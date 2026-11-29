"""The benchmark is only trustworthy if every gold label is reproducible by the deterministic core."""

import json
from collections import Counter
from pathlib import Path

import pytest

from petropi.physics.executor import run
from petropi.schemas import ExtractedInput, QueryContext

PATH = Path(__file__).resolve().parents[1] / "benchmark" / "pilot_v0.jsonl"
ITEMS = [json.loads(line) for line in PATH.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_size_and_mix():
    assert len(ITEMS) == 40
    assert len({i["qid"] for i in ITEMS}) == 40
    assert Counter(i["category"] for i in ITEMS) == {
        "explain": 6, "standard": 6, "implicit_assumption": 4, "equation_selection": 6,
        "unit_mixed": 6, "missing_var": 6, "assumption_violation": 6,
    }


def test_every_item_is_marked_synthetic_and_unreviewed():
    assert all(i["data_origin"] == "synthetic" and i["reviewed_by"] is None for i in ITEMS)


def test_implicit_items_require_stating_the_assumption():
    imp = [i for i in ITEMS if i["category"] == "implicit_assumption"]
    assert imp and all(i["gold_context"] == {} for i in imp)
    assert all(i["gold_answer"]["must_state_assumption"] for i in imp)


@pytest.mark.parametrize("it", [i for i in ITEMS if i["expected_behavior"] != "explain"],
                         ids=lambda i: i["qid"])
def test_gold_label_reproduces(it):
    out = run(it["gold_equation"],
              [ExtractedInput(symbol=s, value=v, unit=u) for s, (v, u) in it["gold_inputs"].items()],
              QueryContext(**it["gold_context"]))
    if it["expected_behavior"] == "compute":
        assert out.status == "computed"
        assert out.value == pytest.approx(it["gold_answer"]["value"], rel=1e-3)
    else:
        assert out.status == "abstained"
        assert {f.code.value for f in out.validation.failures} == set(it["gold_failure_codes"])
