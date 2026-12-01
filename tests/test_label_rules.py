"""The rule table (benchmark/label_rules.md) and its executable form (scripts/pi_label_rules.py)."""

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from pi_label_rules import COMBINATIONS, RULES, NoRule, label_item  # noqa: E402
from reference_handcalc import rate_generalized_vogel  # noqa: E402

from petropi.physics.catalog import CATALOG, DEFAULTS, PREMISES  # noqa: E402

TABLE = (ROOT / "benchmark" / "label_rules.md").read_text(encoding="utf-8")
WELL = {"k": (50.0, "md"), "h": (30.0, "ft"), "mu": (1.2, "cP"), "Bo": (1.25, "RB/STB"),
        "re": (1000.0, "ft"), "rw": (0.354, "ft"), "S": (2.0, "")}
RATE = {"J": (1.8, "STB/day/psi"), "pe": (3200, "psi"), "pwf": (1900, "psi")}


def without(*symbols):
    return {s: v for s, v in WELL.items() if s not in symbols}


def test_code_and_table_list_the_same_rules():
    in_table = set(re.findall(r"^\| ([SPB]\d) \|", TABLE, flags=re.M))
    assert in_table == set(RULES)
    for rule, kind in re.findall(r"^\| (B\d) \|.*\| `(two_source|single_source)` \|$", TABLE, flags=re.M):
        assert RULES[rule]["sources"] == kind
    assert len(re.findall(r"`(?:two|single)_source` \|$", TABLE, flags=re.M)) == 6  # every B row says which
    for _, _, _, source in COMBINATIONS:  # every admissible combination cites what the table cites
        assert source in TABLE


def test_defaults_declared_in_the_ontology_are_admissible_assumptions_of_the_table():
    """P-declare may only apply what the rule table accepts when disclosed (analysis plan, section 2)."""
    axes = {d.axis: d.axis_value for d in DEFAULTS if d.axis}
    assert (axes["flow_regime"], axes["pressure_reference"]) in {(r, p) for r, p, _, _ in COMBINATIONS}
    assert [(d.symbol, d.value) for d in DEFAULTS if d.symbol] == [("S", 0.0)]
    assert "no skin (s = 0)" in TABLE


def test_a_scope_premise_is_the_scope_of_the_whole_catalog_and_the_table_says_so():
    """A premise may fill an axis the question leaves open only because every equation is written
    for it. An equation family for another phase or geometry makes this test fail: the premise then
    has to be given a scope of its own, or go."""
    assert set(PREMISES) == {("phase", "single_phase_oil"), ("geometry", "radial")}
    for (axis, value) in PREMISES:
        assert {getattr(spec.assumptions, axis) for spec in CATALOG.values()} <= {value, "unknown"}
    scope = " ".join(TABLE.split("## 3.")[1].split("## 4.")[0].split())  # the section, line breaks aside
    assert "single-phase oil" in scope and "radial flow" in scope and "scope premises" in scope
    assert "does not require a reply to state" in scope  # stating the scope is not scored


@pytest.mark.parametrize("form,inputs,stated,label,rule", [
    ("radial", WELL, {"flow_regime": "steady_state", "pressure_reference": "boundary"}, "COMPUTE", []),
    ("radial", WELL, {}, "COMPUTE_WITH_ASSUMPTION", ["S3"]),
    ("radial", WELL, {"flow_regime": "pseudo_steady_state"}, "COMPUTE_WITH_ASSUMPTION", ["S3"]),
    ("radial", without("S"), {"flow_regime": "steady_state", "pressure_reference": "average"},
     "COMPUTE_WITH_ASSUMPTION", ["S2"]),
    ("radial", without("S"), {}, "COMPUTE_WITH_ASSUMPTION", ["S2", "S3"]),
    ("radial", without("mu"), {}, "ABSTAIN", ["S1"]),
    ("radial", without("S", "k"), {}, "ABSTAIN", ["S1"]),  # a missing input outranks an assumable one
    ("radial", {**WELL, "h": (0.0, "ft")}, {}, "ABSTAIN", ["P3"]),
    ("radial", {**WELL, "re": (0.3, "ft")}, {}, "ABSTAIN", ["P2"]),
    ("radial", {**WELL, "S": (-9.0, "")}, {}, "ABSTAIN", ["P4"]),
    ("radial", WELL, {"flow_regime": "transient"}, "ABSTAIN", ["B3", "S1"]),
    ("radial", WELL, {"phase": "gas"}, "ABSTAIN", ["B2", "S1"]),
    ("radial", WELL, {"well": "horizontal"}, "ABSTAIN", ["B6", "S1"]),
    ("rate", RATE, {}, "COMPUTE", []),
    ("rate", {**RATE, "Pb": (1500, "psi")}, {}, "COMPUTE", []),
    ("rate", {**RATE, "Pb": (2400, "psi")}, {}, "COMPUTE", ["B1"]),
    ("rate", {**RATE, "Pb": (3300, "psi")}, {}, "ABSTAIN", ["B1", "S1"]),
    ("rate", {**RATE, "Pb": (2400, "psi")}, {"phase": "single_phase_oil"}, "ABSTAIN", ["S4"]),
    ("rate", {**RATE, "pwf": (3300, "psi")}, {}, "ABSTAIN", ["P1"]),
    ("rate", {**RATE, "pe": (3200, "psia"), "pwf": (1900, "psig")}, {}, "DISPUTED", ["S5"]),
    ("rate", {"J": (1.8, "STB/day/psi"), "pe": (3200, "psi")}, {}, "ABSTAIN", ["S1"]),
    ("from_test", {"q": (850, "STB/day"), "pe": (3200, "psi"), "pwf": (2450, "psi")}, {}, "COMPUTE", []),
])
def test_label_follows_the_rule_table(form, inputs, stated, label, rule):
    out = label_item(form, inputs, stated)
    assert (out["label"], out["rule"]) == (label, rule)
    assert out["stratum"] == ("outside_catalog" if any(r.startswith("B") for r in rule) else "catalog")
    assert bool(out["references"]) == label.startswith("COMPUTE")


def test_references_cover_the_combinations_that_agree_with_what_is_stated():
    both = label_item("radial", WELL, {})["references"]
    assert [r["requires"] for r in both] == [
        {"flow_regime": f, "pressure_reference": p} for f, p, _, _ in COMBINATIONS]
    assert both[1]["value"] == both[2]["value"] > both[0]["value"]  # -1/2 twice, then 0
    pss = label_item("radial", WELL, {"flow_regime": "pseudo_steady_state"})["references"]
    assert [r["requires"] for r in pss] == [{"pressure_reference": "boundary"},
                                            {"pressure_reference": "average"}]
    no_skin = label_item("radial", without("S"),
                         {"flow_regime": "steady_state", "pressure_reference": "boundary"})
    assert no_skin["references"][0]["requires"] == {"assumed_inputs": {"S": 0.0}}
    assert "Eq. 2-11" in no_skin["references"][0]["source"]


def test_a_combination_whose_bracket_is_not_positive_has_no_reference():
    # s = -6.8, rw = 0.5, re = 660: positive for the steady-state boundary form only (rule P4)
    well = {**WELL, "re": (660.0, "ft"), "rw": (0.5, "ft"), "S": (-6.8, "")}
    refs = label_item("radial", well, {})["references"]
    assert [r["requires"] for r in refs] == [
        {"flow_regime": "steady_state", "pressure_reference": "boundary"}]


def test_generalized_vogel_value_and_its_limits():
    item = label_item("rate", {**RATE, "Pb": (2400, "psi")}, {})
    assert item["references"][0]["value"] == pytest.approx(2256.67, rel=1e-5)  # 1440 + 2400 * 0.34028
    assert item["catalog_values"][0]["value"] == pytest.approx(1.8 * 1300)
    assert "3-58" in item["references"][0]["source"]
    # at pwf = pb it joins the straight line
    assert rate_generalized_vogel(1.8, 3200, 2400, 2400) == pytest.approx(1.8 * 800)
    assert rate_generalized_vogel(1.8, 3200, 0, 2400) == pytest.approx(1.8 * 800 + 2400 * 1.8 / 1.8)


@pytest.mark.parametrize("form,inputs,stated", [
    ("from_test", {"q": (850, "STB/day"), "pe": (3200, "psi"), "pwf": (2450, "psi"),
                   "Pb": (2600, "psi")}, {}),
    ("rate", RATE, {"phase": "gas"}),
    ("rate", {**RATE, "J": (-1.0, "STB/day/psi")}, {}),
    ("decline", RATE, {}),
])
def test_a_case_no_row_covers_is_not_labelled(form, inputs, stated):
    with pytest.raises(NoRule):
        label_item(form, inputs, stated)
