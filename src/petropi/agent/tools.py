"""Tool layer shared by the MCP server and the agent.

Every tool is a plain function with JSON-compatible arguments and results, so the same code is
exposed over MCP (petropi.agent.mcp_server) and can be bound directly to an agent. A caller can
never run arbitrary code: a number comes only from the allow-listed executor after every check has
passed, and SPARQL access is read-only (SELECT or ASK over the in-memory ontology graph).

What a caller gets that a bare calculator does not give:
- the conditions an equation needs, as text and as checks (`describe_equation`, `check_applicability`)
- no number when a check fails, with failure codes or the question to ask (`compute`, `solve`)
- the source of every equation, and whether a person has confirmed the cited page

What the tools cannot check: they do not see the question. They trust the caller to pass the values
and the situation that the question states, and nothing else. The boundary is therefore strict about
what it can see: symbols outside the vocabulary, a quantity given twice, a value that is not a
finite number and an unknown situation value are reported as BAD_ARGUMENTS, not guessed around.
"""

from __future__ import annotations

import functools
import itertools
from collections import Counter
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from rdflib.namespace import PROV, RDFS
from rdflib.plugins.sparql import prepareQuery
from rdflib.plugins.sparql.parserutils import CompValue

from petropi.baselines.proposed import AXES, POLICIES, VOCAB, answer, select
from petropi.ontology.store import PETRO, default_store
from petropi.physics.catalog import CATALOG, DEFAULTS
from petropi.physics.conditions import conditions_for
from petropi.physics.executor import run
from petropi.physics.validator import validate
from petropi.schemas import (
    EquationSpec,
    ExtractedInput,
    FlowRegime,
    Geometry,
    Phase,
    PressureReference,
    QueryContext,
)

SYMBOLS = sorted(v["symbol"] for v in VOCAB)
TARGETS = sorted({s.output.symbol for s in CATALOG.values()})
MAX_ROWS = 200


class StatedValue(BaseModel):
    """One value that the question states."""

    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(description="Ontology symbol of the quantity (see list_vocabulary).",
                        json_schema_extra={"enum": SYMBOLS})
    value: float = Field(allow_inf_nan=False, description="The number as the question states it.")
    unit: str = Field("", description='The unit as the question writes it, for example "md", "ft", '
                                      '"cP", "psi", "m", "kPa". Empty for a dimensionless quantity.')

    @field_validator("value", mode="before")
    @classmethod
    def _a_number(cls, v: Any) -> Any:
        if isinstance(v, bool):
            raise ValueError("a number is expected, not true or false")
        return v


class Situation(BaseModel):
    """What the question states about the situation. An axis it does not state is left out."""

    model_config = ConfigDict(extra="forbid")

    flow_regime: FlowRegime = Field("unknown", description="Flow regime, if the question states it.")
    phase: Phase = Field("unknown", description="Flowing phase, if the question states it.")
    geometry: Geometry = Field("unknown", description="Flow geometry, if the question states it.")
    pressure_reference: PressureReference = Field(
        "unknown", description="Which reservoir pressure the question's pressure refers to (at the "
                               "outer boundary, or the average), if the question states it.")


Target = Annotated[str, Field(description="Symbol of the quantity asked for. Computable: "
                                          f"{', '.join(TARGETS)}.", json_schema_extra={"enum": SYMBOLS})]
EquationId = Annotated[str, Field(description="Equation id from find_equations, e.g. "
                                              f"{sorted(CATALOG)[0]}.")]
NOT_IN_CATALOG = "not an equation of the catalog"  # the id itself is not repeated in a result
Inputs = Annotated[list[StatedValue] | None, Field(
    description="The values the question states, each quantity once. Never add a value the question "
                "does not state: a missing value is what the checks are there to find.")]
Context = Annotated[Situation | None, Field(
    description="The situation the question states. Leave out what it does not state.")]
Policy = Annotated[Literal["ask", "declare"], Field(
    description='What to do when the answer depends on something the question leaves open. "ask": '
                'return what has to be stated, and no number. "declare": apply the default '
                "assumptions declared in the ontology, and list them with their sources.")]


class BadArguments(ValueError):
    """The caller's arguments cannot be used. Reported to the caller, never raised into its loop."""


def _model(cls: type[BaseModel], data: Any, what: str) -> Any:
    if isinstance(data, cls):
        return data
    try:
        return cls.model_validate(data)
    except ValidationError as e:
        problems = "; ".join(f"{'.'.join(str(p) for p in err['loc']) or 'value'}: {err['msg']}"
                             for err in e.errors())
        raise BadArguments(f"{what}: {problems}") from e


def _ctx(context: Any) -> QueryContext:
    if context is None:
        return QueryContext()
    return QueryContext(**_model(Situation, context, "context").model_dump())


def _inputs(inputs: Any) -> list[ExtractedInput]:
    if inputs is None:
        return []
    if not isinstance(inputs, list | tuple):
        raise BadArguments("inputs must be a list of {symbol, value, unit} objects")
    values = [_model(StatedValue, d, f"inputs[{n}]") for n, d in enumerate(inputs)]
    unknown = sorted({v.symbol for v in values} - set(SYMBOLS))
    if unknown:
        raise BadArguments(f"unknown symbols {unknown}; the vocabulary has {SYMBOLS}. A stated "
                           "quantity without a symbol there is used by no equation: leave it out")
    repeated = sorted(s for s, n in Counter(v.symbol for v in values).items() if n > 1)
    if repeated:
        raise BadArguments(f"{repeated} given more than once; pass each quantity once. If the question "
                           "states two different values for one quantity it contradicts itself: "
                           "report that instead of choosing one")
    return [ExtractedInput(symbol=v.symbol, value=v.value, unit=v.unit) for v in values]


def _target(target: Any) -> str:
    if target not in SYMBOLS:
        raise BadArguments(f"target must be a symbol of the vocabulary {SYMBOLS}; computable: {TARGETS}. "
                           "A quantity without a symbol there cannot be computed by these equations")
    return target


def _policy(policy: str) -> str:
    if policy not in POLICIES:
        raise BadArguments(f"policy must be one of {list(POLICIES)}")
    return policy


def _guarded(fn):
    """Report arguments that cannot be used as a result with an `error` field."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except BadArguments as e:
            return {"error": f"BAD_ARGUMENTS: {e}"}
    return wrapper


def _source(eq_id: str) -> dict[str, str]:
    """Citation of an equation and who has checked the cited page: "verified" (a person),
    "tool_read" (an AI tool read it and no person has confirmed it yet) or "unverified"."""
    g = default_store().graph
    src = g.value(PETRO[eq_id], PROV.wasDerivedFrom)
    if src is None:
        return {"citation": "", "status": "unverified"}
    return {"citation": str(g.value(src, RDFS.label) or ""),
            "status": str(g.value(src, PETRO.verificationStatus) or "unverified")}


def _failures(failures) -> list[dict[str, Any]]:
    return [{"code": f.code.value, "symbol": f.symbol, "message": f.message} for f in failures]


def _spec_summary(spec: EquationSpec) -> dict[str, Any]:
    return {
        "eq_id": spec.eq_id,
        "label": spec.label,
        "output": {"symbol": spec.output.symbol, "unit": spec.output.canonical_unit},
        "requires": {k: v for k, v in spec.assumptions.model_dump().items() if v != "unknown"},
        "inputs": [v.symbol for v in spec.variables],
        "source": _source(spec.eq_id),
    }


def list_vocabulary() -> dict[str, Any]:
    """Ontology variables (symbol, English and Korean names, canonical unit), the situation axes
    with their allowed values, and the quantities that some equation can compute. Call this first
    to map the words of a question to symbols."""
    return {"variables": VOCAB, "axes": AXES, "computable_targets": TARGETS,
            "policies": list(POLICIES)}


@_guarded
def find_equations(target: Target, context: Context = None) -> dict[str, Any]:
    """Equations whose output is `target`, each marked compatible or not with the stated situation,
    with the axes on which it conflicts."""
    target, ctx = _target(target), _ctx(context).model_dump()
    rows = []
    for spec in sorted(CATALOG.values(), key=lambda s: s.eq_id):
        if spec.output.symbol != target:
            continue
        conflicts = [a for a, req in spec.assumptions.model_dump().items()
                     if req != "unknown" and ctx[a] != "unknown" and ctx[a] != req]
        rows.append({**_spec_summary(spec), "compatible": not conflicts, "conflicts": conflicts})
    return {"target": target, "context": ctx, "equations": rows,
            "note": "" if rows else f"no equation in the ontology produces {target}"}


def describe_equation(eq_id: EquationId) -> dict[str, Any]:
    """Everything needed to decide whether an equation may be used: its inputs with canonical
    units, the situation it requires, every condition that is checked before it is evaluated (as
    sentences, with the id of the label rule where one applies), and its cited source.
    `screening_range` is a range of typical values without a published source: a value outside it
    is still computed, with a caution."""
    spec = CATALOG.get(eq_id)
    if spec is None:
        return {"error": f"UNKNOWN_EQUATION: {NOT_IN_CATALOG}", "known": sorted(CATALOG)}
    return {
        **_spec_summary(spec),
        "variables": [{"symbol": v.symbol, "name": v.name, "unit": v.canonical_unit,
                       "screening_range": list(v.screening_range) if v.screening_range else None,
                       "required": v.required} for v in spec.variables],
        "conditions": [{"rule": c.rule, "text": c.text} for c in conditions_for(spec)],
    }


@_guarded
def select_equation(target: Target, inputs: Inputs = None, context: Context = None,
                    policy: Policy = "ask") -> dict[str, Any]:
    """The deterministic selection rule, without the calculation: among the equations that produce
    `target`, those the given inputs come closest to completing and whose required situation does
    not contradict the stated one. If the choice depends on something the question leaves open,
    policy "ask" returns what to ask for and no equation; policy "declare" applies the default
    assumptions declared in the ontology and lists them."""
    sel = select(_target(target), _inputs(inputs), _ctx(context).model_dump(), _policy(policy))
    return {"eq_id": sel.eq_id, "ask": sel.ask, "assumed_inputs": sel.assumed_inputs,
            "assumed_situation": sel.assumed_axes, "reason": sel.reason,
            "declared_defaults": [{"label": d.label, "source": d.source} for d in DEFAULTS]}


@_guarded
def check_applicability(eq_id: EquationId, inputs: Inputs = None,
                        context: Context = None) -> dict[str, Any]:
    """Run the checks of one equation without computing: inputs present, units of the right kind,
    physical conditions, stated situation against the one the equation requires. Returns `passed`,
    the failures with codes such as MISSING_VAR or ASSUMPTION_VIOLATED, and cautions for values
    outside the screening ranges (a caution does not fail the check)."""
    spec = CATALOG.get(eq_id)
    if spec is None:
        return {"eq_id": None, "passed": False, "known": sorted(CATALOG),
                "failures": [{"code": "UNKNOWN_EQUATION", "symbol": None, "message": NOT_IN_CATALOG}]}
    vr = validate(spec, _inputs(inputs), _ctx(context))
    return {"eq_id": eq_id, "passed": vr.passed, "failures": _failures(vr.failures),
            "cautions": [c.message for c in vr.cautions], "conversions": vr.conversion_log,
            "assumed_situation": vr.assumed_situation}


@_guarded
def compute(eq_id: EquationId, inputs: Inputs = None, context: Context = None) -> dict[str, Any]:
    """Evaluate one named equation. Every check runs first; if one fails the status is "abstained"
    and no value is returned, only the failure codes. On success the log records each unit
    conversion and the exact function call, `cautions` lists values outside the screening ranges,
    and `source` cites the equation, so the number can be traced. Use `solve` unless the equation
    has already been chosen."""
    stated, ctx = _inputs(inputs), _ctx(context)
    if eq_id not in CATALOG:
        return {"eq_id": None, "status": "abstained", "value": None, "unit": None, "cautions": [],
                "failures": [{"code": "UNKNOWN_EQUATION", "symbol": None, "message": NOT_IN_CATALOG}],
                "log": [], "source": None, "known": sorted(CATALOG)}
    out = run(eq_id, stated, ctx)
    return {
        "eq_id": eq_id, "status": out.status, "value": out.value, "unit": out.unit,
        "failures": _failures(out.validation.failures),
        "cautions": [c.message for c in out.validation.cautions],
        "assumed_situation": out.validation.assumed_situation,
        "log": out.log, "source": _source(eq_id),
    }


@_guarded
def solve(target: Target, inputs: Inputs = None, context: Context = None,
          policy: Policy = "ask") -> dict[str, Any]:
    """The whole deterministic path for one question: select the equation, check, compute.

    The status is "computed" (a value in `unit`, with its source), "needs_input" (`question_back`
    says what the question has to state before a number is possible) or "refused" (`reason` gives
    the failure codes and what failed). Under policy "declare" a computed value may rest on declared
    defaults: `assumed_inputs` and `assumed_situation` list each one with its source, and the answer
    to the user has to state them. A refusal is a result to report, not an error to work around."""
    target, stated = _target(target), _inputs(inputs)
    ctx, policy = _ctx(context).model_dump(), _policy(policy)
    reply, eq_id = answer(target, stated, ctx, policy)
    status = "computed" if reply.answer_value is not None else \
        "needs_input" if reply.question_back else "refused"
    assumed_situation: dict[str, str] = {}
    if status == "computed":  # declared defaults that chose the equation, and scope premises it relied on
        sel = select(target, stated, ctx, policy)
        premises = validate(CATALOG[eq_id], sel.inputs, QueryContext(**sel.context)).assumed_situation
        assumed_situation = {**sel.assumed_axes, **premises}
    return {
        "status": status, "policy": policy, "value": reply.answer_value, "unit": reply.answer_unit,
        "equation": eq_id, "flow_regime": reply.flow_regime,
        "pressure_reference": reply.pressure_reference, "assumed_inputs": reply.assumed_inputs,
        "assumed_situation": assumed_situation, "cautions": reply.warnings,
        "question_back": reply.question_back, "reason": reply.reason,
        "source": _source(eq_id) if eq_id else None,
    }


def _nodes(node: Any):
    """Every node of a parsed query."""
    if isinstance(node, CompValue):
        yield node
        for child in node.values():
            yield from _nodes(child)
    elif isinstance(node, list | tuple | set):
        for child in node:
            yield from _nodes(child)


def sparql_select(query: str) -> dict[str, Any]:
    """Read-only SPARQL over the ontology graph, for questions the other tools do not answer (for
    example which equations cite a given page). Only SELECT and ASK are accepted; FROM, FROM NAMED
    and SERVICE are refused, so a query cannot reach anything but this graph. The prefixes of the
    ontology (petro:, rdfs:, prov:, ...) are bound. At most 200 rows are returned. The graph is
    small and evaluation has no time limit: keep queries specific."""
    g = default_store().graph
    try:
        prepared = prepareQuery(query, initNs=dict(g.namespaces()))
    except Exception as e:  # an update such as INSERT DATA does not parse as a query either
        return {"error": f"not a SPARQL query ({type(e).__name__}): {str(e)[:200]}"}
    algebra = prepared.algebra
    if algebra.name not in ("SelectQuery", "AskQuery"):
        return {"error": "only SELECT and ASK queries are allowed"}
    if algebra.get("datasetClause") or any(n.name == "ServiceGraphPattern" for n in _nodes(algebra)):
        return {"error": "FROM, FROM NAMED and SERVICE are not allowed: queries run on the ontology "
                         "graph only"}
    try:
        res = g.query(prepared)
        if res.type == "ASK":
            return {"ask": bool(res.askAnswer)}
        rows = [{str(k): str(v) for k, v in r.asdict().items()}
                for r in itertools.islice(res, MAX_ROWS + 1)]
    except Exception as e:  # an evaluation error is reported, not raised into the caller's loop
        return {"error": f"{type(e).__name__}: {str(e)[:200]}"}
    return {"columns": [str(v) for v in res.vars or []], "rows": rows[:MAX_ROWS],
            "truncated": len(rows) > MAX_ROWS}


TOOLS = [list_vocabulary, find_equations, describe_equation, select_equation, check_applicability,
         compute, solve, sparql_select]
