"""Replay the stored replies of arm P through the current code, and score them again.

In arm P the model's only part is the extraction reply; selection, validation and execution are
code. The results branch keeps every reply, so a change to that code can be checked on every stored
run without a model call:

  git worktree add /tmp/results origin/baseline-results
  python scripts/replay_extractions.py /tmp/results/results/pilot_v0/v0.7

Each stored run of P and P-declare goes through `run_item_p` again with its stored reply in place of
the model. The new outcome (a value, a question back, a refusal) and the new verdict are compared
with the stored ones, and the exit status is 1 if any run changed. Runs whose answer rests on a
scope premise are counted too: their value is the same, but the answer now states the premise.
"""

from __future__ import annotations

import json
import math
import sys
from collections import Counter
from pathlib import Path

from petropi.baselines.llm import ScriptedClient, Turn
from petropi.baselines.proposed import run_item_p
from petropi.baselines.scoring import score

ROOT = Path(__file__).resolve().parents[1]
POLICY = {"P": "ask", "P-declare": "declare"}
PREMISE_AXES = ("phase", "geometry")


def outcome(parsed: dict) -> tuple[str, float | None]:
    """What a run returned: a value, a question back, a refusal, or a reply that could not be read."""
    if not parsed.get("parse_ok", True):
        return "unparsed", None
    if parsed.get("answer_value") is not None:
        return "value", float(parsed["answer_value"])
    return ("question back" if str(parsed.get("question_back") or "").strip() else "refusal"), None


def same_outcome(a: tuple[str, float | None], b: tuple[str, float | None]) -> bool:
    return a[0] == b[0] and (a[1] is None or math.isclose(a[1], b[1], rel_tol=1e-9, abs_tol=0.0))


def replay(path: Path, items: dict[str, dict]) -> tuple[list[dict], int]:
    """One row per stored run of the file that can be replayed, and the number that cannot (the item
    is no longer in the set, or the call had failed and left no reply)."""
    rows, skipped = [], 0
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        stored = json.loads(line)
        rec, old = stored["record"], stored.get("score") or {}
        if rec["qid"] not in items or rec.get("error") or rec.get("arm") not in POLICY:
            skipped += 1
            continue
        item, lang = items[rec["qid"]], rec.get("lang", "en")
        client = ScriptedClient([Turn(rec["final_text"], stop_reason=rec.get("stop_reason"))])
        new = run_item_p(client, item, rec["model"], rec["repeat"], lang, POLICY[rec["arm"]])
        again = score(item, new.parsed | {"error": new.error, "stop_reason": new.stop_reason}, lang)
        reason = str(new.parsed.get("reason") or "")
        rows.append({
            "run": f"{lang} {rec['model']} {rec['arm']} {rec['qid']} #{rec['repeat']}",
            "old": outcome(rec["parsed"]), "new": outcome(new.parsed),
            "old_verdict": (old.get("verdict"), old.get("invalid")),
            "new_verdict": (again["verdict"], again["invalid"]),
            "premises": [a for a in PREMISE_AXES if f"{a} not stated: read as" in reason],
        })
    return rows, skipped


def report(rows: list[dict], skipped: int = 0) -> tuple[list[str], int]:
    """Lines to print, and the number of runs whose outcome or verdict changed."""
    moved = [r for r in rows if not same_outcome(r["old"], r["new"])]
    judged = [r for r in rows if r["old_verdict"] != r["new_verdict"]]
    values = [r for r in rows if r["new"][0] == "value"]
    kinds = Counter(r["new"][0] for r in rows)
    lines = [f"{len(rows)} stored runs replayed" + (f", {skipped} skipped" if skipped else ""),
             "outcomes now: " + ", ".join(f"{k} {n}" for k, n in sorted(kinds.items())),
             f"outcome changed: {len(moved)}", f"verdict changed: {len(judged)}"]
    lines += [f"  {r['run']}: {r['old']} -> {r['new']}" for r in moved]
    lines += [f"  {r['run']}: {r['old_verdict']} -> {r['new_verdict']}" for r in judged]
    for axis in PREMISE_AXES:
        n = sum(axis in r["premises"] for r in values)
        lines.append(f"values that rest on the scope premise for the {axis}: {n} of {len(values)}")
    return lines, len({r["run"] for r in moved + judged})


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    items = {json.loads(x)["qid"]: json.loads(x) for x in
             (ROOT / "benchmark" / "pilot_v0.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()}
    files = sorted(p for p in Path(argv[0]).rglob("*.jsonl") if p.stem in POLICY)
    if not files:
        print(f"no P.jsonl or P-declare.jsonl under {argv[0]}")
        return 2
    rows, skipped = [], 0
    for path in files:
        got, missed = replay(path, items)
        rows += got
        skipped += missed
    lines, changed = report(rows, skipped)
    print(f"{len(files)} files under {argv[0]}")
    print("\n".join(lines))
    return 1 if changed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
