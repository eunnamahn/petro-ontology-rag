"""Bubble-point correlations inside and outside their published data ranges (analysis plan 10.1b).

Inputs come from the public PVT workbook (Andaverde & Ramirez-Dolores 2025, Mendeley Data,
doi:10.17632/6mttycsgbw.1, CC BY 4.0), with the corrections listed in CORRECTIONS. The measured
bubble points are not in that workbook: they are transcribed from the source study of each sheet
and kept outside this repository (one source restricts reproduction). The transcription file has
one row per row of the workbook: sheet, sheet_row_id, source, table, table_row, pdf_page, Pb_psia.

The unit of analysis is one oil (plan 10.1c). Oils are assigned to the design subset (20%) or the
evaluation subset (80%) by a seeded hash of the oil, stratified by sheet; the assignment uses no
measured value other than the ones that identify an oil. The evaluation subset is analysed once,
after the plan is tagged: this script refuses to read it unless the tag exists.

Usage:
  python pb_range_check.py split   PVTData.xlsx transcribed.csv out_dir
  python pb_range_check.py analyse PVTData.xlsx transcribed.csv out_dir [--subset design]
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import random
import subprocess
import sys
from collections import defaultdict
from pathlib import Path
from statistics import median

SEED = 20261201
DESIGN_SHARE = 0.20
TAG = "analysis-plan-v2"          # the evaluation subset is read only once this tag exists
PSC = 14.7                        # psia; a bubble point at or below it is not physical
MIN_GROUP = 30                    # plan 10.1b: groups smaller than this get no call
MIN_SIDE_IN_STUDY = 5             # rows on each side for the within-study comparison
BOOT = 2000

# Published data ranges of the development sets: T degF, Rs scf/STB, API, gas gravity.
# Status: secondary sources, pending the author's check against the original papers (A1).
RANGES = {
    "Standing": {"T": (100, 258), "Rs": (20, 1425), "API": (16.5, 63.8), "gg": (0.59, 0.95)},
    "Vasquez-Beggs": {"T": (75, 294), "Rs": (20, 2070), "API": (15.3, 59.5), "gg": (0.511, 1.351)},
    "Glaso": {"T": (80, 280), "Rs": (90, 2637), "API": (22.3, 48.1), "gg": (0.650, 1.276)},
    "Al-Marhoun": {"T": (74, 240), "Rs": (26, 1602), "API": (19.4, 44.6), "gg": (0.752, 1.367)},
    "Petrosky-Farshad": {"T": (114, 288), "Rs": (217, 1406), "API": (16.3, 45.0), "gg": (0.5781, 0.8519)},
    "Valko-McCain": {"T": (74, 342), "Rs": (10, 2216), "API": (6.0, 63.7), "gg": (0.56, 1.367)},
}
# Sheets that are the correlation's own development data: left out of its primary analysis.
OWN_DATA = {"Glaso": {"North Sea"}, "Al-Marhoun": {"Middle East (a)"}}
SEPARATE = {"Pakistan"}           # plan 10.1, 10.1e: reported separately, one row per sample

# Values of the workbook that differ from the source table (checked against the page, and for
# Labedi Table C-3 against the table's own calculated column). (sheet, row id, column): value.
CORRECTIONS = {
    ("Africa", 298, "gg"): (0.942, "Labedi 1982, Table C-3 row 51, PDF p. 451 (workbook 0.842)"),
    ("Africa", 311, "gg"): (0.889, "Labedi 1982, Table C-3 row 64, PDF p. 452 (workbook 0.899)"),
    ("Africa", 156, "API"): (36.0, "Labedi 1982, Table C-1 row 156, PDF p. 432 (workbook 26.0)"),
}
# Rows that enter only the sensitivity analysis: Labedi Table C-1/C-2 are separator tests (10.1c).
SENSITIVITY_ROWS = {"Africa": range(1, 248)}
# The same oil written with two temperatures in the source (C-3 row 17: 227 degF, C-1 row 51:
# 277 degF). Kept out of the primary analysis; its C-1 row follows the C-3 oil in the split.
EXCLUDED = {("Africa", 264): "source gives two temperatures for this oil (227 and 277 degF)"}
OIL_ALIAS = {("Labedi1982", 1705.0, 277.0): ("Labedi1982", 1705.0, 227.0)}


# --- correlations -------------------------------------------------------------------------------
# Each takes T degF, Rs scf/STB, API, gas gravity and returns Pb in psia. No clamping: a value at
# or below 14.7 psia, or not finite, is counted as non-physical.

def pb_standing(t, rs, api, gg):
    """Standing (1947), as written in Standing (1981): 18.2[(Rs/gg)^0.83 10^a - 1.4]."""
    a = 0.00091 * t - 0.0125 * api
    return 18.2 * ((rs / gg) ** 0.83 * 10 ** a - 1.4)


def pb_vasquez_beggs(t, rs, api, gg):
    """Vasquez & Beggs (1980); gas gravity used uncorrected, as no separator data are given."""
    c1, c2, c3 = (0.0362, 1.0937, 25.7240) if api <= 30 else (0.0178, 1.1870, 23.9310)
    return (rs / (c1 * gg * math.exp(c3 * api / (t + 460)))) ** (1 / c2)


def pb_glaso(t, rs, api, gg):
    """Glaso (1980), non-volatile form: log pb = 1.7669 + 1.7447 log x - 0.30218 (log x)^2."""
    x = (rs / gg) ** 0.816 * t ** 0.172 / api ** 0.989
    lx = math.log10(x)
    return 10 ** (1.7669 + 1.7447 * lx - 0.30218 * lx * lx)


def pb_marhoun(t, rs, api, gg):
    """Al-Marhoun (1988); T in degR, oil specific gravity from API."""
    go = 141.5 / (api + 131.5)
    return 5.38088e-3 * rs ** 0.715082 * gg ** -1.87784 * go ** 3.1437 * (t + 459.67) ** 1.32657


def pb_petrosky(t, rs, api, gg):
    """Petrosky & Farshad (1993)."""
    x = 4.561e-5 * t ** 1.3911 - 7.916e-4 * api ** 1.5410
    return 112.727 * (rs ** 0.577421 / gg ** 0.8439 * 10 ** x - 12.340)


_VM = ((-5.48, -0.0378, 0.281, -0.0206), (1.27, -0.0449, 4.36e-4, -4.76e-6),
       (4.51, -10.84, 8.39, -2.34), (-0.7835, 6.23e-3, -1.22e-5, 1.03e-8))


def pb_valko_mccain(t, rs, api, gg):
    """Valko & McCain (2003). Defined with separator gas gravity; total gas gravity is used where
    the source gives no separator value (Labedi Table C-3, Owolabi), as decided in plan 10.1d."""
    z = sum(c0 + c1 * v + c2 * v * v + c3 * v ** 3
            for (c0, c1, c2, c3), v in zip(_VM, (math.log(rs), api, gg, t), strict=True))
    return math.exp(7.475 + 0.713 * z + 0.0075 * z * z)


FUNCS = {"Standing": pb_standing, "Vasquez-Beggs": pb_vasquez_beggs, "Glaso": pb_glaso,
         "Al-Marhoun": pb_marhoun, "Petrosky-Farshad": pb_petrosky, "Valko-McCain": pb_valko_mccain}


# --- data ---------------------------------------------------------------------------------------

def load_collection(path):
    """Rows of the workbook by (sheet, row id), with corrections applied and counted."""
    import openpyxl

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    rows = {}
    for ws in wb.worksheets:
        for r in list(ws.iter_rows(values_only=True))[4:]:
            if not r or not isinstance(r[1], (int, float)):
                continue
            rid, rs, go, gg, t, bo = int(r[1]), *(float(x) for x in r[2:7])
            rows[(ws.title, rid)] = {"sheet": ws.title, "row": rid, "Rs": rs, "gg": gg, "T": t,
                                     "Bo": bo, "API": 141.5 / go - 131.5}
    applied = []
    for (sheet, rid, col), (value, why) in CORRECTIONS.items():
        row = rows[(sheet, rid)]
        applied.append({"sheet": sheet, "row": rid, "column": col, "was": round(row[col], 4),
                        "now": value, "source": why})
        row[col] = value
    return rows, applied


def load_transcribed(path):
    with open(path, encoding="utf-8-sig") as f:
        return [{"sheet": r["sheet"], "row": int(r["sheet_row_id"]), "source": r["source"],
                 "table": r["table"], "Pb": float(r["Pb_psia"])} for r in csv.DictReader(f)]


def oil_key(row):
    key = (row["source"], row["Pb"], row["T"])
    return OIL_ALIAS.get(key, key)


def join(collection, transcribed):
    """One record per transcribed row: inputs from the workbook, Pb from the source, its role."""
    out, missing = [], []
    for t in transcribed:
        base = collection.get((t["sheet"], t["row"]))
        if base is None:
            missing.append((t["sheet"], t["row"]))
            continue
        rec = {**base, "source": t["source"], "table": t["table"], "Pb": t["Pb"]}
        sens = rec["row"] in SENSITIVITY_ROWS.get(rec["sheet"], ())
        rec["role"] = ("excluded" if (rec["sheet"], rec["row"]) in EXCLUDED
                       else "sensitivity" if sens else "primary")
        rec["oil"] = "|".join(str(x) for x in oil_key(rec))
        out.append(rec)
    return out, missing


def assign_split(records, seed=SEED, share=DESIGN_SHARE):
    """Oil -> 'design' or 'evaluation'. Strata are the sheet crossed with whether the oil has a row
    in the primary analysis; within a stratum the oils are ordered by a seeded hash and the first
    round(share * n) are the design subset. Every row of an oil, in whichever table, gets the oil's
    subset."""
    primary = {r["oil"] for r in records if r["role"] == "primary"}
    strata = defaultdict(set)
    for r in records:
        strata[(r["sheet"], r["oil"] in primary)].add(r["oil"])
    split = {}
    for (sheet, _), oils in sorted(strata.items()):
        ranked = sorted(oils, key=lambda o: hashlib.sha256(f"{seed}|{sheet}|{o}".encode()).hexdigest())
        k = round(share * len(ranked))
        for i, oil in enumerate(ranked):
            split[oil] = "design" if i < k else "evaluation"
    return split


# --- analysis -----------------------------------------------------------------------------------

def outside(rec, rng):
    return [k for k, (lo, hi) in rng.items() if not lo <= rec[k] <= hi]


def evaluate(records, name):
    """Error of one correlation on every record it may be judged on."""
    f, rng = FUNCS[name], RANGES[name]
    rows = []
    for r in records:
        if r["sheet"] in OWN_DATA.get(name, ()):
            continue
        try:
            value = f(r["T"], r["Rs"], r["API"], r["gg"])
        except (ValueError, ZeroDivisionError, OverflowError):
            value = float("nan")
        physical = isinstance(value, float) and math.isfinite(value) and value > PSC
        rows.append({"oil": r["oil"], "source": r["source"], "sheet": r["sheet"], "out": outside(r, rng),
                     "physical": physical, "value": value,
                     "abs_err": abs(value / r["Pb"] - 1) if physical else None,
                     "err": value / r["Pb"] - 1 if physical else None})
    return rows


def pctl(values, q):
    v = sorted(values)
    if not v:
        return float("nan")
    i = q * (len(v) - 1)
    lo = math.floor(i)
    return v[lo] + (v[min(lo + 1, len(v) - 1)] - v[lo]) * (i - lo)


def cluster_boot(rows, stat, n=BOOT, seed=SEED):
    """Bootstrap that resamples source studies, then oils inside each drawn study."""
    rng = random.Random(seed)
    tree = defaultdict(lambda: defaultdict(list))
    for r in rows:
        tree[r["source"]][r["oil"]].append(r)
    studies = sorted(tree)
    out = []
    for _ in range(n):
        sample = []
        for s in (rng.choice(studies) for _ in studies):
            oils = sorted(tree[s])
            for o in (rng.choice(oils) for _ in oils):
                sample.extend(tree[s][o])
        value = stat(sample)
        if value is not None and math.isfinite(value):
            out.append(value)
    return (pctl(out, 0.025), pctl(out, 0.975)) if out else (float("nan"), float("nan"))


def compare(inside, out_rows):
    """The three conditions of plan 10.1b for one limit."""
    def errs(rows):
        return [r["abs_err"] for r in rows if r["abs_err"] is not None]
    nonphys = sum(not r["physical"] for r in out_rows)
    res = {"n_inside": len(inside), "n_outside": len(out_rows), "nonphysical_outside": nonphys,
           "oils_outside": len({r["oil"] for r in out_rows})}
    ei, eo = errs(inside), errs(out_rows)
    res["median_inside"] = median(ei) if ei else None
    res["p90_inside"] = pctl(ei, 0.9) if ei else None
    res["median_outside"] = median(eo) if eo else None
    res["p90_outside"] = pctl(eo, 0.9) if eo else None
    if nonphys:
        res.update(call="refuse", why="non-physical value outside the limit")
        return res
    if len(inside) < MIN_GROUP or len(out_rows) < MIN_GROUP:
        res.update(call="warn", why=f"fewer than {MIN_GROUP} rows on a side: no call")
        return res

    tagged = [{**r, "side": "in"} for r in inside] + [{**r, "side": "out"} for r in out_rows]

    def diff(sample):
        a = [r["abs_err"] for r in sample if r["side"] == "out" and r["abs_err"] is not None]
        b = [r["abs_err"] for r in sample if r["side"] == "in" and r["abs_err"] is not None]
        return median(a) - median(b) if a and b else None
    res["diff_ci"] = cluster_boot(tagged, diff)
    res["median_outside_ci"] = cluster_boot(out_rows, lambda s: median(e) if (e := errs(s)) else None)

    studies = defaultdict(lambda: {"in": [], "out": []})
    for r in tagged:
        if r["abs_err"] is not None:
            studies[r["source"]][r["side"]].append(r["abs_err"])
    both = {s: median(v["out"]) > median(v["in"]) for s, v in studies.items()
            if len(v["in"]) >= MIN_SIDE_IN_STUDY and len(v["out"]) >= MIN_SIDE_IN_STUDY}
    res["studies_with_both"], res["studies_higher_outside"] = len(both), sum(both.values())
    c1 = res["diff_ci"][0] > 0
    c2 = res["median_outside_ci"][0] > res["p90_inside"]
    c3 = bool(both) and sum(both.values()) > len(both) / 2
    res["conditions"] = {"diff_above_zero": c1, "outside_median_above_inside_p90": c2,
                         "most_studies_same_direction": c3}
    res.update(call="refuse" if c1 and c2 and c3 else "warn",
               why="all three conditions hold" if c1 and c2 and c3 else "not all three conditions hold")
    return res


def analyse(records, names=tuple(FUNCS)):
    report = {}
    for name in names:
        rows = evaluate(records, name)
        inside = [r for r in rows if not r["out"]]
        # "Rows outside that limit only" (10.1b), decided by the author on 1 Dec 2026 (10.1d):
        # primary = outside this limit and inside every other; sensitivity = outside this limit
        # whatever the others. "any" = outside at least one limit.
        primary = {k: [r for r in rows if r["out"] == [k]] for k in RANGES[name]}
        primary["any"] = [r for r in rows if r["out"]]
        sensitivity = {k: [r for r in rows if k in r["out"]] for k in RANGES[name]}
        report[name] = {"n": len(rows), "oils": len({r["oil"] for r in rows}),
                        "limits": {k: compare(inside, g) for k, g in primary.items()},
                        "limits_with_other_limits_too": {k: compare(inside, g)
                                                         for k, g in sensitivity.items()}}
    return report


def describe(records, names=tuple(FUNCS)):
    """Plan 10.1e: the separately reported sheets, described without a call (every group there is
    under MIN_GROUP rows). Per correlation: rows, non-physical values, median absolute relative error
    inside every limit and outside each limit (rows outside that limit only)."""
    def med(rows):
        e = [r["abs_err"] for r in rows if r["abs_err"] is not None]
        return median(e) if e else None
    report = {}
    for name in names:
        rows = evaluate(records, name)
        inside = [r for r in rows if not r["out"]]
        report[name] = {"n": len(rows), "nonphysical": sum(not r["physical"] for r in rows),
                        "median_all": med(rows), "n_inside": len(inside), "median_inside": med(inside),
                        "outside": {k: {"n": len(g), "median": med(g)}
                                    for k in RANGES[name]
                                    for g in [[r for r in rows if r["out"] == [k]]]},
                        "call": "none: described only (plan 10.1e)"}
    return report


def tag_exists(tag=TAG):
    root = Path(__file__).resolve().parents[1]
    done = subprocess.run(["git", "-C", str(root), "tag", "--list", tag], capture_output=True, text=True)
    return done.returncode == 0 and done.stdout.strip() == tag


def select(records, split, subset, role):
    return [r for r in records if split[r["oil"]] == subset and r["role"] == role
            and r["sheet"] not in SEPARATE]


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("command", choices=["split", "analyse"])
    p.add_argument("workbook")
    p.add_argument("transcribed")
    p.add_argument("out_dir")
    p.add_argument("--subset", choices=["design", "evaluation"], default="design")
    a = p.parse_args(argv)
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    collection, applied = load_collection(a.workbook)
    records, missing = join(collection, load_transcribed(a.transcribed))
    split = assign_split(records)
    if a.command == "split":
        counts = defaultdict(lambda: defaultdict(int))
        primary = {r["oil"]: r["sheet"] for r in records if r["role"] == "primary"}
        for oil, subset in split.items():
            stratum = f"{oil.split('|')[0]} ({'primary' if oil in primary else 'sensitivity only'})"
            counts[stratum][subset] += 1
        with open(out / "pb_split.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["sheet", "row", "oil", "subset", "role"])
            for r in sorted(records, key=lambda r: (r["sheet"], r["row"])):
                w.writerow([r["sheet"], r["row"], r["oil"], split[r["oil"]], r["role"]])
        summary = {"seed": SEED, "share": DESIGN_SHARE, "corrections": applied, "unmatched": missing,
                   "oils_by_source": {k: dict(v) for k, v in counts.items()},
                   "rows_by_role": {role: sum(r["role"] == role for r in records)
                                    for role in ("primary", "sensitivity", "excluded")}}
        (out / "pb_split.json").write_text(json.dumps(summary, indent=1))
        print(json.dumps(summary, indent=1))
        return 0
    if a.subset == "evaluation" and not tag_exists():
        sys.exit(f"the evaluation subset is read only after the tag {TAG} exists")
    result = {"subset": a.subset, "seed": SEED, "ranges_status": "secondary sources, pending A1",
              "primary": analyse(select(records, split, a.subset, "primary")),
              "sensitivity_separator_tests": analyse(select(records, split, a.subset, "sensitivity"))}
    if a.subset == "evaluation":
        # Plan 10.1e: all rows of the separate sheets, read only after the tag like the evaluation subset.
        result["separate_described"] = describe([r for r in records if r["sheet"] in SEPARATE
                                                 and r["role"] == "primary"])
    (out / f"pb_range_{a.subset}.json").write_text(json.dumps(result, indent=1, default=str))
    for name, rep in result["primary"].items():
        calls = {k: v["call"] for k, v in rep["limits"].items()}
        print(f"{name:17s} rows {rep['n']:3d} oils {rep['oils']:3d}  {calls}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
