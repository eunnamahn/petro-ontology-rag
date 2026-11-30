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


@pytest.mark.parametrize("unit", ["STB/day/psi", "STB/d/psi", "STB/D/psi", "STB/day-psi", "STB/day·psi",
                                  "STB/(day·psi)", "STB/(d-psi)", "bbl/D/psi", "BOPD/psi", "bpd/psi"])
def test_productivity_index_notations_all_mean_the_same(unit):
    """A reply must not be scored as wrong for writing the unit another way."""
    assert to_canonical(2.5, unit, "stock_tank_barrel/day/psi") == pytest.approx(2.5)


@pytest.mark.parametrize("v,u,canon,expected", [
    (100, "STB/D", "stock_tank_barrel/day", 100), (100, "BOPD", "stock_tank_barrel/day", 100),
    (50, "md-ft", "millidarcy*foot", 50), (50, "md·ft/cp", "millidarcy*foot/centipoise", 50),
    (0.05, "D", "millidarcy", 50), (0.0012, "Pa·s", "centipoise", 1.2), (1.2, "mPa·s", "centipoise", 1.2),
])
def test_joined_units_and_the_two_meanings_of_d(v, u, canon, expected):
    assert to_canonical(v, u, canon) == pytest.approx(expected, rel=1e-6)


def test_dimension_mismatch_raises():
    with pytest.raises(pint.DimensionalityError):
        to_canonical(30, "psi", "foot")


def test_pressure_reference():
    assert pressure_reference("psia") == "absolute"
    assert pressure_reference("psig") == "gauge"
    assert pressure_reference("psi") == "unspecified"
