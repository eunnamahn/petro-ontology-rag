"""Replaying stored replies of arm P (scripts/replay_extractions.py): same code, same outcome."""

import importlib.util
import json
from pathlib import Path

import pytest

from petropi.baselines.llm import ScriptedClient, Turn
from petropi.baselines.proposed import run_item_p
from petropi.baselines.scoring import score

ROOT = Path(__file__).resolve().parents[1]
PILOT = {json.loads(x)["qid"]: json.loads(x)
         for x in (ROOT / "benchmark" / "pilot_v0.jsonl").read_text(encoding="utf-8").splitlines() if x}


@pytest.fixture(scope="module")
def rp():
    spec = importlib.util.spec_from_file_location("replay_extractions",
                                                  ROOT / "scripts" / "replay_extractions.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def stored(qid, arm="P", context=None):
    """A line as the results branch keeps it: the model's reply, what the code made of it, the score."""
    it = PILOT[qid]
    inputs = [{"symbol": s, "value": v, "unit": u} for s, (v, u) in it["gold_inputs"].items()]
    reply = "```json\n" + json.dumps({
        "target": it["target"], "explain_only": False, "inputs": inputs,
        "context": it["gold_context"] | (context or {})}) + "\n```"
    rec = run_item_p(ScriptedClient([Turn(reply, stop_reason="end_turn")]), it, "scripted",
                     policy={"P": "ask", "P-declare": "declare"}[arm])
    row = {"qid": qid, "arm": arm, "model": "scripted", "repeat": 0, "final_text": reply,
           "parsed": rec.parsed, "error": None, "stop_reason": "end_turn", "lang": "en"}
    return {"record": row, "score": score(it, rec.parsed | {"error": None, "stop_reason": "end_turn"})}


def write(path, rows):
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
    return path


def test_runs_stored_by_this_code_replay_to_the_same_outcome_and_verdict(rp, tmp_path):
    rows = [stored("PI-STD-001"), stored("PI-IMP-001"), stored("PI-MISS-002"), stored("PI-GAS-001")]
    got, skipped = rp.replay(write(tmp_path / "P.jsonl", rows), PILOT)
    lines, changed = rp.report(got, skipped)
    assert (len(got), skipped, changed) == (4, 0, 0)
    assert "outcome changed: 0" in lines and "verdict changed: 0" in lines
    assert [r["new"][0] for r in got] == ["value", "question back", "question back", "refusal"]


def test_a_stored_outcome_that_the_code_no_longer_gives_is_reported(rp, tmp_path):
    row = stored("PI-STD-001")
    row["record"]["parsed"]["answer_value"] *= 1.01  # what an earlier version of the code had returned
    other = stored("PI-STD-002")
    other["score"]["verdict"] = "wrong_value"  # and a verdict the scorer no longer gives
    got, _ = rp.replay(write(tmp_path / "P.jsonl", [row, other]), PILOT)
    lines, changed = rp.report(got)
    assert changed == 2 and "outcome changed: 1" in lines and "verdict changed: 1" in lines
    assert any("PI-STD-001" in ln and "->" in ln for ln in lines)


def test_values_that_rest_on_a_scope_premise_are_counted(rp, tmp_path):
    open_phase = stored("PI-STD-005")  # a rate from a productivity index; the question states no phase
    said = stored("PI-STD-005", context={"phase": "single_phase_oil"})
    got, _ = rp.replay(write(tmp_path / "P-declare.jsonl", [open_phase, said]), PILOT)
    lines, changed = rp.report(got)
    assert changed == 0 and [r["premises"] for r in got] == [["phase"], []]
    assert "values that rest on the scope premise for the phase: 1 of 2" in lines


def test_a_run_that_cannot_be_replayed_is_counted_as_skipped(rp, tmp_path):
    failed = stored("PI-STD-001")
    failed["record"]["error"] = "APIError: overloaded"
    gone = stored("PI-STD-001")
    gone["record"]["qid"] = "PI-GONE-001"
    got, skipped = rp.replay(write(tmp_path / "P.jsonl", [failed, gone, stored("PI-STD-001")]), PILOT)
    assert (len(got), skipped) == (1, 2)


def test_the_command_needs_a_directory_with_stored_runs(rp, tmp_path, capsys):
    assert rp.main([]) == 2 and rp.main([str(tmp_path)]) == 2
    write(tmp_path / "P.jsonl", [stored("PI-STD-001")])
    assert rp.main([str(tmp_path)]) == 0
    assert "1 stored runs replayed" in capsys.readouterr().out
