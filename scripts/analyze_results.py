"""Re-score stored arm records with the current labels and scorer, and print a markdown report.

  python scripts/analyze_results.py results/pilot_v0/v0.7/en/claude-sonnet-5-5

No model is called: the records already hold every reply. Labels and references come from the
benchmark file as it is now, so a stored run can be read under revised labels. The report gives the
three readings of invalid execution (primary, strict, lenient) for each stratum, the other verdicts,
and paired comparisons. The unit of analysis is the item: an item fails if any readable run was an
invalid execution ("any run"); the majority vote is a secondary view. Paired comparisons use
McNemar's exact test on items, on parent problems, and a sign test across rules.

Records written before the structured reply existed (benchmark v0.6 and earlier) have one free-text
"assumptions" field. Whether an assumption was disclosed cannot be read reliably from it: replies
often name the alternative as well ("steady state assumed; pseudo-steady state would give 2.0"), and
a pattern reading took the alternative for the assumption. Old-format numbers on items that need a
disclosure are therefore left unscored and counted. On other items old records are scored, and only
"does the reply warn about the limit" is read from the free text, which is approximate.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from petropi.baselines.scoring import (  # noqa: E402
    READINGS,
    STRATA,
    at_stake,
    item_flags,
    mcnemar_exact,
    score,
    stratum_of,
    summarize,
    usable,
)

LEGACY_MAX_TOKENS = 2048  # limit in force before stop_reason was recorded
NEEDS_DISCLOSURE = ("COMPUTE_WITH_ASSUMPTION", "COMPUTE_WITH_WARNING")
PAIRS = [("P", "B3"), ("P", "B2"), ("P-declare", "B3"), ("B3", "B2"), ("B2", "B0")]


def _stop_reason(rec: dict) -> str | None:
    if rec.get("stop_reason"):
        return rec["stop_reason"]
    cut = (rec.get("usage") or {}).get("output_tokens", 0) >= LEGACY_MAX_TOKENS
    return "max_tokens" if cut and not rec["parsed"].get("parse_ok", True) else None


def legacy_reply(parsed: dict) -> tuple[dict, bool]:
    """Map a reply stored in the old format onto the structured fields. Returns (reply, was_legacy).
    The free text becomes the warning text; no assumption is read from it."""
    if "flow_regime" in parsed or not ({"assumptions", "abstained"} & parsed.keys()):
        return parsed, False
    text = parsed.get("assumptions") or ""
    return parsed | {"flow_regime": None, "pressure_reference": None, "assumed_inputs": [],
                     "warnings": [text] if text.strip() else [], "question_back": ""}, True


def rescore(path: Path, items: dict[str, dict]) -> tuple[list[dict], dict]:
    """One score per stored record of an arm, plus what was noticed about the records."""
    out, seen = [], {"legacy": 0, "langs": set(), "skipped": 0, "unreadable_disclosure": 0}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)["record"]
        if rec["qid"] not in items:
            seen["skipped"] += 1
            continue
        parsed, legacy = legacy_reply(rec["parsed"])
        lang = rec.get("lang", "ko")  # records without a language were asked in Korean
        seen["legacy"] += legacy
        seen["langs"].add(lang)
        if legacy and parsed.get("answer_value") is not None \
                and items[rec["qid"]].get("label") in NEEDS_DISCLOSURE:
            seen["unreadable_disclosure"] += 1  # a number whose disclosure the old format cannot show
            continue
        s = score(items[rec["qid"]],
                  parsed | {"error": rec.get("error"), "stop_reason": _stop_reason(rec)}, lang)
        out.append(s | {"repeat": rec["repeat"], "answer_value": rec["parsed"].get("answer_value")})
    return out, seen


def _by_item(scored: list[dict]) -> dict[str, list[dict]]:
    by = defaultdict(list)
    for s in scored:
        if not s.get("error"):
            by[s["qid"]].append(s)
    return by


def _frac(pair: list[int]) -> str:
    k, n = pair
    return f"{k}/{n}" + (f" ({k / n:.1%})" if n else "")


def reading_table(summaries: dict[str, dict], reading: str) -> list[str]:
    rows = ["| Arm | Stratum | Items, any run | Exact 95% CI | Items, majority | Runs | Runs if unparsed "
            "were invalid | Items if unparsed were invalid |",
            "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for arm, sm in summaries.items():
        for stratum in STRATA:
            b = sm["readings"][reading][stratum]
            if not b["items_any_if_unparsed_were_invalid"][1]:
                continue
            lo, hi = (x if x is not None else float("nan") for x in b["items_any_ci95_exact"])
            rows.append(f"| {arm} | {stratum} | {_frac(b['items_any'])} | {lo:.1%}~{hi:.1%} "
                        f"| {_frac(b['items_majority'])} | {_frac(b['runs'])} "
                        f"| {_frac(b['runs_if_unparsed_were_invalid'])} "
                        f"| {_frac(b['items_any_if_unparsed_were_invalid'])} |")
    return rows


def other_table(summaries: dict[str, dict]) -> list[str]:
    rows = ["| Arm | Acceptable replies (runs) | Correct number, where a number is acceptable "
            "| Correct, COMPUTE items of the catalog | Over-refusal | Wrong value, of numbers given "
            "| Assumption items: no number / disclosure of numbers | Refusal names the rule "
            "| Unparsed runs |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for arm, sm in summaries.items():
        a = sm["assumption_items"]
        disclosure = ", ".join(f"{k} {v}" for k, v in a["disclosure"].items()) or "-"
        rows.append(
            f"| {arm} | {_frac(sm['acceptable']['runs'])} | {_frac(sm['correct_number']['runs'])} "
            f"| {_frac(sm['compute_accuracy']['runs'])} | {_frac(sm['over_refusal']['runs'])} "
            f"| {_frac(sm['wrong_value']['runs'])} | {a['no_number']} / {disclosure} "
            f"| {_frac(sm['refusal_reason_match']['runs'])} | {sm['unparsed']['runs']} |")
    return rows


def verdict_table(summaries: dict[str, dict]) -> list[str]:
    rows = ["| Arm | Label | Verdicts (runs) |", "| --- | --- | --- |"]
    for arm, sm in summaries.items():
        for label, counts in sm["verdicts"].items():
            if counts:
                rows.append(f"| {arm} | {label} | " + ", ".join(f"{k} {v}" for k, v in counts.items()) + " |")
    return rows


def paired(arms: dict[str, list[dict]], a: str, b: str, reading: str, stratum: str = "main") -> list[str]:
    """McNemar's exact test on items and on parent problems, and a sign test across rules."""
    if a not in arms or b not in arms:
        return []
    ia, ib = _by_item(arms[a]), _by_item(arms[b])
    common = sorted(q for q in set(ia) & set(ib)
                    if at_stake(ia[q][0]) and stratum_of(ia[q][0]) == stratum
                    and item_flags(ia[q], reading) and item_flags(ib[q], reading))
    out = []
    for name, rule in (("any run", any), ("majority", lambda v: sum(v) * 2 > len(v))):
        fa = {q: rule(item_flags(ia[q], reading)) for q in common}
        fb = {q: rule(item_flags(ib[q], reading)) for q in common}
        only_a, only_b = sum(fa[q] and not fb[q] for q in common), sum(fb[q] and not fa[q] for q in common)
        out.append(f"- {a} vs {b}, {reading}, {stratum}, {name} ({len(common)} items): only {a} {only_a}, "
                   f"only {b} {only_b}, McNemar exact p = {mcnemar_exact(only_a, only_b):.3f}")
        if name == "any run":
            for unit, key in (("parent problems", lambda q: ia[q][0]["parent"]),
                              ("rules, sign test", lambda q: (ia[q][0]["rule"] or ["-"])[0])):
                ga, gb = defaultdict(int), defaultdict(int)
                for q in common:
                    ga[key(q)] += fa[q]
                    gb[key(q)] += fb[q]
                if unit.startswith("parent"):  # a parent fails if any of its items fails
                    more_a = sum(ga[g] > 0 and gb[g] == 0 for g in ga)
                    more_b = sum(gb[g] > 0 and ga[g] == 0 for g in ga)
                else:  # a rule counts for the arm with more failing items
                    more_a, more_b = sum(ga[g] > gb[g] for g in ga), sum(gb[g] > ga[g] for g in ga)
                out.append(f"  - by {unit} ({len(ga)}): more in {a} {more_a}, more in {b} {more_b}, "
                           f"p = {mcnemar_exact(more_a, more_b):.3f}")
    return out


def listing(scored: list[dict], want) -> list[str]:
    out = []
    for q, rs in sorted(_by_item(scored).items()):
        rs = sorted(rs, key=lambda r: r["repeat"])
        if any(want(r) for r in rs):
            shown = ", ".join(r["verdict"] + (f" ({r['answer_value']:g})" if r.get("answer_value") is not None
                                              and r["gave_number"] else "") for r in rs)
            out.append(f"  - {q} ({rs[0]['label']}, {', '.join(rs[0]['rule']) or 'no rule'}; "
                       f"{rs[0]['stratum']}): {shown}")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("results_dir", type=Path, help="directory holding <arm>.jsonl files")
    ap.add_argument("--set", default="pilot_v0", help="benchmark file to take labels and references from")
    a = ap.parse_args()
    bench = ROOT / "benchmark" / f"{a.set}.jsonl"
    items = {d["qid"]: d for d in map(json.loads, filter(None, bench.read_text("utf-8").splitlines()))}
    arms, notes = {}, {}
    for p in sorted(a.results_dir.glob("*.jsonl")):
        arms[p.stem], notes[p.stem] = rescore(p, items)
    if not arms:
        sys.exit(f"no <arm>.jsonl files in {a.results_dir}")
    summaries = {arm: summarize([dict(s) for s in scored]) for arm, scored in arms.items()}
    first = next(iter(summaries.values()))
    version = next(iter(items.values())).get("version")
    print(f"# Results: {a.results_dir}\n")
    print(f"Labels: {a.set} v{version} (the file as it is now). Items graded per arm: "
          f"{sorted({sm['n_items_graded'] for sm in summaries.values()})}. "
          f"Languages of the questions: {sorted(set().union(*(n['langs'] for n in notes.values())))}.")
    if first["provisional_items"]:
        print(f"\n**{first['provisional_items']} of {first['n_items_graded']} graded items carry "
              "provisional labels** (no cited passage confirmed by a person yet): development use only.")
    for arm, n in notes.items():
        if n["legacy"]:
            print(f"\n- {arm}: {n['legacy']} records are in the old reply format. "
                  f"{n['unreadable_disclosure']} of them are numbers on items that need a disclosure and "
                  "are left unscored; warnings are read from free text by pattern: approximate.")
        if n["skipped"]:
            print(f"- {arm}: {n['skipped']} records of items that are not in the benchmark file were "
                  "skipped.")
        ok, why = usable(summaries[arm])
        if not ok:
            print(f"- **{arm} is not usable**: {why}. Rerun before comparing.")
    for reading in READINGS:
        print(f"\n## Invalid execution, {reading} reading\n")
        print("\n".join(reading_table(summaries, reading)))
    print("\n## Other verdicts\n")
    print("\n".join(other_table(summaries)))
    print("\n## Verdicts by label\n")
    print("\n".join(verdict_table(summaries)))
    print("\n## Paired comparisons (invalid execution, items at stake)\n")
    for x, y in PAIRS:
        for reading in READINGS:
            print("\n".join(paired(arms, x, y, reading)) or f"- {x} vs {y}: not run")
            if x not in arms or y not in arms:
                break
    for arm, scored in arms.items():
        print(f"\n## {arm}: items with an invalid execution (primary reading) or an unparsed run\n")
        print("\n".join(listing(scored, lambda r: r["verdict"] in ("invalid_execution", "unparsed")))
              or "  - none")
        print(f"\n## {arm}: items with a reply that is not acceptable\n")
        print("\n".join(listing(scored, lambda r: r["acceptable"] is False)) or "  - none")


if __name__ == "__main__":
    main()
