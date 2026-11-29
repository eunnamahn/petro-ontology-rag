import math

import pytest

from petropi.physics.equations import (
    REGISTRY,
    pi_from_test,
    pi_radial_pss_avg,
    pi_radial_ss,
    pi_radial_ss_avg,
    rate_from_pi,
)

W = dict(k=50, h=30, mu=1.2, Bo=1.25, re=1000, rw=0.354, S=2)


def test_pi_radial_ss_hand_calculation():
    expected = 50 * 30 / (141.2 * 1.2 * 1.25 * (math.log(1000 / 0.354) + 2))
    assert pi_radial_ss(**W) == pytest.approx(expected)
    assert pi_radial_ss(**W) == pytest.approx(0.7120, abs=1e-4)


def test_formulation_variants_differ_as_documented():
    base = pi_radial_ss(**W)
    assert pi_radial_ss_avg(**W) / base - 1 == pytest.approx(0.053, abs=0.002)
    assert pi_radial_pss_avg(**W) / base - 1 == pytest.approx(0.082, abs=0.002)


def test_rate_and_test_pi_are_inverse():
    assert rate_from_pi(2.5, 3000, 2000) == pytest.approx(2500)
    assert pi_from_test(2500, 3000, 2000) == pytest.approx(2.5)


def test_registry_is_allow_list():
    assert set(REGISTRY) == {"pi_radial_ss", "pi_radial_ss_avg", "pi_radial_pss_avg",
                             "pi_radial_pss_bnd", "pi_from_test", "rate_from_pi"}
