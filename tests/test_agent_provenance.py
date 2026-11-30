"""Where a number came from: the value checks behind the agent's rules A and B."""

import json
from pathlib import Path

import pytest

from petropi.agent.provenance import (
    is_result,
    is_stated,
    is_supported,
    numbers_in,
    unsupported_numbers,
)

ROOT = Path(__file__).resolve().parents[1]
PILOT = [json.loads(x) for x in
         (ROOT / "benchmark" / "pilot_v0.jsonl").read_text(encoding="utf-8").splitlines() if x]


def values(text):
    return [w.value for w in numbers_in(text)]


def test_numbers_are_read_as_written():
    assert values("k = 6 md, h = 65 ft, μ = 0.97 cP, re = 1867 ft, S = 5.2.") == [6, 65, 0.97, 1867, 5.2]
    assert values("re = 1,867 ft; pe = 3,000 psi; 1.2e-3; .5; 2E3") == [1867, 3000, 0.0012, 0.5, 2000]
    # magnitudes: signs are not compared
    assert values("투과도 68 md, 스킨 팩터 −7.2, 2500psi") == [68, 7.2, 2500]
    assert values("EHE 1994, Sec. 2-3, Eq. (2-19), p. 21") == [1994, 2, 3, 2, 19, 21]


def test_digits_inside_names_are_not_numbers():
    assert values("m3/day, CO2, p1 = 3000, v1.2, EQ_2, x10") == [3000]


def test_list_markers_are_not_numbers():
    assert values("1. first\n2) second\n- 3 inputs\n  10. tenth") == [3]


def test_precision_is_kept_for_the_rounding_rule():
    (w,) = numbers_in("0.139")
    assert (w.decimals, w.digits) == (3, 3)
    (w,) = numbers_in("1,867")
    assert (w.decimals, w.digits) == (0, 4)
    (w,) = numbers_in("0.05")
    assert (w.decimals, w.digits) == (2, 1)


@pytest.mark.parametrize("lang", ["en", "ko"])
def test_every_stated_input_of_the_development_items_is_found_in_its_question(lang):
    # otherwise rule A would reject a correct call
    for it in PILOT:
        stated = numbers_in(it[f"question_{lang}"])
        missing = [s for s, (v, _) in (it.get("gold_inputs") or {}).items() if not is_stated(v, stated)]
        assert not missing, (it["qid"], lang, missing)


def test_common_defaults_are_not_found_where_the_question_does_not_write_them():
    absent = {default: sum(not is_stated(default, numbers_in(it["question_en"])) for it in PILOT)
              for default in (0.0, 14.7)}
    assert absent == {0.0: len(PILOT), 14.7: len(PILOT)}
    bo_missing = next(it for it in PILOT if it["qid"] == "PI-MISS-003")
    assert not is_stated(1.0, numbers_in(bo_missing["question_en"]))  # the assumed Bo = 1.0 of the pilot runs


def test_a_stated_value_matches_by_magnitude_only():
    stated = numbers_in("a negative skin of 7.2 and re = 1,867 ft")
    assert is_stated(-7.2, stated) and is_stated(1867.0, stated)
    assert not is_stated(7.25, stated) and not is_stated(0.0, stated)


def test_an_earlier_result_has_to_be_copied_exactly():
    results = [0.1389460183641724, -600.0]
    assert is_result(0.1389460183641724, results) and is_result(-600.0, results)
    assert not is_result(0.139, results) and not is_result(600.0, results)


def test_prose_may_round_a_number_but_not_invent_one():
    pool = numbers_in('{"value": 0.1389460183641724, "citation": "Eq. (2-19), p. 21"}')
    pool += numbers_in('{"range": [0.01, 100000.0]}') + numbers_in("k = 6 md, h = 65 ft")
    assert unsupported_numbers("The PI is 0.139 STB/day/psi (Eq. 2-19, p. 21), with k = 6 md.", pool) == []
    assert unsupported_numbers("about 0.14, upper bound 100,000 md", pool) == []
    assert unsupported_numbers("roughly 0.1", pool) == ["0.1"]  # one digit: only an exact match counts
    assert unsupported_numbers("that is 3.2 m3/day/MPa, or 140 in other units", pool) == ["3.2", "140"]
    assert unsupported_numbers("no numbers here", pool) == []
    (w,) = numbers_in("0.2")
    assert not is_supported(w, pool)
