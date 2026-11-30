"""Recorded agent runs for the demo screen: the recording script with a scripted model, the way the
records travel through a job log, and the recorded file against the questions and the current tools."""

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

from petropi.agent import tools as T
from petropi.demo import recorded as R

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("record_agent_runs", ROOT / "scripts" / "record_agent_runs.py")
rec = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rec)

DECISIVE = ("solve", "compute")


def test_the_questions_are_distinct_and_use_a_known_setting():
    ids = [q.id for q in R.QUESTIONS]
    assert len(ids) == len(set(ids)) == 10
    assert all(q.policy in ("ask", "declare") and q.turns and q.setup for q in R.QUESTIONS)
    assert sum(len(q.turns) for q in R.QUESTIONS) == 11


def test_an_answer_is_split_into_what_code_wrote_and_what_the_model_wrote():
    line = "q = 560 stock_tank_barrel/day\nEquation: EQ_RATE_FROM_PI (source)"
    note = "(The model's text is not shown, because it contained a number.)"
    said = "The well makes 560 STB/day.\n\nThat is the rate at this drawdown."
    assert R.parts({"text": f"{line}\n\n{said}", "explanation": said}) == (line, said)
    assert R.parts({"text": f"{line}\n\n{note}", "explanation": ""}) == (f"{line}\n\n{note}", "")
    assert R.parts({"text": said, "explanation": said}) == ("", said)  # no calculation in the answer
    assert R.FIRST_SHOWN in [q.id for q in R.QUESTIONS]


def test_records_survive_a_job_log_and_a_changed_one_is_refused():
    document = {"format": 1, "recorded_at": "t", "commit": "c", "runs": [{
        "id": "x", "model": "m", "policy": "ask", "error": None,
        "turns": [{"said": "질문 ± µ", "answer": {"usage": {"input_tokens": 3, "output_tokens": 4},
                                                "text": "::error::not a command\n##[group] neither"}}]}]}
    lines = rec.encode(document)
    assert lines[0] == rec.BEGIN and all(len(x) <= 120 and x.isascii() for x in lines[1:-1])
    log = "\n".join(f"2026-11-30T15:20:31.1234567Z {x}" for x in ["before", *lines, "after"])
    assert rec.decode(log) == document
    assert rec.tokens(document["runs"]) == {"m": {"input_tokens": 3, "output_tokens": 4}}
    with pytest.raises(ValueError, match="SHA-256"):
        rec.decode(log.replace(lines[1][:6], "AAAAAA", 1))
    with pytest.raises(ValueError, match="no complete block"):
        rec.decode("\n".join(lines[:-1]))


def test_recording_asks_every_question_of_every_model_once():
    pytest.importorskip("langgraph")
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage

    class Scripted(FakeMessagesListChatModel):
        def bind_tools(self, tools: Any, **kwargs: Any):
            return self

    class Broken(Scripted):
        def invoke(self, *args: Any, **kwargs: Any):
            raise RuntimeError("no network")

    rate = next(q for q in R.QUESTIONS if q.id == "rate")
    two = next(q for q in R.QUESTIONS if q.id == "no_skin")
    stated = (("J", 0.7, "STB/day/psi"), ("pe", 3000, "psi"), ("pwf", 2200, "psi"))
    inputs = [{"symbol": symbol, "value": value, "unit": unit} for symbol, value, unit in stated]
    script = [AIMessage("", tool_calls=[{"name": "solve", "id": "c1",
                                         "args": {"target": "q", "inputs": inputs, "context": {}}}]),
              AIMessage("The well produces 560 STB/day."),
              AIMessage("Which skin factor?"), AIMessage("Thank you.")]
    runs = rec.record((rate, two), {"scripted": Scripted(responses=script), "broken": Broken(responses=[])})
    assert [(r["id"], r["model"], len(r["turns"]), r["error"]) for r in runs] == [
        ("rate", "scripted", 1, None), ("no_skin", "scripted", 2, None),
        ("rate", "broken", 0, "RuntimeError: no network"),
        ("no_skin", "broken", 0, "RuntimeError: no network")]
    first = runs[0]["turns"][0]
    assert first["said"] == rate.turns[0] and first["answer"]["status"] == "computed"
    assert first["answer"]["value"] == pytest.approx(560.0)
    assert first["answer"]["text"].splitlines()[0] == "q = 560 stock_tank_barrel/day"
    assert [t["said"] for t in runs[1]["turns"]] == list(two.turns)
    json.dumps(runs)  # the records are plain data


# --- the recorded file, once it exists -------------------------------------------------------------

DOCUMENT = R.load_runs()
recorded = pytest.mark.skipif(not DOCUMENT["runs"], reason="nothing has been recorded yet")


@recorded
def test_the_recorded_file_holds_every_question_once_per_model_as_it_was_asked():
    models = list(dict.fromkeys(run["model"] for run in DOCUMENT["runs"]))
    assert DOCUMENT["recorded_at"] and DOCUMENT["commit"] and len(models) >= 1
    asked = [(run["id"], run["model"]) for run in DOCUMENT["runs"]]
    assert asked == [(q.id, m) for m in models for q in R.QUESTIONS]
    by_id = {q.id: q for q in R.QUESTIONS}
    for run in DOCUMENT["runs"]:
        question = by_id[run["id"]]
        assert run["policy"] == question.policy
        assert run["error"] or [turn["said"] for turn in run["turns"]] == list(question.turns)
        assert R.runs_of(DOCUMENT, run["id"]).count(run) == 1


@recorded
def test_a_recorded_number_is_what_the_tools_return_today():
    """Each computed answer of the recording is recomputed from the arguments the model passed."""
    checked = 0
    for run in DOCUMENT["runs"]:
        for turn in run["turns"]:
            answer = turn["answer"]
            if answer["status"] != "computed":
                continue
            step = next(s for s in reversed(answer["trace"]) if s["tool"] in DECISIVE and "error" not in s)
            call = dict(step["arguments"])
            again = T.solve(**call, policy=run["policy"]) if step["tool"] == "solve" else T.compute(**call)
            assert again["status"] == "computed"
            assert again["value"] == pytest.approx(answer["value"], rel=1e-12)
            line = f"{answer['target']} = {again['value']:.6g} {again['unit']}"
            assert answer["text"].splitlines()[0] == line
            checked += 1
    assert checked


@recorded
def test_rule_events_are_read_from_the_record():
    for run in DOCUMENT["runs"]:
        for turn in run["turns"]:
            events = R.rule_events(turn["answer"])
            assert events["text_withheld"] == bool(turn["answer"]["withheld_numbers"])
            assert all(str(step["error"]).startswith("NOT_STATED") for step in events["calls_not_run"])


@recorded
def test_every_recorded_answer_splits_back_into_its_text():
    for run in DOCUMENT["runs"]:
        for turn in run["turns"]:
            answer = turn["answer"]
            by_code, by_model = R.parts(answer)
            assert "\n\n".join(part for part in (by_code, by_model) if part) == answer["text"]
            assert by_model == answer["explanation"]
            # a withheld text leaves only what code wrote
            assert not (answer["withheld_numbers"] and by_model)
