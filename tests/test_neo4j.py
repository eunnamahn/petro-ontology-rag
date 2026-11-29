"""Neo4j integration tests. Run only when NEO4J_URI is set (CI starts Neo4j with neosemantics).

The expected answers mirror the SPARQL competency questions, so the RDF view and the property-graph
view of the ontology are checked against each other.
"""

import os

import pytest

pytestmark = [pytest.mark.neo4j,
              pytest.mark.skipif(not os.environ.get("NEO4J_URI"), reason="NEO4J_URI not set")]


ALL_PI = ["EQ_PI_FROM_TEST", "EQ_PI_RADIAL_PSS_AVG", "EQ_PI_RADIAL_PSS_BND", "EQ_PI_RADIAL_SS",
          "EQ_PI_RADIAL_SS_AVG"]


@pytest.fixture(scope="module")
def neo():
    from petropi.graph.neo4j_store import Neo4jStore

    store = Neo4jStore()
    stats = store.load_ontology()
    assert stats["triples"] > 100 and stats["disjoint_pairs"] == 19
    yield store
    store.close()


def test_q1_inputs_of_equation(neo):
    rows = neo.query("q1", eq="EQ_PI_RADIAL_SS")
    assert [r["symbol"] for r in rows] == ["Bo", "S", "h", "k", "mu", "re", "rw"]
    assert next(r for r in rows if r["symbol"] == "k")["unit"] == "millidarcy"


@pytest.mark.parametrize("term,expected", [
    ("생산지수", ALL_PI),
    ("PI", ALL_PI),
    ("생산량", ["EQ_RATE_FROM_PI"]),
])
def test_q2_synonym_to_equations(neo, term, expected):
    assert [r["eq"] for r in neo.query("q2", term=term)] == expected


@pytest.mark.parametrize("stated,expected", [
    ("TransientFlow", ["EQ_PI_FROM_TEST", "EQ_RATE_FROM_PI"]),
    ("PseudoSteadyStateFlow", ["EQ_PI_FROM_TEST", "EQ_PI_RADIAL_PSS_AVG", "EQ_PI_RADIAL_PSS_BND",
                               "EQ_RATE_FROM_PI"]),
    ("LinearGeometry", ["EQ_PI_FROM_TEST", "EQ_RATE_FROM_PI"]),
])
def test_q3_usable_in_situation_matches_sparql_cq4(neo, stated, expected):
    assert [r["eq"] for r in neo.query("q3", stated=stated)] == expected


def test_q4_graphrag_subgraph(neo):
    rows = neo.query("q4", available=["q", "pe", "pwf"])
    assert [r["eq"] for r in rows] == ["EQ_PI_FROM_TEST"]
    assert rows[0]["formula"] == "J = q / (pe - pwf)" and rows[0]["source"]
    radial = neo.query("q4", available=["k", "h", "mu", "Bo", "re", "rw", "S"])
    ss = next(r for r in radial if r["eq"] == "EQ_PI_RADIAL_SS")
    assert set(ss["requires"]) == {"SteadyStateFlow", "SinglePhaseOil", "RadialGeometry",
                                   "BoundaryPressure"}


def test_q5_provenance(neo):
    assert len(neo.query("q5", symbol="J")) == 5
