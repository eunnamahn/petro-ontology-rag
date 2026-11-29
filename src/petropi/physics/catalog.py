"""Equation catalog, generated from the ontology (ontology/*.ttl).

Since week 2 the TTL files are the single source of truth for variables, units, validity ranges
and assumptions. tests/test_ontology.py checks the result against the week-1 hand-written specs.
"""

from __future__ import annotations

from petropi.ontology.equation_registry import load_equations
from petropi.ontology.store import default_store
from petropi.schemas import EquationSpec

CATALOG: dict[str, EquationSpec] = load_equations(default_store())
