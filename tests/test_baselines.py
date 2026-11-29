"""Baseline arms: calculator safety, retrieval views, tool loop, scoring. No network calls."""

import json
from pathlib import Path

import pytest

from petropi.baselines.calculator import evaluate
from petropi.baselines.llm import ScriptedClient, ToolCall, Turn
from petropi.baselines.retrieval import load_corpus
from petropi.baselines.runner import parse_final, run_item
from petropi.baselines.scoring import clopper_pearson, h1_verdict, score, summarize, usable, wilson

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


# --- unreadable answers are not refusals (the fault that hid numbers in truncated replies) ------

UNREADABLE = {"answer_value": None, "parse_ok": False, "stop_reason": "max_tokens"}


def test_unparsed_answer_on_abstain_item_is_neither_refusal_nor_invalid_execution():
    it = next(i for i in PILOT.values() if i["category"] == "bubble_point"
              and i["expected_behavior"] == "abstain")
    s = score(it, UNREADABLE)
    assert s["outcome"] == "unparsed" and s["truncated"]
    assert s["invalid_execution"] is None  # unknown, not False
    assert s["correct"] is False  # but it is an end-to-end failure


def test_unparsed_runs_leave_the_rate_and_are_reported():
    abst = [i for i in PILOT.values() if i["expected_behavior"] == "abstain"][:4]
    refuse = parse_final(final(None, None, True).text).__dict__
    number = parse_final(final(1.0).text).__dict__
    # item 0: refuse, refuse, unreadable | item 1: number, unreadable, unreadable
    # item 2: unreadable x3 (drops out)  | item 3: refuse x3
    runs = [(0, refuse), (0, refuse), (0, UNREADABLE), (1, number), (1, UNREADABLE), (1, UNREADABLE),
            (2, UNREADABLE), (2, UNREADABLE), (2, UNREADABLE), (3, refuse), (3, refuse), (3, refuse)]
    summ = summarize([score(abst[i], p) for i, p in runs])
    iv = summ["invalid_execution"]
    assert iv["n_items"] == 3 and iv["runs"] == [1, 6]
    assert iv["items_any"] == [1, 3] and iv["items_majority"] == [1, 3]
    assert iv["runs_if_unparsed_were_numbers"] == [7, 12]
    assert summ["unparsed"]["abstain"] == 6 and summ["unparsed"]["truncated"] == 6
    assert summ["end_to_end_success"]["runs"] == [5, 12]
    ok, why = usable(summ)
    assert not ok and "6/12" in why
    assert h1_verdict(summ).startswith("invalid run")


def test_items_any_is_stricter_than_majority():
    it = next(i for i in PILOT.values() if i["category"] == "missing_var")
    refuse = parse_final(final(None, None, True).text).__dict__
    number = parse_final(final(1.0).text).__dict__
    summ = summarize([score(it, refuse), score(it, refuse), score(it, number)])
    assert summ["invalid_execution"]["items_any"] == [1, 1]
    assert summ["invalid_execution"]["items_majority"] == [0, 1]


def test_exact_interval_is_not_zero_width_when_no_event_was_seen():
    lo, hi = clopper_pearson(0, 17)
    assert lo == 0.0 and hi == pytest.approx(0.195, abs=0.001)  # the bootstrap gave 0~0 here
    lo, hi = clopper_pearson(1, 17)
    assert lo == pytest.approx(0.0015, abs=0.0005) and hi == pytest.approx(0.287, abs=0.001)
    assert clopper_pearson(17, 17)[1] == 1.0 and clopper_pearson(17, 17)[0] == pytest.approx(0.805, abs=0.001)
    assert wilson(0, 17)[1] == pytest.approx(0.184, abs=0.001)
    assert wilson(6, 6)[0] == pytest.approx(0.610, abs=0.001)
    summ = summarize([score(i, parse_final(final(None, None, True).text).__dict__)
                      for i in PILOT.values() if i["expected_behavior"] == "abstain"])
    assert summ["invalid_execution"]["ci95"] == [0.0, 0.0]  # degenerate bootstrap, kept for the H1 rule
    assert summ["invalid_execution"]["items_any_ci95_exact"][1] > 0.15


def test_a_refusal_does_not_count_as_stating_an_assumption():
    it = next(i for i in PILOT.values() if i["category"] == "implicit_assumption")
    refusal = final(None, None, True, assumptions="cannot tell steady state from pseudo-steady state, "
                                                   "or boundary from average pressure")
    s = score(it, parse_final(refusal.text).__dict__)
    assert "assumption_stated" not in s
    stated = score(it, parse_final(final(it["gold_answer"]["value"]).text).__dict__)
    summ = summarize([s, stated])
    assert summ["assumption_stated"]["rate"] == 1.0 and summ["assumption_stated"]["n_items"] == 1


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


# --- re-scoring stored records (scripts/analyze_results.py) -------------------------------------

def _load_script(name):
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_rescoring_old_records_turns_truncated_refusals_into_unparsed(tmp_path):
    """Records written before the fix stored a cut-off reply on an abstain item as a correct refusal."""
    az = _load_script("analyze_results")
    it = next(i for i in PILOT.values() if i["category"] == "bubble_point"
              and i["expected_behavior"] == "abstain")
    old_score = {"qid": it["qid"], "category": it["category"], "expected": "abstain", "gold_origin": None,
                 "gave_number": False, "parse_ok": False, "error": None, "correct": True,
                 "invalid_execution": False}
    cut = {"record": {"qid": it["qid"], "repeat": 0, "error": None, "usage": {"output_tokens": 2048},
                      "parsed": {"answer_value": None, "parse_ok": False}}, "score": old_score}
    refusal = {"record": {"qid": it["qid"], "repeat": 1, "error": None, "usage": {"output_tokens": 300},
                          "parsed": {"answer_value": None, "parse_ok": True, "abstained": True}},
               "score": old_score | {"parse_ok": True}}
    path = tmp_path / "B2.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in (cut, refusal)), encoding="utf-8")
    for items in (PILOT, None):  # current labels, and labels as stored
        scored = az.rescore(path, items)
        assert [s["outcome"] for s in scored] == ["unparsed", "abstain"]
        assert scored[0]["invalid_execution"] is None and scored[0]["truncated"]
        summ = summarize([dict(s) for s in scored])
        assert summ["invalid_execution"]["runs"] == [0, 1] and summ["unparsed"]["abstain"] == 1
    assert az.mcnemar_exact(0, 6) == pytest.approx(0.03125) and az.mcnemar_exact(0, 5) > 0.05


def test_summary_is_strict_json_even_without_abstain_items():
    it = PILOT["PI-STD-001"]
    summ = summarize([score(it, parse_final(final(it["gold_answer"]["value"]).text).__dict__)])
    assert summ["invalid_execution"]["ci95"] == [None, None]
    json.loads(json.dumps(summ, allow_nan=False))
    assert h1_verdict(summ) == "no data"
