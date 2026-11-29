# Petro-Ontology-RAG (Paper E)

**Constraint-aware, ontology-grounded retrieval and execution for petroleum engineering QA.**

General RAG systems retrieve the right paragraph and then let the LLM do the arithmetic. In
engineering that fails quietly: a thickness given in metres is used as feet, a pseudo-steady-state
question gets the steady-state formula, a missing skin factor is invented. Petro-Ontology-RAG lets the LLM
*interpret* and lets verified code *compute*. Every equation has a machine-readable "manual"
(variables, units, validity ranges, flow assumptions, source), and a calculation runs only after
all checks pass. Otherwise the system refuses and says why.

> Status: **week 2 of a 4-week MVP**. Deterministic core, draft benchmark, RDF/OWL ontology with
> SHACL gates, 10 competency questions, OWL reasoning and the Neo4j graph view are in place;
> retrieval baselines, the LangGraph agent and evaluation follow. Results tables will be added only
> once measured.

## Ontology (week 2)

The equation rules the executor enforces now come from the ontology, not from Python code.

| Piece | What it does |
| --- | --- |
| `ontology/petro_core.ttl` | Classes for Equation, Variable, Source and four axes of applicability (flow regime, phase, geometry, pressure reference). Classes on each axis are pairwise disjoint. Reuses QUDT quantity kinds, SKOS labels (Korean + English synonyms) and PROV-O provenance. |
| `ontology/equations_pi.ttl` | 11 variables with canonical units and validity ranges; 5 equations with inputs, output, required situations, implementation key and source. |
| `ontology/shapes.ttl` | SHACL gates run in CI: every equation is executable and cited, every variable has a unit, bilingual labels and min ≤ max. |
| `ontology/cq/*.rq` | 10 competency questions in SPARQL (e.g. "which equations can be used under transient flow?", "which equations have all their inputs given q, pe, pwf?"). |
| `ontology/reasoner.py` | HermiT (OWL 2 DL) detects assumption conflicts as ontology inconsistency. A test checks it agrees with the Python validator on 90 cases. |
| `graph/neo4j_store.py` + `ontology/neo4j/queries/*.cypher` | Loads the same TTL into Neo4j with neosemantics and answers the graph queries used for GraphRAG. CI runs these against a real Neo4j. |

```bash
docker compose up -d neo4j          # Neo4j 5 + neosemantics, http://localhost:7474
python scripts/load_neo4j.py        # load ontology, print a sample GraphRAG subgraph
python -m petropi.ontology.shacl_check
```

## Example

```python
from petropi.physics.executor import run
from petropi.schemas import ExtractedInput as X, QueryContext

inputs = [X(symbol="k", value=50, unit="md"), X(symbol="h", value=9.144, unit="m"),
          X(symbol="mu", value=1.2, unit="cP"), X(symbol="Bo", value=1.25, unit="RB/STB"),
          X(symbol="re", value=1000, unit="ft"), X(symbol="rw", value=0.354, unit="ft"),
          X(symbol="S", value=2)]

run("EQ_PI_RADIAL_SS", inputs).value            # 0.7120 STB/day/psi (h converted 9.144 m -> 30 ft)
run("EQ_PI_RADIAL_SS", inputs,
    QueryContext(flow_regime="transient")).status  # "abstained": ASSUMPTION_VIOLATED
```

## What is in week 1

| Module | Role |
| --- | --- |
| `physics/units.py` | Pint with an oilfield alias layer. Default Pint reads `md` as milliday, `cp` as cup, `RB` as ronnabyte and `bbl` as a 31.5 gal barrel; all are tested. |
| `physics/equations.py` | Allow-listed PI and rate functions: steady state (boundary / average pressure) and pseudo-steady state (boundary −½ / average −¾), which differ by 5–8 %. Constant 1/141.2 as in the cited textbook. |
| `physics/catalog.py` | Equation specs, generated from the ontology since week 2. |
| `physics/validator.py` | Missing variables, dimensions and conversion, validity range, physical constraints (re > rw, pwf < pe), gauge/absolute pressure mixing, assumption conflicts. Reports all failures at once. |
| `physics/executor.py` | The only path to a number: validate, then call. No `eval`. |
| `benchmark/pilot_v0.jsonl` | Development set, 53 draft items (v0.6): explain 6, standard 6, implicit assumption 4, equation selection 6, unit-mixed 6, missing variable 6, assumption violation 6 (1 disputed), bubble point 6, gas well 2, skin limit 5 (2 disputed). Unique well per item, half written as natural sentences. Every gold label is reproduced by a test. |

## Run

```bash
pip install -e ".[dev,ontology]"
make test          # 200 tests (Neo4j tests need NEO4J_URI)
make bench         # regenerate the draft benchmark
```

## Honest limits

- Wells in the benchmark are synthetic textbook-style values, not Volve measurements.
- Benchmark items are drafts (`reviewed_by: null`) until a petroleum engineer reviews them.
- Formula cards in `cards/` cite Economides, Hill & Ehlig-Economides (1994) by equation and page; textbook examples 2-2 and 2-4 and Table 2-1 are reproduced as tests. The steady-state average-pressure form, absent from that book, is cited to Ahmed (2010), Eq. 6-31.
