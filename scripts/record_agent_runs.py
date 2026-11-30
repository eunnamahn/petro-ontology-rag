"""Record the agent on the demo's own questions, for the demo screen to replay.

  python scripts/record_agent_runs.py --models claude-haiku-5-5 claude-sonnet-5-5
  python scripts/record_agent_runs.py --from-log job.log --out src/petropi/demo/recorded_runs.json

The questions are the ones in src/petropi/demo/recorded.py. One conversation and one run per question
and model; nothing is retried or selected. Every run calls a paid API (key from ANTHROPIC_API_KEY or
.env). The records are printed between two marker lines, base64-encoded, with a SHA-256 of the
document on the last line, so that they can be taken out of a job log unchanged. The second form reads
such a log, checks the SHA-256 and writes the file the screen replays. A person commits that file;
this script commits nothing.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import textwrap
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from petropi.demo.recorded import QUESTIONS, RUNS_FILE, Question  # noqa: E402

BEGIN, END = "RECORDED-RUNS-BEGIN", "RECORDED-RUNS-END"
MODELS = ("claude-haiku-5-5", "claude-sonnet-5-5")


def record(questions: tuple[Question, ...], models: dict[str, Any], max_steps: int = 8) -> list[dict]:
    """One fresh conversation per question and model. A failed call is recorded, not raised."""
    from langgraph.checkpoint.memory import InMemorySaver

    from petropi.agent.graph import ask, build_agent

    runs = []
    for name, model in models.items():
        for q in questions:
            run: dict[str, Any] = {"id": q.id, "model": name, "policy": q.policy, "turns": [], "error": None}
            try:
                agent = build_agent(model, policy=q.policy, max_steps=max_steps, checkpointer=InMemorySaver())
                for said in q.turns:
                    run["turns"].append({"said": said, "answer": ask(agent, said, thread_id=q.id)})
            except Exception as e:  # network, quota, a model that cannot call tools
                run["error"] = f"{type(e).__name__}: {e}"
            runs.append(run)
    return runs


def commit_id() -> str:
    if os.environ.get("GITHUB_SHA"):
        return os.environ["GITHUB_SHA"]
    done = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True)
    return done.stdout.strip() if done.returncode == 0 else ""


def tokens(runs: list[dict]) -> dict[str, dict[str, int]]:
    """Input and output tokens per model, summed over every turn that was answered."""
    total: dict[str, dict[str, int]] = {}
    for run in runs:
        counts = total.setdefault(run["model"], {"input_tokens": 0, "output_tokens": 0})
        for turn in run["turns"]:
            for key in counts:
                counts[key] += int(turn["answer"]["usage"].get(key, 0))
    return total


def encode(document: dict[str, Any]) -> list[str]:
    """The document as lines that survive a job log: markers, base64 text, and its SHA-256."""
    raw = json.dumps(document, ensure_ascii=False, sort_keys=True).encode("utf-8")
    body = textwrap.wrap(base64.b64encode(raw).decode("ascii"), 120)
    return [BEGIN, *body, f"{END} sha256={hashlib.sha256(raw).hexdigest()}"]


def decode(log: str) -> dict[str, Any]:
    """The document back out of a log. Whatever stands before the content of a line (a timestamp) is
    dropped. Raises ValueError when the markers are missing or the SHA-256 does not match."""
    body, inside, digest = [], False, None
    for line in log.splitlines():
        if not inside:
            inside = line.rstrip().endswith(BEGIN)
            continue
        end = re.search(rf"{END} sha256=([0-9a-f]{{64}})\s*$", line)
        if end:
            digest = end.group(1)
            break
        body.append(line.split()[-1] if line.split() else "")
    if digest is None:
        raise ValueError("the log has no complete block of recorded runs")
    raw = base64.b64decode("".join(body), validate=True)
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("the recorded runs in the log do not match their SHA-256")
    return json.loads(raw)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--models", nargs="+", default=list(MODELS))
    ap.add_argument("--only", nargs="+", default=[], help="question ids; default: all")
    ap.add_argument("--max-steps", type=int, default=8)
    ap.add_argument("--from-log", type=Path, help="read recorded runs out of a saved job log instead")
    ap.add_argument("--out", type=Path,
                    help="write the document here (default with --from-log: the demo's file)")
    a = ap.parse_args(argv)

    if a.from_log:
        document = decode(a.from_log.read_text(encoding="utf-8", errors="replace"))
    else:
        from petropi.agent.ask import load_env, make_model

        load_env(ROOT / ".env")
        wanted = [q for q in QUESTIONS if not a.only or q.id in a.only]
        runs = record(tuple(wanted), {name: make_model(name) for name in a.models}, a.max_steps)
        document = {"format": 1, "recorded_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "commit": commit_id(), "runs": runs}
        print("\n".join(encode(document)))

    runs = document["runs"]
    summary = {"runs": len(runs), "errors": sum(bool(r["error"]) for r in runs), "tokens": tokens(runs)}
    print(json.dumps(summary, indent=2))
    out = a.out or (RUNS_FILE if a.from_log else None)
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(document, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"written: {out}")
    return 1 if runs and summary["errors"] == len(runs) else 0


if __name__ == "__main__":
    sys.exit(main())
