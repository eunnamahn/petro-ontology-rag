"""OWL 2 DL reasoning (HermiT via owlready2) as an independent check of assumption conflicts.

The validator compares assumption fields in Python. This module asks a reasoner the same question
from the ontology alone: assert that the question's situation individual belongs both to every
class the equation requires and to every class the question states; if the classes are disjoint
the ontology becomes inconsistent. A test asserts both paths always agree.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from rdflib import Graph

from petropi.ontology.equation_registry import ASSUMPTION_TO_SITUATION
from petropi.ontology.store import ONTOLOGY_DIR, PETRO, OntologyStore
from petropi.schemas import Assumptions

_CORE_NT: Path | None = None


def _core_ntriples() -> Path:
    """owlready2 cannot read Turtle; convert petro_core.ttl once to N-Triples."""
    global _CORE_NT
    if _CORE_NT is None or not _CORE_NT.exists():
        out = Path(tempfile.gettempdir()) / "petropi_core.nt"
        core = Graph().parse(ONTOLOGY_DIR / "petro_core.ttl", format="turtle")
        core.serialize(out, format="nt", encoding="utf-8")
        _CORE_NT = out
    return _CORE_NT


def _classes(a: Assumptions) -> set[str]:
    out = set()
    for axis in ("flow_regime", "phase", "geometry", "pressure_reference"):
        value = getattr(a, axis)
        if value != "unknown":
            out.add(ASSUMPTION_TO_SITUATION[(axis, value)])
    return out


def _consistent(class_names: set[str]) -> bool:
    import owlready2 as owl

    world = owl.World()
    onto = world.get_ontology(_core_ntriples().as_uri()).load()
    with onto:
        sit = onto.search_one(iri=str(PETRO.Situation))("question_situation")
        for name in class_names:
            sit.is_a.append(onto.search_one(iri=str(PETRO[name])))
    try:
        owl.sync_reasoner_hermit(world, infer_property_values=False, debug=0)
        return True
    except owl.OwlReadyInconsistentOntologyError:
        return False
    finally:
        world.close()


def conflicting_axes(eq_id: str, stated: Assumptions, store: OntologyStore) -> list[str]:
    """Axes on which the stated situation contradicts the equation's required situation.

    Returns [] when the reasoner finds the combination consistent. Only when it is inconsistent
    are axes checked one by one to name the culprit(s).
    """
    required = {store.local(o) for o in store.graph.objects(PETRO[eq_id], PETRO.requiresSituation)}
    if _consistent(required | _classes(stated)):
        return []
    culprits = []
    for axis in ("flow_regime", "phase", "geometry", "pressure_reference"):
        only = Assumptions(**{axis: getattr(stated, axis)})
        if _classes(only) and not _consistent(required | _classes(only)):
            culprits.append(axis)
    return culprits
