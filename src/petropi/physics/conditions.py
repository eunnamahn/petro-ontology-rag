"""The conditions under which an equation of the catalog may be used, in one place.

`PHYSICAL` is the table of physical checks that the validator runs. `conditions_for` lists, for one
equation, everything the proposed system (arm P) checks before it computes: that the inputs are
stated and have usable units, the situation the ontology requires, the physical checks that apply to
the equation's inputs, and the check on mixed pressure bases. Arm B3 reads these sentences on the
formula cards (petropi.baselines.retrieval). P and B3 are therefore compared on the same conditions:
checked by code in one arm, stated as text in the other.

Rule ids are those of benchmark/label_rules.md. The screening ranges of the ontology are not listed:
they are not conditions (a value outside them is computed and flagged).
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

from petropi.physics.catalog import PREMISES
from petropi.schemas import EquationSpec

Values = dict[str, float]


@dataclass(frozen=True)
class PhysicalCheck:
    rule: str | None  # rule id of benchmark/label_rules.md; None: no label rule uses this check
    symbols: tuple[str, ...]  # the check runs when all of these have a value (canonical units)
    symbol: str  # the symbol a failure is reported on
    violated: Callable[[Values], bool]
    message: Callable[[Values], str]
    text: str  # the condition as a sentence for a formula card ("" for the grouped positivity checks)
    example: Values  # values that violate the check (used by the tests)


def _positive(sym: str) -> PhysicalCheck:
    return PhysicalCheck("P3", (sym,), sym, lambda v: v[sym] <= 0,
                         lambda v: f"{sym} must be positive (got {v[sym]:g})", "", {sym: 0.0})


def _bracket_not_positive(v: Values) -> bool:
    return v["re"] > v["rw"] > 0 and math.log(v["re"] / v["rw"]) + v["S"] <= 0


PHYSICAL: tuple[PhysicalCheck, ...] = (
    *(_positive(s) for s in ("k", "h", "mu", "Bo", "re", "rw")),
    PhysicalCheck(
        "P2", ("re", "rw"), "re", lambda v: v["re"] <= v["rw"],
        lambda v: f"drainage radius re={v['re']:g} ft must exceed wellbore radius rw={v['rw']:g} ft",
        "The drainage radius must be larger than the wellbore radius.", {"re": 0.2, "rw": 0.354}),
    PhysicalCheck(
        "P1", ("pe", "pwf"), "pwf", lambda v: v["pwf"] >= v["pe"],
        lambda v: f"pwf={v['pwf']:g} psi must be below pe={v['pe']:g} psi for production",
        "The flowing bottomhole pressure must be below the reservoir pressure: the well is producing.",
        {"pe": 2500.0, "pwf": 2800.0}),
    PhysicalCheck(
        None, ("q",), "q", lambda v: v["q"] < 0, lambda v: "rate must be non-negative",
        "The rate must not be negative.", {"q": -1.0}),
    PhysicalCheck(
        "P4", ("re", "rw", "S"), "S", _bracket_not_positive,
        lambda v: f"skin {v['S']:g} gives an effective wellbore radius "
                  f"{v['rw'] * math.exp(-v['S']):.4g} ft >= re",
        "The bracket in the denominator (the logarithm of re/rw, minus the constant of the equation, "
        "plus the skin factor) must be positive. A skin factor negative enough to make it zero or "
        "negative has no valid answer.", {"re": 660.0, "rw": 0.4, "S": -8.0}),
)

# What the ontology requires on each axis, as a sentence. A situation without a sentence is an error:
# a new equation family has to say how its situations read on a card.
SITUATION: dict[tuple[str, str], str] = {
    ("flow_regime", "steady_state"):
        "Flow is at steady state (constant pressure at the outer boundary). The equation is not for "
        "pseudo-steady-state or transient flow.",
    ("flow_regime", "pseudo_steady_state"):
        "Flow is at pseudo-steady state (closed outer boundary whose effect has been felt). The "
        "equation is not for steady-state or transient flow.",
    ("phase", "single_phase_oil"):
        "The well produces single-phase oil. The equation is not for a gas well, and if a "
        "bubble-point pressure is given, neither the reservoir pressure nor the flowing pressure may "
        "be below it: below the bubble point flow is two-phase. If a bubble-point pressure is given "
        "with a pressure to compare, but a unit cannot be read, the phase cannot be checked and the "
        "equation is not used.",
    ("geometry", "radial"): "Flow is radial. The equation is not for linear flow.",
    ("pressure_reference", "boundary"):
        "The drawdown is measured from the pressure at the outer boundary.",
    ("pressure_reference", "average"):
        "The drawdown is measured from the average reservoir pressure.",
}
PRESSURES = ("pe", "pwf", "Pb")  # symbols whose gauge or absolute basis the validator compares
_ORDER = ("k", "h", "mu", "Bo", "re", "rw", "S", "q", "J", "pe", "pwf", "Pb")  # order of inputs on a card
INPUTS_STATED = "Every input is stated in the question: {inputs}."
UNITS = ("Every value has a unit of the right kind. A value in another unit of that kind is converted "
         "to the unit listed; a unit of the wrong kind means the value cannot be used.")
POSITIVE = "These inputs are positive: {inputs}."
SAME_BASIS = "Pressures that are subtracted are on the same basis: both gauge or both absolute."
ONE_VALUE = ("Each quantity has one value. A question that gives two different values for the same "
             "quantity contradicts itself, and the equation is not used. A value restated in another "
             "unit or with fewer digits (3000 psi and 20.7 MPa) is the same value, not a contradiction.")
# A scope premise as a sentence: what an open axis is read as, and that the answer says so.
PREMISE = ("A question that does not state the {axis} is read as {value}, the scope these equations "
           "are written for, and the answer says so. A {axis} that the question does state is never "
           "read over.")
STATED = ("The {axis} has to be stated in the question (or an admissible assumption disclosed in the "
          "answer): it is not taken as met when the question is silent.")
_WORDS = {"single_phase_oil": "single-phase oil", "radial": "radial flow"}


@dataclass(frozen=True)
class Condition:
    rule: str | None  # rule id of benchmark/label_rules.md, where one applies
    text: str


def _named(spec: EquationSpec, symbols: list[str]) -> str:
    names = {v.symbol: v.name for v in spec.variables}
    return ", ".join(f"{names[s]} ({s})" for s in symbols)


def physical_checks_for(spec: EquationSpec) -> list[PhysicalCheck]:
    """The checks of PHYSICAL whose symbols are all inputs of the equation."""
    have = {v.symbol for v in spec.variables}
    return [c for c in PHYSICAL if have.issuperset(c.symbols)]


def conditions_for(spec: EquationSpec) -> list[Condition]:
    """Every condition that arm P checks before it evaluates this equation, as sentences."""
    required = sorted((v.symbol for v in spec.variables if v.required),
                      key=lambda s: _ORDER.index(s) if s in _ORDER else len(_ORDER))
    out = [Condition("S1", INPUTS_STATED.format(inputs=_named(spec, required))), Condition(None, UNITS)]
    out.append(Condition("S4", ONE_VALUE))
    for axis, value in spec.assumptions.model_dump().items():
        if value != "unknown":
            out.append(Condition(None, SITUATION[(axis, value)]))
            words = axis.replace("_", " ")
            if (axis, value) in PREMISES:
                out.append(Condition(None, PREMISE.format(axis=words, value=_WORDS[value])))
            else:
                out.append(Condition("S3", STATED.format(axis=words)))
    checks = physical_checks_for(spec)
    positive = [c.symbol for c in checks if not c.text]
    if positive:
        out.append(Condition("P3", POSITIVE.format(inputs=_named(spec, positive))))
    out += [Condition(c.rule, c.text) for c in checks if c.text]
    if sum(v.symbol in PRESSURES for v in spec.variables) >= 2:
        out.append(Condition("S5", SAME_BASIS))
    return out


def card_block(spec: EquationSpec) -> str:
    """The conditions as the block that the full formula card carries for arm B3."""
    lines = "\n".join(f"- {c.text}" for c in conditions_for(spec))
    return f"**Conditions for use.** The equation gives a valid number only if all of these hold:\n{lines}"
