"""Hand-written equation specs from week 1, kept as a test oracle for the ontology-generated catalog.

"""

from __future__ import annotations

from petropi.schemas import Assumptions, EquationSpec, VariableSpec

_SRC = "TODO: formula card (textbook, edition, eq. no., page)"


def _v(symbol: str, name: str, unit: str, lo: float, hi: float) -> VariableSpec:
    return VariableSpec(symbol=symbol, name=name, iri=f"petro:{symbol}", canonical_unit=unit,
                        screening_range=(lo, hi))


K = _v("k", "permeability", "millidarcy", 0.01, 1e5)
H = _v("h", "net pay thickness", "foot", 1, 2000)
MU = _v("mu", "oil viscosity", "centipoise", 0.05, 1e4)
BO = _v("Bo", "oil formation volume factor", "dimensionless", 1.0, 3.0)
RE = _v("re", "drainage radius", "foot", 50, 1e5)
RW = _v("rw", "wellbore radius", "foot", 0.1, 2.0)
S = _v("S", "skin factor", "dimensionless", -7, 100)
PE = _v("pe", "reservoir pressure", "psi", 1, 30000)
PWF = _v("pwf", "bottomhole flowing pressure", "psi", 0, 30000)
Q = _v("q", "oil rate", "stock_tank_barrel/day", 0, 1e6)
J = _v("J", "productivity index", "stock_tank_barrel/day/psi", 0, 1e4)

_RADIAL_INPUTS = [K, H, MU, BO, RE, RW, S]


def _radial(eq_id: str, label: str, impl: str, regime: str, pref: str) -> EquationSpec:
    return EquationSpec(
        eq_id=eq_id, label=label, variables=_RADIAL_INPUTS, output=J,
        assumptions=Assumptions(flow_regime=regime, phase="single_phase_oil",  # type: ignore[arg-type]
                                geometry="radial", pressure_reference=pref),  # type: ignore[arg-type]
        source=_SRC, implemented_by=impl,
    )


CATALOG: dict[str, EquationSpec] = {
    s.eq_id: s
    for s in [
        _radial("EQ_PI_RADIAL_SS", "PI, steady-state radial, boundary pressure", "pi_radial_ss",
                "steady_state", "boundary"),
        _radial("EQ_PI_RADIAL_SS_AVG", "PI, steady-state radial, average pressure",
                "pi_radial_ss_avg", "steady_state", "average"),
        _radial("EQ_PI_RADIAL_PSS_AVG", "PI, pseudo-steady-state radial, average pressure",
                "pi_radial_pss_avg", "pseudo_steady_state", "average"),
        EquationSpec(eq_id="EQ_PI_FROM_TEST", label="PI from rate and drawdown",
                     variables=[Q, PE, PWF], output=J,
                     assumptions=Assumptions(phase="single_phase_oil"),  # week 3: straight-line IPR
                     source=_SRC, implemented_by="pi_from_test"),
        EquationSpec(eq_id="EQ_RATE_FROM_PI", label="Rate from PI and drawdown",
                     variables=[J, PE, PWF], output=Q,
                     assumptions=Assumptions(phase="single_phase_oil"),  # week 3: straight-line IPR
                     source=_SRC, implemented_by="rate_from_pi"),
    ]
}
