"""Run comparison arms (B0-B3) and the proposed system (P) on a benchmark file and write records + summary.

  python scripts/run_baselines.py --set pilot_v0 --arms B0 B1 B2 B3 \
      --backend anthropic --model claude-sonnet-5-5 --repeats 3

Gate policy (benchmark/README.md): run on the development set (pilot_v0) for the H1 gate.
The test sets (textbook_v1 and later ones) are run once, after prompts and code are frozen.
Output: results/<set>/v<version>/<model>/<arm>.jsonl and summary_<arms>.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from petropi.baselines.llm import make_client  # noqa: E402
from petropi.baselines.proposed import run_item_p  # noqa: E402
from petropi.baselines.runner import ARMS, run_item  # noqa: E402
from petropi.baselines.scoring import h1_verdict, score, summarize, usable  # noqa: E402


def load_env():
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"'))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default="pilot_v0")
    ap.add_argument("--arms", nargs="+", default=[*ARMS, "P"], choices=[*ARMS, "P"])
    ap.add_argument("--backend", default="anthropic", choices=["anthropic", "ollama"])
    ap.add_argument("--model", default="claude-sonnet-5-5")
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--limit", type=int, default=0, help="first N items only (smoke test)")
    ap.add_argument("--max-tokens", type=int, default=8192,
                    help="output limit per call; hidden reasoning counts against it")
    a = ap.parse_args()
    if a.set != "pilot_v0" and os.environ.get("ALLOW_TEST_SET") != "1":
        sys.exit("test sets run once, after freezing: set ALLOW_TEST_SET=1 to confirm")
    load_env()
    items = [json.loads(x) for x in (ROOT / "benchmark" / f"{a.set}.jsonl").read_text(encoding="utf-8")
             .splitlines() if x.strip()]
    if a.limit:
        items = items[: a.limit]
    client = make_client(a.backend, a.model, max_tokens=a.max_tokens)
    # One directory per benchmark version: runs on different versions must never be compared or
    # overwrite each other.
    version = str(items[0].get("version", "unversioned"))
    out = ROOT / "results" / a.set / f"v{version}" / a.model.replace("/", "_")
    out.mkdir(parents=True, exist_ok=True)
    summary = {"set": a.set, "set_version": version, "model": a.model, "repeats": a.repeats,
               "max_tokens": a.max_tokens, "arms": {}}
    for arm in a.arms:
        jobs = [(it, r) for it in items for r in range(a.repeats)]
        with ThreadPoolExecutor(a.workers) as ex:
            if arm == "P":
                recs = list(ex.map(lambda j: run_item_p(client, j[0], a.model, j[1]), jobs))
            else:
                recs = list(ex.map(lambda j, arm=arm: run_item(client, j[0], arm, a.model, j[1]), jobs))
        by_id = {it["qid"]: it for it in items}
        scored = [score(by_id[r.qid], r.parsed | {"error": r.error, "stop_reason": r.stop_reason})
                  | {"repeat": r.repeat} for r in recs]
        with open(out / f"{arm}.jsonl", "w", encoding="utf-8") as f:
            for r, s in zip(recs, scored, strict=True):
                f.write(json.dumps({"record": asdict(r), "score": s}, ensure_ascii=False) + "\n")
        summary["arms"][arm] = summarize(scored) | {
            "errors": sum(r.error is not None for r in recs),
            "response_models": sorted({r.response_model for r in recs if r.response_model})}
        print(arm, json.dumps(summary["arms"][arm]["invalid_execution"]),
              json.dumps(summary["arms"][arm]["compute_accuracy"]),
              json.dumps(summary["arms"][arm]["unparsed"]), flush=True)
        failed = [r for r in recs if r.error]
        if failed:
            print(f"::warning::{arm}: {len(failed)}/{len(recs)} calls failed, e.g. {failed[0].error[:200]}")
    if "B2" in summary["arms"]:
        summary["h1"] = h1_verdict(summary["arms"]["B2"])
        print(summary["h1"])
    # A run is unusable when more than 10% of an arm's calls failed or gave an unreadable answer.
    # The records are still written (they show what went wrong); the exit code marks the run.
    problems = {arm: why for arm, sm in summary["arms"].items() for ok, why in [usable(sm)] if not ok}
    summary["usable"], summary["problems"] = not problems, problems
    name = f"summary_{'-'.join(a.arms)}.json"  # one file per arm set, so runs add up
    (out / name).write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    if problems:
        sys.exit("results are not usable: " + "; ".join(f"{k}: {v}" for k, v in problems.items()))


if __name__ == "__main__":
    main()
