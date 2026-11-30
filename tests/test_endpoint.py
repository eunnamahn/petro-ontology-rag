"""SPARQL endpoint access to the ontology, in three layers.

1. ``bind_parameters`` must give the rows RDFLib gives with ``initBindings``, for every competency
   question and every parameter set the ontology offers. Runs everywhere.
2. ``EndpointStore`` is exercised over HTTP against a small SPARQL Protocol server in this process,
   backed by RDFLib. Runs everywhere.
3. The same comparison against a real Apache Jena Fuseki, plus its read-only configuration. Runs
   when SPARQL_ENDPOINT_URL is set (CI job "fuseki", which starts the docker-compose service).
"""

import os
import socket
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from rdflib import BNode, Graph, Namespace, URIRef
from rdflib.compare import graph_diff, isomorphic
from rdflib.plugins.sparql import prepareQuery

from petropi.ontology.endpoint import (
    DEFAULT_URL,
    ENV_URL,
    EndpointError,
    EndpointStore,
    bind_parameters,
    compare,
    competency_cases,
    main,
    same_order,
)
from petropi.ontology.store import DEFAULT_FILES, PETRO, OntologyStore, cq_text, rows_of

REPO = Path(__file__).resolve().parents[1]
STORE = OntologyStore()
CASES = competency_cases(STORE)
CASE_IDS = [f"{name}-{i}" for i, (name, _) in enumerate(CASES)]

fuseki = pytest.mark.fuseki
needs_endpoint = pytest.mark.skipif(not os.environ.get(ENV_URL), reason=f"{ENV_URL} not set")


# --- 1. bindings written into the query text ---------------------------------------------------

def test_cases_cover_the_ten_questions():
    assert {name for name, _ in CASES} == {f"cq{i:02d}" for i in range(1, 11)}
    assert ("cq05", {"term": "생산지수"}) in CASES and ("cq04", {"stated": PETRO.TransientFlow}) in CASES


@pytest.mark.parametrize("name,bindings", CASES, ids=CASE_IDS)
def test_bound_query_gives_the_rows_of_init_bindings(name, bindings):
    text = bind_parameters(cq_text(name), bindings)
    assert same_order(rows_of(STORE.graph.query(text))) == same_order(STORE.cq(name, **bindings))


def test_values_after_the_query_asks_a_different_question():
    """Why the values are written in as constants. Appended after the query in a VALUES block, they
    are joined once the group has been evaluated, so the FILTER in cq05 never sees ?term."""
    appended = cq_text("cq05") + '\nVALUES (?term) { ("생산지수") }\n'
    assert rows_of(STORE.graph.query(appended)) == []
    assert [r["symbol"] for r in STORE.cq("cq05", term="생산지수")] == ["J"]


def test_parameters_are_replaced_in_patterns_and_filters_only():
    x = "<http://example.org/x>"
    query = ('PREFIX p: <http://example.org/?who#>  # ?who in a comment and a {\n'
             'SELECT ?s WHERE { ?s p:label "?who" , \'\'\'}?who{\'\'\' ; p:knows ?who , $who , ?whom .\n'
             '  FILTER NOT EXISTS { ?s p:hides ?who } }')
    bound = bind_parameters(query, {"who": URIRef("http://example.org/x")})
    assert bound == (query.replace("p:knows ?who , $who", f"p:knows {x} , {x}")
                          .replace("p:hides ?who", f"p:hides {x}"))
    prepareQuery(bound)


def test_several_parameters_and_python_values():
    bound = bind_parameters("ASK { ?s ?p ?o . FILTER (?n > 2) }",
                            {"s": PETRO.EQ_PI_RADIAL_SS, "n": 3, "o": "x"})
    integer = '"3"^^<http://www.w3.org/2001/XMLSchema#integer>'
    assert bound == f'ASK {{ <{PETRO.EQ_PI_RADIAL_SS}> ?p "x" . FILTER ({integer} > 2) }}'
    prepareQuery(bound)


def test_no_bindings_returns_the_query_unchanged():
    assert bind_parameters(cq_text("cq07"), {}) == cq_text("cq07")


@pytest.mark.parametrize("term", [
    'x" } UNION { ?v petro:symbol ?symbol } #',
    "x' } UNION { ?v petro:symbol ?symbol } #",
    'line one\n""" } UNION { ?v petro:symbol ?symbol } #',
    "back\\slash\\",
    "{ } ( ) < > # ?v $v",
])
def test_a_string_cannot_add_patterns(term):
    text = bind_parameters(cq_text("cq05"), {"term": term})
    assert rows_of(STORE.graph.query(text)) == []


@pytest.mark.parametrize("name", ["a b", "1x", "x}", "", "x) { (1) } #"])
def test_variable_names_are_checked(name):
    with pytest.raises(ValueError, match="not a variable name"):
        bind_parameters("ASK { ?s ?p ?o }", {name: 1})


def test_only_iris_and_literals_can_be_bound():
    with pytest.raises(TypeError):
        bind_parameters("ASK { ?s ?p ?o }", {"s": BNode()})
    with pytest.raises(TypeError):
        bind_parameters("ASK { ?s ?p ?o }", {"s": None})
    with pytest.raises(ValueError, match="not a valid IRI"):
        bind_parameters("ASK { ?s ?p ?o }", {"s": URIRef("http://example.org/a> <http://example.org/b")})


@pytest.mark.parametrize("query,message", [
    ("CONSTRUCT { ?x ?p ?s } WHERE { ?x ?p ?s }", "only SELECT and ASK"),
    ("DESCRIBE ?x WHERE { ?x ?p ?s }", "only SELECT and ASK"),
    ("SELECT ?s WHERE { ?s ?p ?o }", "only be used inside the braces"),
    ("SELECT ?x WHERE { ?x ?p ?s } ORDER BY ?s", "only be used inside the braces"),
    ("SELECT ?x", "no group graph pattern"),
    ('SELECT ?x WHERE { ?x ?p ?s , "open }', "unterminated string"),
])
def test_queries_that_cannot_take_bindings(query, message):
    with pytest.raises(ValueError, match=message):
        bind_parameters(query, {"s": 1})


# --- 2. the client, over HTTP, against a protocol server backed by RDFLib ------------------------

class _Protocol(BaseHTTPRequestHandler):
    """Just enough of the SPARQL 1.1 Protocol: a query sent directly by POST, JSON results back."""

    def do_POST(self):  # noqa: N802
        text = self.rfile.read(int(self.headers.get("Content-Length", "0"))).decode("utf-8")
        if self.path == "/not-json":
            return self._send(200, b"<html>hello</html>", "application/sparql-results+json")
        if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/sparql-query":
            return self._send(415, b"send application/sparql-query", "text/plain")
        try:
            body = STORE.graph.query(text).serialize(format="json")
        except Exception as e:  # a query RDFLib cannot parse or evaluate is the client's mistake
            return self._send(400, f"bad query: {e}".encode(), "text/plain")
        return self._send(200, body, "application/sparql-results+json")

    def _send(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def server_url():
    server = HTTPServer(("127.0.0.1", 0), _Protocol)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


@pytest.fixture()
def closed_url():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    return f"http://127.0.0.1:{port}/sparql"


def test_endpoint_store_agrees_with_the_local_store(server_url):
    assert compare(STORE, EndpointStore(server_url + "/sparql"), CASES) == []


def test_size_ask_and_typed_values(server_url):
    remote = EndpointStore(server_url + "/sparql")
    assert remote.size() == len(STORE.graph)
    assert remote.ask(f"ASK {{ ?s a <{PETRO.Equation}> }}") is True
    assert remote.ask("ASK { <http://example.org/s> <http://example.org/p> <http://example.org/o> }") is False
    (row,) = remote.cq("cq06", symbol="rw")
    assert row["unit"] == "foot" and (float(row["lo"]), float(row["hi"])) == (0.1, 2.0)
    assert isinstance(remote.cq("cq01", outSymbol="q")[0]["eq"], URIRef)


def test_result_of_the_wrong_kind_is_an_error(server_url):
    remote = EndpointStore(server_url + "/sparql")
    with pytest.raises(EndpointError, match="ASK result"):
        remote.select("ASK { ?s ?p ?o }")
    with pytest.raises(EndpointError, match="SELECT result"):
        remote.ask("SELECT ?s WHERE { ?s ?p ?o } LIMIT 1")


def test_http_error_carries_status_and_message(server_url):
    with pytest.raises(EndpointError, match="HTTP 400: bad query"):
        EndpointStore(server_url + "/sparql").select("SELEKT ?s")


def test_answer_that_is_not_json_results(server_url):
    with pytest.raises(EndpointError, match="did not send SPARQL JSON results"):
        EndpointStore(server_url + "/not-json").select("SELECT ?s WHERE { ?s ?p ?o }")


def test_unreachable_endpoint(closed_url):
    with pytest.raises(EndpointError, match="cannot reach"):
        EndpointStore(closed_url, timeout=2).size()


def test_url_comes_from_the_argument_then_the_environment(monkeypatch):
    monkeypatch.delenv(ENV_URL, raising=False)
    assert EndpointStore().url == DEFAULT_URL
    monkeypatch.setenv(ENV_URL, "http://example.org/ds/sparql")
    assert EndpointStore().url == "http://example.org/ds/sparql"
    assert EndpointStore("https://example.org/other").url == "https://example.org/other"
    with pytest.raises(ValueError, match="not an http"):
        EndpointStore("file:///etc/hostname")


def test_compare_names_the_question_that_differs():
    class Empty:
        def cq(self, name, **bindings):
            return []

    assert compare(STORE, Empty(), [("cq07", {}), ("cq03", {"situation": PETRO.GasFlow})]) == [
        "cq07(): 6 rows here, 0 rows at the endpoint"]
    (line,) = compare(STORE, Empty(), [("cq01", {"outSymbol": "q"})])
    assert line == "cq01(outSymbol='q'): 1 rows here, 0 rows at the endpoint"


def test_command_line_prints_the_comparison(server_url, closed_url, capsys):
    assert main([server_url + "/sparql"]) == 0
    out = capsys.readouterr().out
    assert f"{len(STORE.graph)} at the endpoint, {len(STORE.graph)} in the files" in out
    assert f"10 queries with {len(CASES)} parameter sets, 0 with different rows" in out
    assert main([closed_url]) == 2
    assert "cannot reach" in capsys.readouterr().err


# --- 3. a real Apache Jena Fuseki (docker compose up -d --build --wait fuseki) -------------------

def test_fuseki_configuration_names_the_files_the_store_reads_and_no_write_operation():
    """Runs everywhere: keeps docker/fuseki/config.ttl in step with OntologyStore's file list."""
    fuseki_ns = Namespace("http://jena.apache.org/fuseki#")
    assembler = Namespace("http://jena.hpl.hp.com/2005/11/Assembler#")
    config = Graph().parse(REPO / "docker" / "fuseki" / "config.ttl", format="turtle")
    served = sorted(str(f).rsplit("/", 1)[-1] for f in config.objects(None, assembler.data))
    assert served == sorted(DEFAULT_FILES)
    assert set(config.objects(None, fuseki_ns.operation)) == {fuseki_ns.query, fuseki_ns.gsp_r}
    names = {str(name) for name in config.objects(None, fuseki_ns.name)}
    assert names == {"petro", "sparql", "query", "data"}
    assert DEFAULT_URL == "http://localhost:3030/petro/sparql"


def _http(url, method="GET", body=None, content_type=None, accept=None):
    headers = {k: v for k, v in (("Content-Type", content_type), ("Accept", accept)) if v}
    request = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


@fuseki
@needs_endpoint
def test_fuseki_serves_the_triples_of_the_files():
    remote = EndpointStore()
    assert remote.size() == len(STORE.graph)
    status, body = _http(remote.url.rsplit("/", 1)[0] + "/data?default", accept="text/turtle")
    assert status == 200
    served = Graph().parse(data=body, format="turtle")
    if not isomorphic(served, STORE.graph):
        _, only_served, only_files = graph_diff(served, STORE.graph)
        pytest.fail(f"{len(only_served)} triples only at the endpoint, {len(only_files)} only in the files, "
                    f"for example {sorted(only_served)[:3]} and {sorted(only_files)[:3]}")


@fuseki
@needs_endpoint
def test_fuseki_answers_every_question_like_the_files():
    assert compare(STORE, EndpointStore(), CASES) == []


@fuseki
@needs_endpoint
def test_fuseki_handles_what_the_binding_code_escapes():
    remote = EndpointStore()
    for term in ['x" } UNION { ?v petro:symbol ?symbol } #', 'line one\n""" }', "back\\slash\\", "생산지수 "]:
        assert remote.cq("cq05", term=term) == []
    assert [r["symbol"] for r in remote.cq("cq05", term="생산지수")] == ["J"]


@fuseki
@needs_endpoint
def test_fuseki_refuses_every_write():
    remote = EndpointStore()
    dataset = remote.url.rsplit("/", 1)[0]
    server = "{0.scheme}://{0.netloc}".format(urlsplit(remote.url))
    before = remote.size()
    update = b"INSERT DATA { <http://example.org/s> <http://example.org/p> <http://example.org/o> }"
    triple = b"<http://example.org/s> <http://example.org/p> <http://example.org/o> ."
    attempts = [
        ("POST", f"{dataset}/update", update, "application/sparql-update"),
        ("POST", dataset, update, "application/sparql-update"),
        ("POST", remote.url, update, "application/sparql-update"),
        ("PUT", f"{dataset}/data?default", triple, "text/turtle"),
        ("POST", f"{dataset}/data?default", triple, "text/turtle"),
        ("DELETE", f"{dataset}/data?default", None, None),
        ("POST", f"{server}/$/datasets", b"dbName=extra&dbType=mem", "application/x-www-form-urlencoded"),
    ]
    for method, url, body, content_type in attempts:
        status, _ = _http(url, method, body, content_type)
        assert 400 <= status < 500, (method, url, status)
    assert remote.size() == before
