# Petro-Ontology-RAG (Paper E)

**Applicability-aware calculation for petroleum engineering questions: an LLM reads the question,
a machine-readable rule set decides whether an equation may be used, and allow-listed code computes.**

An LLM asked to compute a productivity index will usually produce a number. The failure that
matters is quiet: a thickness in metres used as feet, a pseudo-steady-state question answered with
the steady-state formula, a skin factor that was never given. This project lets the LLM *interpret*
and lets verified code *compute*. Every equation has a machine-readable "manual" (variables, units,
validity ranges, required flow situation, source), and a calculation runs only after every check
passes. Otherwise the system refuses and says why.

> **Status, 30 Nov 2026.** Working: the deterministic core, the ontology and its quality gates, a
> Neo4j view, a development benchmark, four comparison arms plus the proposed system, and an
> evaluation harness that runs on GitHub Actions. In progress: a second equation family (PVT
> correlations), a revised scoring protocol whose labels follow cited sources, an MCP server and a
> LangGraph agent over the same tools. **No result is claimed yet.** Development-set runs exist and
> have so far been used to debug the benchmark and the scorer (see "Honest limits").

## How an answer is produced

```
question ──> LLM extracts values, units, situation ──> rule-based equation selection
                                                             │
                              validator: presence, units, ranges, physics, situation
                                             │ pass                    │ fail
                              allow-listed function            refusal + failure codes
                                             │
                        number + unit conversions + cited source
```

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
run("EQ_PI_RADIAL_SS", inputs[:-1]).status         # "abstained": MISSING_VAR (skin factor)
```

Failure codes: `MISSING_VAR`, `UNIT_MISMATCH`, `OUT_OF_RANGE`, `NONPHYSICAL`,
`ASSUMPTION_VIOLATED`, `UNKNOWN_EQUATION`, `NO_APPLICABLE_EQUATION`.

## Ontology

| Piece | What it does |
| --- | --- |
| `ontology/petro_core.ttl` | Classes for Equation, Variable, Source and four axes of applicability: flow regime (steady state, pseudo-steady state, transient), phase (single-phase oil, two-phase, gas), geometry (radial, linear), pressure reference (boundary, average, measured). Classes on each axis are pairwise disjoint. Reuses QUDT quantity kinds, SKOS labels (Korean and English synonyms) and PROV-O provenance. |
| `ontology/equations_pi.ttl` | 12 variables with canonical units and validity ranges; 6 equations with inputs, output, required situation, implementation key and source (equation number and page). |
| `ontology/shapes.ttl` | SHACL gates run in CI: every equation is executable and cited, every variable has a unit, bilingual labels and min ≤ max. |
| `ontology/cq/*.rq` | 10 competency questions in SPARQL, e.g. "which equations can be used under transient flow?", "which equations have all their inputs given q, pe, pwf?". |
| `src/petropi/ontology/reasoner.py` | HermiT (OWL 2 DL) detects assumption conflicts as ontology inconsistency. A test checks that it agrees with the Python validator on 90 cases. |
| `src/petropi/graph/neo4j_store.py`, `ontology/neo4j/queries/*.cypher` | Loads the same TTL into Neo4j with neosemantics and answers five graph queries. CI runs them against a real Neo4j. |

The six equations: radial productivity index for steady state and pseudo-steady state, each
referenced to boundary or average pressure (they differ only in the constant subtracted in the log
term: 0, 1/2, 1/2, 3/4), PI from a production test, and rate from PI.

### What the ontology does at run time, and what is still code

| Read from the ontology (TTL) | Written in Python |
| --- | --- |
| Which equations exist, their inputs and output | The equation functions themselves (allow-list) |
| Canonical unit and validity range of each variable | Physical constraints: re > rw, pwf < pe, positive log-term denominator |
| The situation each equation requires on the four axes | Phase inferred from the bubble point; gauge/absolute pressure mixing |
| Source of each equation | The selection rule and its defaults |

OWL reasoning and SHACL run in tests and CI, not while answering. So at run time the ontology is a
declarative, cited rule set that a small rule engine reads. Moving the physical constraints into
the ontology is the next step, so that adding an equation family changes data rather than code.

```bash
docker compose up -d neo4j          # Neo4j 5 + neosemantics, http://localhost:7474
python scripts/load_neo4j.py        # load the ontology, print a sample subgraph
python -m petropi.ontology.shacl_check
```

## Evaluation

The benchmark is split by **where the gold answer comes from** (`benchmark/README.md`):

| File | Role | Items | Gold |
| --- | --- | --- | --- |
| `benchmark/pilot_v0.jsonl` | development | 53 | generated by the system, cross-checked by an independent hand calculation |
| `benchmark/textbook_v1.jsonl` | test, not yet run | 21 | printed textbook answers, independent hand calculations, out-of-scope questions |
| PVT test set | test, planned | set by a power calculation | published PVT problems and rule-made variants of them; kept in a private repository and hash-frozen before the PVT equations are added to the system |

The independent hand calculation (`scripts/reference_handcalc.py`) imports nothing from this
package. A test set refuses to run unless `ALLOW_TEST_SET=1`, so it is touched once, after the
system and prompts are frozen.

Comparison arms add one thing at a time:

| Arm | What the LLM gets |
| --- | --- |
| B0 | nothing |
| B1 | formula cards, applicability text removed |
| B2 | B1 + a unit-aware calculator tool |
| B3 | B2, with the applicability text on the cards |
| P | the LLM only extracts values, units and the situation; selection, validation and execution are deterministic |

The LLM arms (B0-B3) are told to decline when a method does not apply. The headline metric is
*invalid execution*: a number returned where no number should be. Scoring rules are in
`benchmark/README.md`.

```bash
python scripts/run_baselines.py --set pilot_v0 --repeats 3      # needs ANTHROPIC_API_KEY in .env
python scripts/analyze_results.py <directory with the <arm>.jsonl files>   # tables from stored replies
```

The `baselines` workflow (Actions tab) does the same with a repository secret and stores every
reply on the `baseline-results` branch.

## Modules

| Module | Role |
| --- | --- |
| `physics/units.py` | Pint with an oilfield alias layer. Default Pint reads `md` as milliday, `cp` as cup, `RB` as ronnabyte and `bbl` as a 31.5 gal barrel; all are tested. |
| `physics/equations.py` | Allow-listed PI and rate functions. Constant 1/141.2 as in the cited textbook. |
| `physics/catalog.py` | Equation specs, generated from the ontology. |
| `physics/validator.py` | Missing variables, dimensions and conversion, validity range, physical constraints, gauge/absolute pressure mixing, phase from the bubble point, situation conflicts. Reports all failures at once. |
| `physics/executor.py` | The only path to a number: validate, then call. No `eval`. |
| `baselines/runner.py`, `baselines/calculator.py`, `baselines/retrieval.py` | Arms B0-B3: prompt, BM25 over the formula cards, a calculator that evaluates a safe arithmetic AST with units. |
| `baselines/proposed.py` | Arm P: extraction prompt built from the ontology vocabulary, deterministic selection, guarded execution. |
| `baselines/scoring.py` | Outcomes, rates, item-level counts with exact intervals. |
| `cards/` | One formula card per equation, citing equation number and page only. |

## Run

```bash
pip install -e ".[dev,ontology]"
make test          # OWL tests need Java 17; Neo4j tests need NEO4J_URI
make lint
make bench         # regenerate the development benchmark
```

## Honest limits

- **Scope.** One equation family, six equations, single-equation questions. Transient flow, shape
  factors, horizontal wells and two-phase inflow are recognised and refused, not solved.
- **Benchmark.** Wells are synthetic textbook-style values, not field measurements. No independent
  petroleum engineer has reviewed the items, and none is available to this project. Labels are
  therefore being tied to cited sources, which limits any claim to conformance with published
  applicability conditions. Three items are set aside as disputed. Some refusal labels mean
  "outside the equation catalog" rather than "no defensible answer exists"; they are being revised.
- **Evidence.** LLM arms have run on the development set only, with models from one vendor. Those
  runs exposed labelling and scoring faults and are not reported as results.
- **Sources.** Formula cards cite Economides, Hill & Ehlig-Economides (1994) and Ahmed (2010) by
  equation and page; textbook examples 2-2 and 2-4 and Table 2-1 are reproduced as tests. No
  textbook or journal text is stored in this repository or used as a retrieval corpus.
- **Naming.** The Python package is `petropi` (the repository was renamed).
