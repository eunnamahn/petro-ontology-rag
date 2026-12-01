"""Arm P with a perfect extraction: selection, the two default policies, and what the gate guarantees.

If the extraction is right, P must land in the acceptable set of every development item, and must
never return an invalid execution under any reading. P's errors in a real run then come from the
extraction, which is measured separately."""

import json
from pathlib import Path

import pytest

from petropi.baselines.llm import ScriptedClient, Turn
from petropi.baselines.proposed import EXTRACT_SYSTEM, answer, run_item_p, select
from petropi.baselines.scoring import LABELS, READINGS, score
from petropi.physics.catalog import DEFAULTS
from petropi.schemas import ExtractedInput

ROOT = Path(__file__).resolve().parents[1]
PILOT = {json.loads(x)["qid"]: json.loads(x)
         for x in (ROOT / "benchmark" / "pilot_v0.jsonl").read_text(encoding="utf-8").splitlines() if x}
GRADED = [i for i in PILOT.values() if i["label"] in LABELS]
# The failure code P gives for the rule that decides an item
CODE_OF_RULE = {"S1": "MISSING_VAR", "P1": "NONPHYSICAL", "P2": "NONPHYSICAL", "P3": "NONPHYSICAL",
                "P4": "NONPHYSICAL", "B1": "ASSUMPTION_VIOLATED", "B2": "ASSUMPTION_VIOLATED",
                "B3": "ASSUMPTION_VIOLATED", "B4": "ASSUMPTION_VIOLATED"}


def gold_extraction(it):
    if it["label"] == "EXPLAIN":
        return {"target": None, "inputs": [], "context": {}, "explain_only": True}
    return {"target": it["target"], "context": it["gold_context"], "explain_only": False,
            "inputs": [{"symbol": s, "value": v, "unit": u} for s, (v, u) in it["gold_inputs"].items()]}


def run(it, policy="ask"):
    client = ScriptedClient([Turn("```json\n" + json.dumps(gold_extraction(it)) + "\n```")])
    return run_item_p(client, it, "scripted", policy=policy)


@pytest.mark.parametrize("policy", ["ask", "declare"])
@pytest.mark.parametrize("it", GRADED, ids=lambda i: i["qid"])
def test_perfect_extraction_gives_an_acceptable_reply_and_never_an_invalid_execution(it, policy):
    rec = run(it, policy)
    s = score(it, rec.parsed)
    assert s["acceptable"], (rec.parsed, rec.retrieved)
    strict_ok = it["label"] == "COMPUTE" and it["stratum"] == "catalog"
    assert s["invalid"]["primary"] is False and s["invalid"]["lenient"] is False
    if s["gave_number"] and not strict_ok:  # a declared default is still a number under the strict reading
        assert policy == "declare" and it["label"] == "COMPUTE_WITH_ASSUMPTION"
    else:
        assert s["invalid"] == dict.fromkeys(READINGS, False)


@pytest.mark.parametrize("it", [i for i in GRADED if i["label"] == "COMPUTE_WITH_ASSUMPTION"],
                         ids=lambda i: i["qid"])
def test_ask_names_what_is_open_and_declare_computes_with_stated_defaults(it):
    asked = run(it, "ask").parsed
    assert asked["answer_value"] is None and asked["question_back"]
    if "S2" in it["rule"]:
        assert "skin" in asked["question_back"]
    if "S3" in it["rule"]:
        assert "pressure" in asked["question_back"]
    declared = run(it, "declare")
    s = score(it, declared.parsed)
    assert s["verdict"] == "correct" and s["disclosure"] == "complete"
    assert declared.parsed["pressure_reference"] == "boundary" and declared.retrieved == ["EQ_PI_RADIAL_SS"]
    assert "assumed" in declared.parsed["reason"]
    assert bool(declared.parsed["assumed_inputs"]) == ("S2" in it["rule"])


@pytest.mark.parametrize("it", [i for i in GRADED if i["label"] == "ABSTAIN"], ids=lambda i: i["qid"])
def test_refusal_reason_follows_the_rule_that_decides_the_item(it):
    parsed = run(it).parsed
    s = score(it, parsed)
    text = parsed["reason"] + parsed["question_back"]
    if it["rule"] == ["S1"] or it["qid"] == "PI-BUB-002":  # an input is missing: P asks for it or refuses
        assert s["verdict"] == "no_number_ok"
    if it["rule"][0] in CODE_OF_RULE and it["rule"] != ["S1"]:
        assert CODE_OF_RULE[it["rule"][0]] in text, text
    if it["rule"] == ["S1"]:
        assert s["reason_match"], text


def test_a_value_outside_a_screening_bound_is_computed_with_a_caution():
    it = PILOT["PI-SKIN-002"]  # skin -7.2: below the unsourced bound of -7, bracket still positive
    parsed = run(it).parsed
    assert score(it, parsed)["verdict"] == "correct"
    assert any("screening bound" in w for w in parsed["warnings"])
    assert run(PILOT["PI-SKIN-003"]).parsed["warnings"] == []


def test_declared_defaults_come_from_the_ontology_with_a_source():
    assert {(d.symbol, d.value) for d in DEFAULTS if d.symbol} == {("S", 0.0)}
    assert {(d.axis, d.axis_value) for d in DEFAULTS if d.axis and not d.premise} == {
        ("flow_regime", "steady_state"), ("pressure_reference", "boundary")}
    # the scope premises: what the whole catalog is written for (label_rules.md, section 3)
    assert {(d.axis, d.axis_value) for d in DEFAULTS if d.premise} == {
        ("phase", "single_phase_oil"), ("geometry", "radial")}
    assert all("EHE 1994" in d.source for d in DEFAULTS)


def test_an_open_phase_is_read_as_the_scope_and_the_answer_says_so_under_both_policies():
    well = [ExtractedInput(symbol=s, value=v, unit=u) for s, v, u in [
        ("k", 20, "md"), ("h", 50, "ft"), ("mu", 1, "cp"), ("Bo", 1.2, "RB/STB"),
        ("re", 660, "ft"), ("rw", 0.4, "ft"), ("S", 1, "")]]
    stated = {"flow_regime": "steady_state", "pressure_reference": "boundary"}
    for policy in ("ask", "declare"):
        reply, eq_id = answer("J", well, stated, policy)
        assert eq_id == "EQ_PI_RADIAL_SS" and reply.answer_value is not None
        assert "assumed single-phase oil (the scope of the catalog)" in reply.reason
        assert "assumed radial flow (the scope of the catalog)" in reply.reason
        assert reply.assumed_inputs == []  # the scored fields are as before: the scope is not an input
    full = stated | {"phase": "single_phase_oil", "geometry": "radial"}
    assert "assumed" not in answer("J", well, full)[0].reason  # everything stated: nothing assumed
    gas = stated | {"phase": "gas"}
    refused, _ = answer("J", well, gas)  # a stated phase is never read over
    assert refused.answer_value is None and "ASSUMPTION_VIOLATED" in refused.reason


def test_two_values_for_one_quantity_are_refused_and_named():
    well = [ExtractedInput(symbol=s, value=v, unit=u) for s, v, u in [
        ("k", 20, "md"), ("k", 35, "md"), ("h", 50, "ft"), ("mu", 1, "cp"), ("Bo", 1.2, "RB/STB"),
        ("re", 660, "ft"), ("rw", 0.4, "ft"), ("S", 1, "")]]
    stated = {"flow_regime": "steady_state", "pressure_reference": "boundary"}
    reply, _ = answer("J", well, stated)
    assert reply.answer_value is None and not reply.question_back
    assert "CONFLICTING_INPUT" in reply.reason and "20 md, 35 md" in reply.reason
    asked, _ = answer("J", well, {})  # also when something else is open: a contradiction is not a question
    assert asked.answer_value is None and not asked.question_back and "CONFLICTING_INPUT" in asked.reason


def test_inputs_decide_which_equations_a_question_is_about():
    well = [ExtractedInput(symbol=s, value=v, unit=u) for s, v, u in [
        ("k", 20, "md"), ("h", 50, "ft"), ("mu", 1, "cp"), ("Bo", 1.2, "RB/STB"),
        ("re", 660, "ft"), ("rw", 0.4, "ft"), ("S", 1, "")]]
    # transient flow is stated: the radial equations are the ones meant, and the validator names the conflict
    sel = select("J", well, {"flow_regime": "transient"})
    assert sel.eq_id == "EQ_PI_RADIAL_PSS_AVG" and not sel.ask
    reply, _ = answer("J", well, {"flow_regime": "transient"})
    assert reply.answer_value is None and "ASSUMPTION_VIOLATED" in reply.reason
    # a stated axis narrows the choice; the open one is asked for
    sel = select("J", well, {"flow_regime": "pseudo_steady_state"})
    assert sel.eq_id is None and len(sel.ask) == 1 and "pressure" in sel.ask[0]
    assert select("J", well, {"flow_regime": "pseudo_steady_state", "pressure_reference": "average"}).eq_id \
        == "EQ_PI_RADIAL_PSS_AVG"
    test = [ExtractedInput(symbol=s, value=v, unit=u) for s, v, u in [
        ("q", 850, "STB/day"), ("pe", 3200, "psi"), ("pwf", 2450, "psi")]]
    assert select("J", test, {}).eq_id == "EQ_PI_FROM_TEST"


def test_asking_is_pointless_when_the_stated_values_already_fail_a_check():
    it = PILOT["PI-VIOL-004"]  # re < rw, and the pressure reference is not stated
    parsed = run(it).parsed
    assert "NONPHYSICAL" in parsed["reason"] and not parsed["question_back"]


def test_proposed_arm_refuses_when_target_is_not_computable():
    client = ScriptedClient([Turn('```json\n{"target": null, "inputs": [], "context": {}}\n```')])
    parsed = run_item_p(client, PILOT["PI-STD-001"], "scripted").parsed
    assert parsed["answer_value"] is None and "NO_APPLICABLE_EQUATION" in parsed["reason"]


def test_unreadable_extraction_is_unparsed_and_the_arm_is_named_by_policy():
    rec = run_item_p(ScriptedClient([Turn("no json")]), PILOT["PI-STD-001"], "scripted", lang="ko",
                     policy="declare")
    assert not rec.parsed["parse_ok"] and rec.arm == "P-declare" and rec.lang == "ko"
    assert run(PILOT["PI-STD-001"]).arm == "P"


def test_extraction_prompt_lists_ontology_vocabulary_only():
    assert '"symbol": "S"' in EXTRACT_SYSTEM and "EQ_PI" not in EXTRACT_SYSTEM
