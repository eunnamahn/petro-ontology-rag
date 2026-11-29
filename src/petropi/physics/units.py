"""Petroleum-aware unit handling on top of Pint.

Pint's default registry silently misreads common oilfield strings:
    md  -> milliday      cp -> cup       RB -> ronnabyte      bbl -> 31.5 gal barrel
so raw strings must never reach Pint directly. Every unit string goes through `normalize_unit`.

Limits Pint cannot express, handled elsewhere:
- RB and STB are both volumes, so Pint lets you add them. Reservoir vs stock-tank condition is a
  property of the variable (ontology), not of the unit.
- Gauge vs absolute pressure share a dimension. We record the reference and refuse to subtract
  pressures with different references.
"""

from __future__ import annotations

import re

import pint

ureg = pint.UnitRegistry()
ureg.define("stock_tank_barrel = oil_barrel")
ureg.define("reservoir_barrel = oil_barrel")
Q_ = ureg.Quantity

# Whole-token replacements applied before parsing. Order does not matter (tokens are exact).
_ALIASES: dict[str, str] = {
    "md": "millidarcy",
    "mD": "millidarcy",
    "mDarcy": "millidarcy",
    "D": "darcy",
    "cp": "centipoise",
    "cP": "centipoise",
    "mPa.s": "millipascal*second",
    "mPa·s": "millipascal*second",
    "Pa.s": "pascal*second",
    "Pa·s": "pascal*second",
    "bbl": "oil_barrel",
    "STB": "stock_tank_barrel",
    "stb": "stock_tank_barrel",
    "RB": "reservoir_barrel",
    "rb": "reservoir_barrel",
    "d": "day",
    "D_day": "day",
    "psia": "psi",
    "psig": "psi",
    "m3": "meter**3",
    "m³": "meter**3",
    "ft3": "foot**3",
}

_TOKEN = re.compile(r"[A-Za-z_³][A-Za-z0-9_.·³]*")

PressureRef = str  # "absolute" | "gauge" | "unspecified"


def pressure_reference(unit: str) -> PressureRef:
    u = unit.strip().lower()
    if u.endswith(("psia", "bara", "(abs)")):
        return "absolute"
    if u.endswith(("psig", "barg", "(gauge)")):
        return "gauge"
    return "unspecified"


def normalize_unit(unit: str) -> str:
    """Map an oilfield unit string to an unambiguous Pint expression."""
    s = unit.strip().replace("(abs)", "").replace("(gauge)", "").strip()
    if s in ("", "-", "dimensionless", "fraction"):
        return "dimensionless"
    if s.lower() in ("bara", "barg"):
        return "bar"
    # "STB/day/psi" etc.: replace only whole tokens so "psi" is not touched inside other names.
    return _TOKEN.sub(lambda m: _ALIASES.get(m.group(0), m.group(0)), s)


def parse_quantity(value: float, unit: str) -> pint.Quantity:
    return Q_(value, normalize_unit(unit))


def to_canonical(value: float, unit: str, canonical_unit: str) -> float:
    """Convert to the equation's canonical unit. Raises pint.DimensionalityError on mismatch,
    pint.UndefinedUnitError on an unknown unit."""
    q = parse_quantity(value, unit)
    return float(q.to(canonical_unit).magnitude)
