"""Equation catalog, generated from the ontology (ontology/*.ttl).

Since week 2 the TTL files are the single source of truth for variables, units, screening ranges,
assumptions and declared defaults. tests/test_ontology.py checks the result against the week-1
hand-written specs.
"""

from __future__ import annotations

from petropi.ontology.equation_registry import load_defaults, load_equations
from petropi.ontology.store import default_store
from petropi.schemas import DefaultAssumption, EquationSpec

CATALOG: dict[str, EquationSpec] = load_equations(default_store())
DEFAULTS: list[DefaultAssumption] = load_defaults(default_store())
# Scope premises fill an open phase or geometry under every policy; the other defaults are the
# choices that only the P-declare policy may make.
PREMISES: dict[tuple[str, str], DefaultAssumption] = {
    (d.axis, d.axis_value): d for d in DEFAULTS if d.premise}
CHOICE_DEFAULTS: list[DefaultAssumption] = [d for d in DEFAULTS if not d.premise]
