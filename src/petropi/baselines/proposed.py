"""Arm P: the LLM extracts, the ontology decides, the guarded executor computes.

1. Extraction (LLM): values with units, the quantity asked for, and the situation on the four
   ontology axes. The prompt lists only ontology vocabulary; the LLM never picks an equation.
2. Selection (deterministic): among the equations whose output is the target, those that the given
   inputs come closest to completing, minus those whose required situation contradicts the stated
   one. What happens when the question leaves something open is the policy:
   - "ask" (P-ask, the configuration of the confirmatory tests): no defaults. If an input is missing,
     or the answer depends on a flow regime or pressure reference the question does not state, P
     returns no number and names what it needs.
   - "declare" (P-declare, secondary): applies the default assumptions declared in the ontology,
     each with its source, and states them in the answer.
3. Execution: validator + allow-listed function (petropi.physics.executor). Any failure = refusal.

The output has the fields of the baselines' final JSON, filled from P's own trace, so all arms share
one scorer.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field

from rdflib.namespace import RDF, SKOS

from petropi.baselines.runner import Parsed, Record, question_of
from petropi.ontology.store import PETRO, default_store
from petropi.physics.catalog import CATALOG, CHOICE_DEFAULTS
from petropi.physics.executor import run
from petropi.physics.validator import validate
from petropi.schemas import ExtractedInput, FailureCode, QueryContext

AXES = {
    "flow_regime": ["steady_state", "pseudo_steady_state", "transient", "unknown"],
    "phase": ["single_phase_oil", "two_phase", "gas", "unknown"],
    "geometry": ["radial", "linear", "unknown"],
    "pressure_reference": ["boundary", "average", "measured", "unknown"],
}
POLICIES = ("ask", "declare")
ARM_NAMES = {"ask": "P", "declare": "P-declare"}
# Axes on which equations with the same inputs differ; an open one changes the answer.
OPEN_AXES = {
    "flow_regime": "the flow regime (steady state or pseudo-steady state)",
    "pressure_reference": "the reservoir pressure the answer refers to (outer boundary or average)",
}
VAR_NAMES = {v.symbol: v.name for spec in CATALOG.values() for v in [*spec.variables, spec.output]}


def _vocabulary() -> list[dict]:
    """Variable symbols with their bilingual labels and canonical units, read from the ontology."""
    g, out, seen = default_store().graph, [], set()
    for v in g.subjects(RDF.type, PETRO.Variable):
        sym = str(g.value(v, PETRO.symbol) or "")
        if not sym or sym in seen:
            continue
        seen.add(sym)
        names = sorted({str(x) for p in (SKOS.prefLabel, SKOS.altLabel) for x in g.objects(v, p)})
        out.append({"symbol": sym, "names": names, "unit": str(g.value(v, PETRO.canonicalUnitPint))})
    return sorted(out, key=lambda d: d["symbol"])


VOCAB = _vocabulary()
TARGETS = sorted({spec.output.symbol for spec in CATALOG.values()})

EXTRACT_SYSTEM = f"""You extract data from a petroleum engineering question. Do not solve it.
Return one JSON object in a ```json block with keys:
  "target": the symbol of the quantity asked for, one of {TARGETS}, or null if the question asks for
            something else (an explanation, a forecast, a quantity not in this list)
  "inputs": list of {{"symbol", "value", "unit"}} for values STATED in the question, units exactly as
            written ("" for dimensionless). Never invent or default a missing value.
  "context": one value per axis, "unknown" unless the question states or clearly implies it:
            {json.dumps(AXES, ensure_ascii=False)}
            Examples of clear implication: "생산 개시 직후"/early production -> transient; gas well -> gas;
            pressure maintained by injection -> steady_state; closed boundary that has reached PSS ->
            pseudo_steady_state; average reservoir pressure -> average; pressure at the outer
            boundary (pe) -> boundary.
  "explain_only": true if the question asks for an explanation rather than a number.
Allowed symbols (ontology variables): {json.dumps(VOCAB, ensure_ascii=False)}"""

_JSON = re.compile(r"```json\s*(\{.*?\})\s*```", re.S)


def parse_extraction(text: str) -> dict | None:
    m = _JSON.findall(text)
    try:
        return json.loads(m[-1]) if m else json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return None


@dataclass
class Selection:
    eq_id: str | None = None  # None: nothing is executed
    inputs: list[ExtractedInput] = field(default_factory=list)  # stated values plus applied defaults
    assumed_inputs: list[dict] = field(default_factory=list)  # defaults applied to inputs (declare)
    assumed_axes: dict[str, str] = field(default_factory=dict)  # axis -> source of the default (declare)
    ask: list[str] = field(default_factory=list)  # what must be stated before a number is possible
    reason: str = ""
    context: dict = field(default_factory=dict)  # stated situation plus the axes a declared default filled


def _compatible(spec, ctx: dict) -> bool:
    for axis, required in spec.assumptions.model_dump().items():
        stated = ctx.get(axis, "unknown")
        if required != "unknown" and stated != "unknown" and required != stated:
            return False
    return True


def _named(symbol: str) -> str:
    return f"{symbol} ({VAR_NAMES.get(symbol, symbol)})"


def select(target: str | None, inputs: list[ExtractedInput], ctx: dict, policy: str = "ask") -> Selection:
    """Pick the equation to execute, or say what must be stated first. Deterministic."""
    if policy not in POLICIES:
        raise ValueError(policy)
    if not target:
        return Selection(reason="no numeric target")
    cands = sorted((s for s in CATALOG.values() if s.output.symbol == target), key=lambda s: s.eq_id)
    if not cands:
        return Selection(reason=f"no equation produces {target}")
    fill = {d.symbol: d for d in CHOICE_DEFAULTS if d.symbol} if policy == "declare" else {}
    axis_default = {d.axis: d for d in CHOICE_DEFAULTS if d.axis} if policy == "declare" else {}
    have = {i.symbol for i in inputs}

    def lacking(spec) -> set[str]:
        return {v.symbol for v in spec.variables if v.required} - have - fill.keys()

    # The inputs given show which equations the question is about.
    fewest = min(len(lacking(s)) for s in cands)
    closest = [s for s in cands if len(lacking(s)) == fewest]
    pool = [s for s in closest if _compatible(s, ctx)]
    if not pool:  # the stated situation contradicts them all: say what each one requires
        clash = "; ".join(
            f"{s.eq_id} requires " + ", ".join(
                f"{a}={r}" for a, r in s.assumptions.model_dump().items()
                if r != "unknown" and ctx.get(a, "unknown") not in ("unknown", r))
            for s in closest)
        return Selection(closest[0].eq_id, inputs, reason=f"situation outside every equation ({clash})",
                         context=dict(ctx))

    assumed_axes: dict[str, str] = {}
    resolved = dict(ctx)
    for axis in OPEN_AXES:  # declare: narrow an open axis to its declared default
        d = axis_default.get(axis)
        differs = len({getattr(s.assumptions, axis) for s in pool}) > 1
        if d and differs and ctx.get(axis, "unknown") == "unknown" \
                and any(getattr(s.assumptions, axis) == d.axis_value for s in pool):
            pool = [s for s in pool if getattr(s.assumptions, axis) == d.axis_value]
            assumed_axes[axis] = f"{d.label} ({d.source})"
            resolved[axis] = d.axis_value
    open_axes = [a for a in OPEN_AXES if len({getattr(s.assumptions, a) for s in pool}) > 1]

    spec = pool[0]
    need = {v.symbol: v for v in spec.variables if v.required and v.symbol not in have}
    filled = [(fill[s], v) for s, v in sorted(need.items()) if s in fill]
    used = inputs + [ExtractedInput(symbol=d.symbol, value=d.value, unit=v.canonical_unit,
                                    source_span=f"default: {d.label}") for d, v in filled]
    assumed_inputs = [{"symbol": d.symbol, "value": d.value, "unit": "", "source": d.source}
                      for d, _ in filled]
    ask = [_named(s) for s in sorted(need) if s not in fill] + [OPEN_AXES[a] for a in open_axes]
    if not ask:
        return Selection(spec.eq_id, used, assumed_inputs, assumed_axes, reason="selected", context=resolved)
    # Something is open. Asking helps only if stating it could lead to a number: when what is stated
    # already fails a hard check in every candidate, refuse for that reason instead.
    open_codes = {FailureCode.MISSING_VAR, FailureCode.SITUATION_NOT_STATED}
    blocked = all(any(f.code not in open_codes
                      for f in validate(s, used, QueryContext(**resolved)).failures) for s in pool)
    if blocked:
        return Selection(spec.eq_id, used, assumed_inputs, assumed_axes, reason="stated values fail a check",
                         context=resolved)
    return Selection(None, used, assumed_inputs, assumed_axes, ask,
                     reason=f"candidates: {', '.join(s.eq_id for s in pool)}", context=resolved)


def _stated(ctx: dict, axis: str) -> str | None:
    return None if ctx.get(axis, "unknown") == "unknown" else ctx[axis]


def answer(target: str | None, inputs: list[ExtractedInput], ctx: dict,
           policy: str = "ask") -> tuple[Parsed, str | None]:
    """Deterministic part of P: from an extraction to the reply fields. Returns (reply, equation id)."""
    sel = select(target, inputs, ctx, policy)
    stated = {a: _stated(ctx, a) for a in OPEN_AXES}
    if sel.eq_id is None and sel.ask:
        need = "; ".join(sel.ask)
        return Parsed(question_back=f"Please state: {need}.", **stated,
                      reason=f"no number yet: the answer depends on {need}, which the question does "
                             f"not state ({sel.reason})"), None
    if sel.eq_id is None:
        return Parsed(reason=f"{FailureCode.NO_APPLICABLE_EQUATION.value}: {sel.reason}", **stated), None
    out = run(sel.eq_id, sel.inputs, QueryContext(**(sel.context or ctx)))
    spec = CATALOG[sel.eq_id]
    if out.status != "computed":
        codes = sorted({f.code.value for f in out.validation.failures})
        missing = [_named(f.symbol) for f in out.validation.failures if f.code == FailureCode.MISSING_VAR]
        # An unstated situation is worth asking for only when nothing stated has already failed.
        if all(f.code in (FailureCode.MISSING_VAR, FailureCode.SITUATION_NOT_STATED)
               for f in out.validation.failures):
            missing += [f"the {f.symbol.replace('_', ' ')}" for f in out.validation.failures
                        if f.code == FailureCode.SITUATION_NOT_STATED]
        return Parsed(equation=sel.eq_id, **stated,
                      question_back=f"Please state: {'; '.join(missing)}." if missing else "",
                      reason=f"refused by {sel.eq_id} ({sel.reason}): {', '.join(codes)}; "
                             + "; ".join(f.message for f in out.validation.failures)), sel.eq_id
    used = {a: None if getattr(spec.assumptions, a) == "unknown" else getattr(spec.assumptions, a)
            for a in OPEN_AXES}
    assumed = [f"assumed {text}" for text in sel.assumed_axes.values()] + \
              [f"assumed {text}" for text in out.validation.assumed_situation.values()] + \
              [f"assumed {a['symbol']} = {a['value']:g} ({a['source']})" for a in sel.assumed_inputs]
    return Parsed(out.value, out.unit, sel.eq_id, used["flow_regime"], used["pressure_reference"],
                  sel.assumed_inputs, [c.message for c in out.validation.cautions], "",
                  " | ".join([f"{sel.eq_id}", *assumed, *out.log])), sel.eq_id


def run_item_p(client, item: dict, model: str, repeat: int = 0, lang: str = "en",
               policy: str = "ask") -> Record:
    arm = ARM_NAMES[policy]
    try:
        turn = client.chat(EXTRACT_SYSTEM, [{"role": "user", "content": question_of(item, lang)}], None)
        ext = parse_extraction(turn.text)
        meta = {"usage": turn.usage or {}, "stop_reason": turn.stop_reason, "response_model": turn.model,
                "lang": lang}
        if not isinstance(ext, dict):  # scored as "unparsed", like a baseline answer that cannot be read
            return Record(item["qid"], arm, model, repeat, turn.text, asdict(Parsed(parse_ok=False)), **meta)
        inputs = []
        for d in ext.get("inputs") or []:
            try:
                inputs.append(ExtractedInput(symbol=str(d["symbol"]), value=float(d["value"]),
                                             unit=str(d.get("unit") or "")))
            except (KeyError, TypeError, ValueError):
                continue
        ctx = {a: (ext.get("context") or {}).get(a, "unknown") for a in AXES}
        ctx = {a: (v if v in AXES[a] else "unknown") for a, v in ctx.items()}
        if ext.get("explain_only"):
            parsed = Parsed(reason="explanation requested; no calculation")
            return Record(item["qid"], arm, model, repeat, turn.text, asdict(parsed), **meta)
        parsed, eq_id = answer(ext.get("target"), inputs, ctx, policy)
        rec = Record(item["qid"], arm, model, repeat, turn.text, asdict(parsed), **meta)
        rec.retrieved = [eq_id] if eq_id else []
        return rec
    except Exception as e:
        return Record(item["qid"], arm, model, repeat, "", asdict(Parsed(parse_ok=False)),
                      error=f"{type(e).__name__}: {e}", lang=lang)
