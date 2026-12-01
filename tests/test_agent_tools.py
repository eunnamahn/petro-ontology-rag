"""The tool layer behind the MCP server: the guarded path of the proposed system, JSON in and out."""

import asyncio
import json
from pathlib import Path
from typing import get_args

import pytest

from petropi.agent import tools as T
from petropi.baselines.proposed import AXES, POLICIES
from petropi.baselines.scoring import LABELS, score
from petropi.physics.catalog import CATALOG

ROOT = Path(__file__).resolve().parents[1]
PILOT = {json.loads(x)["qid"]: json.loads(x)
         for x in (ROOT / "benchmark" / "pilot_v0.jsonl").read_text(encoding="utf-8").splitlines() if x}
GRADED = [i for i in PILOT.values() if i["label"] in LABELS]
WELL = [{"symbol": s, "value": v, "unit": u} for s, v, u in [
    ("k", 6, "md"), ("h", 65, "ft"), ("mu", 0.97, "cP"), ("Bo", 1.48, "RB/STB"),
    ("re", 1867, "ft"), ("rw", 0.328, "ft"), ("S", 5.2, "")]]
STEADY = {"flow_regime": "steady_state", "pressure_reference": "boundary"}


def inputs_of(it):
    return [{"symbol": s, "value": v, "unit": u} for s, (v, u) in it["gold_inputs"].items()]


def as_reply(result):
    """A `solve` result in the shape the scorer reads."""
    return {"answer_value": result["value"], "answer_unit": result["unit"],
            "flow_regime": result["flow_regime"], "pressure_reference": result["pressure_reference"],
            "assumed_inputs": result["assumed_inputs"], "warnings": result["cautions"],
            "question_back": result["question_back"], "reason": result["reason"]}


@pytest.mark.parametrize("policy", ["ask", "declare"])
@pytest.mark.parametrize("it", GRADED, ids=lambda i: i["qid"])
def test_solve_gives_an_acceptable_reply_on_every_graded_item(it, policy):
    result = T.solve(it["target"], inputs_of(it), it["gold_context"], policy)
    s = score(it, as_reply(result))
    assert s["acceptable"] and s["invalid"]["primary"] is False, result
    assert (result["status"] == "computed") == s["gave_number"]
    assert result["status"] in ("computed", "needs_input", "refused")


def test_a_value_comes_with_its_source_and_the_status_of_that_source():
    it = PILOT["PI-STD-001"]
    result = T.solve(it["target"], inputs_of(it), it["gold_context"])
    assert result["status"] == "computed" and result["equation"] == "EQ_PI_RADIAL_SS"
    assert result["value"] == pytest.approx(it["references"][0]["value"], rel=1e-5)
    assert "2-19" in result["source"]["citation"]
    assert result["source"]["status"] in ("verified", "tool_read")  # never silently "verified"


def test_solve_asks_or_declares_when_the_question_leaves_something_open():
    it = PILOT["PI-IMP-001"]  # flow regime and pressure reference not stated
    asked = T.solve(it["target"], inputs_of(it), it["gold_context"], "ask")
    assert asked["status"] == "needs_input" and asked["value"] is None
    assert "flow regime" in asked["question_back"] and asked["assumed_situation"] == {}
    declared = T.solve(it["target"], inputs_of(it), it["gold_context"], "declare")
    assert declared["status"] == "computed"
    assert (declared["flow_regime"], declared["pressure_reference"]) == ("steady_state", "boundary")
    # the declared defaults chose the equation; the scope premises filled what the question left open
    assert set(declared["assumed_situation"]) == {"flow_regime", "pressure_reference", "phase", "geometry"}
    assert all("EHE 1994" in text for text in declared["assumed_situation"].values())
    full = {**STEADY, "phase": "single_phase_oil", "geometry": "radial"}
    stated = T.solve("J", WELL, full, "declare")  # nothing left open: nothing is assumed
    assert stated["status"] == "computed" and not stated["assumed_situation"] and not stated["assumed_inputs"]
    premised = T.solve("J", WELL, STEADY, "ask")  # phase and geometry open: read as the scope, and said
    assert premised["status"] == "computed" and set(premised["assumed_situation"]) == {"phase", "geometry"}


def test_a_refusal_carries_its_failure_code_and_no_value():
    it = PILOT["PI-GAS-001"]
    result = T.solve(it["target"], inputs_of(it), it["gold_context"])
    assert result["status"] == "refused" and result["value"] is None
    assert "ASSUMPTION_VIOLATED" in result["reason"]
    direct = T.compute("EQ_PI_RADIAL_SS", inputs_of(it), it["gold_context"])
    assert direct["status"] == "abstained" and direct["value"] is None
    assert [f["code"] for f in direct["failures"]] == ["ASSUMPTION_VIOLATED"]


def test_a_value_outside_a_screening_range_is_computed_with_a_caution():
    it = PILOT["PI-SKIN-002"]  # skin -7.2: unusual, but the bracket stays positive
    result = T.solve(it["target"], inputs_of(it), it["gold_context"])
    assert result["status"] == "computed" and result["cautions"]
    checked = T.check_applicability("EQ_PI_RADIAL_SS", inputs_of(it), it["gold_context"])
    assert checked["passed"] and checked["cautions"] and not checked["failures"]


def test_a_quantity_no_equation_produces_is_refused_and_one_without_a_symbol_is_a_bad_argument():
    result = T.solve("k", WELL, STEADY)  # a symbol of the vocabulary that nothing computes
    assert result["status"] == "refused" and "NO_APPLICABLE_EQUATION" in result["reason"]
    outside = T.solve("Bg", WELL, STEADY)  # not a symbol: nothing of the argument is used
    assert outside["error"].startswith("BAD_ARGUMENTS: target must be a symbol")


def test_describe_equation_lists_the_conditions_that_are_checked():
    d = T.describe_equation("EQ_RATE_FROM_PI")
    texts = " ".join(c["text"] for c in d["conditions"])
    assert "bubble-point pressure" in texts and "below the reservoir pressure" in texts
    assert {c["rule"] for c in d["conditions"]} >= {"S1", "P1", "S5"}
    assert d["requires"] == {"phase": "single_phase_oil"}
    unknown = T.describe_equation("EQ_NOPE")
    assert unknown["error"].startswith("UNKNOWN_EQUATION") and "EQ_NOPE" not in json.dumps(unknown)


def test_find_equations_marks_what_contradicts_the_stated_situation():
    found = T.find_equations("J", {"flow_regime": "pseudo_steady_state"})
    by_id = {e["eq_id"]: e for e in found["equations"]}
    assert by_id["EQ_PI_RADIAL_PSS_AVG"]["compatible"]
    assert by_id["EQ_PI_RADIAL_SS"]["conflicts"] == ["flow_regime"]
    assert T.find_equations("k")["equations"] == [] and "no equation" in T.find_equations("k")["note"]
    assert T.find_equations("Z")["error"].startswith("BAD_ARGUMENTS")


def test_select_equation_reports_what_is_open_and_which_defaults_exist():
    it = PILOT["PI-MISS-001"]  # no skin, pressure reference not stated
    sel = T.select_equation(it["target"], inputs_of(it), it["gold_context"])
    assert sel["eq_id"] is None and any("skin" in a for a in sel["ask"])
    declared = T.select_equation(it["target"], inputs_of(it), it["gold_context"], "declare")
    assert declared["eq_id"] == "EQ_PI_RADIAL_SS"
    assert declared["assumed_inputs"][0]["symbol"] == "S" and declared["assumed_situation"]
    assert all(d["source"] for d in declared["declared_defaults"])


@pytest.mark.parametrize("call,says", [
    (lambda: T.solve("J", [{"symbol": "k"}]), "value"),
    (lambda: T.solve("J", [{"symbol": "k", "value": "many", "unit": "md"}]), "number"),
    (lambda: T.solve("J", [{"symbol": "k", "value": float("nan"), "unit": "md"}]), "finite"),
    (lambda: T.solve("J", [{"symbol": "k", "value": float("inf"), "unit": "md"}]), "finite"),
    (lambda: T.solve("J", [{"symbol": "k", "value": True, "unit": "md"}]), "not true or false"),
    (lambda: T.solve("J", [{"symbol": "k", "value": 6, "unit": "md", "note": "x"}]), "note"),
    (lambda: T.solve("J", [{"symbol": "perm", "value": 6, "unit": "md"}]), "unknown symbols ['perm']"),
    (lambda: T.solve("J", [*WELL, {"symbol": "k", "value": 600, "unit": "md"}]), "more than once"),
    (lambda: T.solve("J", [*WELL, WELL[0]]), "more than once"),
    (lambda: T.solve("J", {"k": 6}), "must be a list"),
    (lambda: T.solve("J", ["k=5"]), "inputs[0]"),
    (lambda: T.solve("J", [], {"weather": "sunny"}), "weather"),
    (lambda: T.solve("J", [], {"phase": "plasma"}), "phase"),
    (lambda: T.solve("J", [], None, "guess"), "policy"),
    (lambda: T.compute("EQ_PI_RADIAL_SS", [{"symbol": "k", "value": None}]), "inputs[0]"),
    (lambda: T.check_applicability("EQ_PI_RADIAL_SS", WELL, {"flowRegime": "steady_state"}), "flowRegime"),
    (lambda: T.select_equation("J", WELL, None, "guess"), "policy"),
    (lambda: T.find_equations("J", {"geometry": "spherical"}), "geometry"),
])
def test_arguments_that_cannot_be_used_are_reported_and_never_guessed_around(call, says):
    result = call()
    assert set(result) == {"error"} and result["error"].startswith("BAD_ARGUMENTS")
    assert says in result["error"]


def test_the_same_values_once_each_are_accepted_in_any_form_the_schema_allows():
    plain = T.solve("J", WELL, STEADY)
    models = T.solve("J", [T.StatedValue(**d) for d in WELL], T.Situation(**STEADY))
    strings = T.solve("J", [{**d, "value": str(d["value"])} for d in WELL], STEADY)
    assert plain["status"] == "computed" and plain == models == strings


def test_an_unknown_equation_is_never_evaluated():
    out = T.compute("EQ_MADE_UP", WELL)
    assert out["status"] == "abstained" and out["value"] is None and out["source"] is None
    assert out["failures"][0]["code"] == "UNKNOWN_EQUATION"
    checked = T.check_applicability("EQ_MADE_UP", WELL)
    assert checked["passed"] is False and checked["failures"][0]["code"] == "UNKNOWN_EQUATION"
    assert "EQ_MADE_UP" not in json.dumps([out, checked])  # the id is not repeated in a result


def test_sparql_runs_select_and_ask_on_the_ontology_only():
    rows = T.sparql_select("SELECT ?e WHERE { ?e a petro:Equation }")  # prefix bound by the graph
    assert {r["e"].rsplit("#", 1)[1] for r in rows["rows"]} == set(CATALOG)
    assert rows["columns"] == ["e"] and rows["truncated"] is False
    assert T.sparql_select("ASK { ?s ?p ?o }") == {"ask": True}
    everything = T.sparql_select("SELECT * WHERE { ?s ?p ?o }")
    assert len(everything["rows"]) == T.MAX_ROWS and everything["truncated"] is True
    # words that are keywords elsewhere are fine as text and as variable names
    assert "rows" in T.sparql_select('SELECT ?add WHERE { ?add rdfs:label ?l FILTER regex(?l, "load from") }')


@pytest.mark.parametrize("query,says", [
    ("INSERT DATA { <urn:a> <urn:b> <urn:c> }", "not a SPARQL query"),
    ("DELETE WHERE { ?s ?p ?o }", "not a SPARQL query"),
    ("DROP ALL", "not a SPARQL query"),
    ("LOAD <http://example.org/x.ttl>", "not a SPARQL query"),
    ("not sparql at all", "not a SPARQL query"),
    ("SELECT ?x WHERE { ?x ?y }", "not a SPARQL query"),
    ("CONSTRUCT { ?s ?p ?o } WHERE { ?s ?p ?o }", "only SELECT and ASK"),
    ("DESCRIBE petro:EQ_PI_RADIAL_SS", "only SELECT and ASK"),
    ("SELECT * WHERE { SERVICE <http://example.org/sparql> { ?s ?p ?o } }", "SERVICE"),
    ("SELECT * WHERE { ?a ?b ?c { SELECT * WHERE { SERVICE <http://example.org/s> { ?s ?p ?o } } } }",
     "SERVICE"),
    ("SELECT * FROM <http://example.org/g.ttl> WHERE { ?s ?p ?o }", "FROM"),
    ("ASK FROM NAMED <http://example.org/g.ttl> { GRAPH ?g { ?s ?p ?o } }", "FROM"),
])
def test_sparql_refuses_whatever_could_write_or_reach_outside_the_graph(query, says):
    before = len(T.default_store().graph)
    result = T.sparql_select(query)
    assert set(result) == {"error"} and says in result["error"]
    assert len(T.default_store().graph) == before


def test_vocabulary_covers_every_symbol_the_equations_use():
    vocab = T.list_vocabulary()
    used = {v.symbol for s in CATALOG.values() for v in [*s.variables, s.output]}
    assert used <= {v["symbol"] for v in vocab["variables"]} == set(T.SYMBOLS)
    assert vocab["computable_targets"] == T.TARGETS == ["J", "q"]


def test_the_argument_schema_says_what_the_ontology_allows():
    situation = T.Situation.model_json_schema()
    assert {a: p["enum"] for a, p in situation["properties"].items()} == AXES
    assert situation["additionalProperties"] is False
    value = T.StatedValue.model_json_schema()
    assert value["properties"]["symbol"]["enum"] == T.SYMBOLS and value["additionalProperties"] is False
    assert get_args(get_args(T.Policy)[0]) == POLICIES


def _schema(tool):
    return getattr(tool, "inputSchema", None) or tool.input_schema  # mcp 1.x or 2.x


def _payload(result):
    if isinstance(result, tuple):  # mcp 1.x: (content, structured content)
        result = result[0]
    return json.loads(getattr(result, "content", result)[0].text)  # mcp 2.x: a result object


def test_mcp_server_exposes_the_same_tools():
    pytest.importorskip("mcp")
    from petropi.agent.mcp_server import INSTRUCTIONS, build_server
    server = build_server()
    listed = asyncio.run(server.list_tools())
    assert [t.name for t in listed] == [fn.__name__ for fn in T.TOOLS]
    assert all(t.description and _schema(t)["type"] == "object" for t in listed)
    assert all(t.annotations.model_dump(by_alias=True)["readOnlyHint"] is True for t in listed)
    solve = _schema(next(t for t in listed if t.name == "solve"))
    assert solve["required"] == ["target"]
    assert set(solve["properties"]) == {"target", "inputs", "context", "policy"}
    assert solve["properties"]["policy"]["enum"] == list(POLICIES)
    assert solve["$defs"]["StatedValue"]["required"] == ["symbol", "value"]
    assert solve["$defs"]["Situation"]["properties"]["phase"]["enum"] == AXES["phase"]
    assert "Do not replace it with your own number" in INSTRUCTIONS

    def call(name, **arguments):
        return _payload(asyncio.run(server.call_tool(name, arguments)))

    it = PILOT["PI-STD-005"]
    done = call("solve", target=it["target"], inputs=inputs_of(it), context=it["gold_context"])
    assert done["status"] == "computed" and done["value"] == pytest.approx(2500.0)
    assert done == T.solve(it["target"], inputs_of(it), it["gold_context"])
    gas = PILOT["PI-GAS-001"]
    refused = call("solve", target=gas["target"], inputs=inputs_of(gas), context=gas["gold_context"])
    assert refused["status"] == "refused" and refused["value"] is None
    twice = call("solve", target="J", inputs=[*WELL, {"symbol": "k", "value": 600, "unit": "md"}])
    assert twice["error"].startswith("BAD_ARGUMENTS")
    assert call("list_vocabulary")["computable_targets"] == ["J", "q"]
    assert call("sparql_select", query="ASK { petro:EQ_PI_RADIAL_SS a petro:Equation }") == {"ask": True}
