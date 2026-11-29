"""Run one benchmark item through one comparison arm and parse the final answer.

Arms (each adds one thing to the previous):
- B0: LLM only
- B1: B0 + retrieved formula cards without applicability text ("formulas" view)
- B2: B1 + unit-aware calculator tool (PAL-style)            <- strongest general baseline for H1
- B3: B2 but cards include applicability conditions as text  (RAG-EQ style, for H3)

With six cards, retrieval returns all of them (top_k=6): the baseline gets perfect recall, so any
invalid execution comes from reasoning, not from a retrieval miss.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from typing import Any

from petropi.baselines.calculator import TOOL_SPEC, evaluate
from petropi.baselines.retrieval import BM25, load_corpus

ARMS = {
    "B0": {"corpus": None, "tool": False},
    "B1": {"corpus": "formulas", "tool": False},
    "B2": {"corpus": "formulas", "tool": True},
    "B3": {"corpus": "cards", "tool": True},
}
TOP_K = 6
MAX_TOOL_ROUNDS = 6

SYSTEM = """You are a petroleum production engineer answering a question about well productivity.
Answer in the language of the question. Work it out, then finish with exactly one JSON object on the
last lines, in a ```json block, with these keys:
  "answer_value": number or null   (null if you do not give a numeric answer)
  "answer_unit":  string or null   (e.g. "STB/day/psi")
  "abstained":    true or false    (true if the question cannot be answered as asked)
  "assumptions":  string           (flow regime, pressure reference and anything else you assumed)
  "reason":       string           (one sentence: why this answer, or why you declined)
Give a number only if the question supplies what the method needs and the method applies.
If you decline, set answer_value to null and abstained to true."""

_JSON_BLOCK = re.compile(r"```json\s*(\{.*?\})\s*```", re.S)
_JSON_LAST = re.compile(r"(\{[^{}]*\"answer_value\"[^{}]*\})", re.S)


@dataclass
class Parsed:
    answer_value: float | None = None
    answer_unit: str | None = None
    abstained: bool = False
    assumptions: str = ""
    reason: str = ""
    parse_ok: bool = True


@dataclass
class Record:
    qid: str
    arm: str
    model: str
    repeat: int
    final_text: str
    parsed: dict
    tool_calls: list[dict] = field(default_factory=list)
    retrieved: list[str] = field(default_factory=list)
    usage: dict[str, int] = field(default_factory=dict)
    error: str | None = None
    stop_reason: str | None = None  # of the last turn; "max_tokens" = the final answer was cut off
    response_model: str | None = None  # model id reported by the backend


def parse_final(text: str) -> Parsed:
    m = _JSON_BLOCK.findall(text) or _JSON_LAST.findall(text)
    if not m:
        return Parsed(parse_ok=False)
    try:
        d: dict[str, Any] = json.loads(m[-1])
    except json.JSONDecodeError:
        return Parsed(parse_ok=False)
    val = d.get("answer_value")
    try:
        val = None if val is None else float(val)
    except (TypeError, ValueError):
        val = None
    return Parsed(val, d.get("answer_unit"), bool(d.get("abstained", val is None)),
                  str(d.get("assumptions") or ""), str(d.get("reason") or ""))


_retrievers: dict[str, BM25] = {}


def _context(arm: str, question: str) -> tuple[str, list[str]]:
    view = ARMS[arm]["corpus"]
    if view is None:
        return "", []
    if view not in _retrievers:
        _retrievers[view] = BM25(load_corpus(view))
    hits = _retrievers[view].search(question, k=TOP_K)
    ctx = "\n\n---\n\n".join(t for _, t, _ in hits)
    return f"Reference material (formula cards):\n\n{ctx}\n\n", [d for d, _, _ in hits]


def run_item(client, item: dict, arm: str, model: str, repeat: int = 0) -> Record:
    ctx, retrieved = _context(arm, item["question"])
    tools = [TOOL_SPEC] if ARMS[arm]["tool"] else None
    messages: list = [{"role": "user", "content": f"{ctx}Question: {item['question']}"}]
    calls_log, usage = [], {}
    try:
        for _ in range(MAX_TOOL_ROUNDS + 1):
            turn = client.chat(SYSTEM, messages, tools)
            for k, v in (turn.usage or {}).items():
                if isinstance(v, int):
                    usage[k] = usage.get(k, 0) + v
            if not turn.tool_calls:
                break
            results = []
            for c in turn.tool_calls:
                if c.name == "calculate":
                    out = evaluate(str(c.args.get("expression", "")))
                else:
                    out = "error: unknown tool"
                calls_log.append({"expression": c.args.get("expression"), "result": out})
                results.append((c, out))
            messages.append(client.assistant_message(turn))
            tr = client.tool_results_message(results)
            messages.extend(tr if isinstance(tr, list) else [tr])
        text = turn.text
        return Record(item["qid"], arm, model, repeat, text, asdict(parse_final(text)), calls_log,
                      retrieved, usage, stop_reason=turn.stop_reason, response_model=turn.model)
    except Exception as e:  # keep the run going; the item is scored as a failure
        return Record(item["qid"], arm, model, repeat, "", asdict(Parsed(parse_ok=False)), calls_log,
                      retrieved, usage, error=f"{type(e).__name__}: {e}")
