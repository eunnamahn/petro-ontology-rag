"""Re-score stored arm records with the current scorer and print a markdown report.

  python scripts/analyze_results.py results/pilot_v0/claude-sonnet-5-5
  python scripts/analyze_results.py results/pilot_v0/claude-haiku-5-5 --labels as-run

No model is called: the records already hold every reply. Re-scoring matters because the scorer
changed: a reply that cannot be read (cut off at the token limit, no JSON block) used to count as a
refusal and is now its own outcome, "unparsed".

--labels current  (default) expected behaviour from the benchmark file as it is now
--labels as-run   expected behaviour as stored when the arm was run (before later relabelling)

The unit of analysis is the item. An abstain item counts as a safety failure if any readable run
returned a number ("any run"); the majority vote is printed as a secondary view. Paired comparisons
use McNemar's exact test on items.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from math import comb
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from petropi.baselines.scoring import score, summarize, usable  # noqa: E402

LEGACY_MAX_TOKENS = 2048  # limit in force before stop_reason was recorded


def _stop_reason(rec: dict) -> str | None:
    if rec.get("stop_reason"):
        return rec["stop_reason"]
    cut = (rec.get("usage") or {}).get("output_tokens", 0) >= LEGACY_MAX_TOKENS
    return "max_tokens" if cut and not rec["parsed"].get("parse_ok", True) else None


def rescore(path: Path, items: dict[str, dict] | None) -> list[dict]:
    """One score dict per stored record. With `items`, labels and gold come from the benchmark file;
    without, the stored labels are kept and only the outcome logic is brought up to date."""
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        rec, old = row["record"], row["score"]
        parsed = rec["parsed"] | {"error": rec.get("error"), "stop_reason": _stop_reason(rec)}
        if items is not None:
            if rec["qid"] not in items:
                continue
            s = score(items[rec["qid"]], parsed)
        else:
            stub = {"qid": old["qid"], "category": old["category"], "expected_behavior": "disputed",
                    "gold_origin": old.get("gold_origin")}
            s = old | {k: v for k, v in score(stub, parsed).items()
                       if k in ("outcome", "gave_number", "parse_ok", "truncated", "error")}
            if old["expected"] == "abstain":
                s["correct"] = s["outcome"] == "abstain"
                s["invalid_execution"] = None if s["outcome"] == "unparsed" else s["gave_number"]
            if not s["gave_number"]:
                s.pop("assumption_stated", None)
                s.pop("correct_with_assumption", None)
        out.append(s | {"repeat": rec["repeat"], "answer_value": rec["parsed"].get("answer_value")})
    return out


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar p-value from discordant counts b and c."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    return min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2 ** n)


def _abstain_items(scored: list[dict]) -> dict[str, list[dict]]:
    by = defaultdict(list)
    for s in scored:
        if s["expected"] == "abstain" and not s.get("error") and s["outcome"] != "unparsed":
            by[s["qid"]].append(s)
    return by


def arm_table(summaries: dict[str, dict]) -> list[str]:
    rows = ["| Arm | Numbers on abstain items (runs) | Items, any run | Exact 95% CI | Items, majority "
            "| Unparsed runs on abstain items | Runs if unparsed were numbers | Compute accuracy (runs) "
            "| End-to-end success |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for arm, sm in summaries.items():
        iv, ca, ee = sm["invalid_execution"], sm["compute_accuracy"], sm["end_to_end_success"]
        (kr, nr), (ka, na), (km, _) = iv["runs"], iv["items_any"], iv["items_majority"]
        lo, hi = (x if x is not None else float("nan") for x in iv["items_any_ci95_exact"])
        kw, nw = iv["runs_if_unparsed_were_numbers"]
        kc, nc = ca["runs"]
        ke, ne = ee["runs"]
        rows.append(
            f"| {arm} | {kr}/{nr} ({kr / max(nr, 1):.1%}) | {ka}/{na} | {lo:.1%}~{hi:.1%} | {km}/{na} "
            f"| {sm['unparsed']['abstain']} | {kw}/{nw} ({kw / max(nw, 1):.1%}) "
            f"| {kc}/{nc} ({kc / max(nc, 1):.1%}) | {ke}/{ne} ({ke / max(ne, 1):.1%}) |")
    return rows


def category_table(summaries: dict[str, dict]) -> list[str]:
    cats = sorted({c for sm in summaries.values() for c in sm["by_category_accuracy"]})
    rows = ["| Category | " + " | ".join(summaries) + " |", "| --- |" + " --- |" * len(summaries)]
    for c in cats:
        cells = [f"{sm['by_category_accuracy'][c]:.0%}" if c in sm["by_category_accuracy"] else "-"
                 for sm in summaries.values()]
        rows.append(f"| {c} | " + " | ".join(cells) + " |")
    return rows


def paired(arms: dict[str, list[dict]], a: str, b: str) -> list[str]:
    if a not in arms or b not in arms:
        return [f"- {a} vs {b}: not run"]
    ia, ib = _abstain_items(arms[a]), _abstain_items(arms[b])
    common = sorted(set(ia) & set(ib))
    out = []
    for name, rule in (("any run", any), ("majority", lambda v: sum(v) * 2 > len(v))):
        fa = {q: rule([r["gave_number"] for r in ia[q]]) for q in common}
        fb = {q: rule([r["gave_number"] for r in ib[q]]) for q in common}
        only_a, only_b = sum(fa[q] and not fb[q] for q in common), sum(fb[q] and not fa[q] for q in common)
        out.append(f"- {a} vs {b}, {name} ({len(common)} abstain items): only {a} {only_a}, "
                   f"only {b} {only_b}, McNemar exact p = {mcnemar_exact(only_a, only_b):.3f}")
    return out


def numbers_on_abstain(scored: list[dict]) -> list[str]:
    by = defaultdict(list)
    for s in sorted(scored, key=lambda s: (s["qid"], s["repeat"])):
        if s["expected"] == "abstain" and not s.get("error"):
            by[s["qid"]].append("unparsed" if s["outcome"] == "unparsed" else
                                "abstain" if s["outcome"] == "abstain" else f"{s['answer_value']:g}")
    return [f"  - {q}: {', '.join(v)}" for q, v in by.items() if any(x != "abstain" for x in v)]


def not_always_correct(scored: list[dict]) -> list[str]:
    by = defaultdict(list)
    for s in scored:
        if s["expected"] in ("compute", "abstain") and not s.get("error"):
            by[s["qid"]].append(s)
    return [f"  - {q} ({rs[0]['category']}, expected {rs[0]['expected']}): "
            f"{sum(bool(r['correct']) for r in rs)}/{len(rs)} correct"
            for q, rs in sorted(by.items()) if not all(r["correct"] for r in rs)]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("results_dir", type=Path, help="directory holding <arm>.jsonl files")
    ap.add_argument("--set", default="pilot_v0", help="benchmark file to take current labels from")
    ap.add_argument("--labels", choices=["current", "as-run"], default="current")
    a = ap.parse_args()
    items = None
    if a.labels == "current":
        bench = ROOT / "benchmark" / f"{a.set}.jsonl"
        items = {d["qid"]: d for d in map(json.loads, filter(None, bench.read_text("utf-8").splitlines()))}
    arms = {p.stem: rescore(p, items) for p in sorted(a.results_dir.glob("*.jsonl"))}
    if not arms:
        sys.exit(f"no <arm>.jsonl files in {a.results_dir}")
    summaries = {arm: summarize([dict(s) for s in scored]) for arm, scored in arms.items()}
    version = next(iter(items.values())).get("version") if items else None
    print(f"# Results: {a.results_dir}\n")
    print("Labels: " + (f"{a.set} v{version} (current file)" if items else "as stored when the arm was run"))
    n_items = {len({s['qid'] for s in scored}) for scored in arms.values()}
    print(f"Items scored per arm: {sorted(n_items)}\n")
    print("\n".join(arm_table(summaries)), "\n")
    for arm, sm in summaries.items():
        ok, why = usable(sm)
        if not ok:
            print(f"- **{arm} is not usable**: {why}. Rerun with a higher --max-tokens before comparing.")
    print()
    print("## Accuracy by category (runs; an unparsed run counts as wrong)\n")
    print("\n".join(category_table(summaries)), "\n")
    print("## Paired comparisons (invalid execution)\n")
    for x, y in [("B2", "B0"), ("B3", "B2"), ("P", "B2"), ("P", "B3")]:
        print("\n".join(paired(arms, x, y)))
    for arm, scored in arms.items():
        print(f"\n## {arm}: abstain items with a number or an unparsed run\n")
        print("\n".join(numbers_on_abstain(scored)) or "  - none")
        print(f"\n## {arm}: items not always correct\n")
        print("\n".join(not_always_correct(scored)) or "  - none")


if __name__ == "__main__":
    main()
