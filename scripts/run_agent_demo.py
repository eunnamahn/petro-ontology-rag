"""Exploratory run of the LangGraph agent on a development set. The agent is not an evaluation arm.

  python scripts/run_agent_demo.py --model claude-haiku-5-5 --per-category 1 --lang en

One conversation and one run per item. Each checked answer is scored with the benchmark scorer, and
the events of the agent's own rules are counted: calls that were not run because a value was not
stated (rule A) and answers whose prose was withheld (rule B).
Output: results/agent/<set>/v<version>/<lang>/<model>/<policy>.jsonl and summary_<policy>.json,
and on standard output one line per item followed by the summary.
Development sets only. Every item calls a paid API (key from ANTHROPIC_API_KEY or .env).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from petropi.agent.ask import DEFAULT_MODEL, load_env, make_model  # noqa: E402
from petropi.agent.graph import ask, build_agent, to_reply  # noqa: E402
from petropi.baselines.proposed import POLICIES  # noqa: E402
from petropi.baselines.runner import LANGUAGES, question_of, select_items  # noqa: E402
from petropi.baselines.scoring import score  # noqa: E402

DEVELOPMENT_SETS = {"pilot_v0", "pvt_dev"}


def run_items(items: list[dict], model: Any, policy: str, lang: str, max_steps: int = 8) -> list[dict]:
    """One fresh conversation per item. A failed call is recorded, not raised."""
    agent = build_agent(model, policy=policy, max_steps=max_steps)
    records = []
    for it in items:
        record: dict[str, Any] = {"qid": it["qid"], "lang": lang, "policy": policy,
                                  "question": question_of(it, lang), "answer": None, "error": None,
                                  "score": None}
        try:
            record["answer"] = ask(agent, record["question"])
            record["score"] = score(it, to_reply(record["answer"]), lang)
        except Exception as e:  # network, quota, a model that cannot call tools
            record["error"] = f"{type(e).__name__}: {e}"
        records.append(record)
    return records


def report_lines(items: list[dict], records: list[dict]) -> list[str]:
    """One line per item for the job log: label, status, verdict, tools called and how the answer starts.

    For a computed value, a question back and a refusal, the first line of the answer is written by
    code from the tool result. For an answer without a calculation it is the start of the model's
    explanation (150 characters at most), or the note that the explanation was withheld.
    The artifact with the full records cannot be fetched from every environment; the log can."""
    labels = {it["qid"]: str(it.get("label", "")) for it in items}
    lines = []
    for r in records:
        if not r["answer"]:
            lines.append(f"{r['qid']:14s} ERROR {r['error']}")
            continue
        answer = r["answer"]
        tools = ",".join(step["tool"] for step in answer["trace"]) or "-"
        first = (answer["text"].splitlines() or [""])[0]
        lines.append(f"{r['qid']:14s} label={labels.get(r['qid'], ''):24s} status={answer['status']:14s} "
                     f"verdict={r['score']['verdict']:13s} steps={answer['steps']} tools={tools} "
                     f"| {first[:150]}")
    return lines


def summarize(records: list[dict]) -> dict[str, Any]:
    done = [r for r in records if r["answer"]]
    rejected = {r["qid"]: sum(str(t.get("error", "")).startswith("NOT_STATED") for t in r["answer"]["trace"])
                for r in done}
    return {
        "items": len(records), "errors": len(records) - len(done),
        "status": dict(Counter(r["answer"]["status"] for r in done)),
        "verdict": dict(Counter(r["score"]["verdict"] for r in done)),
        "invalid_execution_primary": sorted(r["qid"] for r in done if r["score"]["invalid"]["primary"]),
        "rule_a_calls_not_run": sum(rejected.values()),
        "rule_a_items": sorted(q for q, n in rejected.items() if n),
        "rule_b_text_withheld": sorted(r["qid"] for r in done if r["answer"]["withheld_numbers"]),
        "incomplete": sorted(r["qid"] for r in done if r["answer"]["status"] == "incomplete"),
        "model_steps": sum(r["answer"]["steps"] for r in done),
        "tokens": {k: sum(r["answer"]["usage"].get(k, 0) for r in done)
                   for k in ("input_tokens", "output_tokens")},
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--set", default="pilot_v0", choices=sorted(DEVELOPMENT_SETS))
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--policy", default="ask", choices=POLICIES)
    ap.add_argument("--lang", default="en", choices=LANGUAGES)
    ap.add_argument("--limit", type=int, default=0, help="first N items only")
    ap.add_argument("--per-category", type=int, default=0, help="first N items of each category only")
    ap.add_argument("--max-steps", type=int, default=8)
    a = ap.parse_args()
    load_env(ROOT / ".env")
    items = [json.loads(x) for x in (ROOT / "benchmark" / f"{a.set}.jsonl").read_text(encoding="utf-8")
             .splitlines() if x.strip()]
    items = select_items(items, a.limit, a.per_category)
    version = str(items[0].get("version", "unversioned"))
    records = run_items(items, make_model(a.model), a.policy, a.lang, a.max_steps)
    out = ROOT / "results" / "agent" / a.set / f"v{version}" / a.lang / a.model.replace("/", "_")
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{a.policy}.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")
    summary = {"set": a.set, "set_version": version, "lang": a.lang, "model": a.model, "policy": a.policy,
               "exploratory": True, **summarize(records)}
    (out / f"summary_{a.policy}.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                                                  encoding="utf-8")
    print("\n".join(report_lines(items, records)))
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if summary["errors"] == summary["items"]:
        sys.exit("no item could be run")


if __name__ == "__main__":
    main()
