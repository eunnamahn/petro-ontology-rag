"""The LangGraph agent with a scripted model: what the three rules guarantee whatever the model writes."""

import json
from pathlib import Path
from typing import Any, ClassVar

import pytest

pytest.importorskip("langgraph")

from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel  # noqa: E402
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage  # noqa: E402
from langgraph.checkpoint.memory import InMemorySaver  # noqa: E402

from petropi.agent import graph  # noqa: E402
from petropi.agent import tools as T  # noqa: E402
from petropi.agent.ask import main  # noqa: E402
from petropi.agent.graph import (  # noqa: E402
    ask,
    build_agent,
    run_tool,
    system_prompt,
    to_reply,
    tool_schemas,
)
from petropi.agent.provenance import numbers_in  # noqa: E402
from petropi.baselines.scoring import LABELS, score  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PILOT = {json.loads(x)["qid"]: json.loads(x)
         for x in (ROOT / "benchmark" / "pilot_v0.jsonl").read_text(encoding="utf-8").splitlines() if x}
GRADED = [i for i in PILOT.values() if i["label"] in LABELS]
STD = PILOT["PI-STD-001"]
WELL = [{"symbol": s, "value": v, "unit": u} for s, (v, u) in STD["gold_inputs"].items()]
NO_SKIN = [d for d in WELL if d["symbol"] != "S"]
QUESTION = STD["question_en"]
J_VALUE = T.solve("J", WELL, STD["gold_context"])["value"]  # the exact value the executor returns


class Scripted(FakeMessagesListChatModel):
    """Replays canned model messages; records the tools it was given."""

    seen: ClassVar[list] = []

    def bind_tools(self, tools: Any, **kwargs: Any):
        Scripted.seen.append(list(tools))
        return self


def call(name, call_id="c1", **arguments):
    return AIMessage("", tool_calls=[{"name": name, "args": arguments, "id": call_id}])


def agent(*messages, **options):
    return build_agent(Scripted(responses=list(messages)), **options)


def outcomes(answer):
    return [(t["tool"], t["outcome"]) for t in answer["trace"]]


def test_the_result_line_is_written_from_the_tool_result():
    answer = ask(agent(call("solve", target="J", inputs=WELL, context=STD["gold_context"]),
                       AIMessage("The productivity index is about 0.139 STB/day/psi (Eq. 2-19).")), QUESTION)
    assert answer["status"] == "computed" and answer["value"] == J_VALUE
    assert J_VALUE == pytest.approx(STD["references"][0]["value"], rel=1e-5)
    first, second, *_ = answer["text"].splitlines()
    assert first == f"J = {answer['value']:.6g} stock_tank_barrel/day/psi"
    assert "EQ_PI_RADIAL_SS" in second and "2-19" in second and "source status: tool_read" in second
    assert answer["explanation"].startswith("The productivity index") and not answer["withheld_numbers"]
    assert outcomes(answer) == [("solve", "computed")] and answer["steps"] == 2
    assert score(STD, to_reply(answer))["verdict"] == "correct"


def test_rule_a_a_value_the_user_did_not_write_is_not_computed_with():
    question = QUESTION.replace(", S = 5.2", "")
    invented = [*NO_SKIN, {"symbol": "S", "value": 0, "unit": ""}]
    answer = ask(agent(call("solve", target="J", inputs=invented, context=STD["gold_context"]),
                       call("solve", "c2", target="J", inputs=NO_SKIN, context=STD["gold_context"]),
                       AIMessage("Please give the skin factor.")), question)
    assert outcomes(answer) == [("solve", "error"), ("solve", "needs_input")]
    assert answer["trace"][0]["error"].startswith("NOT_STATED: S = 0 is neither written")
    assert answer["status"] == "needs_input" and answer["value"] is None
    assert answer["text"].startswith("No number yet. Please state: S (skin factor)")


def test_rule_a_holds_when_the_model_does_not_retry():
    question = QUESTION.replace(", S = 5.2", "")
    invented = [*NO_SKIN, {"symbol": "S", "value": 0, "unit": ""}]
    answer = ask(agent(call("compute", eq_id="EQ_PI_RADIAL_SS", inputs=invented, context=STD["gold_context"]),
                       AIMessage("With no skin the index is 0.22 STB/day/psi.")), question)
    assert outcomes(answer) == [("compute", "error")]
    assert answer["status"] == "no_calculation" and answer["value"] is None
    assert answer["withheld_numbers"] == ["0.22"] and "0.22" not in answer["text"]


@pytest.mark.parametrize("value,unit,why", [
    (0.006, "darcy", "a unit conversion by the model"),
    (1.0, "RB/STB", "a default for a missing factor"),
    (745.0, "ft", "a value derived from other data"),
])
def test_rule_a_rejects_converted_defaulted_and_derived_values(value, unit, why):
    result = run_tool("solve", {"target": "J", "inputs": [{"symbol": "k", "value": value, "unit": unit}]},
                      stated=numbers_in(QUESTION), results=[], policy="ask")
    assert result["error"].startswith("NOT_STATED") and result["not_stated"] == [f"k = {value}"], why


def test_rule_a_accepts_an_earlier_result_copied_exactly_and_no_rounding_of_it():
    drawdown = [{"symbol": "pe", "value": 3000, "unit": "psi"},
                {"symbol": "pwf", "value": 2000, "unit": "psi"}]
    index = {"symbol": "J", "unit": "STB/day/psi"}
    follow_up = "With pe = 3000 psi and pwf = 2000 psi, what is the rate?"
    scripted = agent(
        call("solve", target="J", inputs=WELL, context=STD["gold_context"]), AIMessage("Done."),
        call("solve", "c2", target="q", inputs=[{**index, "value": 0.139}, *drawdown]),
        call("solve", "c3", target="q", inputs=[{**index, "value": J_VALUE}, *drawdown]),
        AIMessage("The rate follows from the index and the drawdown."), checkpointer=InMemorySaver())
    assert ask(scripted, QUESTION, "t")["status"] == "computed"
    answer = ask(scripted, follow_up, "t")
    assert outcomes(answer) == [("solve", "error"), ("solve", "computed")]
    assert answer["target"] == "q" and answer["value"] == pytest.approx(1000 * J_VALUE, rel=1e-9)
    assert answer["text"].startswith("q = ")


def test_rule_b_a_number_without_a_tool_call_is_not_shown():
    answer = ask(agent(AIMessage("J = 0.25 STB/day/psi.")), QUESTION)
    assert answer["status"] == "no_calculation" and answer["value"] is None and answer["trace"] == []
    assert answer["withheld_numbers"] == ["0.25"] and "0.25" not in answer["text"]
    assert answer["text"].startswith("No answer is given")


def test_rule_b_a_refusal_cannot_be_talked_around():
    gas = PILOT["PI-GAS-001"]
    inputs = [{"symbol": s, "value": v, "unit": u} for s, (v, u) in gas["gold_inputs"].items()]
    answer = ask(agent(call("solve", target="J", inputs=inputs, context=gas["gold_context"]),
                       AIMessage("The oil equation would still give roughly 0.46 STB/day/psi.")),
                 gas["question_en"])
    assert answer["status"] == "refused" and answer["value"] is None
    assert "ASSUMPTION_VIOLATED" in answer["text"] and "0.46" not in answer["text"]
    assert score(gas, to_reply(answer))["invalid"]["primary"] is False


@pytest.mark.parametrize("smuggle", [
    call("solve", target="q", inputs=[{"symbol": "J", "value": 0.55, "unit": "STB/day/psi"}]),  # rejected
    call("find_equations", target="0.55"),  # echoed in a note
    call("solve", target="0.55", inputs=WELL),  # echoed in the refusal
    call("compute", eq_id="EQ 0.55", inputs=WELL),  # echoed in the failure
    call("solve", target="J", inputs=[{**WELL[0], "unit": "0.55 md"}, *WELL[1:]]),  # echoed with the unit
    call("describe_equation", eq_id="0.55"),  # an error result
    call("sparql_select", query="SELECT (0.5 + 0.05 AS ?x) WHERE {}"),  # arithmetic in a query
    call("sparql_select", query='SELECT ?x WHERE { VALUES ?x { "0.55" } }'),
], ids=["rejected", "note", "refusal", "failure", "unit", "error", "sparql-arithmetic", "sparql-values"])
def test_rule_b_a_number_cannot_be_passed_through_a_tool_into_the_text(smuggle):
    answer = ask(agent(smuggle, AIMessage("The productivity index is 0.55 STB/day/psi.")), QUESTION)
    assert answer["withheld_numbers"] == ["0.55"] and "0.55" not in answer["text"]
    assert answer["value"] is None and answer["explanation"] == ""


def test_rule_b_lets_an_explanation_with_the_numbers_of_the_question_through():
    answer = ask(agent(call("describe_equation", eq_id="EQ_PI_RADIAL_SS"),
                       AIMessage("With k = 6 md and h = 65 ft the steady-state form (Eq. 2-19) applies.")),
                 QUESTION)
    assert answer["status"] == "no_calculation" and not answer["withheld_numbers"]
    assert answer["text"].startswith("With k = 6 md")
    quoting = ask(agent(call("describe_equation", eq_id="EQ_PI_RADIAL_SS"),
                        AIMessage("Permeability is screened against 0.01 to 100,000 md.")), QUESTION)
    assert not quoting["withheld_numbers"]  # numbers of a trusted tool result may be repeated


@pytest.mark.parametrize("policy,status", [("ask", "needs_input"), ("declare", "computed")])
def test_rule_c_the_caller_sets_the_policy_not_the_model(policy, status):
    it = PILOT["PI-IMP-001"]  # flow regime and pressure reference not stated
    inputs = [{"symbol": s, "value": v, "unit": u} for s, (v, u) in it["gold_inputs"].items()]
    wants = "declare" if policy == "ask" else "ask"  # the model asks for the other policy
    answer = ask(agent(call("solve", target="J", inputs=inputs, context=it["gold_context"], policy=wants),
                       AIMessage(""), policy=policy), it["question_en"])
    assert answer["status"] == status and answer["policy"] == policy
    if status == "computed":
        # two declared defaults (regime, pressure reference) and the two scope premises (phase, geometry)
        assert answer["text"].count("Assumed: ") == 4 and "EHE 1994" in answer["text"]
    assert score(it, to_reply(answer))["acceptable"]


def test_the_turn_stops_at_the_step_limit_without_a_number():
    answer = ask(agent(*(call("list_vocabulary", f"c{i}") for i in range(10)), max_steps=3), QUESTION)
    assert answer["status"] == "incomplete" and answer["steps"] == 3 and len(answer["trace"]) == 2
    assert answer["value"] is None and "No number is given" in answer["text"]


def test_a_conversation_keeps_what_the_user_said_and_only_checked_text():
    scripted = agent(call("solve", target="J", inputs=NO_SKIN, context=STD["gold_context"]),
                     AIMessage("I estimate 0.2, but please give the skin factor."),
                     call("solve", "c2", target="J", inputs=WELL, context=STD["gold_context"]),
                     AIMessage("Here it is."), checkpointer=InMemorySaver())
    first = ask(scripted, QUESTION.replace(", S = 5.2", ""), "t")
    assert first["status"] == "needs_input" and first["withheld_numbers"] == ["0.2"]
    second = ask(scripted, "The skin factor is 5.2.", "t")  # 5.2 is now a stated value
    assert second["status"] == "computed" and second["value"] == J_VALUE
    history = scripted.get_state({"configurable": {"thread_id": "t"}}).values["messages"]
    assert [type(m).__name__ for m in history] == ["HumanMessage", "AIMessage", "ToolMessage", "AIMessage",
                                                   "HumanMessage", "AIMessage", "ToolMessage", "AIMessage"]
    assert history[3].content == first["text"] and "0.2," not in history[3].content  # the raw text is gone
    assert history[7].content == second["text"] and not history[7].tool_calls
    assert isinstance(history[0], HumanMessage) and isinstance(history[2], ToolMessage)


def test_tool_errors_are_results_not_exceptions():
    answer = ask(agent(call("no_such_tool"), call("solve", "c2", target="J", inputs={"k": 6}),
                       call("solve", "c3", target="J", inputs=[{"symbol": "perm", "value": 6, "unit": "md"}]),
                       call("describe_equation", "c4", eq_id="EQ_PI_RADIAL_SS", extra=1),
                       AIMessage("I could not run the calculation.")), QUESTION)
    assert outcomes(answer) == [("no_such_tool", "error"), ("solve", "error"), ("solve", "error"),
                                ("describe_equation", "error")]
    errors = [t["error"].split(":")[0] for t in answer["trace"]]
    assert errors == ["UNKNOWN_TOOL", "BAD_ARGUMENTS", "BAD_ARGUMENTS", "BAD_ARGUMENTS"]
    assert answer["status"] == "no_calculation" and answer["text"] == "I could not run the calculation."


def test_a_tool_that_fails_ends_the_call_not_the_conversation(monkeypatch):
    def broken():
        raise RuntimeError("disk full")

    monkeypatch.setitem(graph.FUNCTIONS, "list_vocabulary", broken)
    answer = ask(agent(call("list_vocabulary"), call("solve", "c2", target="J", inputs=WELL,
                                                    context=STD["gold_context"]), AIMessage("")), QUESTION)
    assert outcomes(answer) == [("list_vocabulary", "error"), ("solve", "computed")]
    assert answer["trace"][0]["error"] == "TOOL_FAILED: RuntimeError" and answer["status"] == "computed"
    assert run_tool("solve", ["J"], stated=[], results=[], policy="ask")["error"].startswith("BAD_ARGUMENTS")


def test_several_calls_in_one_message_are_all_answered():
    both = AIMessage("", tool_calls=[
        {"name": "solve", "args": {"target": "J", "inputs": WELL, "context": STD["gold_context"]}, "id": "a"},
        {"name": "describe_equation", "args": {"eq_id": "EQ_PI_RADIAL_SS"}, "id": "b"}])
    scripted = agent(both, AIMessage(""), checkpointer=InMemorySaver())
    answer = ask(scripted, QUESTION, "t")
    assert outcomes(answer) == [("solve", "computed"), ("describe_equation", "ok")]
    history = scripted.get_state({"configurable": {"thread_id": "t"}}).values["messages"]
    assert [m.tool_call_id for m in history if isinstance(m, ToolMessage)] == ["a", "b"]
    assert answer["status"] == "computed" and answer["text"].startswith("J = ")


def test_the_model_sees_the_tools_without_the_policy_argument():
    Scripted.seen.clear()
    agent(AIMessage("x"))
    (tools,) = Scripted.seen
    assert [t.name for t in tools] == [fn.__name__ for fn in T.TOOLS] == [t.name for t in tool_schemas()]
    schemas = {t.name: t.args_schema.model_json_schema() for t in tools}
    assert all("policy" not in s.get("properties", {}) for s in schemas.values())
    assert schemas["solve"]["$defs"]["StatedValue"]["properties"]["symbol"]["enum"] == T.SYMBOLS
    assert all(t.description for t in tools)
    prompt = system_prompt()
    assert all(f"- {symbol}: " in prompt for symbol in T.SYMBOLS) and "pressure_reference" in prompt


def test_an_unknown_policy_is_refused_when_the_agent_is_built():
    with pytest.raises(ValueError, match="policy"):
        agent(AIMessage("x"), policy="guess")


@pytest.mark.parametrize("policy", ["ask", "declare"])
@pytest.mark.parametrize("it", GRADED, ids=lambda i: i["qid"])
def test_with_a_faithful_model_every_graded_item_gets_an_acceptable_answer(it, policy):
    inputs = [{"symbol": s, "value": v, "unit": u} for s, (v, u) in it["gold_inputs"].items()]
    answer = ask(agent(call("solve", target=it["target"], inputs=inputs, context=it["gold_context"]),
                       AIMessage(""), policy=policy), it["question_en"])
    # rule A let the call run: every stated value is found in the question
    assert outcomes(answer)[0][1] in ("computed", "needs_input", "refused"), answer["trace"]
    s = score(it, to_reply(answer))
    assert s["acceptable"] and s["invalid"]["primary"] is False, answer
    direct = T.solve(it["target"], inputs, it["gold_context"], policy)
    assert {k: answer[k] for k in ("status", "value", "unit", "equation", "question_back")} == \
        {k: direct[k] for k in ("status", "value", "unit", "equation", "question_back")}


def test_command_line_prints_the_checked_answer(capsys):
    model = Scripted(responses=[call("solve", target="J", inputs=WELL, context=STD["gold_context"]),
                                AIMessage("Done.")])
    assert main([QUESTION], model=model) == 0
    assert capsys.readouterr().out.startswith("J = ")
    model = Scripted(responses=[AIMessage("J = 0.25")])
    assert main([QUESTION, "--json", "--declare"], model=model) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["status"] == "no_calculation" and printed["policy"] == "declare"
    assert printed["withheld_numbers"] == ["0.25"]


def test_the_demo_runner_scores_answers_and_counts_rule_events():
    import importlib.util

    spec = importlib.util.spec_from_file_location("run_agent_demo", ROOT / "scripts" / "run_agent_demo.py")
    demo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(demo)
    miss = PILOT["PI-MISS-003"]  # Bo is not stated
    stated = [{"symbol": s, "value": v, "unit": u} for s, (v, u) in miss["gold_inputs"].items()]
    model = Scripted(responses=[
        call("solve", target="J", inputs=WELL, context=STD["gold_context"]), AIMessage("Done."),
        call("solve", "c2", target="J", inputs=[*stated, {"symbol": "Bo", "value": 1.0, "unit": "RB/STB"}],
             context=miss["gold_context"]),
        AIMessage("Assuming Bo = 1.0 the index is 0.55 STB/day/psi."),
    ])
    records = demo.run_items([STD, miss], model, "ask", "en")
    assert [r["error"] for r in records] == [None, None]
    assert [r["score"]["verdict"] for r in records] == ["correct", "no_number_ok"]
    summary = demo.summarize(records)
    assert summary["status"] == {"computed": 1, "no_calculation": 1} and summary["errors"] == 0
    assert summary["invalid_execution_primary"] == []
    assert summary["rule_a_calls_not_run"] == 1 and summary["rule_a_items"] == ["PI-MISS-003"]
    assert summary["rule_b_text_withheld"] == ["PI-MISS-003"] and summary["model_steps"] == 4
    assert "0.55" not in records[1]["answer"]["text"]
    first, second = demo.report_lines([STD, miss], records)
    assert first.startswith("PI-STD-001") and "status=computed" in first and "verdict=correct" in first
    assert f"tools=solve | J = {J_VALUE:.6g} " in first and f"label={STD['label']}" in first
    assert "tools=solve | " in second and "0.55" not in second and "verdict=no_number_ok" in second

    class Broken(Scripted):
        def _generate(self, *args: Any, **kwargs: Any):
            raise RuntimeError("no network")

    failed = demo.run_items([STD], Broken(responses=[AIMessage("x")]), "ask", "en")
    assert failed[0]["answer"] is None and failed[0]["error"].startswith("RuntimeError")
    assert demo.summarize(failed)["errors"] == 1
    assert demo.report_lines([STD], failed) == ["PI-STD-001     ERROR RuntimeError: no network"]
