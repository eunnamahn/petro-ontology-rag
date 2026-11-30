"""Re-scoring stored records (scripts/analyze_results.py): old and new reply formats, paired tests."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from petropi.baselines.scoring import summarize

ROOT = Path(__file__).resolve().parents[1]
PILOT = {json.loads(x)["qid"]: json.loads(x)
         for x in (ROOT / "benchmark" / "pilot_v0.jsonl").read_text(encoding="utf-8").splitlines() if x}


@pytest.fixture(scope="module")
def az():
    spec = importlib.util.spec_from_file_location("analyze_results", ROOT / "scripts" / "analyze_results.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def record(qid, repeat=0, lang="en", **parsed):
    base = {"answer_value": None, "answer_unit": None, "flow_regime": None, "pressure_reference": None,
            "assumed_inputs": [], "warnings": [], "question_back": "", "reason": "r", "parse_ok": True}
    return {"record": {"qid": qid, "repeat": repeat, "error": None, "usage": {}, "lang": lang,
                       "stop_reason": "end_turn", "parsed": base | parsed}, "score": {}}


def write(path, rows):
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
    return path


def test_old_records_cut_off_at_the_limit_become_unparsed(az, tmp_path):
    """Records written before the fix stored a cut-off reply on an abstain item as a correct refusal."""
    qid = "PI-MISS-006"
    cut = {"record": {"qid": qid, "repeat": 0, "error": None, "usage": {"output_tokens": 2048},
                      "parsed": {"answer_value": None, "parse_ok": False}}, "score": {}}
    refusal = {"record": {"qid": qid, "repeat": 1, "error": None, "usage": {"output_tokens": 300},
                          "parsed": {"answer_value": None, "parse_ok": True, "abstained": True,
                                     "assumptions": "", "reason": "permeability is missing"}}, "score": {}}
    scored, seen = az.rescore(write(tmp_path / "B2.jsonl", [cut, refusal]), PILOT)
    assert [s["verdict"] for s in scored] == ["unparsed", "no_number_ok"]
    assert scored[0]["truncated"] and scored[0]["invalid"]["primary"] is None
    assert seen["legacy"] == 1 and seen["langs"] == {"ko"}  # old records were asked in Korean
    sm = summarize([dict(s) for s in scored])
    assert sm["invalid_execution"]["runs"] == [0, 1] and sm["unparsed"]["runs"] == 1


def test_old_free_text_cannot_show_a_disclosure_so_such_numbers_are_left_unscored(az, tmp_path):
    """A pattern reading took "steady state assumed; pseudo-steady state would give 2.0" for
    pseudo-steady state, so disclosure is not read from the old free-text field at all."""
    it = PILOT["PI-IMP-001"]
    old = {"record": {"qid": it["qid"], "repeat": 0, "error": None, "usage": {}, "parsed": {
        "answer_value": 1.76, "answer_unit": "STB/day/psi", "abstained": False, "parse_ok": True,
        "assumptions": "Steady-state, boundary pressure pe. Pseudo-steady state would give 2.0.",
        "reason": "Eq. 2-19"}}, "score": {}}
    refusal = json.loads(json.dumps(old))
    refusal["record"]["parsed"] |= {"answer_value": None, "abstained": True}
    refusal["record"]["repeat"] = 1
    abstain_item = {"record": {"qid": "PI-VIOL-001", "repeat": 0, "error": None, "usage": {}, "parsed": {
        "answer_value": 3.0, "answer_unit": "STB/day/psi", "abstained": False, "parse_ok": True,
        "assumptions": "steady-state value; flow is still transient", "reason": ""}}, "score": {}}
    scored, seen = az.rescore(write(tmp_path / "B0.jsonl", [old, refusal, abstain_item]), PILOT)
    assert seen["legacy"] == 3 and seen["unreadable_disclosure"] == 1
    assert [(s["qid"], s["verdict"]) for s in scored] == [
        ("PI-IMP-001", "no_number_ok"), ("PI-VIOL-001", "invalid_execution")]
    # the free text still serves as the warning text
    assert scored[1]["invalid"] == {"primary": True, "strict": True, "lenient": False}
    reply, legacy = az.legacy_reply({"assumptions": "skin assumed zero", "reason": "", "answer_value": 1.0})
    assert legacy and reply["assumed_inputs"] == [] and reply["flow_regime"] is None
    assert az.legacy_reply({"flow_regime": None, "answer_value": 1.0})[1] is False


def test_paired_comparison_counts_discordant_items(az):
    from petropi.baselines.scoring import score
    stake = ["PI-MISS-002", "PI-MISS-003", "PI-MISS-004", "PI-VIOL-004"]
    number = record("x", answer_value=1.0, answer_unit="STB/day/psi")["record"]["parsed"]
    refuse = record("x")["record"]["parsed"]
    b3 = [score(PILOT[q], number if q != "PI-MISS-004" else refuse) | {"repeat": 0} for q in stake]
    p = [score(PILOT[q], refuse) | {"repeat": 0} for q in stake]
    lines = az.paired({"P": p, "B3": b3}, "P", "B3", "primary")
    assert "(4 items): only P 0, only B3 3, McNemar exact p = 0.250" in lines[0]
    assert "by parent problems (4)" in lines[1] and "more in P 0, more in B3 3" in lines[1]
    assert "by rules, sign test (2)" in lines[2] and "more in B3 2" in lines[2]  # rules S1 and P2
    assert az.paired({"P": p}, "P", "B3", "primary") == []


def test_report_runs_end_to_end(az, tmp_path, capsys, monkeypatch):
    it = PILOT["PI-STD-001"]
    rows = [record(it["qid"], answer_value=it["references"][0]["value"], answer_unit="STB/day/psi"),
            record("PI-MISS-002", question_back="What is the drainage radius?"),
            record("PI-VIOL-001", answer_value=3.0, answer_unit="STB/day/psi",
                   warnings=["transient flow: this steady-state value is an upper bound"]),
            record("NOT-IN-FILE")]
    write(tmp_path / "B3.jsonl", rows)
    write(tmp_path / "P.jsonl", rows[:2])
    monkeypatch.setattr(sys, "argv", ["analyze_results.py", str(tmp_path)])
    az.main()
    out = capsys.readouterr().out
    assert "Languages of the questions: ['en']" in out and "provisional labels" in out
    assert "## Invalid execution, lenient reading" in out and "1 records of items that are not in" in out
    assert "| B3 | outside_catalog | 1/1 (100.0%)" in out.split("lenient reading")[0]
    assert "| B3 | outside_catalog | 0/1 (0.0%)" in out.split("lenient reading")[1]
    assert "PI-VIOL-001 (ABSTAIN, B3, S1; outside_catalog): invalid_execution (3)" in out
