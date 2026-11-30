"""RDFLib graph over the ontology files, plus named competency-question queries."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

from rdflib import Graph, Literal, Namespace, URIRef

ONTOLOGY_DIR = Path(__file__).resolve().parents[3] / "ontology"
PETRO = Namespace("https://eunnamahn.github.io/petro-ontology-rag/ontology#")
DEFAULT_FILES = ("petro_core.ttl", "equations_pi.ttl")


class OntologyStore:
    def __init__(self, files: tuple[str, ...] = DEFAULT_FILES, root: Path = ONTOLOGY_DIR) -> None:
        self.root = root
        self.graph = Graph()
        self.graph.bind("petro", PETRO)
        for f in files:
            self.graph.parse(root / f, format="turtle")

    def cq(self, name: str, **bindings: Any) -> list[dict[str, Any]]:
        """Run ontology/cq/<name>*.rq with variables bound by keyword (str -> Literal, URIRef kept)."""
        init = {k: v if isinstance(v, URIRef) else Literal(v) for k, v in bindings.items()}
        return rows_of(self.graph.query(cq_text(name, self.root), initBindings=init))

    def local(self, uri: URIRef | str) -> str:
        return str(uri).split("#")[-1]


def cq_text(name: str, root: Path = ONTOLOGY_DIR) -> str:
    """Text of the one file ontology/cq/<name>*.rq."""
    matches = sorted((root / "cq").glob(f"{name}*.rq"))
    if len(matches) != 1:
        raise KeyError(f"expected one CQ file for {name!r}, found {len(matches)}")
    return matches[0].read_text(encoding="utf-8")


def rows_of(result: Any) -> list[dict[str, Any]]:
    """Rows of a SELECT result as dicts of Python values. IRIs stay URIRef; unbound variables are left out."""
    return [{str(k): _py(v) for k, v in row.asdict().items()} for row in result]


def _py(v: Any) -> Any:
    return v.toPython() if isinstance(v, Literal) else v


@lru_cache(maxsize=1)
def default_store() -> OntologyStore:
    return OntologyStore()
