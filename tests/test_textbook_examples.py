"""Worked examples from Economides, Hill & Ehlig-Economides (1994), Chapter 2, reproduced through the
guarded executor. Book values are rounded in print, hence the tolerances."""

import math

import pytest

from petropi.physics.executor import run
from petropi.schemas import ExtractedInput as X
from petropi.schemas import QueryContext

# Appendix A well, as used in Examples 2-1 to 2-5
WELL_A = {"k": (8.2, "md"), "h": (53, "ft"), "mu": (1.7, "cp"), "Bo": (1.1, "RB/STB"),
          "rw": (0.328, "ft")}
SS = QueryContext(flow_regime="steady_state", phase="single_phase_oil", geometry="radial",
                  pressure_reference="boundary")


def inputs(**kv):
    return [X(symbol=s, value=v, unit=u) for s, (v, u) in kv.items()]


def J(eq, ctx=None, **kv):
    out = run(eq, inputs(**kv), ctx)
    assert out.status == "computed", out.validation.failures
    return out.value


def test_example_2_2_steady_state_rate():
    j = J("EQ_PI_RADIAL_SS", SS, **WELL_A, re=(2980, "ft"), S=(10, ""))
    q = run("EQ_RATE_FROM_PI", inputs(J=(j, "STB/day/psi"), pe=(5651, "psi"), pwf=(4500, "psi")))
    assert q.value == pytest.approx(100, rel=0.01)  # book: q = 100 STB/d


def test_example_2_2_skin_for_fifty_percent_more_rate():
    j10 = J("EQ_PI_RADIAL_SS", SS, **WELL_A, re=(2980, "ft"), S=(10, ""))
    log_term = math.log(2980 / 0.328)
    s2 = (log_term + 10) / 1.5 - log_term
    assert s2 == pytest.approx(3.6, abs=0.05)  # book: s = 3.6
    j2 = J("EQ_PI_RADIAL_SS", SS, **WELL_A, re=(2980, "ft"), S=(s2, ""))
    assert j2 / j10 == pytest.approx(1.5, rel=1e-6)


@pytest.mark.parametrize("acres,ratio", [(80, 0.96), (160, 0.92), (640, 0.85)])
def test_table_2_1_drainage_area_ratios(acres, ratio):
    def re_ft(a):
        return math.sqrt(a * 43560 / math.pi)
    j40 = J("EQ_PI_RADIAL_SS", SS, **WELL_A, re=(re_ft(40), "ft"), S=(0, ""))
    ja = J("EQ_PI_RADIAL_SS", SS, **WELL_A, re=(re_ft(acres), "ft"), S=(0, ""))
    assert ja / j40 == pytest.approx(ratio, abs=0.005)


def test_example_2_4_average_pressure_and_rate_ratio():
    pss_bnd = QueryContext(flow_regime="pseudo_steady_state", phase="single_phase_oil",
                           geometry="radial", pressure_reference="boundary")
    pss_avg = QueryContext(flow_regime="pseudo_steady_state", phase="single_phase_oil",
                           geometry="radial", pressure_reference="average")
    common = {**WELL_A, "re": (2980, "ft"), "S": (0, "")}
    j_bnd = J("EQ_PI_RADIAL_PSS_BND", pss_bnd, **common)
    j_avg = J("EQ_PI_RADIAL_PSS_AVG", pss_avg, **common)
    # same rate: j_bnd (pe - pwf) = j_avg (pbar - pwf)  -> Eq. (2-31)
    pbar = 3000 + (6000 - 3000) * j_bnd / j_avg
    assert pbar == pytest.approx(5913, abs=1)  # book: 5913 psi
    assert (pbar - 1000 - 3000) / (pbar - 3000) == pytest.approx(0.66, abs=0.005)  # book: 0.66


def test_pss_boundary_equation_refuses_average_pressure_question():
    ctx = QueryContext(flow_regime="pseudo_steady_state", pressure_reference="average")
    out = run("EQ_PI_RADIAL_PSS_BND", inputs(**WELL_A, re=(2980, "ft"), S=(0, "")), ctx)
    assert out.status == "abstained"


# --- Ahmed (2010), Reservoir Engineering Handbook, 4th ed., Example 6-5, pp. 357-359 -------------
WELL_6_5 = {"k": (120, "md"), "h": (25, "ft"), "mu": (2.5, "cp"), "Bo": (1.25, "RB/STB"),
            "rw": (0.25, "ft"), "re": (745, "ft"), "S": (0, "")}


def test_ahmed_example_6_5_pressure_at_drainage_radius():
    """Table in Step 2: p(745 ft) = 2506.2 psi at q = 600 STB/d, pwf = 1800 psi."""
    j = J("EQ_PI_RADIAL_SS", SS, **WELL_6_5)
    assert 1800 + 600 / j == pytest.approx(2506.2, abs=1.0)


def test_ahmed_eq_6_31_average_pressure_form():
    """Eq. (6-30) uses ln(0.61 re/rw); Eq. (6-31) rewrites it as ln(re/rw) - 0.5."""
    avg = QueryContext(flow_regime="steady_state", phase="single_phase_oil", geometry="radial",
                       pressure_reference="average")
    j = J("EQ_PI_RADIAL_SS_AVG", avg, **WELL_6_5)
    pbar_eq_6_30 = 1800 + 600 * 2.5 * 1.25 / (0.00708 * 120 * 25) * math.log(0.61 * 745 / 0.25)
    assert 1800 + 600 / j == pytest.approx(pbar_eq_6_30, rel=2e-3)
