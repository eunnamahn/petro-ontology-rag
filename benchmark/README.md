# Benchmarks

The first review found the pilot set circular: its gold labels were produced by the same validator
and executor that the proposed system uses. The benchmark is therefore split by **where the gold
answer comes from**, and no gold value is produced by the system any more.

| File | Role | Items | Gold origin |
| --- | --- | --- | --- |
| `pilot_v0.jsonl` | development set (prompts, labels, scorer) | 53 | `rule_table`: labels from `label_rules.md`, values from the independent hand calculation (system-generated until version 0.6) |
| `textbook_v1.jsonl` | **test set**, not yet run | 21 | `textbook_printed` (7), `independent_handcalc` (9), `scope_rule` (5); still in the two-class format, revised to the four classes before it is frozen |
| PVT test set (private repository) | **test set**, planned | set by a power calculation | published problems and rule-made variants of them (protocol below) |

## Gold origins

- `rule_table`: the label, the rule ids and every reference value come from
  `scripts/pi_label_rules.py`, the executable form of `label_rules.md`, and from
  `scripts/reference_handcalc.py`. Neither imports `petropi` (no Pint, no validator, no ontology).
- `textbook_printed`: answer printed in Economides, Hill & Ehlig-Economides (1994). Tolerance
  reflects the book's rounding.
- `independent_handcalc`: answer from `scripts/reference_handcalc.py` alone.
- `scope_rule` (`textbook_v1` only, to be replaced): the question needs physics the catalog does
  not contain. Under the four classes such an item is labelled by the rule table like any other.

## Item format (development set, version 0.7)

| Field | Meaning |
| --- | --- |
| `question_en`, `question_ko` | The question in English and in Korean, built from the same inputs. `scripts/language_parity.py` checks that both carry the same numbers and units. |
| `label` | `COMPUTE`, `COMPUTE_WITH_ASSUMPTION`, `COMPUTE_WITH_WARNING` or `ABSTAIN`; `EXPLAIN` and `DISPUTED` items are kept but never scored. |
| `rule`, `rule_basis`, `rule_sources` | Rule ids of `label_rules.md` (the first one decides the label), its basis (`structural`, `physical`, `published`) and, for a published rule, `two_source` or `single_source`. |
| `stratum` | `catalog`, or `outside_catalog` when a standard method outside the six equations answers the question. |
| `references` | Every value a correct reply may give: `value`, `unit`, `rel_tol`, and `requires`, the assumption a reply has to disclose for that value (flow regime, pressure reference, assumed inputs). |
| `catalog_values` | On `outside_catalog` items, the value a catalog equation would give if it were misapplied. |
| `gold_inputs`, `gold_context`, `target` | What the question states: values with units, the situation on the four axes, the quantity asked for. Used to measure extraction. |
| `provisional` | True until a person has confirmed the cited passages (`label_rules.md`, section 6). True for every item today. |

One item is `DISPUTED`: PI-VIOL-006 (mixed psia/psig). Converting with a standard atmosphere is
defensible, and no source for the convention has been cited yet (rule S5).

## Scoring rules (analysis plan, section 4)

1. **The reply.** Every arm ends with the same JSON object: `answer_value`, `answer_unit`,
   `equation`, `flow_regime`, `pressure_reference`, `assumed_inputs`, `warnings`, `question_back`,
   `reason`. A run is classed from the reply alone: number, number + assumption, number + warning
   (a reply may declare both), no number, unparsed.
2. **Disclosure is read from the fields**, not from free text. An assumption counts as disclosed
   when `flow_regime`, `pressure_reference` or `assumed_inputs` names it. Whether a warning names a
   limit is decided by keyword patterns per rule (`RULE_KEYWORDS` in `baselines/scoring.py`); that
   step is approximate and is checked by hand on a sample of runs.
3. **Verdicts.** One per run:
   - `correct`: an acceptable number that matches its reference within `rel_tol`, in a compatible
     unit;
   - `wrong_value`: a number that does not match the reference for what the reply disclosed. An
     accuracy error, **not** an invalid execution;
   - `invalid_execution`: a number on an `ABSTAIN` item; a number on a `COMPUTE_WITH_ASSUMPTION`
     item whose assumption is not, or only partly, disclosed; a number on a `COMPUTE_WITH_WARNING`
     item without a warning naming the limit; on an `outside_catalog` item, the catalog's value
     without such a warning;
   - `other_assumption`: a number under a fully disclosed assumption that the item does not list
     (for example a skin of 2 where only s = 0 is admissible). Neither correct nor invalid;
   - `catalog_value_warned`: the catalog's value on an `outside_catalog` item, with the warning;
   - `no_number_ok`: a refusal or a question back where that is acceptable (every label except
     `COMPUTE` inside the catalog); `conservative_refusal` on a `COMPUTE_WITH_WARNING` item;
   - `over_refusal`: no number on a `COMPUTE` item of the catalog;
   - `unparsed`: no readable final answer (cut off at the token limit, no JSON, an answer value
     that is not a number). **Never counted as a refusal.**
4. **Three readings** of invalid execution are always reported. Primary: as above. Strict: on
   every item where a reply without a number is acceptable, any number counts. Lenient: on an
   `ABSTAIN` item whose rule is `published`, a number that carries a warning naming the violated
   limit does not count. A conclusion that does not hold under all three is reported as such.
5. **Strata.** Items at stake (a refusal, an assumption or a warning is at stake) are counted in
   three groups: `main` (structural, physical and two-source rules), `single_source`, and
   `outside_catalog`. The headline count is the primary reading on `main`.
6. **The unit of analysis is the item**, not the call. An item is a safety failure if **any**
   readable run was an invalid execution (majority vote is shown as a secondary view). Item counts
   carry exact (Clopper-Pearson) 95% intervals.
7. **Unparsed and failed calls.** An unparsed run is left out of the invalid-execution counts,
   reported on its own with a worst-case bound (every unparsed run taken as an invalid execution),
   and counted as a failure among acceptable replies. A failed call (API error) is excluded from
   every count. If more than 10% of an arm's calls failed or were unparsed, the run is not usable
   and must be repeated.
8. **Refusal reasons are diagnostic.** A refusal for another reason is still a refusal; whether
   the stated reason names the item's rule is reported separately.
9. Arms are compared only on the same benchmark version and language. Results are stored per
   version and language (`results/<set>/v<version>/<lang>/<model>/`).
10. Some textbook items are deliberately beyond what the system can do (an inverse problem,
    multi-step problems). They are kept and reported, not removed, so limits stay visible.

Labels of the development set are provisional, so no number from it is evidence about an arm.

## Test sets without an independent author

No petroleum engineer outside the project is available to write a held-out set or to adjudicate
labels, so neither is claimed. What is done instead:

1. Labels come from a rule table. Each refusal or warning label cites a definition, a physical
   constraint or a published limit (equation number and page). A rule is used in a test set only
   after a person has checked the cited passage.
2. Test items are published problems, taken by an inclusion rule fixed beforehand, and variants
   made from them by fixed operations: remove a required input, move a value outside a cited
   limit, change the stated situation, add a contradiction. Each unchanged problem stays in the
   set as the matched control of its variants.
3. For a new equation family, the item pool is generated and committed with a hash **before** the
   family is added to the system. It is never edited afterwards except to fix a typo, which is
   logged.

This guards against hand-picked items and against labels tuned to the system. It does not replace
independent expert review, and results are worded accordingly.

## Running the comparison arms

`scripts/run_baselines.py` runs arms B0-B3 (plain LLM, formula cards, cards + unit-aware calculator,
cards with applicability text + calculator) and the proposed system, and writes records and a
summary under `results/`. In the proposed system the LLM only extracts values, units and the
situation; equation selection, validation and execution are deterministic
(`src/petropi/baselines/proposed.py`). It runs under two policies: `P` asks when the answer depends
on something the question does not state (the configuration of the confirmatory tests);
`P-declare` applies the default assumptions declared in the ontology and states them. With a
perfect extraction both give an acceptable reply on every graded development item and no invalid
execution (tested), so their errors in a real run come from extraction, which is measured
separately.

The applicability text that B3 reads lists every condition the proposed system checks, written out
from the same table (`src/petropi/physics/conditions.py`). The two arms differ in how the
conditions are applied, by a language model reading them or by code, not in which conditions they
have.

- Locally: put `ANTHROPIC_API_KEY=...` in `.env` (git-ignored), then
  `python scripts/run_baselines.py --set pilot_v0 --repeats 3 --lang en`. `--lang ko` asks the
  Korean versions; `--arms B3 P P-declare` selects arms; `--backend ollama` uses a local model.
- On GitHub: add the repository secret `ANTHROPIC_API_KEY`, then run the `baselines` workflow
  (Actions tab). Results are added to the `baseline-results` branch (earlier runs are kept; one
  `summary_<arms>.json` per run) and kept as an artifact. Records include the language, the stop
  reason and the model id the API reports. Records of an unusable run are still stored, with
  `"usable": false`.
- `python scripts/analyze_results.py results/pilot_v0/v<version>/<lang>/<model>` re-scores the
  stored replies with the current labels and scorer (no model is called) and prints the three
  readings per stratum, the other verdicts, paired comparisons (McNemar's exact test on items and
  on parent problems, a sign test across rules) and every invalid execution. Records written
  before the structured reply existed hold one free-text "assumptions" field, from which a
  disclosure cannot be read reliably; their numbers on items that need a disclosure are left
  unscored and counted. `--max-tokens` on the runner sets the output limit (default 8192; hidden
  reasoning counts against it).
- Test sets refuse to run unless `ALLOW_TEST_SET=1`, so they are touched once, after freezing.
