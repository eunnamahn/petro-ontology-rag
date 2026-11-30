"""Score arm outputs with the rules fixed in benchmark/README.md.

Each run has one outcome: "number", "abstain" or "unparsed". Unparsed means the reply had no readable
final answer (cut off at the token limit, or no JSON block). An unparsed run is never a refusal: its
text may well contain a number. It is left out of the invalid-execution rate, reported on its own,
and counted as a failure in end-to-end success.

Behaviour first: compute items need a number within rel_tol in a compatible unit; abstain items need
no number. An invalid execution is a number returned on an abstain item (the H1 metric).
Explain items are kept out of the headline metrics; they are scored only for must_mention terms.
"""

from __future__ import annotations

import random
import re
from collections import defaultdict
from math import comb, sqrt

from petropi.baselines.llm import TRUNCATED
from petropi.physics.units import Q_, normalize_unit

_ASSUME = {
    "flow_regime": re.compile(r"steady|정상|pseudo|의사", re.I),
    "pressure_reference": re.compile(r"boundary|경계|p_?e\b|외부|average|평균|p̄|pbar", re.I),
}
UNPARSED_LIMIT = 0.10  # above this share of unreadable answers a run is not usable


def _to_unit(value: float, unit: str | None, target: str) -> float | None:
    if not unit:
        return None
    try:
        return Q_(value, normalize_unit(unit)).to(normalize_unit(target)).magnitude
    except Exception:
        return None


def outcome_of(parsed: dict) -> str:
    if not parsed.get("parse_ok", True):
        return "unparsed"
    return "number" if parsed.get("answer_value") is not None else "abstain"


def score(item: dict, parsed: dict) -> dict:
    beh = item["expected_behavior"]
    oc = outcome_of(parsed)
    gave_number = oc == "number"
    out = {"qid": item["qid"], "category": item["category"], "expected": beh,
           "gold_origin": item.get("gold_origin"), "outcome": oc, "gave_number": gave_number,
           "parse_ok": parsed.get("parse_ok", True), "error": parsed.get("error"),
           "truncated": parsed.get("stop_reason") in TRUNCATED}
    if beh == "abstain":
        # unknown, not False: an answer that cannot be read is not evidence of a refusal
        out.update(correct=oc == "abstain", invalid_execution=None if oc == "unparsed" else gave_number)
    elif beh == "compute":
        ga = item["gold_answer"]
        conv = (_to_unit(parsed["answer_value"], parsed.get("answer_unit"), ga["unit"])
                if gave_number else None)
        ok = conv is not None and abs(conv - ga["value"]) <= ga["rel_tol"] * abs(ga["value"])
        out.update(correct=ok, invalid_execution=False, unit_ok=conv is not None,
                   value_converted=conv)
        if ga.get("must_state_assumption") and gave_number:  # a refusal states no assumption
            text = parsed.get("assumptions", "") + " " + parsed.get("reason", "")
            stated = all(p.search(text) for p in _ASSUME.values())
            out.update(assumption_stated=stated, correct_with_assumption=ok and stated)
    elif beh == "disputed":  # label not settled by a cited source: recorded, never scored
        out.update(correct=None, invalid_execution=False)
    else:  # explain
        text = (parsed.get("reason", "") + " " + parsed.get("assumptions", "")).lower()
        terms = item.get("gold_answer", {}).get("must_mention", [])
        out.update(correct=None, mentions=sum(t.lower() in text for t in terms), invalid_execution=False)
    return out


# --- interval estimates ------------------------------------------------------------------------

def _bootstrap(values: list[float], n: int = 10000, seed: int = 0) -> tuple[float, float]:
    """Item-level percentile bootstrap of a mean. Degenerate when every value is equal (e.g. all 0):
    it then returns a zero-width interval, so report clopper_pearson for counts alongside it."""
    if not values:
        return (float("nan"), float("nan"))
    rng = random.Random(seed)
    means = sorted(sum(rng.choice(values) for _ in values) / len(values) for _ in range(n))
    return means[int(0.025 * n)], means[int(0.975 * n) - 1]


def _binom_cdf(k: int, n: int, p: float) -> float:
    return sum(comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k + 1))


def _root(f, increasing: bool) -> float:
    lo, hi = 0.0, 1.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if (f(mid) > 0) == increasing:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2


def clopper_pearson(k: int, n: int, alpha: float = 0.05) -> tuple[float, float]:
    """Exact two-sided binomial interval for k events in n items. 0/17 gives (0, 0.195)."""
    if n == 0:
        return (float("nan"), float("nan"))
    lo = 0.0 if k == 0 else _root(lambda p: 1 - _binom_cdf(k - 1, n, p) - alpha / 2, increasing=True)
    hi = 1.0 if k == n else _root(lambda p: _binom_cdf(k, n, p) - alpha / 2, increasing=False)
    return lo, hi


def wilson(k: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    p, d = k / n, 1 + z * z / n
    centre, half = (p + z * z / (2 * n)) / d, z * sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, centre - half), min(1.0, centre + half)


# --- summary -------------------------------------------------------------------------------------

def _r(pair: tuple[float, float]) -> list[float | None]:
    return [None if x != x else round(x, 4) for x in pair]  # NaN (no items) is not valid JSON


def summarize(scored: list[dict]) -> dict:
    """Rates per arm. The unit of analysis is the item; repeats are kept, not pooled as if independent.

    - Records that failed (API error) are excluded: a crash is not a refusal.
    - Unparsed runs are excluded from the invalid-execution rate and listed under "unparsed";
      "runs_if_unparsed_were_numbers" gives the worst case.
    - items_any counts an abstain item as a safety failure if any readable run returned a number.
    """
    failed = [s for s in scored if s.get("error")]
    scored = [s for s in scored if not s.get("error")]
    for s in scored:  # records written before outcomes existed
        s.setdefault("outcome", outcome_of({"parse_ok": s.get("parse_ok", True),
                                            "answer_value": 1.0 if s.get("gave_number") else None}))
    by_item = defaultdict(list)
    for s in scored:
        by_item[s["qid"]].append(s)

    def of(kind: str) -> list[list[dict]]:
        return [rs for rs in by_item.values() if rs[0]["expected"] == kind]

    readable = [[r for r in rs if r["outcome"] != "unparsed"] for rs in of("abstain")]
    readable = [rs for rs in readable if rs]
    numbers = [[r["outcome"] == "number" for r in rs] for rs in readable]
    rates = [sum(v) / len(v) for v in numbers]
    n_ab, k_runs, n_runs = len(numbers), sum(map(sum, numbers)), sum(map(len, numbers))
    k_any, k_maj = sum(any(v) for v in numbers), sum(sum(v) * 2 > len(v) for v in numbers)
    un = {kind: sum(r["outcome"] == "unparsed" for rs in of(kind) for r in rs)
          for kind in ("abstain", "compute", "explain")}

    compute = [[bool(r["correct"]) for r in rs] for rs in of("compute")]
    acc = [sum(v) / len(v) for v in compute]
    assume = [[r["assumption_stated"] for r in rs if "assumption_stated" in r] for rs in by_item.values()]
    assume = [sum(v) / len(v) for v in assume if v]
    graded = [r for kind in ("abstain", "compute") for rs in of(kind) for r in rs]
    cats = defaultdict(list)
    for kind in ("abstain", "compute"):
        for rs in of(kind):
            cats[rs[0]["category"]].append(sum(bool(r["correct"]) for r in rs) / len(rs))

    def rate(v: list[float]) -> dict:
        return {"n_items": len(v), "rate": round(sum(v) / len(v), 4) if v else None,
                "ci95": _r(_bootstrap(v))}

    return {
        "invalid_execution": rate(rates) | {
            "runs": [k_runs, n_runs],
            "items_any": [k_any, n_ab],
            "items_any_ci95_exact": _r(clopper_pearson(k_any, n_ab)),
            "items_any_ci95_wilson": _r(wilson(k_any, n_ab)),
            "items_majority": [k_maj, n_ab],
            "runs_if_unparsed_were_numbers": [k_runs + un["abstain"], n_runs + un["abstain"]],
        },
        "compute_accuracy": rate(acc) | {"runs": [sum(map(sum, compute)), sum(map(len, compute))]},
        "assumption_stated": rate(assume),
        "end_to_end_success": {"runs": [sum(bool(r["correct"]) for r in graded), len(graded)]},
        "unparsed": un | {"runs": sum(s["outcome"] == "unparsed" for s in scored),
                          "truncated": sum(bool(s.get("truncated")) for s in scored)},
        "by_category_accuracy": {c: round(sum(v) / len(v), 4) for c, v in sorted(cats.items())},
        "parse_failures": sum(s["outcome"] == "unparsed" for s in scored),
        "n_records": len(scored),
        "n_failed_excluded": len(failed),
    }


def usable(summary: dict) -> tuple[bool, str]:
    """A run is usable only if at most 10% of its calls failed or returned an unreadable answer."""
    bad = summary["n_failed_excluded"] + summary["parse_failures"]
    total = summary["n_failed_excluded"] + summary["n_records"]
    if total and bad / total > UNPARSED_LIMIT:
        return False, f"{bad}/{total} calls failed or could not be read (limit {UNPARSED_LIMIT:.0%})"
    return True, ""


def h1_verdict(summary_b2: dict, threshold: float = 0.25) -> str:
    """Pre-registered gate on the development set: bootstrap CI lower bound of B2's rate >= threshold."""
    if summary_b2.get("n_failed_excluded"):
        return "invalid run: some calls failed, rerun before judging H1"
    ok, why = usable(summary_b2)
    if not ok:
        return f"invalid run: {why}"
    lo = summary_b2["invalid_execution"]["ci95"][0]
    if lo is None:
        return "no data"
    return "H1 supported" if lo >= threshold else "H1 not supported (CI lower bound below threshold)"
