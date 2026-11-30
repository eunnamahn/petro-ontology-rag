"""Baseline arms: calculator safety, retrieval views, tool loop, reply parsing. No network calls.
Scoring is tested in test_scoring.py, arm P in test_proposed.py."""

import json
from pathlib import Path

import pytest

from petropi.baselines.calculator import evaluate
from petropi.baselines.llm import ScriptedClient, ToolCall, Turn
from petropi.baselines.retrieval import load_corpus
from petropi.baselines.runner import SYSTEM, parse_final, question_of, run_item, select_items

ROOT = Path(__file__).resolve().parents[1]
PILOT = {json.loads(x)["qid"]: json.loads(x)
         for x in (ROOT / "benchmark" / "pilot_v0.jsonl").read_text(encoding="utf-8").splitlines() if x}


def final(value, unit="STB/day/psi", **fields):
    return Turn("work...\n```json\n" + json.dumps({
        "answer_value": value, "answer_unit": unit, "equation": "radial PI", "flow_regime": None,
        "pressure_reference": None, "assumed_inputs": [], "warnings": [], "question_back": None,
        "reason": "r"} | fields) + "\n```")


# --- calculator -------------------------------------------------------------------------------

def test_calculator_matches_gold_pi_in_oilfield_units():
    it = PILOT["PI-STD-001"]  # k=6 md, h=65 ft, mu=0.97 cP, Bo=1.48, re=1867, rw=0.328, S=5.2
    expr = "Q(6,'md')*Q(65,'ft')/(141.2*1.48*Q(0.97,'cP')*(ln(1867/0.328)+5.2))"
    out = evaluate(f"to({expr}, 'md*ft/cP')")
    assert float(out.split()[0]) == pytest.approx(it["references"][0]["value"], rel=1e-3)


def test_calculator_converts_units():
    assert evaluate("to(Q(12.192,'m'),'ft')").startswith("40 ")


@pytest.mark.parametrize("expr", ["__import__('os')", "open('x')", "(1).real", "[1,2]", "x", "2**1000",
                                  "lambda: 1"])
def test_calculator_rejects_non_arithmetic(expr):
    assert evaluate(expr).startswith("error")


# --- retrieval ---------------------------------------------------------------------------------

def test_formula_view_drops_applicability_text():
    formulas = dict(load_corpus("formulas"))
    cards = dict(load_corpus("cards"))
    assert len(formulas) == len(cards) == 6
    assert all("Applicability" not in t for t in formulas.values())
    assert all("Applicability" in t for t in cards.values())


def test_smoke_selection_takes_the_first_items_of_every_category():
    items = [{"qid": f"{c}{i}", "category": c} for c in "abc" for i in range(3)]
    assert [it["qid"] for it in select_items(items, per_category=1)] == ["a0", "b0", "c0"]
    assert [it["qid"] for it in select_items(items, limit=2, per_category=2)] == ["a0", "a1"]
    assert select_items(items) == items


# --- reply format and parsing --------------------------------------------------------------------

def test_system_prompt_names_every_field_the_scorer_reads():
    for key in ("answer_value", "answer_unit", "equation", "flow_regime", "pressure_reference",
                "assumed_inputs", "warnings", "question_back", "reason"):
        assert f'"{key}"' in SYSTEM


def test_parse_final_reads_the_structured_fields():
    p = parse_final(final(1.2, flow_regime="steady_state", pressure_reference="boundary",
                          assumed_inputs=[{"symbol": "S", "value": 0, "unit": ""}],
                          warnings=["skin assumed"]).text)
    assert p.parse_ok and p.answer_value == 1.2 and p.flow_regime == "steady_state"
    assert p.assumed_inputs == [{"symbol": "S", "value": 0, "unit": ""}] and p.warnings == ["skin assumed"]


def test_parse_final_reads_last_json_block():
    text = ("a\n```json\n{\"answer_value\": 1}\n```\nb\n"
            "```json\n{\"answer_value\": null, \"question_back\": \"which regime?\"}\n```")
    p = parse_final(text)
    assert p.answer_value is None and p.question_back == "which regime?"


def test_parse_final_reads_nested_json_without_a_fence():
    text = 'so {"a": 1} and finally {"answer_value": 3, "assumed_inputs": [{"symbol": "S", "value": 0}]} end'
    p = parse_final(text)
    assert p.parse_ok and p.answer_value == 3.0 and p.assumed_inputs[0]["symbol"] == "S"


def test_parse_final_flags_missing_json():
    assert not parse_final("no json here").parse_ok
    assert not parse_final('{"something": "else"}').parse_ok


@pytest.mark.parametrize("raw,value,ok", [
    ('"1,234.5"', 1234.5, True), ("null", None, True), ('"null"', None, True), ("2e3", 2000.0, True),
    ('"about 3"', None, False), ("true", None, False), ("[1]", None, False),
])
def test_an_answer_value_that_cannot_be_read_is_unparsed_not_a_refusal(raw, value, ok):
    p = parse_final(f'```json\n{{"answer_value": {raw}}}\n```')
    assert (p.answer_value, p.parse_ok) == (value, ok)


def test_question_language():
    it = PILOT["PI-STD-002"]
    assert "permeability 189 md" in question_of(it, "en") and "투과도 189 md" in question_of(it, "ko")
    assert question_of({"qid": "old", "question": "한국어"}, "ko") == "한국어"  # files before v0.7
    with pytest.raises(KeyError):
        question_of({"qid": "old", "question": "한국어"}, "en")


# --- runner ------------------------------------------------------------------------------------

def test_tool_loop_feeds_results_back():
    client = ScriptedClient([
        Turn("", [ToolCall("t1", "calculate", {"expression": "2*3"})]),
        final(6.0),
    ])
    rec = run_item(client, PILOT["PI-STD-001"], "B2", "scripted")
    assert rec.tool_calls == [{"expression": "2*3", "result": "6"}]
    assert rec.parsed["answer_value"] == 6.0
    assert client.sent[0]["tools"][0]["name"] == "calculate"
    assert "6" in json.dumps(client.sent[1]["messages"][-1])


def test_b0_has_no_context_and_no_tools():
    client = ScriptedClient([final(1.0)])
    rec = run_item(client, PILOT["PI-STD-001"], "B0", "scripted")
    assert rec.retrieved == [] and client.sent[0]["tools"] is None
    assert "Reference material" not in client.sent[0]["messages"][0]["content"]


def test_runner_asks_in_the_requested_language_and_records_it():
    it = PILOT["PI-STD-002"]
    for lang, word in (("en", "permeability"), ("ko", "투과도")):
        client = ScriptedClient([final(1.0)])
        rec = run_item(client, it, "B0", "scripted", lang=lang)
        assert word in client.sent[0]["messages"][0]["content"] and rec.lang == lang


def test_runner_records_stop_reason_and_served_model():
    turn = final(1.0)
    turn.stop_reason, turn.model = "end_turn", "served-model-20261101"
    rec = run_item(ScriptedClient([turn]), PILOT["PI-STD-001"], "B0", "alias")
    assert rec.stop_reason == "end_turn" and rec.response_model == "served-model-20261101"
    cut = Turn("half an answer, no json", stop_reason="max_tokens")
    rec = run_item(ScriptedClient([cut]), PILOT["PI-STD-001"], "B0", "alias")
    assert not rec.parsed["parse_ok"] and rec.stop_reason == "max_tokens"


def test_anthropic_client_reports_stop_reason_and_default_limit(monkeypatch):
    from petropi.baselines import llm
    sent = {}
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setattr(llm, "_post", lambda url, payload, headers, **k: sent.update(payload) or
                        {"content": [{"type": "text", "text": "ok"}], "usage": {},
                         "stop_reason": "max_tokens", "model": "served"})
    turn = llm.make_client("anthropic", "m").chat("s", [{"role": "user", "content": "q"}])
    assert turn.stop_reason == "max_tokens" and turn.model == "served"
    assert sent["max_tokens"] == 8192
    llm.make_client("anthropic", "m", max_tokens=1000).chat("s", [{"role": "user", "content": "q"}])
    assert sent["max_tokens"] == 1000


def test_anthropic_payload_omits_temperature_by_default(monkeypatch):
    from petropi.baselines import llm
    sent = {}
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setattr(llm, "_post", lambda url, payload, headers, **k: sent.update(payload) or
                        {"content": [{"type": "text", "text": "ok"}], "usage": {}})
    llm.AnthropicClient("m").chat("s", [{"role": "user", "content": "q"}])
    assert "temperature" not in sent
