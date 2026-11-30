"""A LangGraph agent over the guarded tools.

    model  <->  tools        the model chooses tools; code runs them
      |
    finish                   code writes the result line and checks the model's prose

The model reads the question, picks tools and explains. It does not author numbers. Three rules are
enforced by code, so they hold whatever the model writes:

A. A value passed to a calculation is a number the user wrote or the result of an earlier
   calculation. Otherwise the call is not run and the model is told why (the default of 1.0 for a
   missing formation volume factor is the typical case).
B. The result line of the final answer (value, unit, equation, source, assumptions) is rendered from
   the tool result. The model's prose is shown only if every number in it is in the question or in a
   tool result; otherwise the prose is withheld and the result line stands alone. A tool result
   counts only where the model could not have put the number there itself: not a call that was
   rejected, not an echo of the model's own arguments, and not the result of a free-form SPARQL
   query, which can do arithmetic.
C. Whether declared default assumptions may be applied is set by the caller (`policy`), not by the
   model.

The agent is not one of the evaluation arms. It shows the same checks behind a tool-calling loop.
Limits: the rules compare numbers written with digits. Rule A does not check that a stated number is
passed for the right quantity or with the unit the user wrote, and neither rule reads numbers
written as words (see petropi.agent.provenance).
"""

from __future__ import annotations

import inspect
import json
from typing import Any

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import StructuredTool
from langchain_core.tools.base import create_schema_from_function
from langgraph.graph import END, START, MessagesState, StateGraph

from petropi.agent import tools as T
from petropi.agent.provenance import Written, is_result, is_stated, numbers_in, unsupported_numbers
from petropi.baselines.proposed import POLICIES
from petropi.physics.catalog import CATALOG

FUNCTIONS = {fn.__name__: fn for fn in T.TOOLS}
CALCULATIONS = ("select_equation", "check_applicability", "compute", "solve")  # tools that take inputs
DECISIVE = ("solve", "compute")  # tools whose result can be the answer
# Tools whose results may be quoted with their numbers (rule B). A SPARQL query can compute.
TRUSTED = tuple(name for name in FUNCTIONS if name != "sparql_select")

SYSTEM = """You answer petroleum engineering questions about the productivity index of a vertical \
oil well and the rate that follows from a productivity index. You have tools that check whether an \
equation may be used and that compute. Rules:

1. Every number comes from a tool. Never calculate, convert units or estimate yourself.
2. Pass to a tool only values the user wrote, exactly as written and with their units (the tool \
converts units), or the value an earlier calculation returned, copied exactly. Never supply a value \
the user did not state, not even a common default: such a call is rejected.
3. Map the question to the symbols and situation values listed below, then call solve.
4. If solve returns needs_input, ask the user for what it says is missing. If it returns refused, \
explain the reason in plain words. Do not work around either.
5. Reply briefly, in the user's language. A line with the value, the equation and its source is put \
in front of your reply automatically, so explain and do not recompute. Write no number that is not \
in the user's messages or in a tool result.

For a conceptual question, use describe_equation or find_equations and say what the equations \
require."""


def system_prompt() -> str:
    """The rules, followed by the vocabulary of the ontology so that a question needs one call."""
    vocabulary = T.list_vocabulary()
    variables = "\n".join(f"- {v['symbol']}: {', '.join(v['names'])} [{v['unit']}]"
                          for v in vocabulary["variables"])
    axes = "\n".join(f"- {axis}: {', '.join(values)}" for axis, values in vocabulary["axes"].items())
    return (f"{SYSTEM}\n\nSymbols (names in questions) [canonical unit]:\n{variables}\n\n"
            f"Situation axes and values (leave an axis out when the question does not state it):\n{axes}\n\n"
            f"Quantities that can be computed: {', '.join(vocabulary['computable_targets'])}")

NOT_STATED = ("NOT_STATED: {values} {verb} neither written in the user's messages nor the result of "
              "an earlier calculation, so the call was not run. Pass values exactly as the user wrote "
              "them (the tool converts units), or a returned value copied exactly, and leave out what "
              "the user did not state")


class AgentState(MessagesState):
    steps: int  # model calls in the current turn
    usage: dict[str, int]  # tokens of those calls, as the model reports them
    answer: dict[str, Any] | None  # the checked answer of the current turn


def tool_schemas() -> list[StructuredTool]:
    """The tools as the model sees them: the argument schema of the tool layer without `policy`."""
    return [StructuredTool(name=name, description=inspect.getdoc(fn) or name, func=fn,
                           args_schema=create_schema_from_function(name, fn, filter_args=["policy"]))
            for name, fn in FUNCTIONS.items()]


def text_of(message: AnyMessage) -> str:
    content = message.content
    if isinstance(content, str):
        return content
    return "".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")


def _load(message: ToolMessage) -> dict[str, Any]:
    try:
        result = json.loads(text_of(message))
    except json.JSONDecodeError:
        return {"error": "unreadable tool result"}
    return result if isinstance(result, dict) else {"result": result}


def _stated_numbers(messages: list[AnyMessage]) -> list[Written]:
    return [w for m in messages if isinstance(m, HumanMessage) for w in numbers_in(text_of(m))]


def _earlier_results(messages: list[AnyMessage]) -> list[float]:
    values = []
    for m in messages:
        if isinstance(m, ToolMessage) and m.name in DECISIVE:
            result = _load(m)
            if result.get("status") == "computed" and isinstance(result.get("value"), int | float):
                values.append(float(result["value"]))
    return values


def _strings(value: Any):
    """Every string inside the arguments of a tool call."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, list | tuple):
        for v in value:
            yield from _strings(v)


def _tool_numbers(messages: list[AnyMessage]) -> list[Written]:
    """Numbers of tool results that the model's prose may repeat (rule B): results of executed calls
    of the trusted tools, without the numbers the model wrote into the strings of that call (a
    target, an equation id, a unit), which a tool may echo in a message."""
    calls = {c["id"]: c for m in messages if isinstance(m, AIMessage) for c in m.tool_calls}
    out: list[Written] = []
    for m in messages:
        if not isinstance(m, ToolMessage) or m.name not in TRUSTED or "error" in _load(m):
            continue
        echoed = numbers_in(" ".join(_strings(calls.get(m.tool_call_id, {}).get("args"))))
        out += [w for w in numbers_in(text_of(m)) if not is_stated(w.value, echoed)]
    return out


def _not_stated(arguments: dict[str, Any], stated: list[Written], results: list[float]) -> list[str]:
    """Rule A: the inputs of a calculation that neither the user nor an earlier calculation gave."""
    missing = []
    inputs = arguments.get("inputs")
    for item in inputs if isinstance(inputs, list) else []:
        raw = item.get("value") if isinstance(item, dict) else None
        if isinstance(raw, bool) or raw is None:
            continue  # the tool layer reports arguments it cannot read
        try:
            value = float(raw)
        except (TypeError, ValueError):
            continue
        if not (is_stated(value, stated) or is_result(value, results)):
            missing.append(f"{item.get('symbol')} = {raw}")
    return missing


def run_tool(name: str, arguments: dict[str, Any], *, stated: list[Written], results: list[float],
             policy: str) -> dict[str, Any]:
    """Run one tool call under rules A and C. Always returns a JSON-compatible result."""
    fn = FUNCTIONS.get(name)
    if fn is None:
        return {"error": "UNKNOWN_TOOL: no such tool", "known": sorted(FUNCTIONS)}
    if not isinstance(arguments, dict):
        return {"error": "BAD_ARGUMENTS: the arguments of a call must be an object"}
    parameters = inspect.signature(fn).parameters
    arguments = {k: v for k, v in arguments.items() if k != "policy"}
    unknown = sorted(set(arguments) - set(parameters))
    if unknown:
        return {"error": f"BAD_ARGUMENTS: {name} takes {sorted(set(parameters) - {'policy'})}"}
    if name in CALCULATIONS:
        missing = _not_stated(arguments, stated, results)
        if missing:
            return {"error": NOT_STATED.format(values=", ".join(missing),
                                               verb="is" if len(missing) == 1 else "are"),
                    "not_stated": missing}
    if "policy" in parameters:
        arguments["policy"] = policy
    try:
        return fn(**arguments)
    except Exception as e:  # a failing tool ends the call, not the conversation; the trace shows it
        return {"error": f"TOOL_FAILED: {type(e).__name__}"}


def _turn(messages: list[AnyMessage]) -> list[AnyMessage]:
    """The messages after the user's latest message."""
    last = max((i for i, m in enumerate(messages) if isinstance(m, HumanMessage)), default=-1)
    return messages[last + 1:]


def _without_echo(reason: str, arguments: dict[str, Any]) -> str:
    """A failure message may repeat a string of the call, such as a unit. Where such a string carries
    a number, it is left out of the reason that is shown."""
    for text in sorted(set(_strings(arguments)), key=len, reverse=True):
        if text and numbers_in(text):
            reason = reason.replace(text, "...")
    return reason


def _outcome(name: str, arguments: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    """A solve or compute result in one shape."""
    if name == "solve":
        return {"status": result["status"], "target": arguments.get("target"),
                **{k: result.get(k) for k in ("value", "unit", "equation", "source", "flow_regime",
                                               "pressure_reference", "assumed_inputs",
                                               "assumed_situation", "cautions", "question_back")},
                "reason": _without_echo(result.get("reason") or "", arguments)}
    spec = CATALOG.get(result.get("eq_id"))
    required = spec.assumptions.model_dump() if spec else {}
    computed = result.get("status") == "computed"
    failures = result.get("failures") or []
    return {"status": "computed" if computed else "refused",
            "target": spec.output.symbol if spec else None,
            "value": result.get("value"), "unit": result.get("unit"), "equation": result.get("eq_id"),
            "source": result.get("source"),
            "flow_regime": required.get("flow_regime") if required.get("flow_regime") != "unknown" else None,
            "pressure_reference": (required.get("pressure_reference")
                                   if required.get("pressure_reference") != "unknown" else None),
            "assumed_inputs": [], "assumed_situation": {}, "cautions": result.get("cautions") or [],
            "question_back": "",
            "reason": "" if computed else _without_echo(
                "; ".join(f"{f['code']}: {f['message']}" for f in failures), arguments)}


def render(answer: dict[str, Any]) -> str:
    """The final text: a result line written by code, then the model's prose if it passed rule B."""
    status, lines = answer["status"], []
    if status == "computed":
        source = answer.get("source") or {}
        lines.append(f"{answer['target']} = {answer['value']:.6g} {answer['unit']}")
        lines.append(f"Equation: {answer['equation']} ({source.get('citation', '')}; "
                     f"source status: {source.get('status', 'unverified')})")
        lines += [f"Assumed: {text}" for text in (answer.get("assumed_situation") or {}).values()]
        lines += [f"Assumed: {a['symbol']} = {a['value']:g} ({a['source']})"
                  for a in answer.get("assumed_inputs") or []]
        lines += [f"Caution: {c}" for c in answer.get("cautions") or []]
    elif status == "needs_input":
        lines.append(f"No number yet. {answer['question_back']}")
    elif status == "refused":
        lines.append(f"No valid answer by these equations. {answer['reason']}")
    elif status == "incomplete":
        lines.append(f"Stopped after {answer['steps']} model steps without a final answer. "
                     "No number is given.")
    if answer["explanation"]:
        lines += ["", answer["explanation"]] if lines else [answer["explanation"]]
    elif answer["withheld_numbers"]:  # the numbers themselves stay in the answer record, not in the text
        note = ("the model's text is not shown, because it contained a number that is neither in the "
                "question nor in a tool result")
        lines += ["", f"({note[0].upper()}{note[1:]}.)"] if lines else \
            [f"No answer is given: {note}. Numbers come only from the calculation tools."]
    return "\n".join(lines)


def to_reply(answer: dict[str, Any]) -> dict[str, Any]:
    """The answer in the reply fields that the benchmark scorer reads."""
    return {"answer_value": answer.get("value"), "answer_unit": answer.get("unit"),
            "equation": answer.get("equation") or "", "flow_regime": answer.get("flow_regime"),
            "pressure_reference": answer.get("pressure_reference"),
            "assumed_inputs": answer.get("assumed_inputs") or [],
            "warnings": answer.get("cautions") or [], "question_back": answer.get("question_back") or "",
            "reason": answer.get("reason") or answer.get("explanation") or ""}


def build_agent(model: Any, *, policy: str = "ask", max_steps: int = 8, checkpointer: Any = None):
    """Compile the agent. `model` is a LangChain chat model that supports tool calling; `policy` is
    "ask" (ask back when the answer depends on something left open) or "declare" (apply the default
    assumptions declared in the ontology and list them); `max_steps` bounds the model calls of a turn;
    with a `checkpointer`, turns that share a thread id form one conversation."""
    if policy not in POLICIES:
        raise ValueError(f"policy must be one of {list(POLICIES)}")
    bound = model.bind_tools(tool_schemas())
    system = SystemMessage(system_prompt())

    def call_model(state: AgentState) -> dict[str, Any]:
        reply = bound.invoke([system, *state["messages"]])
        reported = getattr(reply, "usage_metadata", None) or {}
        usage = {k: (state.get("usage") or {}).get(k, 0) + int(reported.get(k) or 0)
                 for k in ("input_tokens", "output_tokens")}
        return {"messages": [reply], "steps": (state.get("steps") or 0) + 1, "usage": usage}

    def route(state: AgentState) -> str:
        last = state["messages"][-1]
        more = isinstance(last, AIMessage) and bool(last.tool_calls)
        return "tools" if more and state["steps"] < max_steps else "finish"

    def run_tools(state: AgentState) -> dict[str, Any]:
        messages = state["messages"]
        stated = _stated_numbers(messages)
        out = []
        for call in messages[-1].tool_calls:
            results = _earlier_results([*messages, *out])
            result = run_tool(call["name"], call["args"], stated=stated, results=results, policy=policy)
            out.append(ToolMessage(json.dumps(result, ensure_ascii=False), name=call["name"],
                                   tool_call_id=call["id"]))
        return {"messages": out}

    def finish(state: AgentState) -> dict[str, Any]:
        messages = state["messages"]
        last, turn = messages[-1], _turn(messages)
        calls = {c["id"]: c for m in turn if isinstance(m, AIMessage) for c in m.tool_calls}
        done = [(calls.get(m.tool_call_id, {"name": m.name, "args": {}}), _load(m))
                for m in turn if isinstance(m, ToolMessage)]
        trace = [{"tool": c["name"], "arguments": c["args"],
                  "outcome": r.get("status") or ("error" if "error" in r else "ok"),
                  **({"error": r["error"]} if "error" in r else {})} for c, r in done]
        decisive = next(((c, r) for c, r in reversed(done)
                         if c["name"] in DECISIVE and "error" not in r), None)
        cut_short = bool(getattr(last, "tool_calls", None))
        answer: dict[str, Any] = {"status": "no_calculation", "target": None, "value": None, "unit": None,
                                  "equation": None, "source": None, "flow_regime": None,
                                  "pressure_reference": None, "assumed_inputs": [],
                                  "assumed_situation": {}, "cautions": [], "question_back": "",
                                  "reason": ""}
        if cut_short:
            answer["status"] = "incomplete"
        elif decisive:
            answer.update(_outcome(decisive[0]["name"], decisive[0]["args"], decisive[1]))
        prose = "" if cut_short else text_of(last).strip()
        withheld = unsupported_numbers(prose, [*_stated_numbers(messages), *_tool_numbers(messages)])  # B
        answer.update(explanation="" if withheld else prose, withheld_numbers=withheld, trace=trace,
                      steps=state["steps"], policy=policy, usage=state.get("usage") or {})
        answer["text"] = render(answer) or "No answer was produced."
        # The checked text replaces the model's last message, so an unchecked number does not stay
        # in the conversation, and no tool call is left unanswered when the turn was cut short.
        return {"messages": [AIMessage(answer["text"], id=last.id)], "answer": answer}

    graph = StateGraph(AgentState)
    graph.add_node("model", call_model)
    graph.add_node("tools", run_tools)
    graph.add_node("finish", finish)
    graph.add_edge(START, "model")
    graph.add_conditional_edges("model", route, {"tools": "tools", "finish": "finish"})
    graph.add_edge("tools", "model")
    graph.add_edge("finish", END)
    return graph.compile(checkpointer=checkpointer)


def ask(agent: Any, question: str, thread_id: str = "default") -> dict[str, Any]:
    """Put one user message to the agent and return the checked answer (its `text` is the reply)."""
    state = agent.invoke({"messages": [HumanMessage(question)], "steps": 0, "usage": {}, "answer": None},
                         {"configurable": {"thread_id": thread_id}, "recursion_limit": 100})
    return state["answer"]
