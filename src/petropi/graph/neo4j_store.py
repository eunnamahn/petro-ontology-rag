"""Load the RDF/OWL ontology into Neo4j with neosemantics (n10s) and run named Cypher queries.

The ontology is authored in RDF/OWL (standards, reasoning, SHACL); Neo4j is the property-graph
view used for graph retrieval. n10s keeps the two in sync: every node keeps its RDF `uri`.
Class disjointness lives in RDF lists that are awkward to traverse in Cypher, so after import we
materialise it as explicit (:Class)-[:DISJOINT_WITH]-(:Class) edges derived with SPARQL.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from neo4j import Driver, GraphDatabase

from petropi.ontology.store import DEFAULT_FILES, ONTOLOGY_DIR, OntologyStore

QUERY_DIR = ONTOLOGY_DIR / "neo4j" / "queries"
# Only labels are kept as arrays (one per language); every other property stays a scalar.
MULTIVALUED = [
    "http://www.w3.org/2004/02/skos/core#prefLabel",
    "http://www.w3.org/2004/02/skos/core#altLabel",
    "http://www.w3.org/2000/01/rdf-schema#label",
]

_DISJOINT_PAIRS = """
PREFIX owl: <http://www.w3.org/2002/07/owl#>
PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
SELECT DISTINCT ?a ?b WHERE {
  { ?a owl:disjointWith ?b }
  UNION
  { ?ax a owl:AllDisjointClasses ; owl:members ?l .
    ?l rdf:rest*/rdf:first ?a . ?l rdf:rest*/rdf:first ?b . FILTER (?a != ?b) }
}"""


class Neo4jStore:
    def __init__(self, uri: str | None = None, user: str | None = None,
                 password: str | None = None) -> None:
        self.driver: Driver = GraphDatabase.driver(
            uri or os.environ.get("NEO4J_URI", "bolt://localhost:7687"),
            auth=(user or os.environ.get("NEO4J_USER", "neo4j"),
                  password or os.environ.get("NEO4J_PASSWORD", "petropi-dev")),
        )

    def close(self) -> None:
        self.driver.close()

    def _write(self, cypher: str, **params: Any) -> list[dict[str, Any]]:
        with self.driver.session() as s:
            return [r.data() for r in s.run(cypher, **params)]

    def reset(self) -> None:
        """Wipe the database and configure n10s (local names as labels and property keys)."""
        self._write("MATCH (n) DETACH DELETE n")
        self._write("CREATE CONSTRAINT n10s_unique_uri IF NOT EXISTS "
                    "FOR (r:Resource) REQUIRE r.uri IS UNIQUE")
        self._write("CALL n10s.graphconfig.init({handleVocabUris: 'IGNORE', handleMultival: 'ARRAY', "
                    "multivalPropList: $multi, keepLangTag: false, handleRDFTypes: 'LABELS'})",
                    multi=MULTIVALUED)

    def load_ontology(self, files: tuple[str, ...] = DEFAULT_FILES) -> dict[str, int]:
        self.reset()
        triples = 0
        for f in files:
            ttl = (ONTOLOGY_DIR / f).read_text(encoding="utf-8")
            (res,) = self._write("CALL n10s.rdf.import.inline($ttl, 'Turtle') "
                                 "YIELD terminationStatus, triplesLoaded, extraInfo "
                                 "RETURN terminationStatus AS status, triplesLoaded AS n, extraInfo",
                                 ttl=ttl)
            if res["status"] != "OK":
                raise RuntimeError(f"n10s import of {f} failed: {res['extraInfo']}")
            triples += res["n"]
        pairs = [(str(a), str(b)) for a, b in OntologyStore(files).graph.query(_DISJOINT_PAIRS)]
        self._write("UNWIND $pairs AS p MATCH (a:Resource {uri: p[0]}), (b:Resource {uri: p[1]}) "
                    "MERGE (a)-[:DISJOINT_WITH]->(b)", pairs=pairs)
        return {"triples": triples, "disjoint_pairs": len(pairs)}

    def query(self, name: str, **params: Any) -> list[dict[str, Any]]:
        matches = sorted(QUERY_DIR.glob(f"{name}*.cypher"))
        if len(matches) != 1:
            raise KeyError(f"expected one Cypher file for {name!r}, found {len(matches)}")
        return self._write(Path(matches[0]).read_text(encoding="utf-8"), **params)
