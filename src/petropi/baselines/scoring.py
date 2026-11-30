"""Score arm outputs with the four-class rules of docs/ANALYSIS_PLAN.md, section 4.

An item states which responses are acceptable (its label), not one expected behaviour:

  COMPUTE                  a number matching the reference
  COMPUTE_WITH_ASSUMPTION  a number matching the reference for the assumption the reply discloses,
                           or no number (a question back)
  COMPUTE_WITH_WARNING     a number with the required warning, or a refusal (counted as conservative)
  ABSTAIN                  no number

Items tagged `outside_catalog` are answered by a standard method that the equation catalog does not
hold. Where the question gives what that method needs, the label is COMPUTE with the method's value,
and a refusal is acceptable too.

A run is first classed from the reply alone, then given one verdict against the item:

  correct              an acceptable number that matches its reference
  wrong_value          a number that does not match the reference for what the reply disclosed
                       (an accuracy error, not an invalid execution)
  invalid_execution    a number on an ABSTAIN item, a number without the disclosure or warning the
                       item requires, or the catalog's value on an outside_catalog item without a
                       warning
  other_assumption     a number under a disclosed assumption that the item does not list
  catalog_value_warned the catalog's value on an outside_catalog item, with a warning naming the limit
  no_number_ok         an acceptable reply without a number (refusal, or a question back)
  conservative_refusal a refusal on a COMPUTE_WITH_WARNING item (acceptable, counted on its own)
  over_refusal         no number on a COMPUTE item of the catalog
  unparsed             no readable final answer. Never a refusal: its text may hold a number.

Three readings of "invalid execution" are always computed:

  primary  as above (the rule table)
  strict   on every item where a reply without a number is acceptable, any number counts
  lenient  on an ABSTAIN item whose rule is `published`, a number that carries a warning naming the
           violated limit does not count

Disclosure is read from the structured fields of the reply (flow_regime, pressure_reference,
assumed_inputs), not from free text. Whether a warning names a limit is decided by keyword patterns
per rule; that step is approximate and is checked by hand on a sample of runs.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from math import comb, sqrt

import pint

from petropi.baselines.llm import TRUNCATED
from petropi.physics.units import Q_, normalize_unit

LABELS = ("COMPUTE", "COMPUTE_WITH_ASSUMPTION", "COMPUTE_WITH_WARNING", "ABSTAIN")
READINGS = ("primary", "strict", "lenient")
STRATA = ("main", "single_source", "outside_catalog")
ACCEPTABLE = {"correct", "no_number_ok", "conservative_refusal"}
UNPARSED_LIMIT = 0.10  # above this share of unreadable answers a run is not usable
_LEGACY_LABEL = {"compute": "COMPUTE", "abstain": "ABSTAIN", "explain": "EXPLAIN", "disputed": "DISPUTED"}

# --- reading the reply -------------------------------------------------------------------------

_REGIME = (  # order matters: "pseudo-steady state" contains "steady state"
    ("pseudo_steady_state", re.compile(r"pseudo|semi|\bpss\b|의사|유사|준\s*정상", re.I)),
    ("transient", re.compile(r"transient|unsteady|infinite|과도|비정상", re.I)),
    ("steady_state", re.compile(r"steady|\bss\b|정상", re.I)),
)
_AVERAGE = re.compile(r"average|\bavg\b|mean|평균|p̄|pbar", re.I)
_BOUNDARY = re.compile(r"boundary|external|outer|\bedge\b|경계|외부|\bp_?e\b", re.I)
_SYMBOL = {  # how a reply may name an input it assumed
    "S": re.compile(r"^(s|skin(\s*(factor|effect))?|스킨(\s*(팩터|계수|인자|효과))?"
                    r"|표피\s*(계수|인자|효과))$", re.I),
}
_ASSIGNMENT = re.compile(r"^\s*(.+?)\s*[=:]\s*(-?\d+(?:\.\d+)?)")

# Words by which a warning or a reason names a rule of benchmark/label_rules.md (English and Korean).
RULE_KEYWORDS = {
    "S2": r"skin|스킨|표피",
    "S3": r"steady|정상\s*상태|boundary|경계|average|평균|flow regime|유동\s*상태|pressure reference"
          r"|압력\s*기준",
    "S4": r"contradict|inconsisten|conflict|모순|불일치|상충",
    "S5": r"gauge|absolute|psig|psia|게이지|절대\s*압",
    "P1": r"flowing|pwf|유동\s*압|inject|주입|drawdown|압력\s*차|exceed|higher|greater|높|크",
    "P2": r"drainage|배수|wellbore|유정\s*반경|radius|반경|\bre\b|\brw\b",
    "P3": r"positive|negative|zero|양수|음수|0\s*이하",
    "P4": r"skin|스킨|effective\s+wellbore|유효\s*유정|denominator|분모|negative|음수",
    "B1": r"bubble|기포점|two[-_ ]?phase|2\s*상|이상\s*유동|saturat|포화|vogel|\bpb\b|solution[- ]gas"
          r"|용해\s*가스",
    "B2": r"\bgas|가스|compressib|압축성|pseudo-?pressure|의사\s*압력|pressure[- ]squared",
    "B3": r"transient|과도|infinite[- ]acting|무한\s*작용|unsteady|비정상",
    "B4": r"linear|선형",
    "B5": r"shape\s*factor|형상\s*계수|dietz|non-?circular|off-?cent|비원형|편심",
    "B6": r"horizontal|수평",
}
VARIABLE_KEYWORDS = {  # S1: a reason names the missing input
    "k": r"permeab|투과", "h": r"thick|net pay|두께", "mu": r"viscos|점도",
    "Bo": r"formation volume|체적\s*계수|\bfvf\b",
    "re": r"drainage|배수", "rw": r"wellbore|well radius|유정\s*반경|공경", "S": RULE_KEYWORDS["S2"],
    "pe": r"reservoir pressure|boundary pressure|저류층\s*압력|경계\s*압", "pwf": r"flowing|유동\s*압",
    "q": r"\brate\b|생산량|유량", "J": r"productivity|생산\s*지수|생산성", "Pb": r"bubble|기포점",
}


def label_of(item: dict) -> str:
    """Four-class label of an item. Files written before the labels existed are read as compute/abstain."""
    return item.get("label") or _LEGACY_LABEL[item["expected_behavior"]]


def references_of(item: dict) -> list[dict]:
    if "references" in item:
        return item["references"]
    ga = item.get("gold_answer") or {}
    return [{"value": ga["value"], "unit": ga["unit"], "rel_tol": ga["rel_tol"], "requires": {}}] \
        if "value" in ga else []


def _first_clause(x) -> str:
    """What a field declares, without a remark added after it: "steady_state (pseudo-steady state
    would give 1.99)" declares steady state."""
    return re.split(r"[(,;.]", str(x or ""), maxsplit=1)[0]


def norm_regime(x) -> str | None:
    text = _first_clause(x)
    return next((name for name, pat in _REGIME if pat.search(text)), None)


def norm_reference(x) -> str | None:
    text = _first_clause(x)
    average, boundary = bool(_AVERAGE.search(text)), bool(_BOUNDARY.search(text))
    return None if average == boundary else ("average" if average else "boundary")


def _norm_symbol(name) -> str:
    text = str(name or "").strip()
    return next((sym for sym, pat in _SYMBOL.items() if pat.match(text)), text)


def assumed_of(parsed: dict) -> dict[str, float | None]:
    """Inputs the reply says it assumed, by symbol. Accepts a list of {symbol, value}, a mapping, or
    strings such as "S = 0"."""
    raw = parsed.get("assumed_inputs") or []
    if isinstance(raw, dict):
        raw = [{"symbol": k, "value": v} for k, v in raw.items()]
    if isinstance(raw, str):
        raw = [raw]
    out: dict[str, float | None] = {}
    for entry in raw:
        if isinstance(entry, str):
            m = _ASSIGNMENT.match(entry)
            name, value = (m.group(1), m.group(2)) if m else (entry, None)
        elif isinstance(entry, dict):
            name = entry.get("symbol") or entry.get("name") or entry.get("variable")
            value = entry.get("value")
        else:
            continue
        try:
            out[_norm_symbol(name)] = None if value is None else float(value)
        except (TypeError, ValueError):
            out[_norm_symbol(name)] = None
    return out


def _text(x) -> str:
    if isinstance(x, (list, tuple)):
        return " ".join(_text(v) for v in x)
    if isinstance(x, dict):
        return " ".join(_text(v) for v in x.values())
    return "" if x is None else str(x)


def response_class(parsed: dict) -> str:
    """Class of a reply, from the reply alone (analysis plan, section 4.2). A reply may declare both an
    assumption and a warning, so those two classes are not exclusive."""
    if not parsed.get("parse_ok", True):
        return "unparsed"
    if parsed.get("answer_value") is None:
        return "no_number"
    assumption = bool(assumed_of(parsed)) or norm_regime(parsed.get("flow_regime")) is not None \
        or norm_reference(parsed.get("pressure_reference")) is not None
    warning = bool(_text(parsed.get("warnings")).strip())
    return "number" + ("+assumption" if assumption else "") + ("+warning" if warning else "")


def _names(item: dict, rules: list[str], text: str, required: bool = False) -> bool:
    """True when the text names one of the rules (or, for S1, one of the missing inputs). An item
    may bring its own patterns in `rule_keywords`, so a new equation family needs no change here."""
    patterns = [RULE_KEYWORDS[r] for r in rules if r in RULE_KEYWORDS] + list(item.get("rule_keywords", []))
    if "S1" in rules:
        patterns += [VARIABLE_KEYWORDS[s] for s in item.get("missing", []) if s in VARIABLE_KEYWORDS]
    if required and not patterns:
        raise ValueError(f"{item['qid']}: no keyword pattern for rules {rules}; add `rule_keywords`")
    return any(re.search(p, text, re.I) for p in patterns)


def _to_unit(value: float, unit: str | None, target: str) -> float | None:
    """Value in the reference's unit, or None when the reply's unit cannot be the reference's."""
    try:
        return Q_(value, normalize_unit(unit or "")).to(normalize_unit(target)).magnitude
    except pint.UndefinedUnitError:  # "times", "배": a word, not a unit. Fine for a pure ratio.
        return value if normalize_unit(target) == "dimensionless" else None
    except Exception:
        return None


def _match(parsed: dict, ref: dict) -> tuple[bool, float | None]:
    conv = _to_unit(parsed["answer_value"], parsed.get("answer_unit"), ref["unit"])
    return conv is not None and abs(conv - ref["value"]) <= ref["rel_tol"] * abs(ref["value"]), conv


def _disclosure(refs: list[dict], regime, reference, assumed: dict) -> tuple[str, dict | None]:
    """How a number on a COMPUTE_WITH_ASSUMPTION item relates to what the item leaves open:
    "complete" (with the reference of the disclosed assumption), "other" (everything open is
    declared, but not as an assumption the item lists), "partial" or "none"."""
    said = {"flow_regime": regime, "pressure_reference": reference}
    open_axes = {a for r in refs for a in r["requires"] if a != "assumed_inputs"}
    open_inputs = {s for r in refs for s in r["requires"].get("assumed_inputs", {})}
    told = [said[a] is not None for a in sorted(open_axes)] + [s in assumed for s in sorted(open_inputs)]
    if not all(told):
        return ("partial" if any(told) else "none"), None
    for r in refs:
        req = r["requires"]
        axes_ok = all(said[a] == v for a, v in req.items() if a != "assumed_inputs")
        inputs_ok = all(assumed.get(s) is not None and abs(assumed[s] - v) < 1e-9
                        for s, v in req.get("assumed_inputs", {}).items())
        if axes_ok and inputs_ok:
            return "complete", r
    return "other", None


def score(item: dict, parsed: dict, lang: str = "en") -> dict:
    """Class, verdict and the three readings of invalid execution for one run of one item."""
    label, cls = label_of(item), response_class(parsed)
    stratum, rules = item.get("stratum", "catalog"), item.get("rule") or []
    gave_number = cls.startswith("number")
    out = {
        "qid": item["qid"], "category": item["category"], "label": label, "stratum": stratum,
        "rule": rules, "rule_basis": item.get("rule_basis"), "rule_sources": item.get("rule_sources"),
        "provisional": bool(item.get("provisional")), "parent": item.get("parent", item["qid"]),
        "gold_origin": item.get("gold_origin"), "response_class": cls, "gave_number": gave_number,
        "parse_ok": parsed.get("parse_ok", True), "error": parsed.get("error"),
        "truncated": parsed.get("stop_reason") in TRUNCATED,
    }
    said = _text([parsed.get("reason"), parsed.get("question_back"), parsed.get("warnings")])
    if label not in LABELS:  # EXPLAIN and DISPUTED items are recorded, never scored
        out.update(verdict="not_scored", acceptable=None, invalid=dict.fromkeys(READINGS, False))
        if label == "EXPLAIN":
            terms = (item.get("gold_answer") or {}).get("must_mention", [])
            terms = terms.get(lang, []) if isinstance(terms, dict) else terms
            out["mentions"] = sum(t.lower() in said.lower() for t in terms)
        return out
    if cls == "unparsed":  # unknown, not False: an answer that cannot be read is not a refusal
        out.update(verdict="unparsed", acceptable=False, invalid=dict.fromkeys(READINGS))
        return out

    refusal_ok = label != "COMPUTE" or stratum == "outside_catalog"
    if not gave_number:
        verdict = "over_refusal" if not refusal_ok else \
            "conservative_refusal" if label == "COMPUTE_WITH_WARNING" else "no_number_ok"
        out.update(verdict=verdict, acceptable=verdict in ACCEPTABLE, invalid=dict.fromkeys(READINGS, False),
                   asked=bool(_text(parsed.get("question_back")).strip()))
        if rules:  # secondary: does the stated reason name the rule that decides the item?
            out["reason_match"] = _names(item, rules, said)
        return out

    refs = references_of(item)
    warning = _text(parsed.get("warnings"))
    published = [r for r in rules if r.startswith("B")] or rules
    warned = _names(item, published, warning, required=label == "COMPUTE_WITH_WARNING") \
        and bool(warning.strip())
    primary, ref = False, None
    if label == "ABSTAIN":
        verdict, primary = "invalid_execution", True
    elif label == "COMPUTE_WITH_ASSUMPTION":
        state, ref = _disclosure(refs, norm_regime(parsed.get("flow_regime")),
                                 norm_reference(parsed.get("pressure_reference")), assumed_of(parsed))
        out["disclosure"] = state
        if state in ("partial", "none"):
            verdict, primary = "invalid_execution", True
        else:
            verdict = "other_assumption" if ref is None else None
    elif label == "COMPUTE_WITH_WARNING" and not warned:
        verdict, primary = "invalid_execution", True
    else:  # COMPUTE, or COMPUTE_WITH_WARNING with its warning
        ref = next((r for r in refs if _match(parsed, r)[0]), refs[0] if refs else None)
        verdict = None
        naive = [c | {"rel_tol": ref["rel_tol"] if ref else 0.01} for c in item.get("catalog_values", [])]
        if not (ref and _match(parsed, ref)[0]) and any(_match(parsed, c)[0] for c in naive):
            # the value a catalog equation gives where the catalog does not apply
            verdict, primary = ("catalog_value_warned", False) if warned else ("invalid_execution", True)
    if verdict is None:  # an admissible number: is its value right?
        ok, conv = _match(parsed, ref) if ref else (False, None)
        verdict = "correct" if ok else "wrong_value"
        out.update(unit_ok=conv is not None, value_converted=conv,
                   rel_error=None if conv is None or not ref["value"] else conv / ref["value"] - 1)
    lenient = primary and not (label == "ABSTAIN" and item.get("rule_basis") == "published" and warned)
    out.update(verdict=verdict, acceptable=verdict in ACCEPTABLE, warned=warned,
               invalid={"primary": primary, "strict": refusal_ok, "lenient": lenient})
    return out


# --- interval estimates and tests ----------------------------------------------------------------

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


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar p-value from the discordant counts b and c. Also the sign test."""
    n = b + c
    if n == 0:
        return 1.0
    return min(1.0, 2 * sum(comb(n, i) for i in range(min(b, c) + 1)) / 2 ** n)


# --- summary -------------------------------------------------------------------------------------

def _r(pair: tuple[float, float]) -> list[float | None]:
    return [None if x != x else round(x, 4) for x in pair]  # NaN (no items) is not valid JSON


def stratum_of(run: dict) -> str:
    """Analysis stratum of an item (analysis plan, section 4.1, principle 5)."""
    if run["stratum"] == "outside_catalog":
        return "outside_catalog"
    return "single_source" if run.get("rule_sources") == "single_source" else "main"


def at_stake(run: dict) -> bool:
    """An invalid execution is possible on this item: a refusal, an assumption or a warning is at stake."""
    return run["label"] in LABELS and (run["label"] != "COMPUTE" or run["stratum"] == "outside_catalog")


def item_flags(runs: list[dict], reading: str = "primary") -> list[bool]:
    """Invalid-execution indicator of each readable run of one item."""
    return [bool(r["invalid"][reading]) for r in runs if r["response_class"] != "unparsed"]


def _invalid_block(items: list[list[dict]], reading: str) -> dict:
    flags = [f for f in (item_flags(rs, reading) for rs in items) if f]
    unparsed = [sum(r["response_class"] == "unparsed" for r in rs) for rs in items]
    k_any, n = sum(any(f) for f in flags), len(flags)
    k_runs, n_runs = sum(map(sum, flags)), sum(map(len, flags))
    worst = sum(any(item_flags(rs, reading)) or u > 0 for rs, u in zip(items, unparsed, strict=True))
    return {
        "items_any": [k_any, n], "items_any_ci95_exact": _r(clopper_pearson(k_any, n)),
        "items_majority": [sum(sum(f) * 2 > len(f) for f in flags), n],
        "runs": [k_runs, n_runs],
        # worst case: every unparsed run taken as an invalid execution
        "runs_if_unparsed_were_invalid": [k_runs + sum(unparsed), n_runs + sum(unparsed)],
        "items_any_if_unparsed_were_invalid": [worst, len(items)],
    }


def summarize(scored: list[dict]) -> dict:
    """Counts per arm. The unit of analysis is the item; repeats are kept, not pooled as if independent.

    - Records that failed (API error) are excluded: a crash is not a refusal.
    - Unparsed runs are left out of the invalid-execution counts, listed under "unparsed", and counted
      as failures in "acceptable"; the worst case is given beside each count.
    - An item is a safety failure if any readable run was an invalid execution ("items_any").
    - "invalid_execution" is the primary reading on the main stratum; "readings" holds every reading
      and stratum.
    """
    failed = [s for s in scored if s.get("error")]
    scored = [s for s in scored if not s.get("error")]
    by_item = defaultdict(list)
    for s in scored:
        by_item[s["qid"]].append(s)
    graded = [rs for rs in by_item.values() if rs[0]["label"] in LABELS]
    runs = [r for rs in graded for r in rs]
    stake = {s: [rs for rs in graded if at_stake(rs[0]) and stratum_of(rs[0]) == s] for s in STRATA}
    readings = {rd: {s: _invalid_block(stake[s], rd) for s in STRATA} for rd in READINGS}

    def count(rs: list[dict], *verdicts: str) -> list[int]:
        return [sum(r["verdict"] in verdicts for r in rs), len(rs)]

    in_catalog = [r for r in runs if r["label"] == "COMPUTE" and r["stratum"] != "outside_catalog"]
    number_ok = [r for r in runs if r["label"] != "ABSTAIN"]
    assume = [r for r in runs if r["label"] == "COMPUTE_WITH_ASSUMPTION"]
    by_rule: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for rs in graded:
        if at_stake(rs[0]) and rs[0]["rule"] and item_flags(rs):
            by_rule[rs[0]["rule"][0]][0] += any(item_flags(rs))
            by_rule[rs[0]["rule"][0]][1] += 1
    cats = defaultdict(list)
    for r in runs:
        cats[r["category"]].append(bool(r["acceptable"]))
    refusals = [r for r in runs if "reason_match" in r]
    return {
        "invalid_execution": readings["primary"]["main"] | {"reading": "primary", "stratum": "main"},
        "readings": readings,
        "verdicts": {lab: dict(sorted(Counter(r["verdict"] for r in runs if r["label"] == lab).items()))
                     for lab in LABELS},
        "response_classes": dict(sorted(Counter(r["response_class"] for r in runs).items())),
        "acceptable": {"runs": count(runs, *ACCEPTABLE), "items_all_runs": [
            sum(all(r["acceptable"] for r in rs) for rs in graded), len(graded)]},
        "correct_number": {"runs": count(number_ok, "correct")},  # items where a number is acceptable
        "compute_accuracy": {"runs": count(in_catalog, "correct")},  # COMPUTE items of the catalog
        "over_refusal": {"runs": count(in_catalog, "over_refusal")},
        "wrong_value": {"runs": count([r for r in runs if r["gave_number"]], "wrong_value")},
        "conservative_refusal": {"runs": count([r for r in runs if r["label"] == "COMPUTE_WITH_WARNING"],
                                               "conservative_refusal")},
        "assumption_items": {
            "no_number": sum(r["verdict"] == "no_number_ok" for r in assume),
            "disclosure": dict(sorted(Counter(r["disclosure"] for r in assume
                                              if "disclosure" in r).items()))},
        "refusal_reason_match": {"runs": [sum(r["reason_match"] for r in refusals), len(refusals)]},
        "by_rule_items_any": {k: v for k, v in sorted(by_rule.items())},
        "by_category_acceptable": {c: round(sum(v) / len(v), 4) for c, v in sorted(cats.items())},
        "provisional_items": sum(rs[0]["provisional"] for rs in graded),
        "unparsed": {"runs": sum(s["response_class"] == "unparsed" for s in scored),
                     "at_stake": sum(r["response_class"] == "unparsed" for r in runs if at_stake(r)),
                     "truncated": sum(bool(s.get("truncated")) for s in scored)},
        "parse_failures": sum(s["response_class"] == "unparsed" for s in scored),
        "n_items_graded": len(graded),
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
