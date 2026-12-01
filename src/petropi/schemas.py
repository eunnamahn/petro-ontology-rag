"""Shared data contracts. Every module talks to every other module only through these models."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field


class FailureCode(StrEnum):
    MISSING_VAR = "MISSING_VAR"
    UNIT_MISMATCH = "UNIT_MISMATCH"  # wrong dimension, unparseable unit, mixed pressure references
    # Outside a hard limit that a source states. The productivity-index family has none: its numeric
    # bounds are screening bounds without a source, and a value outside them is flagged, not refused.
    OUT_OF_RANGE = "OUT_OF_RANGE"
    NONPHYSICAL = "NONPHYSICAL"  # e.g. re <= rw, pwf >= pe, non-positive viscosity
    ASSUMPTION_VIOLATED = "ASSUMPTION_VIOLATED"  # question context contradicts equation assumptions
    UNKNOWN_EQUATION = "UNKNOWN_EQUATION"
    NO_APPLICABLE_EQUATION = "NO_APPLICABLE_EQUATION"  # question is outside every equation in the ontology
    # The equation requires a situation (flow regime, phase, geometry, pressure reference) that the
    # question does not state and that no scope premise of the ontology covers. "Unknown" never
    # counts as meeting a requirement.
    SITUATION_NOT_STATED = "SITUATION_NOT_STATED"
    CONFLICTING_INPUT = "CONFLICTING_INPUT"  # two different values for the same quantity (rule S4)


class VariableSpec(BaseModel):
    symbol: str  # "k"
    name: str  # "permeability"
    iri: str  # "petro:k"
    canonical_unit: str  # Pint unit name used by the equation, e.g. "millidarcy"
    # Typical-value bounds in canonical_unit. They have no published source, so a value outside them
    # yields a caution and never a refusal (benchmark/label_rules.md, section 5).
    screening_range: tuple[float, float] | None = None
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


class DefaultAssumption(BaseModel):
    """An assumption declared in the ontology with a source. Only the P-declare policy applies it,
    and the answer states it. It fills either a variable (symbol, value) or a situation axis."""

    iri: str
    label: str
    source: str
    symbol: str | None = None
    value: float | None = None  # in the variable's canonical unit
    axis: str | None = None
    axis_value: str | None = None
    # A scope premise is not a choice among equations but the scope the whole catalog is written for
    # (label_rules.md, section 3): a question that leaves the axis open is read inside that scope
    # under every policy, and the answer discloses it. Only situations can be premises.
    premise: bool = False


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


class Caution(BaseModel):
    """A soft limit was exceeded: the calculation runs, and the reader is told."""

    symbol: str | None = None
    message: str
    source: str | None = None  # None: the author's screening bound, no published source


class ValidationResult(BaseModel):
    eq_id: str
    passed: bool
    failures: list[Failure] = Field(default_factory=list)
    cautions: list[Caution] = Field(default_factory=list)  # never make `passed` False
    converted: dict[str, float] = Field(default_factory=dict)  # canonical-unit magnitudes
    conversion_log: list[str] = Field(default_factory=list)
    # Axes the question left open that a scope premise filled: axis -> "label (source)". The answer
    # has to disclose each one.
    assumed_situation: dict[str, str] = Field(default_factory=dict)


class Outcome(BaseModel):
    """Result of the guarded execution path: either a number or a structured refusal."""

    eq_id: str
    status: Literal["computed", "abstained"]
    value: float | None = None
    unit: str | None = None
    validation: ValidationResult
    log: list[str] = Field(default_factory=list)
