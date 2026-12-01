"""Ontology tests: generated catalog matches the week-1 oracle, SHACL passes, all 10 CQs answer."""

import pytest
from rdflib import URIRef
from reference_catalog import CATALOG as ORACLE

from petropi.ontology.equation_registry import load_equations
from petropi.ontology.shacl_check import validate_ontology
from petropi.ontology.store import PETRO, OntologyStore


@pytest.fixture(scope="module")
def store():
    return OntologyStore()


def eqs(rows):
    return [r["eq"].split("#")[-1] for r in rows]


def test_generated_catalog_matches_handwritten_oracle(store):
    gen = load_equations(store)
    assert set(gen) >= set(ORACLE)  # week 2 adds EQ_PI_RADIAL_PSS_BND from the textbook
    for eq_id, o in ORACLE.items():
        g = gen[eq_id]
        assert g.implemented_by == o.implemented_by
        assert g.assumptions == o.assumptions
        assert g.output.symbol == o.output.symbol
        assert {(v.symbol, v.canonical_unit, v.screening_range) for v in g.variables} == \
               {(v.symbol, v.canonical_unit, v.screening_range) for v in o.variables}


def test_shacl_quality_gates_pass(store):
    ok, report = validate_ontology(store)
    assert ok, report


def test_shacl_catches_a_broken_equation():
    broken = OntologyStore()
    broken.graph.remove((PETRO.EQ_PI_FROM_TEST, PETRO.implementedBy, None))
    ok, report = validate_ontology(broken)
    assert not ok and "implementation" in report


def test_shacl_catches_a_default_assumption_without_a_source():
    from rdflib.namespace import PROV
    broken = OntologyStore()
    broken.graph.remove((PETRO.DEFAULT_NO_SKIN, PROV.wasDerivedFrom, None))
    ok, report = validate_ontology(broken)
    assert not ok and "Default assumption must cite a source" in report


def test_shacl_catches_a_default_that_sets_nothing():
    broken = OntologyStore()
    broken.graph.remove((PETRO.DEFAULT_STEADY_STATE, PETRO.defaultSituation, None))
    ok, report = validate_ontology(broken)
    assert not ok and "either one variable with a value or one situation" in report


def test_shacl_catches_a_scope_premise_that_is_not_a_situation():
    from rdflib import Literal
    broken = OntologyStore()
    broken.graph.add((PETRO.DEFAULT_NO_SKIN, PETRO.scopePremise, Literal(True)))  # a value, not a situation
    ok, report = validate_ontology(broken)
    assert not ok and "A scope premise is a situation" in report


def test_no_source_is_called_verified_before_a_person_has_checked_it(store):
    """Every page so far was read by an AI tool; "verified" is kept for a person's confirmation
    (benchmark/label_rules.md, section 6). Change this test in the commit that records that check."""
    from rdflib import RDF
    status = {str(store.graph.value(s, PETRO.verificationStatus))
              for s in store.graph.subjects(RDF.type, PETRO.Source)}
    assert status == {"tool_read"}


def test_cq01_equations_for_output(store):
    assert eqs(store.cq("cq01", outSymbol="J")) == [
        "EQ_PI_FROM_TEST", "EQ_PI_RADIAL_PSS_AVG", "EQ_PI_RADIAL_PSS_BND", "EQ_PI_RADIAL_SS",
        "EQ_PI_RADIAL_SS_AVG"]
    assert eqs(store.cq("cq01", outSymbol="q")) == ["EQ_RATE_FROM_PI"]


def test_cq02_inputs_and_units(store):
    rows = store.cq("cq02", eq=PETRO.EQ_PI_RADIAL_SS)
    assert [r["symbol"] for r in rows] == ["Bo", "S", "h", "k", "mu", "re", "rw"]
    k = next(r for r in rows if r["symbol"] == "k")
    assert k["unit"] == "millidarcy" and float(k["lo"]) == 0.01


def test_cq03_equations_requiring_steady_state(store):
    assert eqs(store.cq("cq03", situation=PETRO.SteadyStateFlow)) == [
        "EQ_PI_RADIAL_SS", "EQ_PI_RADIAL_SS_AVG"]


@pytest.mark.parametrize("stated,expected", [
    ("TransientFlow", ["EQ_PI_FROM_TEST", "EQ_RATE_FROM_PI"]),
    ("PseudoSteadyStateFlow", ["EQ_PI_FROM_TEST", "EQ_PI_RADIAL_PSS_AVG", "EQ_PI_RADIAL_PSS_BND",
                               "EQ_RATE_FROM_PI"]),
    ("LinearGeometry", ["EQ_PI_FROM_TEST", "EQ_RATE_FROM_PI"]),
])
def test_cq04_equations_usable_in_situation(store, stated, expected):
    assert eqs(store.cq("cq04", stated=PETRO[stated])) == expected


@pytest.mark.parametrize("term,symbol", [
    ("생산지수", "J"), ("PI", "J"), ("productivity index", "J"), ("생산성 지수", "J"),
    ("스킨", "S"), ("유효 두께", "h"), ("BHFP", "pwf"),
])
def test_cq05_synonyms_resolve_to_one_variable(store, term, symbol):
    assert [r["symbol"] for r in store.cq("cq05", term=term)] == [symbol]


def test_cq06_variable_range(store):
    (row,) = store.cq("cq06", symbol="rw")
    assert row["unit"] == "foot" and (float(row["lo"]), float(row["hi"])) == (0.1, 2.0)


def test_cq07_every_equation_has_a_source(store):
    rows = store.cq("cq07")
    assert len(rows) == 6 and all(r["source"] is not None for r in rows)
    ss = next(r for r in rows if r["eq"].endswith("EQ_PI_RADIAL_SS"))
    assert "Eq. (2-19), p. 21" in ss["citation"]


def test_cq08_average_pressure_equations(store):
    assert eqs(store.cq("cq08", pressureReference=PETRO.AveragePressure)) == [
        "EQ_PI_RADIAL_PSS_AVG", "EQ_PI_RADIAL_SS_AVG"]


def test_cq09_equations_using_skin(store):
    assert eqs(store.cq("cq09", symbol="S")) == [
        "EQ_PI_RADIAL_PSS_AVG", "EQ_PI_RADIAL_PSS_BND", "EQ_PI_RADIAL_SS", "EQ_PI_RADIAL_SS_AVG"]


@pytest.mark.parametrize("available,expected", [
    ("q pe pwf", ["EQ_PI_FROM_TEST"]),
    ("J pe pwf", ["EQ_RATE_FROM_PI"]),
    ("k h mu Bo re rw", []),  # skin missing -> nothing executable
    ("k h mu Bo re rw S", ["EQ_PI_RADIAL_PSS_AVG", "EQ_PI_RADIAL_PSS_BND", "EQ_PI_RADIAL_SS",
                           "EQ_PI_RADIAL_SS_AVG"]),
])
def test_cq10_executable_with_available_inputs(store, available, expected):
    assert eqs(store.cq("cq10", available=available)) == expected


def test_unknown_cq_name_raises(store):
    with pytest.raises(KeyError):
        store.cq("cq99")


def test_uri_bindings_are_kept(store):
    assert isinstance(PETRO.EQ_PI_RADIAL_SS, URIRef)
