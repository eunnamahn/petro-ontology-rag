"""What the demo screen needs besides widgets: reading typed values, the examples, the optional agent.

Kept apart from the Streamlit script so that it can be tested without a browser session. Nothing
here computes a result: every number on the screen comes from ``petropi.agent.tools.solve``.
"""

from __future__ import annotations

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
