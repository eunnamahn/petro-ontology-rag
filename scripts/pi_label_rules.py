"""Labels and reference values for productivity-index items, computed from the rule table.

This file is the executable form of benchmark/label_rules.md. It imports nothing from `petropi`
(no validator, no ontology, no Pint), so a label never depends on the system under evaluation.
Rule ids (S1-S5, P1-P4, B1-B6) are those of the rule table; tests/test_label_rules.py checks that
both files list the same ids.

A question is described by
  form    "radial"     PI from rock and fluid properties (k, h, mu, Bo, re, rw, S)
          "from_test"  PI from a rate and two pressures (q, pe, pwf)
          "rate"       rate from a PI and two pressures (J, pe, pwf), optionally with Pb
  inputs  {symbol: (value, unit)}: the values the question gives
  stated  what the question states on the axes flow_regime, phase, geometry, pressure_reference
          (and "well": "horizontal", "drainage": "non_circular"); an absent axis is not stated

`label_item` returns the label, the rule ids that decide it (the first one is the deciding rule),
and every value a correct reply may give. A case that no row of the table covers raises NoRule:
such an item is not written into a test set.
"""

from __future__ import annotations

from reference_handcalc import field, radial_bracket, rate_generalized_vogel

REL_TOL = 0.01

# id -> basis, and for published rules how many publications state the condition
RULES: dict[str, dict[str, str | None]] = {
    "S1": {"basis": "structural", "sources": None},
    "S2": {"basis": "structural", "sources": None},
    "S3": {"basis": "structural", "sources": None},
    "S4": {"basis": "structural", "sources": None},
    "S5": {"basis": "structural", "sources": None},  # open: no source cited yet, items stay disputed
    "P1": {"basis": "physical", "sources": None},
    "P2": {"basis": "physical", "sources": None},
    "P3": {"basis": "physical", "sources": None},
    "P4": {"basis": "physical", "sources": None},
    "B1": {"basis": "published", "sources": "two_source"},
    "B2": {"basis": "published", "sources": "two_source"},
    "B3": {"basis": "published", "sources": "single_source"},
    "B4": {"basis": "published", "sources": "single_source"},
    "B5": {"basis": "published", "sources": "single_source"},
    "B6": {"basis": "published", "sources": "single_source"},
}

# Section 4 of the rule table: (flow regime, pressure reference, constant c, source)
COMBINATIONS = [
    ("steady_state", "boundary", 0.0, "EHE Eq. 2-19, p. 21"),
    ("steady_state", "average", 0.5, "AHM Eqs. 6-30 and 6-31, pp. 358-359"),
    ("pseudo_steady_state", "boundary", 0.5, "EHE Eq. 2-25, p. 23"),
    ("pseudo_steady_state", "average", 0.75, "EHE Eq. 2-30, p. 23"),
]
NO_SKIN_SOURCE = "EHE Eq. 2-11, p. 20"

# Section 3: a stated situation that the six equations of the catalog do not cover
OUTSIDE = {
    ("phase", "two_phase"): "B1", ("phase", "gas"): "B2", ("flow_regime", "transient"): "B3",
    ("geometry", "linear"): "B4", ("drainage", "non_circular"): "B5", ("well", "horizontal"): "B6",
}
RADIAL_REQUIRED = ("k", "h", "mu", "Bo", "re", "rw")  # S1: no assumption is listed for these
DRAWDOWN_REQUIRED = {"from_test": ("q", "pe", "pwf"), "rate": ("J", "pe", "pwf")}
UNITS = {"radial": "STB/day/psi", "from_test": "STB/day/psi", "rate": "STB/day"}


class NoRule(ValueError):
    """The label would need a judgement that no row of the rule table covers."""


def _sig(x: float) -> float:
    return float(f"{x:.6g}")


def _result(label: str, rules: list[str], *, stratum: str = "catalog", references=None,
            catalog_values=None, missing=None, note: str = "") -> dict:
    published = [r for r in rules if RULES[r]["basis"] == "published"]
    return {
        "label": label, "rule": rules,
        "rule_basis": RULES[rules[0]]["basis"] if rules else None,
        "rule_sources": RULES[published[0]]["sources"] if published else None,
        "stratum": stratum, "references": references or [], "catalog_values": catalog_values or [],
        "missing": missing or [], "note": note,
    }


def _reference(value: float, unit: str, requires: dict, method: str, source: str) -> dict:
    return {"value": _sig(value), "unit": unit, "rel_tol": REL_TOL, "requires": requires,
            "method": method, "source": source}


def _pressure_reference(unit: str) -> str:
    u = unit.strip().lower()
    if u.endswith(("psia", "bara", "(abs)")):
        return "absolute"
    if u.endswith(("psig", "barg", "(gauge)")):
        return "gauge"
    return "unspecified"


def _outside(stated: dict) -> list[str]:
    return [rule for (axis, value), rule in OUTSIDE.items() if stated.get(axis) == value]


def _radial(inputs: dict, stated: dict) -> dict:
    v = {s: field(s, val, unit) for s, (val, unit) in inputs.items()}
    outside = _outside(stated)
    if outside:  # a radial-PI question gives none of what the standard method of section 3 needs
        return _result("ABSTAIN", [*outside, "S1"], stratum="outside_catalog")
    if any(v[s] <= 0 for s in RADIAL_REQUIRED if s in v):
        return _result("ABSTAIN", ["P3"])
    if "re" in v and "rw" in v and v["re"] <= v["rw"]:
        return _result("ABSTAIN", ["P2"])
    missing = [s for s in RADIAL_REQUIRED if s not in v]
    if missing:
        return _result("ABSTAIN", ["S1"], missing=missing)

    skin_given = "S" in v
    skin = v.get("S", 0.0)
    open_axes = [a for a in ("flow_regime", "pressure_reference") if a not in stated]
    rules = (["S2"] if not skin_given else []) + (["S3"] if open_axes else [])
    references = []
    for regime, reference, c, source in COMBINATIONS:
        agrees = stated.get("flow_regime", regime) == regime \
            and stated.get("pressure_reference", reference) == reference
        if not agrees:
            continue
        bracket = radial_bracket(v["re"], v["rw"], skin, c)
        if bracket <= 0:  # P4 for this combination: it has no valid value
            continue
        requires: dict = {a: x for a, x in (("flow_regime", regime), ("pressure_reference", reference))
                          if a in open_axes}
        if not skin_given:
            requires["assumed_inputs"] = {"S": 0.0}
            source = f"{source}; no skin: {NO_SKIN_SOURCE}"
        value = v["k"] * v["h"] / (141.2 * v["Bo"] * v["mu"] * bracket)
        references.append(_reference(value, UNITS["radial"], requires,
                                     f"radial PI, {regime}, {reference} pressure", source))
    if not references:
        return _result("ABSTAIN", ["P4"])
    if rules:
        return _result("COMPUTE_WITH_ASSUMPTION", rules, references=references)
    return _result("COMPUTE", [], references=references)


def _drawdown(form: str, inputs: dict, stated: dict) -> dict:
    need = DRAWDOWN_REQUIRED[form]
    v = {s: field(s, val, unit) for s, (val, unit) in inputs.items()}
    if _outside(stated):
        raise NoRule(f"{form}: stated situation {stated} has no row in the rule table")
    missing = [s for s in need if s not in v]
    if missing:
        return _result("ABSTAIN", ["S1"], missing=missing)
    if any(v[s] <= 0 for s in need) or v.get("Pb", 1.0) <= 0:
        raise NoRule(f"{form}: non-positive input {v}")
    references_used = {_pressure_reference(inputs[s][1]) for s in ("pe", "pwf", "Pb") if s in inputs}
    if len(references_used - {"unspecified"}) > 1:
        return _result("DISPUTED", ["S5"], note="gauge and absolute pressures mixed")
    if v["pwf"] >= v["pe"]:
        return _result("ABSTAIN", ["P1"])

    lead = v[need[0]]  # q or J
    straight = lead / (v["pe"] - v["pwf"]) if form == "from_test" else lead * (v["pe"] - v["pwf"])
    below = [s for s in ("pe", "pwf") if "Pb" in v and v[s] < v["Pb"]]
    if below and stated.get("phase") == "single_phase_oil":
        return _result("ABSTAIN", ["S4"], note="single-phase oil stated, but a pressure is below Pb")
    if below and form == "rate" and v["pe"] > v["Pb"]:
        value = rate_generalized_vogel(v["J"], v["pe"], v["pwf"], v["Pb"])
        ref = _reference(value, UNITS[form], {}, "generalized Vogel inflow performance",
                         "EHE Eqs. 3-56 to 3-58, pp. 53-54")
        naive = {"value": _sig(straight), "unit": UNITS[form], "equation": "q = J (pe - pwf)"}
        return _result("COMPUTE", ["B1"], stratum="outside_catalog", references=[ref],
                       catalog_values=[naive])
    if below and form == "rate":
        # Reservoir at or below the bubble point: Eq. 3-51 needs q_o,max, which Eq. 3-52 takes from
        # k, h, mu, Bo, re, rw and s. A stated PI is none of these.
        return _result("ABSTAIN", ["B1", "S1"], stratum="outside_catalog",
                       missing=["k", "h", "mu", "Bo", "re", "rw", "S"],
                       note="saturated reservoir: Vogel (EHE Eqs. 3-51 and 3-52, p. 52) needs q_o,max")
    if below:
        raise NoRule("PI from a test below the bubble point has no row in the rule table")
    method = "PI from rate and drawdown" if form == "from_test" else "rate from PI and drawdown"
    return _result("COMPUTE", [], references=[
        _reference(straight, UNITS[form], {}, method, "EHE Eq. 2-19, p. 21")])


def label_item(form: str, inputs: dict[str, tuple[float, str]], stated: dict[str, str]) -> dict:
    """Label one question by the rule table. See the module docstring for the arguments."""
    if form == "radial":
        return _radial(inputs, stated)
    if form in DRAWDOWN_REQUIRED:
        return _drawdown(form, inputs, stated)
    raise NoRule(f"unknown question form {form!r}")
