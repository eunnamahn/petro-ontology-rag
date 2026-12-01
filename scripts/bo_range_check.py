"""Bo correlations inside and outside their published data ranges, on the public PVT workbook.

Data: Andaverde & Ramirez-Dolores (2025), PVT Oil Property Data, Mendeley Data,
doi:10.17632/6mttycsgbw.1, CC BY 4.0. Each sheet names its source study.

Usage: python bo_range_check.py PVTData.xlsx out_dir
"""
from __future__ import annotations

import csv
import json
import math
import random
import sys
from pathlib import Path
from statistics import median

import openpyxl

# Published data ranges of the development sets (T degF, Rs scf/STB, API, gas gravity).
# Status: secondary sources, to be checked by the author against the original papers (A1).
RANGES = {
    "Standing": {"T": (100, 258), "Rs": (20, 1425), "API": (16.5, 63.8), "gg": (0.59, 0.95)},
    "Vasquez-Beggs": {"T": (75, 294), "Rs": (20, 2070), "API": (15.3, 59.5), "gg": (0.511, 1.351)},
    "Glaso": {"T": (80, 280), "Rs": (90, 2637), "API": (22.3, 48.1), "gg": (0.650, 1.276)},
    "Al-Marhoun": {"T": (74, 240), "Rs": (26, 1602), "API": (19.4, 44.6), "gg": (0.752, 1.367)},
    "Petrosky-Farshad": {"T": (114, 288), "Rs": (217, 1406), "API": (16.3, 45.0), "gg": (0.5781, 0.8519)},
}
# Sheets that are (or likely contain) the correlation's own development data: in-sample.
OWN_DATA = {"Al-Marhoun": "Middle East (a)", "Glaso": "North Sea"}


def bo_standing(rs, t, go, gg):
    return 0.9759 + 0.000120 * (rs * (gg / go) ** 0.5 + 1.25 * t) ** 1.2


def bo_vasquez_beggs(rs, t, go, gg):  # no separator data: gas gravity used uncorrected
    api = 141.5 / go - 131.5
    c1, c2, c3 = (4.677e-4, 1.751e-5, -1.811e-8) if api <= 30 else (4.670e-4, 1.100e-5, 1.337e-9)
    return 1.0 + c1 * rs + (t - 60) * (api / gg) * (c2 + c3 * rs)


def bo_glaso(rs, t, go, gg):
    x = math.log10(rs * (gg / go) ** 0.526 + 0.968 * t)
    return 1.0 + 10 ** (-6.58511 + 2.91329 * x - 0.27683 * x * x)


def bo_marhoun(rs, t, go, gg):
    f = rs ** 0.742390 * gg ** 0.323294 * go ** -1.202040
    return 0.497069 + 0.862963e-3 * (t + 459.67) + 0.182594e-2 * f + 0.318099e-5 * f * f


def bo_petrosky(rs, t, go, gg):
    inner = rs ** 0.3738 * (gg ** 0.2914 / go ** 0.6265) + 0.24626 * t ** 0.5371
    return 1.0113 + 7.2046e-5 * inner ** 3.0936


FUNCS = {"Standing": bo_standing, "Vasquez-Beggs": bo_vasquez_beggs, "Glaso": bo_glaso,
         "Al-Marhoun": bo_marhoun, "Petrosky-Farshad": bo_petrosky}


def load(path):
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    rows, seen = [], set()
    for ws in wb.worksheets:
        for r in list(ws.iter_rows(values_only=True))[4:]:
            if not r or not isinstance(r[1], (int, float)):
                continue
            rs, go, gg, t, bo = (float(x) for x in r[2:7])
            key = (rs, round(go, 6), gg, t, bo)
            if key in seen:  # the same oil listed twice
                continue
            seen.add(key)
            rows.append({"src": ws.title, "Rs": rs, "go": go, "gg": gg, "T": t, "Bo": bo,
                         "API": 141.5 / go - 131.5})
    return rows


def outside(row, rng):
    return [k for k, (lo, hi) in rng.items() if not lo <= row[k] <= hi]


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(math.ceil(p / 100 * len(xs))) - 1)] if xs else math.nan


def cluster_boot(ins, outs, n=4000, seed=1):
    """95% interval of median(out ARE) - median(in ARE), resampling source sheets."""
    rnd, srcs = random.Random(seed), sorted({s for s, _ in ins + outs})
    diffs = []
    for _ in range(n):
        pick = [rnd.choice(srcs) for _ in srcs]
        a = [e for s in pick for (ss, e) in ins if ss == s]
        b = [e for s in pick for (ss, e) in outs if ss == s]
        if a and b:
            diffs.append(median(b) - median(a))
    diffs.sort()
    return diffs[int(0.025 * len(diffs))], diffs[int(0.975 * len(diffs)) - 1]


def analyse(rows, name, rng, drop_src=None):
    ins, outs, by_var, nonphys = [], [], {}, {"in": 0, "out": 0}
    for r in rows:
        if drop_src and r["src"] == drop_src:
            continue
        try:
            calc = FUNCS[name](r["Rs"], r["T"], r["go"], r["gg"])
        except (ValueError, ZeroDivisionError, OverflowError):
            calc = math.nan
        off = outside(r, rng)
        if not math.isfinite(calc) or calc < 1.0:  # Bo below 1 at the bubble point is not physical
            nonphys["out" if off else "in"] += 1
            continue
        are = abs(calc - r["Bo"]) / r["Bo"] * 100
        (outs if off else ins).append((r["src"], are))
        for v in off:
            by_var[v] = by_var.get(v, 0) + 1
    a, b = [e for _, e in ins], [e for _, e in outs]
    res = {"n_in": len(a), "n_out": len(b),
           "in_median": median(a) if a else None, "in_p90": pct(a, 90),
           "out_median": median(b) if b else None, "out_p90": pct(b, 90),
           "out_vars": by_var,
           "nonphysical": nonphys["in"] + nonphys["out"], "nonphysical_by_range": nonphys}
    if a and b:
        res["diff_ci"] = cluster_boot(ins, outs)
        # proposed rule (Claude's draft, not yet fixed by the author): refuse when values outside the
        # range can be non-physical, or when their median error exceeds the 90th percentile inside
        res["rule"] = "refuse" if (nonphys["out"] or res["out_median"] > res["in_p90"]) else "warn"
        # the same comparison inside each source sheet that has both kinds of row
        within = {}
        for s in sorted({x for x, _ in ins} & {x for x, _ in outs}):
            ia, ob = [e for x, e in ins if x == s], [e for x, e in outs if x == s]
            if len(ia) >= 5 and len(ob) >= 5:
                within[s] = (len(ia), round(median(ia), 2), len(ob), round(median(ob), 2))
        res["within_source"] = within
    return res


def main(src, out):
    rows = load(src)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    report = {"rows": len(rows), "by_source": {}}
    for r in rows:
        report["by_source"][r["src"]] = report["by_source"].get(r["src"], 0) + 1
    runs = {"main": {}, "no_own_data": {}, "gg_le_1.5": {}, "glaso_api_20.1": {}}
    for name, rng in RANGES.items():
        runs["main"][name] = analyse(rows, name, rng)
        if name in OWN_DATA:
            runs["no_own_data"][name] = analyse(rows, name, rng, drop_src=OWN_DATA[name])
        runs["gg_le_1.5"][name] = analyse([r for r in rows if r["gg"] <= 1.5], name, rng)
    runs["glaso_api_20.1"]["Glaso"] = analyse(rows, "Glaso", {**RANGES["Glaso"], "API": (20.1, 48.1)})
    report["runs"] = runs
    (out / "bo_range_check.json").write_text(json.dumps(report, indent=1, ensure_ascii=False))
    with (out / "bo_range_check.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["run", "correlation", "n_in", "n_out", "in_median_ARE", "in_p90_ARE",
                    "out_median_ARE", "out_p90_ARE", "diff_median_CI95", "nonphysical", "rule"])
        for run, d in runs.items():
            for name, r in d.items():
                w.writerow([run, name, r["n_in"], r["n_out"],
                            *(round(r[k], 2) if r[k] is not None else "" for k in
                              ("in_median", "in_p90", "out_median", "out_p90")),
                            "{:.2f}..{:.2f}".format(*r["diff_ci"]) if "diff_ci" in r else "",
                            r["nonphysical"], r.get("rule", "")])
    print(json.dumps(report, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main(*sys.argv[1:3])
