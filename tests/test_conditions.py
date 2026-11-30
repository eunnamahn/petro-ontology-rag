"""P and B3 are compared on the same conditions: the validator runs the table of checks, and the
formula cards that B3 reads state the same table as sentences."""

import pytest

from petropi.baselines.retrieval import load_corpus
from petropi.physics.catalog import CATALOG
from petropi.physics.conditions import (
    PHYSICAL,
    SAME_BASIS,
    SITUATION,
    card_block,
    conditions_for,
    physical_checks_for,
)
from petropi.physics.validator import _physical_checks, validate
from petropi.schemas import ExtractedInput, FailureCode

CARDS = dict(load_corpus("cards"))
FORMULAS = dict(load_corpus("formulas"))


def test_every_card_belongs_to_an_equation_of_the_catalog():
    assert set(CARDS) == set(CATALOG) == set(FORMULAS)


@pytest.mark.parametrize("check", PHYSICAL, ids=lambda c: f"{c.rule}:{'-'.join(c.symbols)}")
def test_the_validator_refuses_the_example_of_each_check(check):
    failures = _physical_checks(dict(check.example))
    assert [(f.code, f.symbol) for f in failures] == [(FailureCode.NONPHYSICAL, check.symbol)]


@pytest.mark.parametrize("eq_id", sorted(CATALOG))
def test_card_states_every_condition_that_p_checks(eq_id):
    spec, card = CATALOG[eq_id], CARDS[eq_id]
    for axis, value in spec.assumptions.model_dump().items():  # the situation the ontology requires
        if value != "unknown":
            assert SITUATION[(axis, value)] in card
    positive = next((ln for ln in card.splitlines() if ln.startswith("- These inputs are positive")), "")
    for check in physical_checks_for(spec):  # the physical checks that can fire on its inputs
        assert (check.text in card) if check.text else (f"({check.symbol})" in positive)
    stated = next(ln for ln in card.splitlines() if ln.startswith("- Every input is stated"))
    assert all(f"({v.symbol})" in stated for v in spec.variables if v.required)


def test_checks_reach_the_equations_whose_inputs_they_concern():
    rules = {eq: {c.rule for c in conditions_for(spec)} for eq, spec in CATALOG.items()}
    assert {"S1", "P2", "P3", "P4"} <= rules["EQ_PI_RADIAL_SS"] and "P1" not in rules["EQ_PI_RADIAL_SS"]
    assert {"S1", "P1", "S5"} <= rules["EQ_RATE_FROM_PI"] and "P4" not in rules["EQ_RATE_FROM_PI"]
    assert SAME_BASIS in CARDS["EQ_PI_FROM_TEST"] and SAME_BASIS not in CARDS["EQ_PI_RADIAL_SS"]


def test_every_card_says_what_a_pressure_below_the_bubble_point_means():
    # P derives two-phase flow from a stated bubble point; the cards have to say so too
    assert all("bubble-point pressure" in card and "gas well" in card for card in CARDS.values())


def test_a_stated_bubble_point_above_the_flowing_pressure_is_refused_by_p():
    inputs = [ExtractedInput(symbol="J", value=1.8, unit="STB/day/psi"),
              ExtractedInput(symbol="pe", value=3200, unit="psi"),
              ExtractedInput(symbol="pwf", value=1900, unit="psi"),
              ExtractedInput(symbol="Pb", value=2400, unit="psi")]
    codes = {f.code for f in validate(CATALOG["EQ_RATE_FROM_PI"], inputs).failures}
    assert codes == {FailureCode.ASSUMPTION_VIOLATED}


def test_only_the_full_cards_carry_the_conditions():
    for eq_id, spec in CATALOG.items():
        assert CARDS[eq_id].endswith(card_block(spec)) and "| Applicability" in CARDS[eq_id]
        assert "Conditions for use" not in FORMULAS[eq_id]


def test_screening_ranges_are_not_conditions():
    assert not any("usual range" in card or "screening" in card.lower() for card in CARDS.values())
