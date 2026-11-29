"""Load the ontology into a running Neo4j (see docker-compose.yml) and print a short summary.

Usage: NEO4J_URI=bolt://localhost:7687 NEO4J_PASSWORD=petropi-dev python scripts/load_neo4j.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from petropi.graph.neo4j_store import Neo4jStore  # noqa: E402

if __name__ == "__main__":
    store = Neo4jStore()
    try:
        print(store.load_ontology())
        for row in store.query("q4", available=["q", "pe", "pwf"]):
            print(row)
    finally:
        store.close()
