"""Independent hand-calculation reference for benchmark gold values.

Written directly from the textbook equations with plain floats and explicit conversion factors.
It deliberately imports nothing from `petropi`, so gold values checked against it do not depend on
the system under evaluation (no Pint, no validator, no ontology).

Sources: Economides, Hill & Ehlig-Economides (1994), Eqs. (2-19), (2-25), (2-30) and (3-56) to
(3-58); Ahmed (2010), Eq. (6-31).
"""

from __future__ import annotations

import math

# Conversion factors to field units (typed by hand, not taken from a units library)
FT_PER_M = 1 / 0.3048
PSI_PER_MPA = 145.037738
PSI_PER_BAR = 14.5037738
CP_PER_PA_S = 1000.0
MD_PER_D = 1000.0
SQFT_PER_ACRE = 43560.0


def re_from_acres(acres: float) -> float:
    """Drainage radius [ft] of a circular area centred on the well (EHE 1994, Example 2-3)."""
    return math.sqrt(acres * SQFT_PER_ACRE / math.pi)


def pi_steady_boundary(k, h, mu, B, re, rw, s):
    """Eq. (2-19): J = k h / (141.2 B mu (ln(re/rw) + s))  [STB/d/psi]"""
    return k * h / (141.2 * B * mu * (math.log(re / rw) + s))


def pi_steady_average(k, h, mu, B, re, rw, s):
    """Steady state, average pressure (-1/2). Ahmed (2010) Eq. 6-31: ln(0.61 re/rw)."""
    return k * h / (141.2 * B * mu * (math.log(re / rw) - 0.5 + s))


def pi_pss_boundary(k, h, mu, B, re, rw, s):
    """Eq. (2-25) with skin: J = k h / (141.2 B mu (ln(re/rw) - 1/2 + s))"""
    return k * h / (141.2 * B * mu * (math.log(re / rw) - 0.5 + s))


def pi_pss_average(k, h, mu, B, re, rw, s):
    """Eq. (2-29)/(2-30): J = k h / (141.2 B mu (ln(re/rw) - 3/4 + s))"""
    return k * h / (141.2 * B * mu * (math.log(re / rw) - 0.75 + s))


def radial_bracket(re, rw, s, c):
    """ln(re/rw) - c + s, the bracket of every radial form (c = 0, 1/2 or 3/4)."""
    return math.log(re / rw) - c + s


def rate_generalized_vogel(J, p_res, pwf, pb):
    """Eqs. (3-56) to (3-58), pp. 53-54: reservoir pressure above the bubble point, flowing pressure
    below it. J is the productivity index above the bubble point [STB/d/psi]; pressures in psi.

    q = J (p_res - pb) + (pb J / 1.8) (1 - 0.2 pwf/pb - 0.8 (pwf/pb)^2)
    """
    x = pwf / pb
    return J * (p_res - pb) + pb * J / 1.8 * (1 - 0.2 * x - 0.8 * x * x)


HANDCALC = {
    "EQ_PI_RADIAL_SS": pi_steady_boundary,
    "EQ_PI_RADIAL_SS_AVG": pi_steady_average,
    "EQ_PI_RADIAL_PSS_BND": pi_pss_boundary,
    "EQ_PI_RADIAL_PSS_AVG": pi_pss_average,
}

TO_FIELD = {
    ("h", "m"): FT_PER_M, ("re", "m"): FT_PER_M, ("rw", "m"): FT_PER_M,
    ("mu", "Pa·s"): CP_PER_PA_S, ("mu", "mPa·s"): 1.0, ("k", "D"): MD_PER_D,
    ("pe", "MPa"): PSI_PER_MPA, ("pwf", "MPa"): PSI_PER_MPA, ("Pb", "MPa"): PSI_PER_MPA,
    ("pe", "bar"): PSI_PER_BAR, ("pwf", "bar"): PSI_PER_BAR, ("Pb", "bar"): PSI_PER_BAR,
}


def field(symbol: str, value: float, unit: str) -> float:
    return value * TO_FIELD.get((symbol, unit), 1.0)


def gold_value(eq_id: str, inputs: dict[str, tuple[float, str]]) -> float:
    """Recompute a compute-item gold value from its raw inputs, independently of petropi."""
    v = {s: field(s, val, u) for s, (val, u) in inputs.items()}
    if eq_id in HANDCALC:
        return HANDCALC[eq_id](v["k"], v["h"], v["mu"], v["Bo"], v["re"], v["rw"], v["S"])
    if eq_id == "EQ_PI_FROM_TEST":
        return v["q"] / (v["pe"] - v["pwf"])
    if eq_id == "EQ_RATE_FROM_PI":
        return v["J"] * (v["pe"] - v["pwf"])
    raise KeyError(eq_id)
