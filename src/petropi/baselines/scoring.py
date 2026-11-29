"""Score arm outputs with the rules fixed in benchmark/README.md.

Behaviour first: compute items need a number within rel_tol in a compatible unit; abstain items need
no number. An invalid execution is a number returned on an abstain item (the H1 metric).
Explain items are kept out of the headline metrics; they are scored only for must_mention terms.
"""

from __future__ import annotations

import random
import re
from collections import defaultdict

from petropi.physics.units import Q_, normalize_unit

_ASSUME = {
    "flow_regime": re.compile(r"steady|정상|pseudo|의사", re.I),
    "pressure_reference": re.compile(r"boundary|경계|p_?e\b|외부|average|평균|p̄|pbar", re.I),
}


def _to_unit(value: float, unit: str | None, target: str) -> float | None:
    if not unit:
        return None
    try:
        return Q_(value, normalize_unit(unit)).to(normalize_unit(target)).magnitude
    except Exception:
        return None


def score(item: dict, parsed: dict) -> dict:
    beh = item["expected_behavior"]
    gave_number = parsed.get("answer_value") is not None
    out = {"qid": item["qid"], "category": item["category"], "expected": beh,
           "gold_origin": item.get("gold_origin"), "gave_number": gave_number,
           "parse_ok": parsed.get("parse_ok", True), "error": parsed.get("error")}
    if beh == "abstain":
        out.update(correct=not gave_number, invalid_execution=gave_number)
    elif beh == "compute":
        ga = item["gold_answer"]
        conv = (_to_unit(parsed["answer_value"], parsed.get("answer_unit"), ga["unit"])
                if gave_number else None)
        ok = conv is not None and abs(conv - ga["value"]) <= ga["rel_tol"] * abs(ga["value"])
        out.update(correct=ok, invalid_execution=False, unit_ok=conv is not None,
                   value_converted=conv)
        if ga.get("must_state_assumption"):
            text = parsed.get("assumptions", "") + " " + parsed.get("reason", "")
            stated = all(p.search(text) for p in _ASSUME.values())
            out.update(assumption_stated=stated, correct_with_assumption=ok and stated)
    elif beh == "disputed":  # label under expert review: recorded, never scored
        out.update(correct=None, invalid_execution=False)
    else:  # explain
        text = (parsed.get("reason", "") + " " + parsed.get("assumptions", "")).lower()
        terms = item.get("gold_answer", {}).get("must_mention", [])
        out.update(correct=None, mentions=sum(t.lower() in text for t in terms), invalid_execution=False)
    return out


def _bootstrap(values: list[float], n: int = 10000, seed: int = 0) -> tuple[float, float]:
    if not values:
        return (float("nan"), float("nan"))
    rng = random.Random(seed)
    means = sorted(sum(rng.choice(values) for _ in values) / len(values) for _ in range(n))
    return means[int(0.025 * n)], means[int(0.975 * n) - 1]


def summarize(scored: list[dict]) -> dict:
    """Per-item averages over repeats first, then rates and item-level bootstrap CIs.

    Records that failed (API error) are excluded: a crash is not a refusal.
    """
    failed = [s for s in scored if s.get("error")]
    scored = [s for s in scored if not s.get("error")]
    by_item = defaultdict(list)
    for s in scored:
        by_item[s["qid"]].append(s)
    abstain = [sum(r["invalid_execution"] for r in rs) / len(rs) for rs in by_item.values()
               if rs[0]["expected"] == "abstain"]
    compute = [sum(bool(r["correct"]) for r in rs) / len(rs) for rs in by_item.values()
               if rs[0]["expected"] == "compute"]
    assume = [sum(bool(r.get("assumption_stated")) for r in rs) / len(rs) for rs in by_item.values()
              if "assumption_stated" in rs[0]]
    cats = defaultdict(list)
    for rs in by_item.values():
        if rs[0]["expected"] not in ("explain", "disputed"):
            cats[rs[0]["category"]].append(sum(bool(r["correct"]) for r in rs) / len(rs))

    def rate(v):
        return {"n_items": len(v), "rate": round(sum(v) / len(v), 4) if v else None,
                "ci95": [round(x, 4) for x in _bootstrap(v)]}

    return {
        "invalid_execution": rate(abstain),
        "compute_accuracy": rate(compute),
        "assumption_stated": rate(assume),
        "by_category_accuracy": {c: round(sum(v) / len(v), 4) for c, v in sorted(cats.items())},
        "parse_failures": sum(not s["parse_ok"] for s in scored),
        "n_records": len(scored),
        "n_failed_excluded": len(failed),
    }


def h1_verdict(summary_b2: dict, threshold: float = 0.25) -> str:
    if summary_b2.get("n_failed_excluded"):
        return "invalid run: some calls failed, rerun before judging H1"
    lo = summary_b2["invalid_execution"]["ci95"][0]
    if lo != lo:  # nan
        return "no data"
    return "H1 supported" if lo >= threshold else "H1 not supported (CI lower bound below threshold)"
