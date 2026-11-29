"""Arm P: LLM extracts, the ontology decides, the guarded executor computes.

1. Extraction (LLM): values with units, the quantity asked for, and the situation on the four
   ontology axes. The prompt lists only ontology vocabulary; the LLM never picks an equation.
2. Selection (deterministic): equations whose output is the target, whose required situation does
   not contradict the stated one, and whose inputs are present. If the question leaves an axis open
   and several equations remain, a fixed default is applied and reported as an assumption.
3. Execution: validator + allow-listed function (petropi.physics.executor). Any failure = refusal.

The output is the same Parsed record the baselines produce, so all arms share one scorer.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict

from rdflib.namespace import RDF, SKOS

from petropi.baselines.runner import Parsed, Record
from petropi.ontology.store import PETRO, default_store
from petropi.physics.catalog import CATALOG
from petropi.physics.executor import run
from petropi.schemas import ExtractedInput, FailureCode, QueryContext

AXES = {
    "flow_regime": ["steady_state", "pseudo_steady_state", "transient", "unknown"],
    "phase": ["single_phase_oil", "two_phase", "gas", "unknown"],
    "geometry": ["radial", "linear", "unknown"],
    "pressure_reference": ["boundary", "average", "measured", "unknown"],
}
# Applied only when the question leaves the axis open and the choice would change the equation.
DEFAULTS = {"flow_regime": "steady_state", "pressure_reference": "boundary"}
DEFAULT_TEXT = {"flow_regime": "steady state (정상상태)",
                "pressure_reference": "boundary pressure pe (경계압력)"}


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
            pseudo_steady_state; average reservoir pressure -> average.
  "explain_only": true if the question asks for an explanation rather than a number.
Allowed symbols (ontology variables): {json.dumps(VOCAB, ensure_ascii=False)}"""

_JSON = re.compile(r"```json\s*(\{.*?\})\s*```", re.S)


def parse_extraction(text: str) -> dict | None:
    m = _JSON.findall(text)
    try:
        return json.loads(m[-1]) if m else json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return None


def _compatible(spec, ctx: dict) -> bool:
    for axis, required in spec.assumptions.model_dump().items():
        stated = ctx.get(axis, "unknown")
        if required != "unknown" and stated != "unknown" and required != stated:
            return False
    return True


def select(target: str | None, inputs: list[ExtractedInput], ctx: dict) -> tuple[str | None, list[str], str]:
    """Return (equation id or None, assumptions applied, reason)."""
    if not target:
        return None, [], "no numeric target"
    have = {i.symbol for i in inputs}
    cands = [s for s in CATALOG.values() if s.output.symbol == target]
    if not cands:
        return None, [], f"no equation produces {target}"
    ok_ctx = [s for s in cands if _compatible(s, ctx)]
    if not ok_ctx:
        # every equation contradicts the stated situation: run the closest one so the validator
        # reports which assumption is violated
        return cands[0].eq_id, [], "situation outside every equation"
    full = [s for s in ok_ctx if {v.symbol for v in s.variables if v.required} <= have]
    pool = full or sorted(ok_ctx, key=lambda s: -len({v.symbol for v in s.variables} & have))[:1]
    applied: list[str] = []
    for axis, default in DEFAULTS.items():
        values = {getattr(s.assumptions, axis) for s in pool}
        if len(values) > 1 and ctx.get(axis, "unknown") == "unknown":
            pool = [s for s in pool if getattr(s.assumptions, axis) in (default, "unknown")]
            applied.append(DEFAULT_TEXT[axis])
    return pool[0].eq_id, applied, "selected"


def run_item_p(client, item: dict, model: str, repeat: int = 0) -> Record:
    try:
        turn = client.chat(EXTRACT_SYSTEM, [{"role": "user", "content": item["question"]}], None)
        ext = parse_extraction(turn.text)
        meta = {"usage": turn.usage or {}, "stop_reason": turn.stop_reason, "response_model": turn.model}
        if ext is None:  # scored as "unparsed", like a baseline answer that cannot be read
            return Record(item["qid"], "P", model, repeat, turn.text, asdict(Parsed(parse_ok=False)), **meta)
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
            parsed = Parsed(None, None, True, "", "explanation requested; no calculation")
            return Record(item["qid"], "P", model, repeat, turn.text, asdict(parsed), **meta)
        eq_id, applied, why = select(ext.get("target"), inputs, ctx)
        if eq_id is None:
            parsed = Parsed(None, None, True, "", f"{FailureCode.NO_APPLICABLE_EQUATION.value}: {why}")
            return Record(item["qid"], "P", model, repeat, turn.text, asdict(parsed), **meta)
        out = run(eq_id, inputs, QueryContext(**ctx))
        assumed = "; ".join(applied) if applied else ""
        ctx_txt = ", ".join(f"{a}={v}" for a, v in ctx.items() if v != "unknown")
        if out.status == "computed":
            parsed = Parsed(out.value, out.unit, False,
                            "; ".join(x for x in [f"assumed {assumed}" if assumed else "", ctx_txt] if x),
                            f"{eq_id}: {' | '.join(out.log)}")
        else:
            codes = sorted({f.code.value for f in out.validation.failures})
            parsed = Parsed(None, None, True, ctx_txt,
                            f"refused by {eq_id}: {', '.join(codes)}; "
                            + "; ".join(f.message for f in out.validation.failures))
        rec = Record(item["qid"], "P", model, repeat, turn.text, asdict(parsed), **meta)
        rec.retrieved = [eq_id]
        return rec
    except Exception as e:
        return Record(item["qid"], "P", model, repeat, "", asdict(Parsed(parse_ok=False)),
                      error=f"{type(e).__name__}: {e}")
