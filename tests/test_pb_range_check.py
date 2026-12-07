"""Bubble-point range check (analysis plan 10.1b): correlations, split, decision rule, guard."""
import importlib.util
import math
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "pb_range_check", Path(__file__).resolve().parents[1] / "scripts" / "pb_range_check.py")
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)

# synthetic inputs only: T degF, Rs scf/STB, API, gas gravity
CASES = [(180, 500, 35.0, 0.85), (220, 1200, 40.0, 0.75), (130, 150, 28.0, 1.05), (260, 2000, 45.0, 0.70)]


@pytest.mark.parametrize("t,rs,api,gg", CASES)
def test_standing_and_valko_mccain_match_pyrestoolbox(t, rs, api, gg):
    oil = pytest.importorskip("pyrestoolbox.oil")
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        stan = oil.oil_pbub(api=api, degf=t, rsb=rs, sg_g=gg, pbmethod=oil.pb_method.STAN)
        vm = oil.oil_pbub(api=api, degf=t, rsb=rs, sg_sp=gg, pbmethod=oil.pb_method.VALMC)
    assert M.pb_standing(t, rs, api, gg) == pytest.approx(stan, rel=1e-9)
    assert M.pb_valko_mccain(t, rs, api, gg) == pytest.approx(vm, rel=1e-9)


@pytest.mark.parametrize("t,rs,api,gg", CASES)
def test_vasquez_beggs_and_petrosky_match_their_other_printed_forms(t, rs, api, gg):
    # the forms of Ahmed's handbook (as coded in the public pvt-workbench repository)
    c1, c2, c3 = (27.624, 0.914328, 11.172) if api <= 30 else (56.18, 0.84246, 10.393)
    vb = ((c1 * rs / gg) * 10 ** (-c3 * api / (t + 460))) ** c2
    x = 7.916e-4 * api ** 1.5410 - 4.561e-5 * t ** 1.3911
    pf = 112.727 * rs ** 0.577421 / (gg ** 0.8439 * 10 ** x) - 1391.051
    assert M.pb_vasquez_beggs(t, rs, api, gg) == pytest.approx(vb, rel=1e-4)
    assert M.pb_petrosky(t, rs, api, gg) == pytest.approx(pf, abs=0.01)  # 112.727 x 12.340 = 1391.0512


def test_glaso_and_marhoun_written_as_printed():
    t, rs, api, gg = CASES[0]
    x = (rs / gg) ** 0.816 * t ** 0.172 * api ** -0.989
    assert M.pb_glaso(t, rs, api, gg) == pytest.approx(
        10 ** (1.7669 + 1.7447 * math.log10(x) - 0.30218 * math.log10(x) ** 2))
    go = 141.5 / (api + 131.5)
    assert M.pb_marhoun(t, rs, api, gg) == pytest.approx(
        5.38088e-3 * rs ** 0.715082 * gg ** -1.87784 * go ** 3.1437 * (t + 459.67) ** 1.32657)


def test_no_value_is_clamped_so_a_negative_one_is_counted_as_non_physical():
    assert M.pb_petrosky(150, 15, 40, 1.3) < M.PSC
    rec = {"oil": "a", "source": "s", "sheet": "x", "T": 150, "Rs": 15, "API": 40, "gg": 1.3, "Pb": 100}
    (row,) = M.evaluate([rec], "Petrosky-Farshad")
    assert not row["physical"] and row["abs_err"] is None and row["out"] == ["Rs", "gg"]


def records(n_oils, sheet="S", rows_per_oil=1, role="primary"):
    return [{"sheet": sheet, "row": i * rows_per_oil + j, "oil": f"{sheet}|{i}", "role": role}
            for i in range(n_oils) for j in range(rows_per_oil)]


def test_split_is_seeded_stratified_and_keeps_an_oil_together():
    recs = records(84, "A", rows_per_oil=2) + records(24, "B") + records(33, "A", role="sensitivity")
    for r in recs[-33:]:
        r["oil"] = "A|s" + r["oil"]
    split = M.assign_split(recs)
    assert split == M.assign_split(list(reversed(recs)))           # order does not matter
    count = lambda pre: sum(v == "design" for k, v in split.items() if k.startswith(pre))  # noqa: E731
    assert count("B|") == 5 and count("A|s") == 7                 # round(0.2 n) in each stratum
    assert sum(v == "design" for k, v in split.items() if k.startswith("A|") and "s" not in k) == 17
    assert M.assign_split(recs, seed=1) != split


def test_the_alias_puts_both_temperatures_of_one_oil_together():
    a = {"source": "Labedi1982", "Pb": 1705.0, "T": 277.0}
    b = {"source": "Labedi1982", "Pb": 1705.0, "T": 227.0}
    assert M.oil_key(a) == M.oil_key(b)


def fake(n, err, source="s", out=None, physical=True):
    return [{"oil": f"{source}{err}{i}", "source": source, "sheet": "x", "out": out or [],
             "physical": physical, "abs_err": err + 0.001 * i if physical else None} for i in range(n)]


def test_decision_rule():
    inside = fake(40, 0.05, "a") + fake(40, 0.05, "b") + fake(40, 0.05, "c")
    far = fake(20, 0.60, "a", ["T"]) + fake(20, 0.60, "b", ["T"]) + fake(20, 0.60, "c", ["T"])
    assert M.compare(inside, far)["call"] == "refuse"
    near = fake(20, 0.07, "a", ["T"]) + fake(20, 0.07, "b", ["T"]) + fake(20, 0.07, "c", ["T"])
    res = M.compare(inside, near)
    assert res["call"] == "warn" and res["conditions"]["diff_above_zero"]
    assert not res["conditions"]["outside_median_above_inside_p90"]
    assert M.compare(inside, fake(10, 0.9, "a", ["T"]))["why"].startswith("fewer than 30")
    assert M.compare(inside, fake(3, 0, "a", ["T"], physical=False))["call"] == "refuse"


def test_the_evaluation_subset_needs_the_tag(tmp_path, monkeypatch):
    monkeypatch.setattr(M, "tag_exists", lambda tag=M.TAG: False)
    monkeypatch.setattr(M, "load_collection", lambda path: ({}, []))
    monkeypatch.setattr(M, "load_transcribed", lambda path: [])
    with pytest.raises(SystemExit, match="only after the tag"):
        M.main(["analyse", "w.xlsx", "t.csv", str(tmp_path), "--subset", "evaluation"])


def test_corrections_name_their_source_page():
    for (_, _, col), (_, why) in M.CORRECTIONS.items():
        assert col in {"gg", "API"} and "Labedi 1982, Table C-" in why and "PDF p." in why


def test_a_single_limit_group_holds_rows_outside_that_limit_only():
    base = {"source": "s", "sheet": "x", "Pb": 2000.0}
    recs = [{**base, "oil": "in", "T": 180, "Rs": 500, "API": 35, "gg": 0.85},
            {**base, "oil": "gg", "T": 180, "Rs": 500, "API": 35, "gg": 1.30},
            {**base, "oil": "both", "T": 180, "Rs": 15, "API": 35, "gg": 1.30}]
    rep = M.analyse(recs, names=("Petrosky-Farshad",))["Petrosky-Farshad"]
    assert rep["limits"]["gg"]["n_outside"] == 1                      # primary: gg only
    assert rep["limits_with_other_limits_too"]["gg"]["n_outside"] == 2
    assert rep["limits"]["any"]["n_outside"] == 2


def test_the_separate_sheet_is_described_without_a_call():
    base = {"source": "s", "sheet": "Pakistan", "Pb": 2000.0}
    recs = [{**base, "oil": "in", "T": 180, "Rs": 500, "API": 35, "gg": 0.85},
            {**base, "oil": "gg", "T": 180, "Rs": 500, "API": 35, "gg": 1.30},
            {**base, "oil": "both", "T": 180, "Rs": 15, "API": 35, "gg": 1.30}]
    rep = M.describe(recs, names=("Petrosky-Farshad",))["Petrosky-Farshad"]
    assert rep["n"] == 3 and rep["n_inside"] == 1
    assert rep["outside"]["gg"]["n"] == 1                               # rows outside that limit only
    assert rep["call"].startswith("none")
    assert "limits" not in rep                                           # no refuse/warn call
