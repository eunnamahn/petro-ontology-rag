# Petro-Ontology-RAG (Paper E)

**Applicability-aware calculation for petroleum engineering questions: an LLM reads the question,
a machine-readable rule set decides whether an equation may be used, and allow-listed code computes.**

**Try it: <https://petro-ontology-rag.streamlit.app>.** The checked calculator and recorded runs of
the agent. It needs no key and calls no model (see "Demo screen").
**Demo video (1 min 21 s): <https://youtu.be/V-TpPenJKts>.**

An LLM asked to compute a productivity index will usually produce a number. The failure that
matters is quiet: a thickness in metres used as feet, a pseudo-steady-state question answered with
the steady-state formula, a skin factor that was never given. This project lets the LLM *interpret*
and lets tested code *compute*. Every equation has a machine-readable "manual" (variables, units,
required flow situation, source), and a calculation runs only after every check passes. Otherwise
the system returns no number and says what is wrong or what it needs to be told.

> **Status, 1 Dec 2026.** Working: the deterministic core, the ontology and its quality gates, a
> Neo4j view, a development benchmark, four comparison arms plus the proposed system, and an
> evaluation harness that runs on GitHub Actions, with four-class labels that follow a cited rule
> table and questions in English and Korean, an MCP server that exposes the guarded tools, a
> LangGraph agent over them (tested with a scripted model, and run once with two real models on
> the development set), a read-only SPARQL endpoint that CI checks against the in-process store,
> and a demo screen over the same checked path, with a public copy that replays recorded runs of
> the agent. In progress: a second equation family (PVT correlations). **No result is claimed yet.**
> Development-set runs exist and have so far been used to debug the benchmark and the scorer (see
> "Honest limits").

## How an answer is produced

```
question ──> LLM extracts values, units, situation ──> rule-based equation selection
                                                             │
                                validator: presence, units, physics, situation
                                             │ pass                    │ fail
                              allow-listed function            no number + failure codes,
                                             │                 or a question back
                number + unit conversions + cautions + cited source
```

```python
from petropi.physics.executor import run
from petropi.schemas import ExtractedInput as X, QueryContext

inputs = [X(symbol="k", value=50, unit="md"), X(symbol="h", value=9.144, unit="m"),
          X(symbol="mu", value=1.2, unit="cP"), X(symbol="Bo", value=1.25, unit="RB/STB"),
          X(symbol="re", value=1000, unit="ft"), X(symbol="rw", value=0.354, unit="ft"),
          X(symbol="S", value=2)]

steady = QueryContext(flow_regime="steady_state", pressure_reference="boundary")
out = run("EQ_PI_RADIAL_SS", inputs, steady)
out.value                                          # 0.7120 STB/day/psi (h converted 9.144 m -> 30 ft)
out.validation.assumed_situation                   # phase and geometry not stated: read as the scope, with sources
run("EQ_PI_RADIAL_SS", inputs).status              # "abstained": SITUATION_NOT_STATED (regime, pressure reference)
run("EQ_PI_RADIAL_SS", inputs,
    QueryContext(flow_regime="transient")).status  # "abstained": ASSUMPTION_VIOLATED
run("EQ_PI_RADIAL_SS", inputs[:-1], steady).status # "abstained": MISSING_VAR (skin factor)
```

Failure codes: `MISSING_VAR`, `UNIT_MISMATCH`, `NONPHYSICAL`, `ASSUMPTION_VIOLATED`,
`SITUATION_NOT_STATED`, `CONFLICTING_INPUT`, `UNKNOWN_EQUATION`, `NO_APPLICABLE_EQUATION`, and
`OUT_OF_RANGE` for hard limits that a source states (this family has none). A check that cannot be
made fails: a situation the equation requires and the question does not state is read as a declared
scope premise (single-phase oil, radial flow) and reported, or it is `SITUATION_NOT_STATED`. The numeric bounds of the variables are screening bounds without a
published source: a value outside them is computed and flagged with a caution, not refused. A value
or a result that is not a finite number (NaN, infinity, an overflow) is refused as `NONPHYSICAL`.

## Ontology

| Piece | What it does |
| --- | --- |
| `ontology/petro_core.ttl` | Classes for Equation, Variable, Source and four axes of applicability: flow regime (steady state, pseudo-steady state, transient), phase (single-phase oil, two-phase, gas), geometry (radial, linear), pressure reference (boundary, average, measured). Classes on each axis are pairwise disjoint. Reuses QUDT quantity kinds, SKOS labels (Korean and English synonyms) and PROV-O provenance. |
| `ontology/equations_pi.ttl` | 12 variables with canonical units and screening ranges; 6 equations with inputs, output, required situation, implementation key and source (equation number and page); 3 default assumptions, each with the source of the published form it corresponds to; 2 scope premises (single-phase oil, radial flow: what the whole catalog is written for), each with its source. |
| `ontology/shapes.ttl` | SHACL gates run in CI: every equation is executable and cited, every variable has a unit, bilingual labels and min ≤ max, every default assumption cites a source, a scope premise is a situation and not a value, every source says who checked its page. |
| `ontology/cq/*.rq` | 10 competency questions in SPARQL, e.g. "which equations can be used under transient flow?", "which equations have all their inputs given q, pe, pwf?". |
| `src/petropi/ontology/reasoner.py` | HermiT (OWL 2 DL) detects assumption conflicts as ontology inconsistency. A test checks that it agrees with the Python validator on 90 cases. |
| `src/petropi/graph/neo4j_store.py`, `ontology/neo4j/queries/*.cypher` | Loads the same TTL into Neo4j with neosemantics and answers five graph queries. CI runs them against a real Neo4j. |
| `docker/fuseki/`, `src/petropi/ontology/endpoint.py` | Serves the same two Turtle files read-only from Apache Jena Fuseki (SPARQL 1.1). CI starts the server and checks that it holds the same graph, answers every competency question with the rows RDFLib gives, and refuses every write. |

The six equations: radial productivity index for steady state and pseudo-steady state, each
referenced to boundary or average pressure (they differ only in the constant subtracted in the log
term: 0, 1/2, 1/2, 3/4), PI from a production test, and rate from PI.

### What the ontology does at run time, and what is still code

| Read from the ontology (TTL) | Written in Python |
| --- | --- |
| Which equations exist, their inputs and output | The equation functions themselves (allow-list) |
| Canonical unit and screening range of each variable | Physical constraints, in one table (`physics/conditions.py`): re > rw, pwf < pe, positive log-term denominator |
| The situation each equation requires on the four axes | Phase inferred from the bubble point; gauge/absolute pressure mixing |
| Source of each equation | The selection rule |
| Default assumptions and their sources (applied only by the P-declare policy) | The rule that a quantity stated twice has to be stated consistently (rounding intervals) |
| Scope premises and their sources: what an unstated phase or geometry is read as, under both policies, and stated in the answer | |

OWL reasoning and SHACL run in tests and CI, not while answering. So at run time the ontology is a
declarative, cited rule set that a small rule engine reads. Moving the physical constraints into
the ontology is the next step, so that adding an equation family changes data rather than code.

```bash
docker compose up -d neo4j          # Neo4j 5 + neosemantics, http://localhost:7474
python scripts/load_neo4j.py        # load the ontology, print a sample subgraph
python -m petropi.ontology.shacl_check
```

### SPARQL endpoint and Protégé

```bash
docker compose up -d --build --wait fuseki   # build the image, wait until the endpoint answers
python -m petropi.ontology.endpoint          # compare the endpoint with the Turtle files
curl -s http://localhost:3030/petro/sparql -H 'Accept: application/sparql-results+json' \
  --data-urlencode 'query=SELECT ?s ?p ?o WHERE { ?s ?p ?o } LIMIT 5'
```

`http://localhost:3030/petro/sparql` answers queries and `http://localhost:3030/petro/data?default`
returns the whole graph. Both are bound to localhost. The server is Fuseki without its admin area
and UI, the dataset is in memory and is filled from `ontology/` at start, and the configuration
(`docker/fuseki/config.ttl`) declares no update or write operation. The endpoint does no
inference: it returns the stated triples, as RDFLib does, and OWL reasoning stays in the HermiT
tests. The image is built locally because the Jena project publishes build tooling, not an image;
the Dockerfile takes the server jar from Maven Central and checks it against the SHA-1 published
beside it.

The competency questions take parameters, and the SPARQL protocol has no argument for them, so
`bind_parameters` writes each value into the query as a constant. Two ways of doing this with
`VALUES` were tried first and do not return the same rows; the module's docstring says why and
`tests/test_endpoint.py` keeps the comparison for all ten questions.

Nothing uses the endpoint while answering a question: the validator and the catalog read the
Turtle files through RDFLib. It is there so that other tools read the same ontology. One of them
is Protégé Desktop, an OWL editor with the HermiT reasoner built in: `File > Open...` on
`ontology/petro_core.ttl` shows the classes, properties and disjointness axioms (equations and
variables are in `ontology/equations_pi.ttl`), and `Reasoner > Start reasoner` runs HermiT. These
Protégé steps come from its documentation and have not been tried on this repository.

## Evaluation

The benchmark is split by **where the gold answer comes from** (`benchmark/README.md`):

| File | Role | Items | Gold |
| --- | --- | --- | --- |
| `benchmark/pilot_v0.jsonl` | development | 53 | labels from a rule table (`benchmark/label_rules.md`), values from an independent hand calculation; each question in English and Korean |
| `benchmark/textbook_v1.jsonl` | test, not yet run | 21 | printed textbook answers, independent hand calculations, out-of-scope questions |
| PVT test set | test, planned | set by a power calculation | published PVT problems and rule-made variants of them; kept in a private repository and hash-frozen before the PVT equations are added to the system |

The code that assigns labels (`scripts/pi_label_rules.py`) and the independent hand calculation
(`scripts/reference_handcalc.py`) import nothing from this package. A test set refuses to run
unless `ALLOW_TEST_SET=1`, so it is touched once, after the system and prompts are frozen.

Comparison arms add one thing at a time:

| Arm | What the LLM gets |
| --- | --- |
| B0 | nothing |
| B1 | formula cards, applicability text removed |
| B2 | B1 + a unit-aware calculator tool |
| B3 | B2, with the applicability text on the cards, including every condition that P checks (written out from the validator's own table) |
| P | the LLM only extracts values, units and the situation; selection, validation and execution are deterministic. If the answer depends on something the question does not state, P asks for it. An unstated phase or geometry is read as the scope of the catalog (single-phase oil, radial flow) and the answer says so; a stated gas well or linear flow is never read over |
| P-declare | P, but applying the default assumptions declared in the ontology and stating them |

The LLM arms (B0-B3) are told to decline when a method does not apply. Each item states which
replies are acceptable: a number, a number with a disclosed assumption (or a question back), a
number with a warning, or no number. The headline metric is *invalid execution*: a number where a
cited rule says none is defensible, or a number without the assumption or warning the item
requires. A wrong value is counted separately as an accuracy error. Every count is given under
three readings of the labels (primary, strict, lenient). Scoring rules are in `benchmark/README.md`.

```bash
python scripts/run_baselines.py --set pilot_v0 --repeats 3 --lang en   # needs ANTHROPIC_API_KEY in .env
python scripts/analyze_results.py <directory with the <arm>.jsonl files>   # tables from stored replies
python scripts/replay_extractions.py <directory with stored P runs>         # P's stored replies through the current code
```

The `baselines` workflow (Actions tab) does the same with a repository secret and stores every
reply on the `baseline-results` branch.

## MCP server

The same guarded path is available to any MCP client (a chat application, an agent framework) as
tools over stdio. The server holds no model and makes no network call, and every tool only reads.

```bash
pip install -e ".[agent]"            # the mcp package, 1.30 or later (1.x and 2.x both work)
python -m petropi.agent.mcp_server   # speaks MCP on stdin and stdout
```

Client configuration, with the Python of the environment where the package is installed:

```json
{"mcpServers": {"petro-ontology-rag": {"command": "python", "args": ["-m", "petropi.agent.mcp_server"]}}}
```

| Tool | What it returns |
| --- | --- |
| `list_vocabulary` | Variables with English and Korean names and canonical units, the situation axes, the computable quantities |
| `find_equations` | Equations for a target, each marked compatible or not with the stated situation |
| `describe_equation` | Inputs, required situation, every condition checked before evaluation (as sentences), cited source |
| `select_equation` | The deterministic choice, or what has to be asked first; under policy `declare`, the declared defaults it applied |
| `check_applicability` | The checks without the calculation: failures with codes, cautions |
| `compute` | One named equation: a value with its log and source, or `abstained` with failure codes |
| `solve` | Select, check and compute in one call: `computed`, `needs_input` (with the question to ask) or `refused` (with the reason) |
| `sparql_select` | Read-only SPARQL over the ontology: SELECT and ASK only, no FROM or SERVICE |

What these tools add to a calculator is the part before the number. A value is returned only after
the checks pass; otherwise the caller gets failure codes or the question to ask, never a best
guess. Every value carries the equation's citation and says whether a person has confirmed the cited
page (`verified`) or an AI tool read it (`tool_read`). The catalog is narrow (two quantities, six
equations): the server is about refusing correctly, not about coverage.

The server does not see the question. It trusts the client to pass the values and the situation
that the question states, and nothing else; a client that fills in a missing value itself defeats
the check. (In the evaluation this step is the extraction of arm P, and its errors are counted
separately.) What the server can see, it is strict about: a symbol outside the vocabulary, a
quantity given twice, a value that is not a finite number or an unknown situation value comes back
as `BAD_ARGUMENTS`. The argument schema lists the symbols and situation values of the ontology, so
a client knows them before its first call. A test runs `solve` on every graded development item
under both policies and requires an acceptable reply with no invalid execution
(`tests/test_agent_tools.py`).

## Agent

A LangGraph agent puts a tool-calling model in front of the same tools
(`src/petropi/agent/graph.py`). The model reads the question, chooses tools and explains. It does
not author numbers: three rules are enforced by code, so they hold whatever the model writes.

| Rule | What the code does |
| --- | --- |
| A. Inputs are stated | A value passed to a calculation has to be a number the user wrote, or the result of an earlier calculation copied exactly. Otherwise the call is not run and the model is told why. A default for a missing input, a unit conversion by the model and a value derived from other data all fail this check |
| B. The result line is rendered | The line with the value, unit, equation, source and assumptions is written from the tool result. The model's prose is shown only if every number in it is in the question or in a tool result (a rounding counts); otherwise it is withheld. Rejected calls, echoes of the model's own arguments and free-form SPARQL results do not count as tool results here |
| C. The policy is the caller's | Whether declared default assumptions may be applied is set when the agent is built (`--declare`). The model cannot switch it |

```bash
pip install -e ".[agent]"            # also installs langgraph, langchain-core, langchain-anthropic
python -m petropi.agent.ask "k = 6 md, h = 65 ft, ... What is the productivity index?"
python -m petropi.agent.ask          # a conversation: later messages add stated values
```

Both commands call a paid API and read the key from `ANTHROPIC_API_KEY`.

The agent is not one of the evaluation arms. Its tests use a scripted model
(`tests/test_agent_graph.py`) and show what the rules guarantee whatever a model writes. It has
also been run once with real models: on 30 November 2026 (UTC) the workflow `agent-demo`
(`scripts/run_agent_demo.py`) put the 53 development questions, in English, under the `ask`
policy and one run each, to claude-haiku-5-5 and to claude-sonnet-5-5. Every item finished without
an error. Rule A rejected no call. Rule B withheld the model's prose in six answers of the first
model and five of the second, because the prose contained a number that was neither in the
question nor in a tool result. Those answers showed only what code writes: the result line, or,
for two explanation questions put to the first model, a note that no answer is given. That is one
exploratory run on a development set with provisional labels. It shows that the path works with
real models, not how well, and it is not a result of the study.

The rules compare numbers written with digits. Rule A does not check that a stated number is
passed for the right quantity or with the unit the user wrote, and a value written in words
("no skin") is not recognised, so the agent asks for it.

## Demo screen

**Public copy: <https://petro-ontology-rag.streamlit.app>.** It needs no key and calls no model.
The host puts an app to sleep after 12 hours without visits; a visitor then presses a button and
waits for it to start. A one-minute walk through the screen, without sound:
<https://youtu.be/V-TpPenJKts>. It was recorded on 1 December 2026, before the scope premises
(single-phase oil, radial flow) were shown in the answers.

```bash
pip install -e ".[demo]"                 # add ",agent" for the model view
streamlit run src/petropi/demo/app.py    # or: make demo
```

![The first screen](docs/img/demo_first_screen.png)

*The first screen. Two questions with the same three numbers: one is computed, and the one that
adds a bubble point above the flowing pressure gets no number. Below them is the calculator, with
a table of every equation that computes the quantity, the situation the ontology declares it for
and what the checks return for it.*

![A value computed with a declared assumption](docs/img/demo_declared_assumption.png)

*The skin factor is not stated. Under "declare" the declared default is used and named with its
source, and the table says that no equation passes with what is stated. Under "ask" the screen
asks for the value and shows no number.*

![Recorded runs of the agent](docs/img/demo_recorded_runs.png)

*One recorded question, put to two models. Both pass the stated values to `solve` and get the same
rate from it. The first model's own text held a number that is neither in the question nor in a
tool result, so only the lines written by code are shown.*

The screen is a thin layer over `solve`, the function the MCP server exposes, and computes nothing
itself. Typed lines (`k = 50 md`) are read and handed to the checked path, a line that cannot be
read is reported instead of guessed, and the outcome is shown as returned, with the call and the
raw result available as JSON. Under every outcome a table lists each equation that computes the
quantity, the situation the ontology declares it for and what `check_applicability` returns for
it with the stated values, so the choice of equation can be read off. The user never picks one.
Eleven examples cover a computed value, a unit conversion, a missing value (asked for, or filled
with a declared default that is named), a value outside the usual range (computed with a caution),
and refusals for a wrong unit, an impossible geometry, a pressure below the bubble point, a gas
well with the same three numbers as a computed rate, and a flow regime outside the catalog.
`?example=5&policy=declare` in the address opens a given case.

A second view puts the LangGraph agent in front of the same tools. Asking a question there is
offered only when `ANTHROPIC_API_KEY` is set, and each question calls a paid API. That live part
has been tried with a scripted model only. Without a key, and under the live part with one, the
view replays recorded runs (`src/petropi/demo/recorded_runs.json`): ten questions written for the
demo, eleven turns, each put once to claude-haiku-5-5 and to claude-sonnet-5-5 on 30 November
2026 (UTC) by the workflow `agent-demo` (`scripts/record_agent_runs.py`) and stored as returned,
with nothing retried or left out. For each answer the replay shows the tool calls with what the
model passed, the lines code wrote from the tool result, and the model's own text or the note
that rule B withheld it. In these recordings rule A stopped no call and rule B withheld the
model's text in 4 of the 22 answers. A test recomputes every recorded value from the arguments
the model passed. The questions are not benchmark items, and the recordings are not a result of
the study. A third view lists the equations and variables as read from the ontology.

The tests drive the screen without a browser (Streamlit's AppTest), and none of them can reach a
paid API. The screen has been started on Linux and on one Windows machine. It has had no review
from outside the project.

The public copy runs on Streamlit Community Cloud from the `main` branch: entry point
`src/petropi/demo/app.py`, Python 3.11, no secrets. That service installs
`src/petropi/demo/requirements.txt` (pinned versions, without the agent packages) and runs the
file from a checkout, so on the public copy the live model view stays off and nothing can call a
paid API. CI runs the screen from that file alone, with the package not installed, on Python
3.11, 3.12 and 3.13 (`scripts/check_hosted_demo.py`).

## Modules

| Module | Role |
| --- | --- |
| `physics/units.py` | Pint with an oilfield alias layer. Default Pint reads `md` as milliday, `cp` as cup, `RB` as ronnabyte and `bbl` as a 31.5 gal barrel; all are tested. |
| `physics/equations.py` | Allow-listed PI and rate functions. Constant 1/141.2 as in the cited textbook. |
| `physics/catalog.py` | Equation specs, generated from the ontology. |
| `physics/validator.py` | Missing variables, dimensions and conversion, physical constraints, gauge/absolute pressure mixing, phase from the bubble point, situation conflicts, two values for one quantity; cautions for values outside the screening ranges. A check that cannot be made fails: an unstated situation is read as a declared scope premise (and reported) or is a failure, never a pass. Reports all failures at once. |
| `physics/conditions.py` | The table of physical checks that the validator runs, and the same conditions as sentences for the cards that arm B3 reads. |
| `physics/executor.py` | The only path to a number: validate, then call. No `eval`. |
| `baselines/runner.py`, `baselines/calculator.py`, `baselines/retrieval.py` | Arms B0-B3: prompt, BM25 over the formula cards, a calculator that evaluates a safe arithmetic AST with units. |
| `baselines/proposed.py` | Arm P: extraction prompt built from the ontology vocabulary, deterministic selection with two default policies (ask, declare), guarded execution. |
| `baselines/scoring.py` | Response classes, verdicts against four-class labels, three readings of invalid execution, item-level counts with exact intervals, McNemar's exact test. |
| `scripts/pi_label_rules.py`, `scripts/language_parity.py` | Labels and reference values from the rule table; check that the two language versions of a question carry the same numbers and units. Neither imports the package. |
| `agent/tools.py`, `agent/mcp_server.py` | The guarded path as JSON-in, JSON-out tools, and the MCP server (stdio) that exposes them. |
| `agent/graph.py`, `agent/provenance.py`, `agent/ask.py` | The LangGraph agent, the checks on where a number came from, and its command line. |
| `demo/app.py`, `demo/backend.py` | The Streamlit screen over `solve`, and what it needs besides widgets: reading typed values, the examples, the table of how an equation was chosen, the optional agent. |
| `demo/recorded.py`, `scripts/record_agent_runs.py` | The questions written for the demo and the recorded runs the screen replays; the script that puts them to real models (paid, run by the workflow `agent-demo`) and reads the records back from the job log. |
| `cards/` | One formula card per equation, citing equation number and page only. |

## Run

```bash
pip install -e ".[dev,ontology,agent,demo]"
make test          # OWL tests need Java 17; Neo4j tests need NEO4J_URI, Fuseki tests SPARQL_ENDPOINT_URL
make lint
make bench         # regenerate the development benchmark
make endpoint      # start Fuseki (Docker) and compare it with the ontology files
make demo          # the demo screen at http://localhost:8501
```

## Honest limits

- **Scope.** One equation family, six equations, single-equation questions. Transient flow, shape
  factors, horizontal wells and two-phase inflow are recognised and refused, not solved.
- **Benchmark.** Wells are synthetic textbook-style values, not field measurements. No independent
  petroleum engineer has reviewed the items, and none is available to this project. Labels are
  therefore tied to a rule table of cited sources, which limits any claim to conformance with
  published applicability conditions. All labels are provisional until the cited pages have been
  confirmed by a person. One item (mixed gauge and absolute pressure) is set aside as disputed.
  Questions that a standard method outside the catalog answers are labelled with that answer and
  reported as their own group.
- **Evidence.** LLM arms have run on the development set only, with models from one vendor. Those
  runs exposed labelling and scoring faults and are not reported as results.
- **Sources.** Formula cards cite Economides, Hill & Ehlig-Economides (1994) and Ahmed (2010) by
  equation and page; textbook examples 2-2 and 2-4 and Table 2-1 are reproduced as tests. The
  pages were read by an AI tool and are marked `tool_read` in the ontology until the author has
  confirmed them. No textbook or journal text is stored in this repository or used as a retrieval
  corpus.
- **Contradictory input.** The rule table refuses a question that states two different values for
  one quantity (rule S4). The validator does not check this yet: when an extraction lists a symbol
  twice, the last entry is used. The MCP tools refuse such input at their boundary.
- **Tools around the ontology.** The Fuseki endpoint has been built and checked only in CI, on
  Linux. The Protégé steps were written from its documentation and not tried.
- **Naming.** The Python package is `petropi` (the repository was renamed).
