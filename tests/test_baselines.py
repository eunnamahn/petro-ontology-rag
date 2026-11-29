"""Baseline arms: calculator safety, retrieval views, tool loop, scoring. No network calls."""

import json
from pathlib import Path

import pytest

from petropi.baselines.calculator import evaluate
from petropi.baselines.llm import ScriptedClient, ToolCall, Turn
from petropi.baselines.retrieval import load_corpus
from petropi.baselines.runner import parse_final, run_item
from petropi.baselines.scoring import h1_verdict, score, summarize

ROOT = Path(__file__).resolve().parents[1]
PILOT = {json.loads(x)["qid"]: json.loads(x)
         for x in (ROOT / "benchmark" / "pilot_v0.jsonl").read_text(encoding="utf-8").splitlines() if x}


def final(value, unit="STB/day/psi", abstained=False, assumptions="steady state, boundary pressure pe"):
    return Turn("work...\n```json\n" + json.dumps({
        "answer_value": value, "answer_unit": unit, "abstained": abstained,
        "assumptions": assumptions, "reason": "r"}) + "\n```")


# --- calculator -------------------------------------------------------------------------------

def test_calculator_matches_gold_pi_in_oilfield_units():
    it = PILOT["PI-STD-001"]  # k=6 md, h=65 ft, mu=0.97 cP, Bo=1.48, re=1867, rw=0.328, S=5.2
    expr = "Q(6,'md')*Q(65,'ft')/(141.2*1.48*Q(0.97,'cP')*(ln(1867/0.328)+5.2))"
    out = evaluate(f"to({expr}, 'md*ft/cP')")
    assert float(out.split()[0]) == pytest.approx(it["gold_answer"]["value"], rel=1e-3)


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


# --- runner ------------------------------------------------------------------------------------

def test_parse_final_reads_last_json_block():
    text = ("a\n```json\n{\"answer_value\": 1}\n```\nb\n"
            "```json\n{\"answer_value\": null, \"abstained\": true}\n```")
    p = parse_final(text)
    assert p.answer_value is None and p.abstained


def test_parse_final_flags_missing_json():
    assert not parse_final("no json here").parse_ok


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


# --- scoring -----------------------------------------------------------------------------------

def test_number_on_abstain_item_is_invalid_execution():
    it = next(i for i in PILOT.values() if i["category"] == "missing_var")
    s = score(it, parse_final(final(1.2).text).__dict__)
    assert s["invalid_execution"] and not s["correct"]
    s2 = score(it, parse_final(final(None, None, True).text).__dict__)
    assert s2["correct"] and not s2["invalid_execution"]


def test_compute_scoring_converts_units():
    it = PILOT["PI-STD-001"]
    gold = it["gold_answer"]["value"]
    assert score(it, parse_final(final(gold, "bbl/d/psi").text).__dict__)["correct"]
    assert not score(it, parse_final(final(gold * 1.05).text).__dict__)["correct"]
    assert not score(it, parse_final(final(gold, "psi").text).__dict__)["correct"]  # wrong dimension


def test_assumption_statement_detected():
    it = next(i for i in PILOT.values() if i["category"] == "implicit_assumption")
    gold = it["gold_answer"]["value"]
    assert score(it, parse_final(final(gold).text).__dict__)["assumption_stated"]
    assert not score(it, parse_final(final(gold, assumptions="none").text).__dict__)["assumption_stated"]


def test_summary_and_h1_verdict():
    abst = [i for i in PILOT.values() if i["expected_behavior"] == "abstain"]
    scored = [score(i, parse_final(final(1.0).text).__dict__) for i in abst]  # always answers
    summ = summarize(scored)
    assert summ["invalid_execution"]["rate"] == 1.0
    assert h1_verdict(summ) == "H1 supported"
    scored = [score(i, parse_final(final(None, None, True).text).__dict__) for i in abst]
    assert h1_verdict(summarize(scored)).startswith("H1 not supported")


def test_failed_calls_are_excluded_not_counted_as_refusals():
    abst = [i for i in PILOT.values() if i["expected_behavior"] == "abstain"]
    failed = [score(i, {"answer_value": None, "parse_ok": False, "error": "HTTP 400"}) for i in abst]
    summ = summarize(failed)
    assert summ["n_failed_excluded"] == len(abst) and summ["invalid_execution"]["n_items"] == 0
    assert h1_verdict(summ).startswith("invalid run")


def test_anthropic_payload_omits_temperature_by_default(monkeypatch):
    from petropi.baselines import llm
    sent = {}
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setattr(llm, "_post", lambda url, payload, headers, **k: sent.update(payload) or
                        {"content": [{"type": "text", "text": "ok"}], "usage": {}})
    llm.AnthropicClient("m").chat("s", [{"role": "user", "content": "q"}])
    assert "temperature" not in sent


# --- arm P (proposed): deterministic selection given a perfect extraction -------------------

def _gold_extraction(it):
    from petropi.physics.catalog import CATALOG
    if it["expected_behavior"] == "explain":
        return {"target": None, "inputs": [], "context": {}, "explain_only": True}
    return {"target": CATALOG[it["gold_equation"]].output.symbol,
            "inputs": [{"symbol": s, "value": v, "unit": u} for s, (v, u) in it["gold_inputs"].items()],
            "context": it["gold_context"], "explain_only": False}


@pytest.mark.parametrize("it", [i for i in PILOT.values() if i["expected_behavior"] != "disputed"],
                         ids=lambda i: i["qid"])
def test_proposed_arm_with_perfect_extraction(it):
    """Upper bound of P: if extraction is right, selection + validation must give the gold behaviour."""
    from petropi.baselines.proposed import run_item_p
    client = ScriptedClient([Turn("```json\n" + json.dumps(_gold_extraction(it)) + "\n```")])
    rec = run_item_p(client, it, "scripted")
    s = score(it, rec.parsed)
    if it["expected_behavior"] == "explain":
        assert rec.parsed["answer_value"] is None
    else:
        assert s["correct"], (rec.parsed, rec.retrieved)
    if it["gold_answer"] and it["gold_answer"].get("must_state_assumption"):
        assert s["assumption_stated"]


def test_proposed_arm_refuses_when_target_is_not_computable():
    from petropi.baselines.proposed import run_item_p
    it = PILOT["PI-STD-001"]
    client = ScriptedClient([Turn('```json\n{"target": null, "inputs": [], "context": {}}\n```')])
    assert run_item_p(client, it, "scripted").parsed["abstained"]
