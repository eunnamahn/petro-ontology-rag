"""Allow-listed calculation functions. Inputs are plain floats already in canonical field units.

Nothing here parses units or checks assumptions; that is the validator's job. These functions are
only reachable through `executor.run`, which validates first.
"""

from __future__ import annotations

import math
from collections.abc import Callable

REGISTRY: dict[str, Callable[..., float]] = {}

# Field-unit constant for radial Darcy flow: 2*pi*k*h/mu with k[md], h[ft], mu[cp] -> bbl/day/psi.
# Economides, Hill & Ehlig-Economides (1994) write it as 1/141.2 (Eqs. 2-15, 2-19, 2-30), which is
# 0.0070822; the exact unit conversion gives 0.0070819. We follow the cited source.
C_FIELD = 1 / 141.2


def register(key: str) -> Callable[[Callable[..., float]], Callable[..., float]]:
    def deco(fn: Callable[..., float]) -> Callable[..., float]:
        if key in REGISTRY:
            raise ValueError(f"duplicate equation implementation: {key}")
        REGISTRY[key] = fn
        return fn

    return deco


class NonPhysicalResult(ValueError):
    """The inputs pass every check but make this particular equation meaningless."""


def _radial_pi(k: float, h: float, mu: float, Bo: float, re: float, rw: float, S: float,
               shape_term: float) -> float:
    denom = math.log(re / rw) + shape_term + S
    if denom <= 0:  # depends on the equation's shape term, so it is checked here, not in the validator
        raise NonPhysicalResult(f"ln(re/rw) {shape_term:+g} + s = {denom:.3g} is not positive")
    return C_FIELD * k * h / (mu * Bo * denom)


@register("pi_radial_ss")
def pi_radial_ss(k: float, h: float, mu: float, Bo: float, re: float, rw: float, S: float) -> float:
    """Steady-state radial PI referenced to boundary pressure pe (STB/day/psi)."""
    return _radial_pi(k, h, mu, Bo, re, rw, S, 0.0)


@register("pi_radial_ss_avg")
def pi_radial_ss_avg(k: float, h: float, mu: float, Bo: float, re: float, rw: float,
                     S: float) -> float:
    """Steady-state radial PI referenced to average reservoir pressure (-1/2 term)."""
    return _radial_pi(k, h, mu, Bo, re, rw, S, -0.5)


@register("pi_radial_pss_avg")
def pi_radial_pss_avg(k: float, h: float, mu: float, Bo: float, re: float, rw: float,
                      S: float) -> float:
    """Pseudo-steady-state radial PI referenced to average reservoir pressure (-3/4 term)."""
    return _radial_pi(k, h, mu, Bo, re, rw, S, -0.75)


@register("pi_radial_pss_bnd")
def pi_radial_pss_bnd(k: float, h: float, mu: float, Bo: float, re: float, rw: float,
                      S: float) -> float:
    """Pseudo-steady-state radial PI referenced to outer-boundary pressure pe (-1/2 term, Eq. 2-25)."""
    return _radial_pi(k, h, mu, Bo, re, rw, S, -0.5)


@register("pi_from_test")
def pi_from_test(q: float, pe: float, pwf: float) -> float:
    """PI from a rate and pressure drawdown: J = q / (p - pwf)."""
    return q / (pe - pwf)


@register("rate_from_pi")
def rate_from_pi(J: float, pe: float, pwf: float) -> float:
    """Oil rate from PI and drawdown: q = J * (p - pwf) (STB/day)."""
    return J * (pe - pwf)
