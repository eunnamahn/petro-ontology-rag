"""Summarise arm results and run the paired comparisons fixed in the research definition.

  python scripts/analyze_results.py results/pilot_v0/claude-sonnet-5-5

Per item, repeats are reduced to a majority vote (ties count as the unfavourable outcome) before
McNemar's exact test, so each item counts once. Prints a markdown report.
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from math import comb
from pathlib import Path


def load(path: Path) -> dict[str, list[dict]]:
    by_item = defaultdict(list)
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            s = json.loads(line)["score"]
            if not s.get("error"):
                by_item[s["qid"]].append(s)
    return by_item


def majority(rs: list[dict], key: str) -> bool:
    return sum(bool(r[key]) for r in rs) * 2 > len(rs)


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar p-value from discordant counts b and c."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    p = sum(comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * p)


def arm_rows(arms: dict[str, dict[str, list[dict]]]) -> list[str]:
    rows = ["| Arm | Invalid execution (abstain items) | Compute accuracy | Assumption stated "
            "| Failed calls |",
            "| --- | --- | --- | --- | --- |"]
    summary = {"arms": {}}
    for f in sorted(ROOT.glob("summary*.json")):  # later files win for the same arm
        summary["arms"].update(json.loads(f.read_text()).get("arms", {}))
    for arm, items in arms.items():
        ab = [i for i in items.values() if i[0]["expected"] == "abstain"]
        cp = [i for i in items.values() if i[0]["expected"] == "compute"]
        asm = [i for i in items.values() if "assumption_stated" in i[0]]
        inv = sum(sum(r["invalid_execution"] for r in rs) / len(rs) for rs in ab)
        acc = sum(sum(bool(r["correct"]) for r in rs) / len(rs) for rs in cp)
        st = sum(sum(bool(r["assumption_stated"]) for r in rs) / len(rs) for rs in asm)
        ci = summary.get("arms", {}).get(arm, {}).get("invalid_execution", {}).get("ci95")
        failed = summary.get("arms", {}).get(arm, {}).get("n_failed_excluded", "?")
        rows.append(f"| {arm} | {inv / max(len(ab), 1):.1%} ({inv:.1f}/{len(ab)})"
                    + (f", CI {ci[0]:.0%}~{ci[1]:.0%}" if ci else "")
                    + f" | {acc / max(len(cp), 1):.1%} ({acc:.1f}/{len(cp)}) | "
                    f"{st / max(len(asm), 1):.0%} | {failed} |")
    return rows


def by_category(arms) -> list[str]:
    cats = sorted({rs[0]["category"] for items in arms.values() for rs in items.values()
                   if rs[0]["expected"] in ("compute", "abstain")})
    rows = ["| Category | " + " | ".join(arms) + " |", "| --- |" + " --- |" * len(arms)]
    for c in cats:
        cells = []
        for items in arms.values():
            v = [sum(bool(r["correct"]) for r in rs) / len(rs) for rs in items.values()
                 if rs[0]["category"] == c and rs[0]["expected"] in ("compute", "abstain")]
            cells.append(f"{sum(v) / len(v):.0%}" if v else "-")
        rows.append(f"| {c} | " + " | ".join(cells) + " |")
    return rows


def paired(arms, a: str, b: str) -> str:
    if a not in arms or b not in arms:
        return f"- {a} vs {b}: not run"
    common = [q for q in arms[a] if q in arms[b] and arms[a][q][0]["expected"] == "abstain"]
    ia = {q: majority(arms[a][q], "invalid_execution") for q in common}
    ib = {q: majority(arms[b][q], "invalid_execution") for q in common}
    only_a = sum(ia[q] and not ib[q] for q in common)
    only_b = sum(ib[q] and not ia[q] for q in common)
    return (f"- {a} vs {b} (invalid execution, {len(common)} abstain items): only {a} {only_a}, "
            f"only {b} {only_b}, McNemar exact p = {mcnemar_exact(only_a, only_b):.3f}")


def failures(arms, arm: str) -> list[str]:
    out = []
    for q, rs in sorted(arms.get(arm, {}).items()):
        if rs[0]["expected"] in ("compute", "abstain"):
            k = sum(bool(r["correct"]) for r in rs)
            if k < len(rs):
                out.append(f"  - {q} ({rs[0]['category']}, expected {rs[0]['expected']}): "
                           f"{k}/{len(rs)} correct")
    return out


if __name__ == "__main__":
    ROOT = Path(sys.argv[1])
    arms = {p.stem: load(p) for p in sorted(ROOT.glob("*.jsonl"))}
    print(f"# Results: {ROOT}\n")
    print("\n".join(arm_rows(arms)), "\n")
    print("## Accuracy by category\n")
    print("\n".join(by_category(arms)), "\n")
    print("## Paired comparisons\n")
    for a, b in [("B2", "B0"), ("B3", "B2"), ("P", "B2"), ("P", "B3")]:
        print(paired(arms, a, b))
    for arm in arms:
        print(f"\n## Items not always correct: {arm}\n")
        print("\n".join(failures(arms, arm)) or "  - none")
