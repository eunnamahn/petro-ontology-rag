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
    "BOPD": "stock_tank_barrel/day",
    "bopd": "stock_tank_barrel/day",
    "BPD": "oil_barrel/day",
    "bpd": "oil_barrel/day",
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


_COMPOUND = ("mPa·s", "Pa·s")  # written with a dot, and aliased as one token


def normalize_unit(unit: str) -> str:
    """Map an oilfield unit string to an unambiguous Pint expression.

    Oilfield notation that Pint would misread is rewritten first: "D" after a slash is a day
    ("STB/D"), not a darcy; and a hyphen or a dot joins units, on the side of the slash where it
    stands ("md-ft/cp" is md*ft/cp, "STB/day-psi" is STB/day/psi).
    """
    s = unit.strip().replace("(abs)", "").replace("(gauge)", "").strip()
    if s in ("", "-", "dimensionless", "fraction"):
        return "dimensionless"
    if s.lower() in ("bara", "barg"):
        return "bar"
    s = re.sub(r"/\s*D\b", "/day", s)
    for i, compound in enumerate(_COMPOUND):  # keep "Pa·s" whole while the joins are rewritten
        s = s.replace(compound, f"\x00{i}\x00")
    head, slash, tail = s.partition("/")
    head = re.sub(r"(?<=[A-Za-z0-9)\x00])[-·](?=[A-Za-z(\x00])", "*", head)
    if "(" in tail:
        tail = re.sub(r"(?<=[A-Za-z0-9)\x00])[-·](?=[A-Za-z(\x00])", "*", tail)
    else:
        tail = re.sub(r"(?<=[A-Za-z0-9\x00])[-·*](?=[A-Za-z\x00])", "/", tail)
    s = head + slash + tail
    for i, compound in enumerate(_COMPOUND):
        s = s.replace(f"\x00{i}\x00", compound)
    # "STB/day/psi" etc.: replace only whole tokens so "psi" is not touched inside other names.
    return _TOKEN.sub(lambda m: _ALIASES.get(m.group(0), m.group(0)), s)


def parse_quantity(value: float, unit: str) -> pint.Quantity:
    return Q_(value, normalize_unit(unit))


def to_canonical(value: float, unit: str, canonical_unit: str) -> float:
    """Convert to the equation's canonical unit. Raises pint.DimensionalityError on mismatch,
    pint.UndefinedUnitError on an unknown unit."""
    q = parse_quantity(value, unit)
    return float(q.to(canonical_unit).magnitude)
