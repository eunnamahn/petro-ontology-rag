"""Constraint checks run before any equation executes. All failures are collected, not just the first.

Hard checks refuse: a missing input, a unit of the wrong dimension, mixed gauge and absolute pressures,
a non-physical value, a stated situation the equation does not cover. They are the rules of
benchmark/label_rules.md, and petropi.physics.conditions lists them as the sentences that arm B3
reads on the formula cards. The numeric screening bounds of the ontology have no published source, so
a value outside them is reported as a caution and the calculation still runs.

One check is about the code path and not about the question, so the cards have no sentence for it:
a value that is not a finite number (NaN or infinity, from a malformed extraction or tool call, or
from a unit conversion that overflows) is refused. Comparisons with NaN are false, so without this
check such a value would pass every test below.

A unit string is text from outside, and the unit library raises many kinds of error on text that is
not a unit ("10^3 m3/d", "100", "((", "1/0"): any of them means that the unit cannot be used.

A check that cannot be made fails; it never passes by default. In particular:
- "unknown" on a situation axis does not meet the equation's requirement. An open phase or geometry
  is filled by the scope premise the ontology declares for it (petropi.physics.catalog.PREMISES),
  and the result lists it in `assumed_situation` for the answer to disclose. An open axis that no
  premise covers (the flow regime or the pressure reference of the radial forms) fails with
  SITUATION_NOT_STATED (reported when nothing stated has failed): the caller has to ask for it, or
  apply a declared default first.
- a bubble-point pressure, or a pressure compared with it, whose unit cannot be read leaves the
  phase undecided, so the phase requirement fails instead of being skipped.
- a bubble-point pressure with no stated pressure to compare it with decides nothing about the phase.
- two different values for the same quantity are a contradiction (rule S4), not "use the last one".
  A value restated in another unit, or with fewer digits, is the same value: two statements agree
  when their rounding intervals overlap (20.7 MPa is 20.65 to 20.75 MPa, which contains 3000 psi),
  and the statement with the narrowest interval is the one used.
"""

from __future__ import annotations

import math
from decimal import Decimal

from petropi.physics.catalog import PREMISES
from petropi.physics.conditions import PHYSICAL, PRESSURES
from petropi.physics.units import parse_quantity, pressure_reference, to_canonical
from petropi.schemas import (
    Caution,
    EquationSpec,
    ExtractedInput,
    Failure,
    FailureCode,
    QueryContext,
    ValidationResult,
)


def _physical_checks(v: dict[str, float]) -> list[Failure]:
    """Run the table of physical checks (petropi.physics.conditions) on the values that are present."""
    return [Failure(code=FailureCode.NONPHYSICAL, symbol=c.symbol, message=c.message(v))
            for c in PHYSICAL if all(s in v for s in c.symbols) and c.violated(v)]


UNDECIDED = "undecided"


def _derived_phase(by_sym: dict[str, ExtractedInput]) -> str | None:
    """A pressure below the bubble point means gas comes out of solution: two-phase flow.
    None: no bubble point, or no pressure to compare it with, so nothing is derived.
    UNDECIDED: there is a comparison to make, but a unit cannot be read."""
    if "Pb" not in by_sym or not any(s in by_sym for s in ("pwf", "pe")):
        return None
    try:
        pb = to_canonical(by_sym["Pb"].value, by_sym["Pb"].unit, "psi")
        below = [s for s in ("pwf", "pe") if s in by_sym
                 and to_canonical(by_sym[s].value, by_sym[s].unit, "psi") < pb]
    except Exception:  # a pressure whose unit cannot be read: no comparison is possible
        return UNDECIDED
    return "two_phase" if below else "single_phase_oil"


def _half_step(value: float) -> float:
    """Half of the last decimal place a value is written to: 20.7 stands for 20.65 to 20.75, and 3000
    for 2999.5 to 3000.5. A number is read as exact to its last written digit, which is the narrow
    reading: it reports a conflict sooner."""
    if not math.isfinite(value):
        return math.nan
    if float(value).is_integer():
        return 0.5
    return 0.5 * 10.0 ** Decimal(repr(float(value))).as_tuple().exponent


def _one_value(inputs: list[ExtractedInput]) -> tuple[list[ExtractedInput], list[Failure], list[str]]:
    """Rule S4 for quantities: a quantity stated twice has to be stated consistently.

    Returns the inputs with one statement per quantity, the conflicts, and a log line for every
    quantity that was restated consistently. Statements agree when their rounding intervals, in a
    common unit, overlap; the one with the narrowest interval is kept. Pressures restated on
    different bases (gauge and absolute) are not compared: that needs an atmospheric pressure the
    question does not give, and it is refused like any other mix of the two bases."""
    groups: dict[str, list[ExtractedInput]] = {}
    for i in inputs:
        groups.setdefault(i.symbol, []).append(i)
    kept: list[ExtractedInput] = []
    failures: list[Failure] = []
    log: list[str] = []
    for sym, group in groups.items():
        if len(group) == 1:
            kept.append(group[0])
            continue
        shown = ", ".join(f"{g.value:g} {g.unit}".strip() for g in group)
        bases = {pressure_reference(g.unit) for g in group} - {"unspecified"}
        if sym in PRESSURES and len(bases) > 1:
            kept.append(group[0])
            failures.append(Failure(code=FailureCode.UNIT_MISMATCH, symbol=sym,
                                    message=f"{sym} is stated on gauge and absolute bases ({shown})"))
            continue
        try:
            common = parse_quantity(1.0, group[0].unit).units
            spans = [sorted(float(parse_quantity(g.value + d, g.unit).to(common).magnitude)
                            for d in (-_half_step(g.value), _half_step(g.value))) for g in group]
            agree = all(math.isfinite(x) for span in spans for x in span) \
                and max(lo for lo, _ in spans) <= min(hi for _, hi in spans)
        except Exception:  # a unit that cannot be read or compared: only identical statements agree
            spans, agree = [], len({(g.value, g.unit.strip()) for g in group}) == 1
        if not agree:
            kept.append(group[0])
            failures.append(Failure(code=FailureCode.CONFLICTING_INPUT, symbol=sym,
                                    message=f"{sym} is stated with different values ({shown})"))
            continue
        best = min(range(len(group)), key=lambda n: spans[n][1] - spans[n][0]) if spans else 0
        kept.append(group[best])
        if len({(g.value, g.unit.strip()) for g in group}) > 1:
            used = f"{group[best].value:g} {group[best].unit}".strip()
            log.append(f"{sym} is stated more than once ({shown}): the values agree within rounding, "
                       f"and {used} is used")
    return kept, failures, log


def _assumption_checks(spec: EquationSpec, ctx: QueryContext, derived: str | None = None) -> list[Failure]:
    out: list[Failure] = []
    for axis in ("flow_regime", "phase", "geometry", "pressure_reference"):
        required = getattr(spec.assumptions, axis)
        stated = getattr(ctx, axis)
        if required != "unknown" and stated != "unknown" and required != stated:
            found = f"a stated pressure is below the bubble point Pb ({stated})" \
                if axis == "phase" and derived else f"question states {stated}"
            out.append(Failure(
                code=FailureCode.ASSUMPTION_VIOLATED, symbol=axis,
                message=f"{spec.eq_id} requires {axis}={required}, {found}",
            ))
    return out


def validate(spec: EquationSpec, inputs: list[ExtractedInput],
             ctx: QueryContext | None = None) -> ValidationResult:
    ctx = ctx or QueryContext()
    stated = inputs  # every statement, also a repeated one: each has to be a number
    inputs, failures, log = _one_value(inputs)
    by_sym = {i.symbol: i for i in inputs}
    cautions: list[Caution] = []
    converted: dict[str, float] = {}

    # 0. every stated value is a number, whether or not this equation uses it
    not_finite = sorted({i.symbol for i in stated if not math.isfinite(i.value)})
    failures += [Failure(code=FailureCode.NONPHYSICAL, symbol=s, message=f"{s} is not a finite number")
                 for s in not_finite]

    # 1. presence
    for var in spec.variables:
        if var.required and var.symbol not in by_sym:
            failures.append(Failure(code=FailureCode.MISSING_VAR, symbol=var.symbol,
                                    message=f"missing {var.name} ({var.symbol})"))

    # 2. dimension + conversion, 3. screening range (caution only)
    for var in spec.variables:
        inp = by_sym.get(var.symbol)
        if inp is None or var.symbol in not_finite:
            continue
        try:
            val = to_canonical(inp.value, inp.unit, var.canonical_unit)
        except Exception as e:  # wrong dimension, unknown unit, or text that is not a unit at all
            failures.append(Failure(code=FailureCode.UNIT_MISMATCH, symbol=var.symbol,
                                    message=f"{var.symbol}: cannot use '{inp.unit}' as "
                                            f"{var.canonical_unit} ({type(e).__name__})"))
            continue
        if not math.isfinite(val):
            failures.append(Failure(code=FailureCode.NONPHYSICAL, symbol=var.symbol,
                                    message=f"{var.symbol} in {var.canonical_unit} is not a finite number"))
            continue
        converted[var.symbol] = val
        if inp.unit.strip() and abs(val - inp.value) > 1e-12 * max(1.0, abs(val)):
            log.append(f"{var.symbol}: {inp.value:g} {inp.unit} -> {val:.6g} {var.canonical_unit}")
        if var.screening_range is not None:
            lo, hi = var.screening_range
            if not lo <= val <= hi:
                cautions.append(Caution(
                    symbol=var.symbol,
                    message=f"{var.symbol} = {val:.4g} {var.canonical_unit} is outside the usual range "
                            f"[{lo:g}, {hi:g}] (screening bound, no published source): check the value "
                            "and its unit"))

    # mixed gauge/absolute pressures cannot be subtracted
    refs = {s: pressure_reference(by_sym[s].unit) for s in PRESSURES if s in by_sym}
    explicit = {r for r in refs.values() if r != "unspecified"}
    if len(explicit) > 1:
        failures.append(Failure(code=FailureCode.UNIT_MISMATCH, symbol="pwf",
                                message=f"mixed pressure references {refs}"))

    # 4. physical constraints, 5. assumptions
    failures += _physical_checks(converted)
    derived = _derived_phase(by_sym)
    undecided = derived == UNDECIDED
    if undecided:
        derived = None
        if spec.assumptions.phase == "single_phase_oil":
            failures.append(Failure(code=FailureCode.UNIT_MISMATCH, symbol="Pb",
                                    message="a bubble-point pressure is stated, but a pressure unit cannot "
                                            "be read, so whether the flow is single-phase cannot be checked"))
    if derived == "two_phase" and ctx.phase == "single_phase_oil":
        failures.append(Failure(code=FailureCode.ASSUMPTION_VIOLATED, symbol="Pb",
                                message="question states single-phase oil, but a pressure is below Pb"))
        derived = None
    elif derived and ctx.phase == "unknown":
        ctx = ctx.model_copy(update={"phase": derived})
        log.append(f"phase derived from Pb: {derived}")
    else:
        derived = None
    failures += _assumption_checks(spec, ctx, derived)

    # 6. a required situation the question leaves open: a scope premise, or a failure
    assumed: dict[str, str] = {}
    unstated: list[Failure] = []
    for axis in ("flow_regime", "phase", "geometry", "pressure_reference"):
        required = getattr(spec.assumptions, axis)
        if required == "unknown" or getattr(ctx, axis) != "unknown":
            continue
        premise = PREMISES.get((axis, required))
        if premise is not None and not (axis == "phase" and undecided):
            assumed[axis] = f"{premise.label} ({premise.source})"
            log.append(f"{axis} not stated: read as {required}, the scope of the catalog")
        elif not (axis == "phase" and undecided):  # an undecided phase has failed above already
            unstated.append(Failure(code=FailureCode.SITUATION_NOT_STATED, symbol=axis,
                                    message=f"{spec.eq_id} requires {axis}={required}, which the question "
                                            "does not state"))
    # An unstated situation is what to ask for, not a reason to refuse: it is reported when nothing
    # stated has failed. Either way the result does not pass.
    if not failures:
        failures = unstated

    return ValidationResult(eq_id=spec.eq_id, passed=not failures, failures=failures,
                            cautions=cautions, converted=converted, conversion_log=log,
                            assumed_situation=assumed)
