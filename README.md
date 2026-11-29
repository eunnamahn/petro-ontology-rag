# PetroPI-RAG (Paper E)

**Constraint-aware, ontology-grounded retrieval and execution for petroleum engineering QA.**

General RAG systems retrieve the right paragraph and then let the LLM do the arithmetic. In
engineering that fails quietly: a thickness given in metres is used as feet, a pseudo-steady-state
question gets the steady-state formula, a missing skin factor is invented. PetroPI-RAG lets the LLM
*interpret* and lets verified code *compute*. Every equation has a machine-readable "manual"
(variables, units, validity ranges, flow assumptions, source), and a calculation runs only after
all checks pass. Otherwise the system refuses and says why.

> Status: **week 1 of a 4-week MVP**. Deterministic core and draft benchmark are done; ontology,
> retrieval, LangGraph agent and evaluation follow. Results tables will be added only once measured.

## Example

```python
from petropi.physics.executor import run
from petropi.schemas import ExtractedInput as X, QueryContext

inputs = [X(symbol="k", value=50, unit="md"), X(symbol="h", value=9.144, unit="m"),
          X(symbol="mu", value=1.2, unit="cP"), X(symbol="Bo", value=1.25, unit="RB/STB"),
          X(symbol="re", value=1000, unit="ft"), X(symbol="rw", value=0.354, unit="ft"),
          X(symbol="S", value=2)]

run("EQ_PI_RADIAL_SS", inputs).value            # 0.7118 STB/day/psi (h converted 9.144 m -> 30 ft)
run("EQ_PI_RADIAL_SS", inputs,
    QueryContext(flow_regime="transient")).status  # "abstained": ASSUMPTION_VIOLATED
```

## What is in week 1

| Module | Role |
| --- | --- |
| `physics/units.py` | Pint with an oilfield alias layer. Default Pint reads `md` as milliday, `cp` as cup, `RB` as ronnabyte and `bbl` as a 31.5 gal barrel; all are tested. |
| `physics/equations.py` | Allow-listed PI and rate functions, including the boundary-pressure, average-pressure (−½) and pseudo-steady-state (−¾) variants, which differ by 5–8 %. |
| `physics/catalog.py` | Equation specs: variables, canonical units, validity ranges, assumptions. Moves to OWL/TTL in week 2. |
| `physics/validator.py` | Missing variables, dimensions and conversion, validity range, physical constraints (re > rw, pwf < pe), gauge/absolute pressure mixing, assumption conflicts. Reports all failures at once. |
| `physics/executor.py` | The only path to a number: validate, then call. No `eval`. |
| `benchmark/pilot_v0.jsonl` | 40 draft items (v0.2): explain 6, standard 6, implicit assumption 4, equation selection 6, unit-mixed 6, missing variable 6, assumption violation 6. Unique well per item, half written as natural sentences. Every gold label is reproduced by a test. |

## Run

```bash
pip install -e ".[dev]"
make test          # 75 tests
make bench         # regenerate the draft benchmark
```

## Honest limits

- Wells in the benchmark are synthetic textbook-style values, not Volve measurements.
- Benchmark items are drafts (`reviewed_by: null`) until a petroleum engineer reviews them.
- Formula sources are placeholders until each formula card is written.
