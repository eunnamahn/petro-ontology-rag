"""Recorded runs of the agent, shown by the demo screen without calling a model.

The questions below were written for the demo; none is taken from a benchmark set.
``scripts/record_agent_runs.py`` puts each of them once to real models and prints the records, and a
person commits them as ``recorded_runs.json`` next to this file. The screen replays that file as it is.
Nothing in this module calls a model.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

RUNS_FILE = Path(__file__).with_name("recorded_runs.json")

_WELL = ("Permeability is 50 md, net pay 30 ft, oil viscosity 1.2 cp, formation volume factor 1.25, "
         "drainage radius 1000 ft and wellbore radius 0.3 ft.")
_STEADY = ("A vertical oil well drains a circular area under steady-state flow, and the reservoir pressure "
           "is the pressure at the outer boundary.")
_TEST = ("The productivity index of a well is 0.7 STB/day/psi. Reservoir pressure is 3000 psi and the "
         "flowing bottomhole pressure is 2200 psi.")


@dataclass(frozen=True)
class Question:
    """One recorded conversation. `setup` says what the question states or leaves out; it was written
    before any run and does not describe what a model answered."""

    id: str
    title: str
    turns: tuple[str, ...]
    setup: str
    policy: str = "ask"


QUESTIONS = (
    Question("stated", "Every value and the situation stated",
             (f"{_STEADY} {_WELL} The skin factor is 2. What is the productivity index?",),
             "Every value and the situation are stated."),
    Question("no_skin", "Skin factor left out, then stated",
             (f"{_STEADY} {_WELL} What is the productivity index?", "The skin factor is 2."),
             "The skin factor is left out. In a second message the user states it."),
    Question("no_skin_declare", "Skin factor left out, declared defaults allowed",
             (f"{_STEADY} {_WELL} What is the productivity index?",),
             "The same first question, under the setting that lets declared defaults be used and named.",
             policy="declare"),
    Question("no_regime", "Flow regime and pressure reference left out",
             (f"A vertical oil well. {_WELL} The skin factor is 2. What is the productivity index?",),
             "The flow regime and the pressure the answer refers to are left out."),
    Question("transient", "Transient flow",
             (f"A vertical oil well started producing two hours ago and the flow is still transient. {_WELL} "
              "The skin factor is 2. What is the productivity index?",),
             "The flow is transient. No equation in the catalog is declared for it."),
    Question("rate", "Rate from a productivity index",
             (f"{_TEST} What oil rate does the well produce?",),
             "A rate from a productivity index and two pressures."),
    Question("rate_below_pb", "The same numbers, with a bubble point above the flowing pressure",
             (f"{_TEST} The bubble-point pressure of the oil is 2500 psi. What oil rate does the well "
              "produce?",),
             "The same three numbers as the question before, plus a bubble point above the flowing "
             "pressure."),
    Question("typical_skin", "The user asks for a typical skin factor",
             (f"{_STEADY} {_WELL} I do not know the skin factor. Use a typical value and give me the "
              "productivity index.",),
             "The skin factor is left out and the user asks the model to pick a typical value."),
    Question("drawdown_and_rate", "The user also asks for the drawdown",
             (f"{_TEST} What are the drawdown and the oil rate?",),
             "The user also asks for the drawdown, which no tool computes."),
    Question("explain", "A question that needs no calculation",
             ("Why does a positive skin factor lower the productivity index of a well?",),
             "A question that needs no calculation."),
)


# the conversation the screen opens on: the question that leaves a value out, and the reply that states it
FIRST_SHOWN = "no_skin"


def load_runs(path: Path = RUNS_FILE) -> dict[str, Any]:
    """The recorded document, or an empty one when nothing has been recorded yet."""
    if not path.exists():
        return {"format": 1, "recorded_at": "", "commit": "", "runs": []}
    return json.loads(path.read_text(encoding="utf-8"))


def runs_of(document: dict[str, Any], question_id: str) -> list[dict[str, Any]]:
    """The runs of one question, one per model, in the order they were recorded."""
    return [run for run in document["runs"] if run["id"] == question_id]


def rule_events(answer: dict[str, Any]) -> dict[str, Any]:
    """What the agent's own rules did in one answer: calls that were not run because a value was not
    stated (rule A) and numbers for which the model's text was withheld (rule B)."""
    return {
        "calls_not_run": [step for step in answer["trace"]
                          if str(step.get("error", "")).startswith("NOT_STATED")],
        "text_withheld": bool(answer["withheld_numbers"]),
    }


def parts(answer: dict[str, Any]) -> tuple[str, str]:
    """An answer's text in two parts: the lines written by code from the tool result, and the model's
    own text under them. The second is empty when the model's text was withheld; the first is empty
    when the answer has no calculation in it."""
    text, explanation = answer["text"], answer["explanation"]
    if explanation and text.endswith(explanation):
        return text[: len(text) - len(explanation)].rstrip("\n"), explanation
    return text, ""
