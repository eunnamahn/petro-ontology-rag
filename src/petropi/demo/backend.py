"""What the demo screen needs besides widgets: reading typed values, the examples, the optional agent.

Kept apart from the Streamlit script so that it can be tested without a browser session. Nothing
here computes a result: every number on the screen comes from ``petropi.agent.tools.solve``.
"""

from __future__ import annotations

import functools
import importlib.util
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

AXES = ("flow_regime", "phase", "geometry", "pressure_reference")
MODELS = ("claude-haiku-5-5", "claude-sonnet-5-5")

_HEAD = re.compile(r"\s*([A-Za-z][A-Za-z0-9_]*)\s*=\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)")
_UNIT_START = "°%µμ"


def parse_values(text: str) -> tuple[list[dict[str, Any]], list[str]]:
    """Read lines such as ``k = 50 md`` into the ``inputs`` of ``solve``. Returns (values, problems).

    Blank lines and anything after ``#`` are skipped. The value has to be a plain number: nothing is
    evaluated, and ``1,000`` or ``2,5`` is reported instead of guessed. Whether the symbol and the
    unit are known is not decided here; that is the job of the checked tools.
    """
    values: list[dict[str, Any]] = []
    problems: list[str] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        head = _HEAD.match(line)
        rest = line[head.end():] if head else ""
        glued = bool(rest) and not (rest[0].isspace() or rest[0].isalpha() or rest[0] in _UNIT_START)
        if head is None or glued:
            problems.append(f"line {number}: cannot read {line!r} (write: symbol = number unit)")
            continue
        values.append({"symbol": head.group(1), "value": float(head.group(2)), "unit": rest.strip()})
    return values, problems


@dataclass(frozen=True)
class Example:
    title: str
    target: str
    values: str
    context: dict[str, str] = field(default_factory=dict)


_WELL = "k = 50 md\nh = 30 ft\nmu = 1.2 cp\nBo = 1.25\nre = 1000 ft\nrw = 0.3 ft\n"
# The examples that state the regime state the whole situation, so a fully stated question shows no
# assumption. Examples that leave the phase or geometry open show the scope premise in the answer.
_STEADY = {"flow_regime": "steady_state", "pressure_reference": "boundary", "phase": "single_phase_oil",
           "geometry": "radial"}
_TEST = "J = 0.7 STB/day/psi\npe = 3000 psi\npwf = 2200 psi\n"

EXAMPLES = (
    Example("Steady state, every input stated", "J", _WELL + "S = 2\n", _STEADY),
    Example("Same well, thickness in metres", "J", _WELL.replace("h = 30 ft", "h = 9.144 m") + "S = 2\n",
            _STEADY),
    Example("Skin factor not stated", "J", _WELL, _STEADY),
    Example("Flow regime and pressure reference not stated", "J", _WELL + "S = 2\n"),
    Example("Thickness given in psi", "J", _WELL.replace("h = 30 ft", "h = 30 psi") + "S = 2\n", _STEADY),
    Example("Transient flow", "J", _WELL + "S = 2\n", {"flow_regime": "transient"}),
    Example("Drainage radius inside the wellbore", "J",
            _WELL.replace("re = 1000 ft", "re = 0.1 ft") + "S = 2\n", _STEADY),
    Example("Permeability outside the usual range", "J",
            _WELL.replace("k = 50 md", "k = 500000 md") + "S = 2\n", _STEADY),
    Example("Rate from a productivity index", "q", _TEST),
    Example("Flowing pressure below the bubble point", "q", _TEST + "Pb = 2500 psi\n"),
    Example("Same values, but a gas well", "q", _TEST, {"phase": "gas"}),
)


def english_names() -> dict[str, str]:
    """Symbol -> English preferred label of every variable, read from the ontology."""
    from rdflib import RDF, SKOS

    from petropi.ontology.store import PETRO, default_store

    graph = default_store().graph
    names = {}
    for variable in graph.subjects(RDF.type, PETRO.Variable):
        labels = [str(x) for x in graph.objects(variable, SKOS.prefLabel) if x.language == "en"]
        symbol = str(graph.value(variable, PETRO.symbol))
        names[symbol] = labels[0] if labels else symbol
    return names


OUTCOME_WORDS = {"computed": "computed", "needs_input": "asks back", "refused": "refused"}
# the two examples the screen sets side by side: the same three numbers, and one of them adds a bubble point
CONTRAST = ("Rate from a productivity index", "Flowing pressure below the bubble point")
# the one sentence the screen says of the second example in its own words; a test holds that it is true of it
BELOW_BUBBLE_POINT = ("The flowing pressure pwf is below the bubble point Pb, so gas comes out of the oil "
                      "and two phases flow.")


@functools.lru_cache(maxsize=1)
def example_outcomes() -> dict[str, str]:
    """What each example ends in when nothing may be assumed, as the checked tool returns it."""
    from petropi.agent import tools as T

    outcomes = {}
    for example in EXAMPLES:
        values, _ = parse_values(example.values)
        outcomes[example.title] = T.solve(example.target, values, example.context, "ask")["status"]
    return outcomes


def run_example(title: str, policy: str = "ask") -> dict[str, Any]:
    """The call and the result of one example, for a part of the screen that shows it as it is."""
    from petropi.agent import tools as T

    example = next(e for e in EXAMPLES if e.title == title)
    values, _ = parse_values(example.values)
    call = {"target": example.target, "inputs": values, "context": dict(example.context), "policy": policy}
    return {"call": call, "result": T.solve(**call)}


PASSES = "passes every check"


def decision(call: dict[str, Any], result: dict[str, Any] | None = None) -> dict[str, Any]:
    """How the equation was chosen, for the screen to print as it is.

    ``rows`` has one row for every equation that computes the target: the situation the ontology
    declares it for, and what the checks say about it with what the call states. ``summary`` counts
    them. Nothing is decided here: the rows come from ``find_equations`` and ``check_applicability``,
    and the equation marked as used is the one ``solve`` reports. Where ``solve`` used a declared
    default, every equation is checked a second time with the default added, and the row of the
    equation that was used says what that check returned."""
    from petropi.agent import tools as T

    result = result or {}
    used = result.get("equation") if result.get("status") == "computed" else None
    assumed = [{"symbol": item["symbol"], "value": item["value"], "unit": item["unit"]}
               for item in result.get("assumed_inputs") or []]
    # declared defaults that chose the equation (flow regime, pressure reference); the scope premises
    # (phase, geometry) are filled by check_applicability itself and are not added here
    situation = {axis: text for axis, text in (result.get("assumed_situation") or {}).items()
                 if result.get(axis)}
    names = [f"{item['symbol']} = {item['value']:g} {item['unit']}".strip() for item in assumed]
    names += [text.split(" (")[0] for text in situation.values()]
    default = f"the declared default ({', '.join(names)})"
    with_default = {"inputs": call["inputs"] + assumed,
                    "context": {**call["context"], **{axis: result[axis] for axis in situation}}}

    rows, passing, passing_with_default = [], 0, []
    for equation in T.find_equations(call["target"], call["context"])["equations"]:
        eq_id = equation["eq_id"]
        check = T.check_applicability(eq_id, call["inputs"], call["context"])
        verdict = _verdict(check, eq_id)
        passing += check["passed"]
        if used and names:
            again = T.check_applicability(eq_id, **with_default)
            passing_with_default += [eq_id] * again["passed"]
            if eq_id == used and not check["passed"]:
                verdict = f"{verdict}; with {default} added: {_verdict(again, eq_id)}"
        rows.append({"Equation": eq_id,
                     "Declared for": ", ".join(
                         v.replace("_", " ") + (" pressure" if axis == "pressure_reference" else "")
                         for axis, v in equation["requires"].items()),
                     "With what is stated": verdict + (" (used)" if eq_id == used else ""),
                     "failures": len(check["failures"])})
    # the equation that was used first, then the ones nearest to passing
    rows.sort(key=lambda row: (row["Equation"] != used, row.pop("failures")))

    if len(rows) == 1:
        summary = ("1 equation in the ontology computes this quantity. It is checked against what you "
                   f"stated, and it {'passes' if passing else 'does not pass'}.")
    else:
        summary = (f"{len(rows)} equations in the ontology compute this quantity. You do not pick one: "
                   f"each is checked against what you stated, and {passing} "
                   f"pass{'es' if passing == 1 else ''}.")
    if passing > 1:
        summary += " More than one passes, so the answer depends on what was left open."
    if used and names:
        summary += (f" With {default} added, only {used} passes, and it is the one used."
                    if passing_with_default == [used] else f" {used} is the one used, with {default}.")
    return {"rows": rows, "summary": summary}


def _verdict(check: dict[str, Any], eq_id: str) -> str:
    return PASSES if check["passed"] else "; ".join(_plain(f["message"], eq_id) for f in check["failures"])


def _plain(message: str, eq_id: str) -> str:
    """A failure message without the equation id it starts with, and with the ontology's names spelled out."""
    text = message.removeprefix(f"{eq_id} ")
    return re.sub(r"(\w)=(\w)", r"\1 = \2", text).replace("_", " ")


def failed_checks(call: dict[str, Any], eq_id: str) -> list[str]:
    """The messages of the checks one equation fails for a call, as ``check_applicability`` gives them."""
    from petropi.agent import tools as T

    check = T.check_applicability(eq_id, call["inputs"], call["context"])
    return [_plain(failure["message"], eq_id) for failure in check["failures"]]


def load_env(path: Path | None = None) -> None:
    """Read KEY=value lines of a .env file into the environment without overriding what is set.

    The file is read as UTF-8 with or without a byte-order mark, which some Windows editors write."""
    env = path or Path.cwd() / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8-sig").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip('"'))


def agent_ready() -> tuple[bool, str]:
    """Whether the agent view can run here and, if not, what is missing."""
    if any(importlib.util.find_spec(name) is None for name in ("langgraph", "langchain_anthropic")):
        return False, 'The agent packages are not installed. Install them with: pip install -e ".[agent]"'
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return False, ("ANTHROPIC_API_KEY is not set. Put it in the environment or in a .env file in the "
                       "directory where you start the app. It is never shown or stored by this screen.")
    return True, ""


def make_model(name: str) -> Any:
    from petropi.agent.ask import make_model as chat_model

    return chat_model(name)


def ask_agent(question: str, policy: str, model_name: str) -> dict[str, Any]:
    """One question to the LangGraph agent. Returns its checked answer (text, status, trace ...)."""
    from petropi.agent.graph import ask, build_agent

    return ask(build_agent(make_model(model_name), policy=policy), question)
