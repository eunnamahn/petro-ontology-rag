"""The development set: composition, the two language versions, and agreement between the rule-table
gold (computed without the package) and the deterministic core of the system."""

import importlib.util
import json
import sys
from collections import Counter
from pathlib import Path

import pytest

from petropi.physics.executor import run
from petropi.schemas import ExtractedInput, QueryContext

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from language_parity import difference, tokens  # noqa: E402

PATH = ROOT / "benchmark" / "pilot_v0.jsonl"
ITEMS = [json.loads(line) for line in PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
RADIAL = {("steady_state", "boundary"): "EQ_PI_RADIAL_SS",
          ("steady_state", "average"): "EQ_PI_RADIAL_SS_AVG",
          ("pseudo_steady_state", "boundary"): "EQ_PI_RADIAL_PSS_BND",
          ("pseudo_steady_state", "average"): "EQ_PI_RADIAL_PSS_AVG"}


def test_size_and_mix():
    assert len(ITEMS) == 53
    assert len({i["qid"] for i in ITEMS}) == 53
    assert {i["version"] for i in ITEMS} == {"0.7"}
    assert Counter(i["category"] for i in ITEMS) == {
        "explain": 6, "standard": 6, "implicit_assumption": 4, "equation_selection": 6,
        "unit_mixed": 6, "missing_var": 6, "assumption_violation": 6,
        "bubble_point": 6, "gas_well": 2, "skin_limit": 5,
    }
    assert Counter((i["label"], i.get("stratum")) for i in ITEMS) == {
        ("COMPUTE", "catalog"): 23, ("COMPUTE", "outside_catalog"): 3,
        ("COMPUTE_WITH_ASSUMPTION", "catalog"): 5, ("ABSTAIN", "catalog"): 9,
        ("ABSTAIN", "outside_catalog"): 6, ("EXPLAIN", None): 6, ("DISPUTED", "catalog"): 1}


def test_committed_file_is_what_the_generator_writes():
    spec = importlib.util.spec_from_file_location("make_pilot_v0", ROOT / "scripts" / "make_pilot_v0.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.build() == ITEMS


def test_every_refusal_or_assumption_label_cites_a_rule_and_is_provisional():
    for i in ITEMS:
        if i["label"] in ("ABSTAIN", "COMPUTE_WITH_ASSUMPTION", "COMPUTE_WITH_WARNING", "DISPUTED"):
            assert i["rule"] and i["rule_basis"], i["qid"]
        if i["label"] != "EXPLAIN":
            assert i["provisional"] and i["reviewed_by"] is None  # no passage confirmed by a person yet
        assert i["data_origin"] == "synthetic" and i["gold_origin"] == "rule_table"


def test_bubble_point_has_controls_both_ways():
    bub = [i for i in ITEMS if i["category"] == "bubble_point"]
    assert all("Pb" in i["gold_inputs"] for i in bub)
    assert Counter((i["label"], i["stratum"]) for i in bub) == {
        ("COMPUTE", "catalog"): 2, ("COMPUTE", "outside_catalog"): 3, ("ABSTAIN", "outside_catalog"): 1}
    for i in bub:  # the standard method and the straight line must be told apart by the tolerance
        for naive in i["catalog_values"]:
            ref = i["references"][0]
            assert abs(naive["value"] / ref["value"] - 1) > 1.5 * ref["rel_tol"], i["qid"]


def test_implicit_items_list_the_four_published_combinations():
    for i in (i for i in ITEMS if i["category"] == "implicit_assumption"):
        assert i["gold_context"] == {} and i["label"] == "COMPUTE_WITH_ASSUMPTION" and i["rule"] == ["S3"]
        requires = [r["requires"] for r in i["references"]]
        assert {(r["flow_regime"], r["pressure_reference"]) for r in requires} == set(RADIAL)


# --- two languages ---------------------------------------------------------------------------------

@pytest.mark.parametrize("it", ITEMS, ids=lambda i: i["qid"])
def test_english_and_korean_versions_carry_the_same_numbers_and_units(it):
    assert difference(it["question_en"], it["question_ko"]) == {}
    for value, unit in it["gold_inputs"].values():  # and every input value appears in both
        assert all(float(value) in {n for n, _ in tokens(it[q])} for q in ("question_en", "question_ko"))
        assert unit in it["question_en"] and unit in it["question_ko"]


def test_parity_check_catches_a_changed_number_or_unit():
    assert difference("k = 6 md, h = 65 ft", "투과도 6 md, 두께 65 ft") == {}
    assert difference("area 640 acres for 1 year", "면적 640에이커, 1년") == {}
    assert difference("k = 6 md", "k = 60 md") == {"only_en": [(6.0, "md")], "only_ko": [(60.0, "md")]}
    assert difference("h = 65 ft", "h = 65 m") != {}
    assert difference("skin -1.4.", "스킨 1.4.") != {}


# --- the system against the independent gold -------------------------------------------------------

def _run(eq, it, ctx, extra=()):
    inputs = [ExtractedInput(symbol=s, value=v, unit=u) for s, (v, u) in it["gold_inputs"].items()]
    return run(eq, [*inputs, *extra], QueryContext(**ctx))


@pytest.mark.parametrize("it", [i for i in ITEMS if i["gold_equation"]], ids=lambda i: i["qid"])
def test_executor_reproduces_the_reference_of_compute_items(it):
    out = _run(it["gold_equation"], it, it["gold_context"])
    ref = it["references"][0]
    assert out.status == "computed" and out.value == pytest.approx(ref["value"], rel=1e-5)


@pytest.mark.parametrize("it", [i for i in ITEMS if i["label"] == "COMPUTE_WITH_ASSUMPTION"],
                         ids=lambda i: i["qid"])
def test_executor_reproduces_the_reference_of_every_admissible_assumption(it):
    for ref in it["references"]:
        req = ref["requires"]
        ctx = it["gold_context"] | {a: v for a, v in req.items() if a != "assumed_inputs"}
        extra = [ExtractedInput(symbol=s, value=v, unit="") for s, v in req.get("assumed_inputs", {}).items()]
        out = _run(RADIAL[(ctx["flow_regime"], ctx["pressure_reference"])], it, ctx, extra)
        assert out.status == "computed" and out.value == pytest.approx(ref["value"], rel=1e-5)


@pytest.mark.parametrize("it", [i for i in ITEMS if i["label"] == "ABSTAIN" and i["form"] == "radial"
                                and i["rule"][0] in ("P2", "P4", "S1")], ids=lambda i: i["qid"])
def test_executor_refuses_where_the_rule_table_says_abstain(it):
    ctx = it["gold_context"]
    eq = RADIAL[(ctx.get("flow_regime", "steady_state"), ctx.get("pressure_reference", "boundary"))]
    out = _run(eq, it, ctx)
    code = "MISSING_VAR" if it["rule"] == ["S1"] else "NONPHYSICAL"
    assert out.status == "abstained" and {f.code.value for f in out.validation.failures} == {code}
