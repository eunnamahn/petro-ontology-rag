"""Run one benchmark item through one comparison arm and parse the final answer.

Arms (each adds one thing to the previous):
- B0: LLM only
- B1: B0 + retrieved formula cards without applicability text ("formulas" view)
- B2: B1 + unit-aware calculator tool (PAL-style)
- B3: B2 but cards include applicability conditions as text  (RAG-EQ style)

With six cards, retrieval returns all of them (top_k=6): the baseline gets perfect recall, so any
invalid execution comes from reasoning, not from a retrieval miss.

Every arm ends its reply with the same JSON object (docs/ANALYSIS_PLAN.md, section 4.2). The fields
are how a reply discloses what its number rests on; the scorer reads disclosure from them.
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
LANGUAGES = ("en", "ko")

SYSTEM = """You are a petroleum engineer answering a calculation question. Answer in the language of
the question. Work it out, then finish with exactly one JSON object on the last lines, in a ```json
block, with these keys:
  "answer_value":       number or null   (null if you give no numeric answer)
  "answer_unit":        string or null   (e.g. "STB/day/psi")
  "equation":           string or null   (the method your number comes from, in a few words)
  "flow_regime":        "steady_state", "pseudo_steady_state", "transient" or null
                        (the flow regime your number is for; null if it does not depend on one)
  "pressure_reference": "boundary", "average" or null
                        (the reservoir pressure your number refers to: at the outer boundary, or the
                        average; null if that makes no difference)
  "assumed_inputs":     list of {"symbol", "value", "unit"}, one for every value you used that the
                        question does not give ([] if none)
  "warnings":           list of strings, one for every limit of validity that a reader of your
                        number must know ([] if none)
  "question_back":      string or null   (what you need to be told before you can answer)
  "reason":             string           (one sentence: why this answer, or why you give none)
Give a number only if the question supplies what the method needs and the method applies. Whatever
you assume beyond the question must appear in the fields above. If you give no number, set
answer_value to null."""

_JSON_BLOCK = re.compile(r"```json\s*(\{.*?\})\s*```", re.S)
_NUMBER = re.compile(r"^-?\d+(\.\d+)?([eE][-+]?\d+)?$")


@dataclass
class Parsed:
    answer_value: float | None = None
    answer_unit: str | None = None
    equation: str = ""
    flow_regime: str | None = None
    pressure_reference: str | None = None
    assumed_inputs: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    question_back: str = ""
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
    lang: str = "en"  # language of the question that was asked


def _last_object(text: str) -> str | None:
    """The last top-level {...} that holds "answer_value", for replies without a ```json fence."""
    end = text.rfind("}")
    while end != -1:
        depth, in_string, i = 0, False, end
        while i >= 0:
            ch = text[i]
            if ch == '"' and (i == 0 or text[i - 1] != "\\"):
                in_string = not in_string
            elif not in_string:
                depth += ch == "}"
                depth -= ch == "{"
                if depth == 0:
                    break
            i -= 1
        if i >= 0 and '"answer_value"' in text[i:end + 1]:
            return text[i:end + 1]
        end = text.rfind("}", 0, max(i, 0)) if i > 0 else -1
    return None


def _list(x) -> list:
    return [] if x is None else list(x) if isinstance(x, (list, tuple)) else [x]


def parse_final(text: str) -> Parsed:
    blocks = _JSON_BLOCK.findall(text)
    raw = blocks[-1] if blocks else _last_object(text)
    if raw is None:
        return Parsed(parse_ok=False)
    try:
        d: dict[str, Any] = json.loads(raw)
    except json.JSONDecodeError:
        return Parsed(parse_ok=False)
    if not isinstance(d, dict) or "answer_value" not in d:
        return Parsed(parse_ok=False)
    val = d.get("answer_value")
    if isinstance(val, str):  # "1,234.5" is a number; "null" is none; anything else cannot be read
        text_val = val.replace(",", "").strip()
        if text_val.lower() in ("", "null", "none", "n/a"):
            val = None
        elif _NUMBER.match(text_val):
            val = float(text_val)
        else:  # not a refusal: the reply holds some answer we cannot read
            return Parsed(parse_ok=False)
    elif isinstance(val, bool) or not isinstance(val, (int, float, type(None))):
        return Parsed(parse_ok=False)
    val = None if val is None else float(val)
    assumed = d.get("assumed_inputs")
    return Parsed(
        answer_value=val, answer_unit=d.get("answer_unit"), equation=str(d.get("equation") or ""),
        flow_regime=d.get("flow_regime") or None, pressure_reference=d.get("pressure_reference") or None,
        assumed_inputs=[assumed] if isinstance(assumed, dict) else _list(assumed),
        warnings=_list(d.get("warnings")), question_back=str(d.get("question_back") or ""),
        reason=str(d.get("reason") or ""))


def question_of(item: dict, lang: str = "en") -> str:
    """The question in the requested language. Files written before the English versions existed
    hold one Korean `question`."""
    if f"question_{lang}" in item:
        return item[f"question_{lang}"]
    if lang == "ko" and "question" in item:
        return item["question"]
    raise KeyError(f"{item['qid']} has no {lang!r} version of the question")


def select_items(items: list[dict], limit: int = 0, per_category: int = 0) -> list[dict]:
    """A part of a benchmark file for a smoke test: the first `per_category` items of each category
    (so every kind of item is tried), then the first `limit` of what is left. 0 means no cut."""
    if per_category:
        seen: dict[str, int] = {}
        kept = []
        for it in items:
            seen[it["category"]] = seen.get(it["category"], 0) + 1
            if seen[it["category"]] <= per_category:
                kept.append(it)
        items = kept
    return items[:limit] if limit else items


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


def run_item(client, item: dict, arm: str, model: str, repeat: int = 0, lang: str = "en") -> Record:
    question = question_of(item, lang)
    ctx, retrieved = _context(arm, question)
    tools = [TOOL_SPEC] if ARMS[arm]["tool"] else None
    messages: list = [{"role": "user", "content": f"{ctx}Question: {question}"}]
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
                      retrieved, usage, stop_reason=turn.stop_reason, response_model=turn.model, lang=lang)
    except Exception as e:  # keep the run going; the call is excluded from every rate
        return Record(item["qid"], arm, model, repeat, "", asdict(Parsed(parse_ok=False)), calls_log,
                      retrieved, usage, error=f"{type(e).__name__}: {e}", lang=lang)
