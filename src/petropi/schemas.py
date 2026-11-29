"""Shared data contracts. Every module talks to every other module only through these models."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field


class FailureCode(StrEnum):
    MISSING_VAR = "MISSING_VAR"
    UNIT_MISMATCH = "UNIT_MISMATCH"  # wrong dimension, unparseable unit, mixed pressure references
    OUT_OF_RANGE = "OUT_OF_RANGE"  # outside the equation's declared validity range
    NONPHYSICAL = "NONPHYSICAL"  # e.g. re <= rw, pwf >= pe, non-positive viscosity
    ASSUMPTION_VIOLATED = "ASSUMPTION_VIOLATED"  # question context contradicts equation assumptions
    UNKNOWN_EQUATION = "UNKNOWN_EQUATION"
    NO_APPLICABLE_EQUATION = "NO_APPLICABLE_EQUATION"  # question is outside every equation in the ontology


class VariableSpec(BaseModel):
    symbol: str  # "k"
    name: str  # "permeability"
    iri: str  # "petro:k"
    canonical_unit: str  # Pint unit name used by the equation, e.g. "millidarcy"
    valid_range: tuple[float, float] | None = None  # in canonical_unit
    required: bool = True


# Situation axes the validator compares. "unknown" means the question did not say.
FlowRegime = Literal["steady_state", "pseudo_steady_state", "transient", "unknown"]
Phase = Literal["single_phase_oil", "two_phase", "gas", "unknown"]
Geometry = Literal["radial", "linear", "unknown"]
PressureReference = Literal["boundary", "average", "measured", "unknown"]


class Assumptions(BaseModel):
    flow_regime: FlowRegime = "unknown"
    phase: Phase = "unknown"
    geometry: Geometry = "unknown"
    pressure_reference: PressureReference = "unknown"


class EquationSpec(BaseModel):
    eq_id: str  # "EQ_PI_RADIAL_SS"
    label: str
    variables: list[VariableSpec]
    output: VariableSpec
    assumptions: Assumptions  # what the equation requires; "unknown" = no requirement
    source: str  # bibliographic pointer, filled in when the formula card is written
    implemented_by: str  # key in physics.equations.REGISTRY


class ExtractedInput(BaseModel):
    symbol: str
    value: float
    unit: str = ""  # unit string exactly as it appeared (normalised later)
    source_span: str = ""  # where in the question / chunk it came from


class QueryContext(Assumptions):
    """Situation the question describes, as extracted by the LLM (or written by hand in tests)."""


class Failure(BaseModel):
    code: FailureCode
    symbol: str | None = None
    message: str


class ValidationResult(BaseModel):
    eq_id: str
    passed: bool
    failures: list[Failure] = Field(default_factory=list)
    converted: dict[str, float] = Field(default_factory=dict)  # canonical-unit magnitudes
    conversion_log: list[str] = Field(default_factory=list)


class Outcome(BaseModel):
    """Result of the guarded execution path: either a number or a structured refusal."""

    eq_id: str
    status: Literal["computed", "abstained"]
    value: float | None = None
    unit: str | None = None
    validation: ValidationResult
    log: list[str] = Field(default_factory=list)
