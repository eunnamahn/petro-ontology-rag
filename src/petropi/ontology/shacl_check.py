"""Run the SHACL quality gates in ontology/shapes.ttl against the ontology."""

from __future__ import annotations

from pyshacl import validate as _validate
from rdflib import Graph

from petropi.ontology.store import ONTOLOGY_DIR, OntologyStore


def validate_ontology(store: OntologyStore) -> tuple[bool, str]:
    shapes = Graph().parse(ONTOLOGY_DIR / "shapes.ttl", format="turtle")
    conforms, _, text = _validate(store.graph, shacl_graph=shapes, inference="rdfs",
                                  advanced=True, allow_warnings=False)
    return bool(conforms), str(text)


if __name__ == "__main__":
    ok, report = validate_ontology(OntologyStore())
    print(report)
    raise SystemExit(0 if ok else 1)
