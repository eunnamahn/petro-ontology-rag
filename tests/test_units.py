import pint
import pytest

from petropi.physics.units import normalize_unit, pressure_reference, to_canonical


@pytest.mark.parametrize("raw,expected", [
    ("md", "millidarcy"), ("cp", "centipoise"), ("RB/STB", "reservoir_barrel/stock_tank_barrel"),
    ("bbl/day", "oil_barrel/day"), ("STB/day/psi", "stock_tank_barrel/day/psi"), ("", "dimensionless"),
])
def test_oilfield_aliases_are_not_misread(raw, expected):
    assert normalize_unit(raw) == expected


def test_default_pint_traps_are_avoided():
    # Default Pint: md = milliday, cp = cup. Ours must give permeability / viscosity.
    assert to_canonical(50, "md", "millidarcy") == pytest.approx(50)
    assert to_canonical(1.2, "cp", "centipoise") == pytest.approx(1.2)
    assert to_canonical(1, "bbl", "gallon") == pytest.approx(42)  # oil barrel, not 31.5 gal


@pytest.mark.parametrize("v,u,canon,expected", [
    (9.144, "m", "foot", 30.0), (0.05, "D", "millidarcy", 50.0), (1.2, "mPa·s", "centipoise", 1.2),
    (0.0012, "Pa·s", "centipoise", 1.2), (20.684, "MPa", "psi", 3000.0), (250, "bar", "psi", 3625.94),
    (1.25, "RB/STB", "dimensionless", 1.25),
])
def test_conversions(v, u, canon, expected):
    assert to_canonical(v, u, canon) == pytest.approx(expected, rel=1e-3)


def test_dimension_mismatch_raises():
    with pytest.raises(pint.DimensionalityError):
        to_canonical(30, "psi", "foot")


def test_pressure_reference():
    assert pressure_reference("psia") == "absolute"
    assert pressure_reference("psig") == "gauge"
    assert pressure_reference("psi") == "unspecified"
