"""Run comparison arms (B0-B3) and the proposed system (P) on a benchmark file and write records + summary.

  python scripts/run_baselines.py --set pilot_v0 --arms B0 B1 B2 B3 \
      --backend anthropic --model claude-sonnet-5-5 --repeats 3

Gate policy (benchmark/README.md): run on the development set (pilot_v0) for the H1 gate.
The test sets (textbook_v1, heldout_v1) are run once, after prompts and code are frozen.
Output: results/<set>/<model>/<arm>.jsonl and summary.json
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
from petropi.baselines.scoring import h1_verdict, score, summarize  # noqa: E402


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
    a = ap.parse_args()
    if a.set != "pilot_v0" and os.environ.get("ALLOW_TEST_SET") != "1":
        sys.exit("test sets run once, after freezing: set ALLOW_TEST_SET=1 to confirm")
    load_env()
    items = [json.loads(x) for x in (ROOT / "benchmark" / f"{a.set}.jsonl").read_text(encoding="utf-8")
             .splitlines() if x.strip()]
    if a.limit:
        items = items[: a.limit]
    client = make_client(a.backend, a.model)
    out = ROOT / "results" / a.set / a.model.replace("/", "_")
    out.mkdir(parents=True, exist_ok=True)
    summary = {"set": a.set, "model": a.model, "repeats": a.repeats, "arms": {}}
    for arm in a.arms:
        jobs = [(it, r) for it in items for r in range(a.repeats)]
        with ThreadPoolExecutor(a.workers) as ex:
            if arm == "P":
                recs = list(ex.map(lambda j: run_item_p(client, j[0], a.model, j[1]), jobs))
            else:
                recs = list(ex.map(lambda j, arm=arm: run_item(client, j[0], arm, a.model, j[1]), jobs))
        by_id = {it["qid"]: it for it in items}
        scored = [score(by_id[r.qid], r.parsed | {"error": r.error}) | {"repeat": r.repeat} for r in recs]
        with open(out / f"{arm}.jsonl", "w", encoding="utf-8") as f:
            for r, s in zip(recs, scored, strict=True):
                f.write(json.dumps({"record": asdict(r), "score": s}, ensure_ascii=False) + "\n")
        summary["arms"][arm] = summarize(scored) | {"errors": sum(r.error is not None for r in recs)}
        print(arm, json.dumps(summary["arms"][arm]["invalid_execution"]),
              json.dumps(summary["arms"][arm]["compute_accuracy"]), flush=True)
        failed = [r for r in recs if r.error]
        if failed:
            print(f"::warning::{arm}: {len(failed)}/{len(recs)} calls failed, e.g. {failed[0].error[:200]}")
    if "B2" in summary["arms"]:
        summary["h1"] = h1_verdict(summary["arms"]["B2"])
        print(summary["h1"])
    name = f"summary_{'-'.join(a.arms)}.json"  # one file per arm set, so runs add up
    (out / name).write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    n_fail = sum(a["n_failed_excluded"] for a in summary["arms"].values())
    n_all = n_fail + sum(a["n_records"] for a in summary["arms"].values())
    if n_all and n_fail / n_all > 0.1:
        sys.exit(f"{n_fail}/{n_all} calls failed: results are not usable")


if __name__ == "__main__":
    main()
