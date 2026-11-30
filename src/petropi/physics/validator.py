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
"""

from __future__ import annotations

import math

from petropi.physics.conditions import PHYSICAL, PRESSURES
from petropi.physics.units import pressure_reference, to_canonical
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


def _derived_phase(by_sym: dict[str, ExtractedInput]) -> str | None:
    """A pressure below the bubble point means gas comes out of solution: two-phase flow."""
    if "Pb" not in by_sym:
        return None
    try:
        pb = to_canonical(by_sym["Pb"].value, by_sym["Pb"].unit, "psi")
        below = [s for s in ("pwf", "pe") if s in by_sym
                 and to_canonical(by_sym[s].value, by_sym[s].unit, "psi") < pb]
    except Exception:  # a pressure whose unit cannot be read: no comparison is possible
        return None
    return "two_phase" if below else "single_phase_oil"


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
    by_sym = {i.symbol: i for i in inputs}
    failures: list[Failure] = []
    cautions: list[Caution] = []
    converted: dict[str, float] = {}
    log: list[str] = []

    # 0. every stated value is a number, whether or not this equation uses it
    not_finite = sorted({i.symbol for i in inputs if not math.isfinite(i.value)})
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

    return ValidationResult(eq_id=spec.eq_id, passed=not failures, failures=failures,
                            cautions=cautions, converted=converted, conversion_log=log)
