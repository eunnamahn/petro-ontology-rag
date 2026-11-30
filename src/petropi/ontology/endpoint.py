"""The competency questions over the SPARQL 1.1 Protocol (Apache Jena Fuseki, docker-compose.yml).

``OntologyStore`` answers the questions in ``ontology/cq`` from an in-process RDFLib graph.
``EndpointStore`` sends the same query files to a SPARQL endpoint, so a tool that is not this Python
package (Protégé, a notebook, another service) reads the same ontology and gets the same answers.
``compare`` checks that, and ``python -m petropi.ontology.endpoint`` prints the check for a running
endpoint.

The query files take parameters (``?outSymbol``, ``?stated`` ...). RDFLib binds them before it
evaluates the query (``initBindings``); the protocol has no such argument, so the values have to be
written into the query text. ``bind_parameters`` replaces each parameter by its value, as a constant.
Two ways of doing it with ``VALUES`` were tried first and do not give the same rows:

- ``VALUES`` appended after the query, which is what RDFLib's remote store does, joins the values
  after the group has been evaluated. A parameter used only inside ``FILTER`` or ``FILTER NOT
  EXISTS`` (cq04, cq05, cq08, cq10) is then still unbound where it is needed.
- ``VALUES`` at the start of the group binds early enough, but RDFLib 7.6.0 then answers cq04
  differently: the ``FILTER`` in the nested group inside ``NOT EXISTS`` does not see the value.

The endpoint is another way to read the ontology. The validator and the equation catalog read the
Turtle files through RDFLib and do not use it.
"""

from __future__ import annotations

import io
import os
import re
import sys
import urllib.error
import urllib.request
from collections.abc import Mapping
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from rdflib import RDF, RDFS, SKOS, Literal, URIRef
from rdflib.query import Result, ResultException
from rdflib.term import Node

from petropi.ontology.store import ONTOLOGY_DIR, PETRO, OntologyStore, cq_text, default_store, rows_of

DEFAULT_URL = "http://localhost:3030/petro/sparql"
ENV_URL = "SPARQL_ENDPOINT_URL"

_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
_VARIABLE = re.compile(r"[?$](\w+)")
_IRIREF = re.compile(r'<[^<>"{}|^`\\\x00-\x20]*>')
_FORM = re.compile(r"\b(SELECT|ASK|CONSTRUCT|DESCRIBE)\b", re.IGNORECASE)


class EndpointError(RuntimeError):
    """The endpoint could not be reached, refused the request or sent something unreadable."""


def bind_parameters(query: str, bindings: Mapping[str, Any]) -> str:
    """The SELECT or ASK query with each bound variable replaced by its value.

    Values are IRIs (``URIRef``) or literals; any other Python value becomes a literal. RDFLib
    serialises them, so a string cannot end its own quotes and add patterns. Text in comments,
    strings and IRIs is left alone. A bound variable may be used only inside the braces of the
    query: one that is also selected or ordered by cannot be replaced by a constant.
    """
    if not bindings:
        return query
    for name in bindings:
        if not _NAME.match(name):
            raise ValueError(f"not a variable name: {name!r}")
    terms = {name: _term(value) for name, value in bindings.items()}
    out: list[str] = []
    head: list[str] = []  # the text before the first brace, without IRIs, strings and comments
    depth, opened = 0, False
    i, n = 0, len(query)
    while i < n:
        c = query[i]
        if c == "#":
            end = query.find("\n", i)
            end = n if end < 0 else end
        elif c == "<" and (iri := _IRIREF.match(query, i)):
            end = iri.end()
        elif c in "\"'":
            end = _string_end(query, i)
        elif c in "?$" and (variable := _VARIABLE.match(query, i)):
            name, end = variable.group(1), variable.end()
            if name in terms:
                if depth == 0:
                    raise ValueError(f"?{name} is bound, so it can only be used inside the braces")
                out.append(terms[name])
                i = end
                continue
        else:
            end = i + 1
            if c == "{":
                if not opened:
                    form = _FORM.search("".join(head))
                    if form is None or form.group(1).upper() not in ("SELECT", "ASK"):
                        raise ValueError("only SELECT and ASK queries take bindings")
                    opened = True
                depth += 1
            elif c == "}":
                depth -= 1
            elif not opened:
                head.append(c)
        out.append(query[i:end])
        i = end
    if not opened:
        raise ValueError("the query has no group graph pattern")
    return "".join(out)


def _term(value: Any) -> str:
    if value is None or (isinstance(value, Node) and not isinstance(value, (URIRef, Literal))):
        raise TypeError(f"only IRIs and literals can be bound, not {value!r}")
    if isinstance(value, URIRef):
        try:
            return value.n3()
        except Exception as e:  # RDFLib raises a bare Exception for an IRI it cannot write
            raise ValueError(f"not a valid IRI: {str(value)!r}") from e
    return (value if isinstance(value, Literal) else Literal(value)).n3()


def _string_end(query: str, start: int) -> int:
    """Position just after the string literal that begins at ``start``."""
    quote = query[start]
    long = query.startswith(quote * 3, start)
    close = quote * 3 if long else quote
    i = start + len(close)
    while i < len(query):
        if query[i] == "\\":
            i += 2
        elif query.startswith(close, i):
            return i + len(close)
        elif query[i] == "\n" and not long:
            break
        else:
            i += 1
    raise ValueError("unterminated string in the query")


class EndpointStore:
    """The competency questions answered by a SPARQL endpoint. Same ``cq`` interface as ``OntologyStore``."""

    def __init__(self, url: str | None = None, *, root: Path = ONTOLOGY_DIR, timeout: float = 10.0) -> None:
        self.url = url or os.environ.get(ENV_URL) or DEFAULT_URL
        if urlsplit(self.url).scheme not in ("http", "https"):
            raise ValueError(f"not an http(s) URL: {self.url!r}")
        self.root = root
        self.timeout = timeout

    def select(self, query: str) -> list[dict[str, Any]]:
        result = self._result(query)
        if result.type != "SELECT":
            raise EndpointError(f"{self.url} answered a SELECT query with a {result.type} result")
        return rows_of(result)

    def ask(self, query: str) -> bool:
        result = self._result(query)
        if result.type != "ASK":
            raise EndpointError(f"{self.url} answered an ASK query with a {result.type} result")
        return bool(result.askAnswer)

    def cq(self, name: str, **bindings: Any) -> list[dict[str, Any]]:
        """Run ontology/cq/<name>*.rq at the endpoint with variables bound by keyword."""
        return self.select(bind_parameters(cq_text(name, self.root), bindings))

    def size(self) -> int:
        """Number of triples in the default graph."""
        (row,) = self.select("SELECT (COUNT(*) AS ?n) WHERE { ?s ?p ?o }")
        return int(row["n"])

    def _result(self, query: str) -> Result:
        request = urllib.request.Request(
            self.url,
            data=query.encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/sparql-query; charset=utf-8",
                     "Accept": "application/sparql-results+json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = response.read()
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace").strip()[:300]
            raise EndpointError(f"{self.url} answered HTTP {e.code}: {detail}") from e
        except OSError as e:  # refused connection, unknown host, timeout
            raise EndpointError(f"cannot reach {self.url}: {e}") from e
        try:
            return Result.parse(io.BytesIO(body), format="json")
        except (ValueError, KeyError, TypeError, ResultException) as e:
            raise EndpointError(f"{self.url} did not send SPARQL JSON results: {e}") from e


def competency_cases(store: OntologyStore) -> list[tuple[str, dict[str, Any]]]:
    """Parameter sets for the ten competency questions, taken from the ontology itself:
    every equation, variable symbol, variable label and situation class it declares."""
    g = store.graph
    equations = sorted(set(g.subjects(RDF.type, PETRO.Equation)))
    symbols = sorted({str(s) for s in g.objects(None, PETRO.symbol)})
    labels = sorted({str(label) for v in g.subjects(RDF.type, PETRO.Variable)
                     for p in (SKOS.prefLabel, SKOS.altLabel) for label in g.objects(v, p)})
    axes = sorted(set(g.subjects(RDFS.subClassOf, PETRO.Situation)))
    situations = sorted({c for axis in axes for c in g.subjects(RDFS.subClassOf, axis)})
    references = sorted(set(g.subjects(RDFS.subClassOf, PETRO.PressureReference)))
    inputs = sorted({" ".join(sorted(str(g.value(v, PETRO.symbol))
                                     for v in g.objects(eq, PETRO.hasInputVariable)))
                     for eq in equations})
    cases: list[tuple[str, dict[str, Any]]] = []
    cases += [("cq01", {"outSymbol": s}) for s in symbols]
    cases += [("cq02", {"eq": eq}) for eq in equations]
    cases += [("cq03", {"situation": c}) for c in situations]
    cases += [("cq04", {"stated": c}) for c in situations]
    cases += [("cq05", {"term": t}) for t in labels]
    cases += [("cq06", {"symbol": s}) for s in symbols]
    cases += [("cq07", {})]
    cases += [("cq08", {"pressureReference": c}) for c in references]
    cases += [("cq09", {"symbol": s}) for s in symbols]
    cases += [("cq10", {"available": given}) for given in [*inputs, " ".join(symbols), ""]]
    return cases


def compare(local: Any, remote: Any, cases: list[tuple[str, dict[str, Any]]] | None = None) -> list[str]:
    """Competency questions whose rows differ between two stores, one line each. Empty when they agree.

    Row order is not compared: several of the queries order by one column only, and the order of
    rows that tie there is up to the engine.
    """
    if cases is None:
        cases = competency_cases(local)
    different = []
    for name, bindings in cases:
        a, b = same_order(local.cq(name, **bindings)), same_order(remote.cq(name, **bindings))
        if a != b:
            given = ", ".join(f"{k}={_short(v)}" for k, v in bindings.items())
            different.append(f"{name}({given}): {len(a)} rows here, {len(b)} rows at the endpoint")
    return different


def same_order(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The rows sorted by their content, so that two answers can be compared without their order."""
    return sorted(rows, key=lambda row: sorted((k, _sort_text(v)) for k, v in row.items()))


def _sort_text(value: Any) -> str:
    if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
        return format(float(value), ".12g")
    return str(value)


def _short(value: Any) -> str:
    return str(value).split("#")[-1] if isinstance(value, URIRef) else repr(str(value))


def main(argv: list[str] | None = None) -> int:
    """Compare a running endpoint with the Turtle files. Exit code 0 same, 1 different, 2 unreachable."""
    args = sys.argv[1:] if argv is None else argv
    local, remote = default_store(), EndpointStore(args[0] if args else None)
    cases = competency_cases(local)
    try:
        served = remote.size()
        different = compare(local, remote, cases)
    except EndpointError as e:
        print(e, file=sys.stderr)
        return 2
    here = len(local.graph)
    print(f"endpoint  {remote.url}")
    print(f"triples   {served} at the endpoint, {here} in the files")
    print(f"questions {len({name for name, _ in cases})} queries with {len(cases)} parameter sets, "
          f"{len(different)} with different rows")
    for line in different:
        print(f"  {line}")
    return 0 if served == here and not different else 1


if __name__ == "__main__":
    sys.exit(main())
