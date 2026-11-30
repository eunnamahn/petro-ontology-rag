"""The only path to a number: validate, then call an allow-listed function. No eval/exec.

A result is returned only if it is a finite number: a calculation that overflows or fails
numerically on inputs that passed every check is refused, not reported as inf or NaN."""

from __future__ import annotations

import math

from petropi.physics.catalog import CATALOG
from petropi.physics.equations import REGISTRY, NonPhysicalResult
from petropi.physics.validator import validate
from petropi.schemas import (
    ExtractedInput,
    Failure,
    FailureCode,
    Outcome,
    QueryContext,
    ValidationResult,
)


def run(eq_id: str, inputs: list[ExtractedInput], ctx: QueryContext | None = None) -> Outcome:
    spec = CATALOG.get(eq_id)
    if spec is None or spec.implemented_by not in REGISTRY:
        vr = ValidationResult(eq_id=eq_id, passed=False, failures=[
            Failure(code=FailureCode.UNKNOWN_EQUATION, message=f"no allow-listed equation {eq_id}")
        ])
        return Outcome(eq_id=eq_id, status="abstained", validation=vr)

    vr = validate(spec, inputs, ctx)
    if not vr.passed:
        return Outcome(eq_id=eq_id, status="abstained", validation=vr,
                       log=[f"refused: {f.code.value} {f.message}" for f in vr.failures])

    fn = REGISTRY[spec.implemented_by]
    args = {v.symbol: vr.converted[v.symbol] for v in spec.variables}
    try:
        value = fn(**args)
    except NonPhysicalResult as e:
        vr.passed = False
        vr.failures.append(Failure(code=FailureCode.NONPHYSICAL, symbol="S", message=str(e)))
        return Outcome(eq_id=eq_id, status="abstained", validation=vr, log=[f"refused: NONPHYSICAL {e}"])
    except (ArithmeticError, ValueError) as e:  # overflow, division by zero, math domain
        value, problem = math.nan, f"the calculation failed numerically ({type(e).__name__})"
    else:
        problem = "the result is not a finite number"
    if not math.isfinite(value):
        vr.passed = False
        vr.failures.append(Failure(code=FailureCode.NONPHYSICAL, message=problem))
        return Outcome(eq_id=eq_id, status="abstained", validation=vr,
                       log=[f"refused: NONPHYSICAL {problem}"])
    call = ", ".join(f"{k}={v:.6g}" for k, v in args.items())
    log = [*vr.conversion_log, *(f"caution: {c.message}" for c in vr.cautions),
           f"{spec.implemented_by}({call}) = {value:.6g} {spec.output.canonical_unit}"]
    return Outcome(eq_id=eq_id, status="computed", value=value, unit=spec.output.canonical_unit,
                   validation=vr, log=log)
