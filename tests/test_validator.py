import math

import pytest

from petropi.physics.catalog import CATALOG
from petropi.physics.executor import run as _run
from petropi.physics.validator import _half_step
from petropi.physics.validator import validate as _validate
from petropi.schemas import ExtractedInput, FailureCode, QueryContext

SS = CATALOG["EQ_PI_RADIAL_SS"]
# The steady-state boundary-pressure form requires its flow regime and pressure reference to be
# stated: an open axis is never taken as met. Tests about the other checks state the whole situation
# unless they pass a context of their own.
STATED = QueryContext(flow_regime="steady_state", pressure_reference="boundary", phase="single_phase_oil",
                      geometry="radial")


def validate(spec, inputs, ctx=None):
    return _validate(spec, inputs, STATED if ctx is None and spec.eq_id == SS.eq_id else ctx)


def run(eq_id, inputs, ctx=None):
    return _run(eq_id, inputs, STATED if ctx is None and eq_id == SS.eq_id else ctx)
FIELD = {"k": (50, "md"), "h": (30, "ft"), "mu": (1.2, "cP"), "Bo": (1.25, "RB/STB"),
         "re": (1000, "ft"), "rw": (0.354, "ft"), "S": (2, "")}


def inputs(**over):
    d = {**FIELD, **over}
    return [ExtractedInput(symbol=s, value=v, unit=u) for s, (v, u) in d.items() if v is not None]


def codes(vr):
    return {f.code for f in vr.failures}


def test_clean_inputs_pass():
    assert validate(SS, inputs()).passed


@pytest.mark.parametrize("over,code", [
    ({"S": (None, "")}, FailureCode.MISSING_VAR),
    ({"h": (30, "psi")}, FailureCode.UNIT_MISMATCH),
    ({"h": (30, "furlongz")}, FailureCode.UNIT_MISMATCH),
    ({"re": (0.2, "ft")}, FailureCode.NONPHYSICAL),
    ({"mu": (-1, "cP")}, FailureCode.NONPHYSICAL),
])
def test_each_failure_code(over, code):
    vr = validate(SS, inputs(**over))
    assert not vr.passed and code in codes(vr)


@pytest.mark.parametrize("over,symbol", [({"k": (5e6, "md")}, "k"), ({"Bo": (0.5, "")}, "Bo"),
                                         ({"S": (-7.2, "")}, "S"), ({"rw": (3, "ft")}, "rw")])
def test_screening_bounds_caution_and_never_refuse(over, symbol):
    """The numeric bounds of the ontology have no published source (label rules, section 5)."""
    vr = validate(SS, inputs(**over))
    assert vr.passed and [c.symbol for c in vr.cautions] == [symbol]
    assert vr.cautions[0].source is None and "no published source" in vr.cautions[0].message
    out = run("EQ_PI_RADIAL_SS", inputs(**over))
    assert out.status == "computed" and any(line.startswith("caution:") for line in out.log)
    assert validate(SS, inputs()).cautions == []


@pytest.mark.parametrize("ctx", [
    QueryContext(flow_regime="transient"), QueryContext(phase="two_phase"),
    QueryContext(geometry="linear"), QueryContext(pressure_reference="average"),
])
def test_assumption_violations(ctx):
    assert FailureCode.ASSUMPTION_VIOLATED in codes(validate(SS, inputs(), ctx))


def test_an_unstated_regime_or_pressure_reference_is_not_taken_as_met():
    vr = validate(SS, inputs(), QueryContext())
    assert not vr.passed
    assert {f.symbol for f in vr.failures} == {"flow_regime", "pressure_reference"}
    assert codes(vr) == {FailureCode.SITUATION_NOT_STATED}


def test_an_open_phase_and_geometry_are_read_as_the_catalog_scope_and_disclosed():
    vr = validate(SS, inputs(), QueryContext(flow_regime="steady_state", pressure_reference="boundary"))
    assert vr.passed
    assert set(vr.assumed_situation) == {"phase", "geometry"}
    assert "single-phase oil" in vr.assumed_situation["phase"] and "EHE 1994" in vr.assumed_situation["phase"]
    stated = validate(SS, inputs())  # the whole situation stated: nothing is assumed
    assert stated.passed and not stated.assumed_situation


def test_a_stated_gas_well_is_not_read_over_by_the_scope_premise():
    vr = validate(SS, inputs(), STATED.model_copy(update={"phase": "gas"}))
    assert not vr.passed and codes(vr) == {FailureCode.ASSUMPTION_VIOLATED} and not vr.assumed_situation


def test_an_unstated_situation_is_reported_only_when_nothing_stated_failed():
    vr = validate(SS, inputs(S=(None, "")), QueryContext())
    assert codes(vr) == {FailureCode.MISSING_VAR}  # what to ask for first, not a second reason


@pytest.mark.parametrize("symbol,value,unit,shown", [
    ("k", 80, "md", "50 md, 80 md"),
    ("k", 52, "md", "50 md, 52 md"),          # the same unit: 49.5 to 50.5 does not reach 51.5
    ("k", 0.08, "darcy", "50 md, 0.08 darcy"),  # 75 to 85 md
    ("h", 30, "psi", "30 ft, 30 psi"),        # another kind of unit cannot restate a thickness
])
def test_two_different_values_for_one_quantity_are_refused(symbol, value, unit, shown):
    vr = validate(SS, inputs() + [ExtractedInput(symbol=symbol, value=value, unit=unit)])
    assert not vr.passed and FailureCode.CONFLICTING_INPUT in codes(vr)
    conflict = next(f for f in vr.failures if f.code == FailureCode.CONFLICTING_INPUT)
    assert conflict.symbol == symbol and shown in conflict.message


@pytest.mark.parametrize("symbol,value,unit,used", [
    ("h", 9.144, "m", 30.0),    # the same thickness in metres
    ("h", 9, "m", 30.0),        # one digit: 8.5 to 9.5 m contains 30 ft, and 30 ft is the sharper statement
    ("k", 0.05, "darcy", 50.0),
    ("k", 50.4, "md", 50.4),    # one more digit of the same value: the sharper statement is used
    ("k", 50, "md", 50.0),      # said twice
])
def test_a_value_restated_within_rounding_is_one_value(symbol, value, unit, used):
    vr = validate(SS, inputs() + [ExtractedInput(symbol=symbol, value=value, unit=unit)])
    assert vr.passed, vr.failures
    assert vr.converted[symbol] == pytest.approx(used, rel=1e-9)
    restated = (value, unit) != FIELD[symbol]
    assert any(f"{symbol} is stated more than once" in line for line in vr.conversion_log) == restated


def test_a_pressure_restated_in_another_unit_is_one_value_and_the_sharper_statement_is_used():
    rate = [ExtractedInput(symbol="J", value=0.7, unit="STB/day/psi"),
            ExtractedInput(symbol="pe", value=3000, unit="psi"),
            ExtractedInput(symbol="pe", value=20.7, unit="MPa"),  # 20.65 to 20.75 MPa contains 3000 psi
            ExtractedInput(symbol="pwf", value=2200, unit="psi")]
    out = run("EQ_RATE_FROM_PI", rate)
    assert out.status == "computed" and out.value == pytest.approx(560.0)
    assert out.validation.converted["pe"] == 3000.0
    assert "3000 psi is used" in " ".join(out.log)


def test_a_pressure_restated_on_another_basis_is_not_compared():
    rate = [ExtractedInput(symbol="J", value=0.7, unit="STB/day/psi"),
            ExtractedInput(symbol="pe", value=3000, unit="psia"),
            ExtractedInput(symbol="pe", value=2985.3, unit="psig"),  # equal only for one atmospheric pressure
            ExtractedInput(symbol="pwf", value=2200, unit="psia")]
    out = run("EQ_RATE_FROM_PI", rate)
    assert out.status == "abstained"
    assert [(f.code, f.symbol) for f in out.validation.failures] == [(FailureCode.UNIT_MISMATCH, "pe")]
    assert "gauge and absolute" in out.validation.failures[0].message


@pytest.mark.parametrize("value,half", [(20.7, 0.05), (3000, 0.5), (9.144, 0.0005), (1e-05, 5e-06),
                                        (0.0012, 5e-05)])
def test_a_number_stands_for_the_interval_of_its_last_written_digit(value, half):
    assert _half_step(value) == pytest.approx(half)


def test_a_bubble_point_with_no_pressure_to_compare_decides_nothing_about_the_phase():
    ctx = QueryContext(flow_regime="steady_state", pressure_reference="boundary")
    vr = validate(SS, inputs() + [ExtractedInput(symbol="Pb", value=2400, unit="psi")], ctx)
    assert vr.passed and "phase" in vr.assumed_situation  # read as the scope and said, not "derived"
    assert not any("derived from Pb" in line for line in vr.conversion_log)


def test_all_failures_reported_at_once():
    vr = validate(SS, inputs(S=(None, ""), re=(0.1, "ft")), QueryContext(flow_regime="transient"))
    assert {FailureCode.MISSING_VAR, FailureCode.NONPHYSICAL,
            FailureCode.ASSUMPTION_VIOLATED} <= codes(vr)


def test_mixed_gauge_absolute_pressure():
    vr = validate(CATALOG["EQ_RATE_FROM_PI"], [
        ExtractedInput(symbol="J", value=1.5, unit="STB/day/psi"),
        ExtractedInput(symbol="pe", value=3000, unit="psia"),
        ExtractedInput(symbol="pwf", value=2000, unit="psig"),
    ])
    assert FailureCode.UNIT_MISMATCH in codes(vr)


def test_executor_refuses_instead_of_computing():
    out = run("EQ_PI_RADIAL_SS", inputs(S=(None, "")))
    assert out.status == "abstained" and out.value is None


def test_executor_converts_si_and_matches_field_answer():
    field = run("EQ_PI_RADIAL_SS", inputs()).value
    si = run("EQ_PI_RADIAL_SS", inputs(h=(9.144, "m"), mu=(0.0012, "Pa·s")))
    assert si.status == "computed" and si.value == pytest.approx(field, rel=1e-4)
    assert any("9.144 m" in line for line in si.log)


def test_unknown_equation_is_refused():
    out = run("EQ_DOES_NOT_EXIST", inputs())
    assert out.status == "abstained"
    assert out.validation.failures[0].code == FailureCode.UNKNOWN_EQUATION


def test_pressure_below_bubble_point_implies_two_phase():
    base = [ExtractedInput(symbol="J", value=1.8, unit="STB/day/psi"),
            ExtractedInput(symbol="pe", value=3200, unit="psi"),
            ExtractedInput(symbol="pwf", value=1900, unit="psi")]
    below = run("EQ_RATE_FROM_PI", base + [ExtractedInput(symbol="Pb", value=2400, unit="psi")])
    assert below.status == "abstained"
    assert {f.code.value for f in below.validation.failures} == {"ASSUMPTION_VIOLATED"}
    assert "below the bubble point" in below.validation.failures[0].message  # derived, not stated
    mpa = run("EQ_RATE_FROM_PI", base + [ExtractedInput(symbol="Pb", value=15, unit="MPa")])
    assert mpa.status == "abstained"  # 15 MPa = 2176 psi, still above pwf 1900 psi
    ok = run("EQ_RATE_FROM_PI", base + [ExtractedInput(symbol="Pb", value=1500, unit="psi")])
    assert ok.status == "computed"


@pytest.mark.parametrize("symbol", ["k", "S", "rw"])
@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_a_value_that_is_not_a_finite_number_is_refused(symbol, value):
    # comparisons with NaN are false, so the positivity and bracket checks alone would let it pass
    out = run("EQ_PI_RADIAL_SS", inputs(**{symbol: (value, FIELD[symbol][1])}))
    assert out.status == "abstained" and out.value is None
    assert [(f.code, f.symbol) for f in out.validation.failures] == [(FailureCode.NONPHYSICAL, symbol)]
    assert "not a finite number" in out.validation.failures[0].message


def test_a_value_that_is_not_a_number_is_refused_even_if_the_equation_does_not_use_it():
    # Pb is no input of the equation, but the phase is derived from it
    bad = inputs() + [ExtractedInput(symbol="Pb", value=float("nan"), unit="psi")]
    vr = validate(SS, bad)
    assert not vr.passed and [(f.code, f.symbol) for f in vr.failures] == [(FailureCode.NONPHYSICAL, "Pb")]


def test_a_unit_conversion_that_overflows_is_refused():
    out = run("EQ_PI_RADIAL_SS", inputs(k=(1e308, "darcy")))  # 1e311 md is not representable
    assert out.status == "abstained"
    assert [(f.code, f.symbol) for f in out.validation.failures] == [(FailureCode.NONPHYSICAL, "k")]


@pytest.mark.parametrize("unit", ["10^3 m3/d", "0.55 md", "100", "((", "1/0", "md^", "ft**ft", "\x00",
                                  "__import__('os')", "md. The answer is 5", ""])
def test_text_that_is_not_a_unit_is_a_unit_mismatch_not_a_crash(unit):
    out = run("EQ_PI_RADIAL_SS", inputs(k=(50, unit)))
    assert out.status == "abstained" and out.value is None
    assert [(f.code, f.symbol) for f in out.validation.failures] == [(FailureCode.UNIT_MISMATCH, "k")]


@pytest.mark.parametrize("pb_unit", ["10^3 psi", "ft", "psx"])
def test_a_bubble_point_with_an_unreadable_unit_leaves_the_phase_undecided_and_refuses(pb_unit):
    base = [ExtractedInput(symbol="J", value=1.8, unit="STB/day/psi"),
            ExtractedInput(symbol="pe", value=3200, unit="psi"),
            ExtractedInput(symbol="pwf", value=1900, unit="psi")]
    out = run("EQ_RATE_FROM_PI", base + [ExtractedInput(symbol="Pb", value=2400, unit=pb_unit)])
    # the phase check cannot be made, so it fails: no number, and no scope premise read over it
    assert out.status == "abstained" and out.value is None
    assert [(f.code, f.symbol) for f in out.validation.failures] == [(FailureCode.UNIT_MISMATCH, "Pb")]
    assert not out.validation.assumed_situation


def test_a_result_that_is_not_a_finite_number_is_refused():
    # every input is a positive finite number, but the division overflows
    out = run("EQ_PI_RADIAL_SS", inputs(mu=(1e-320, "cP")))
    assert out.status == "abstained" and out.value is None
    assert [(f.code, f.symbol) for f in out.validation.failures] == [(FailureCode.NONPHYSICAL, None)]
    assert "refused" in out.log[0]


def test_a_numerical_failure_inside_an_equation_is_refused(monkeypatch):
    from petropi.physics import equations

    def overflowing(**_):
        return math.exp(1000.0)  # raises OverflowError

    monkeypatch.setitem(equations.REGISTRY, SS.implemented_by, overflowing)
    out = run("EQ_PI_RADIAL_SS", inputs())
    assert out.status == "abstained" and out.value is None
    assert "OverflowError" in out.validation.failures[0].message


def _well(skin, rw=0.4):
    return [ExtractedInput(symbol=s, value=v, unit=u) for s, v, u in [
        ("k", 20, "md"), ("h", 50, "ft"), ("mu", 1, "cp"), ("Bo", 1.2, "RB/STB"),
        ("re", 660, "ft"), ("rw", rw, "ft"), ("S", skin, "")]]


def test_effective_wellbore_radius_beyond_re_is_nonphysical():
    out = run("EQ_PI_RADIAL_SS", _well(-8.0))  # 0.4 * e^8 = 1192 ft > re = 660 ft
    assert "NONPHYSICAL" in {f.code.value for f in out.validation.failures}


def test_skin_limit_depends_on_the_equation():
    """s = -6.8, rw = 0.5: ln(re/rw) + s = 0.39 (steady state fine), minus 3/4 is negative (PSS avg)."""
    ss = run("EQ_PI_RADIAL_SS", _well(-6.8, rw=0.5), QueryContext(
        flow_regime="steady_state", phase="single_phase_oil", geometry="radial",
        pressure_reference="boundary"))
    pss = run("EQ_PI_RADIAL_PSS_AVG", _well(-6.8, rw=0.5), QueryContext(
        flow_regime="pseudo_steady_state", phase="single_phase_oil", geometry="radial",
        pressure_reference="average"))
    assert ss.status == "computed" and ss.value > 0
    assert pss.status == "abstained"
    assert {f.code.value for f in pss.validation.failures} == {"NONPHYSICAL"}
