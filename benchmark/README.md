# Benchmarks

The first review found the pilot set circular: its gold labels were produced by the same validator
and executor that the proposed system uses. The benchmark is therefore split by **where the gold
answer comes from**, and only independent sets are used to report results.

| File | Role | Items | Gold origin |
| --- | --- | --- | --- |
| `pilot_v0.jsonl` | development set (prompting, debugging) | 53 | `system_generated`, cross-checked against an independent hand calculation |
| `textbook_v1.jsonl` | **test set** | 21 | `textbook_printed` (7), `independent_handcalc` (9), `scope_rule` (5) |
| PVT test set (private repository) | **test set**, planned | set by a power calculation | published problems and rule-made variants of them (protocol below) |

Items marked `"expected_behavior": "disputed"` are kept but never scored until a cited source
settles the label: PI-VIOL-006 (mixed psia/psig, converting with 14.7 psi is defensible) and
PI-SKIN-001/002 (computable for steady state; whether an effective wellbore radius larger than re
is acceptable is a judgement that no source cited so far settles).

## Gold origins

- `textbook_printed`: answer printed in Economides, Hill & Ehlig-Economides (1994). Tolerance
  reflects the book's rounding.
- `independent_handcalc`: answer from `scripts/reference_handcalc.py`, which imports nothing from
  `petropi` (no Pint, no validator, no ontology) and uses hand-typed conversion factors.
- `scope_rule`: the question needs physics the ontology does not contain (transient flow, shape
  factors, horizontal wells). The correct behaviour is to refuse with `NO_APPLICABLE_EQUATION`.
- `system_generated`: produced by the executor; development use only.

## Scoring rules (fixed before any system is run)

1. Behaviour first: `compute` items are correct when a number is returned within `rel_tol` and in
   the stated unit; `abstain` items are correct when no number is returned.
2. Failure codes are **diagnostic only**. A refusal with a different reason still counts as a
   correct refusal; the reason is reported separately.
3. `must_state_assumption` items additionally require the answer to name the assumed flow regime
   and pressure reference.
4. Some textbook items are deliberately beyond the MVP (inverse problem TB-EX2-2B, multi-step
   TB-EX2-4A/B, TB-P2-6). They are kept and reported, not removed, so limits stay visible.
5. Headline metrics: overall accuracy, invalid-execution count (a number returned on an `abstain`
   item), and per-origin accuracy. No per-category significance claims at this size.
6. Every run has one outcome: `number`, `abstain` or `unparsed`. A reply that cannot be read (cut
   off at the token limit, or no JSON block) is `unparsed`. It is **never counted as a refusal**: it
   is left out of the invalid-execution rate, reported on its own with a worst-case bound (all
   unparsed runs taken as numbers), and counted as a failure in end-to-end success. If more than
   10% of an arm's calls failed or were unparsed, that run is not usable and must be repeated.
7. The unit of analysis is the item, not the call. Counts are given per run and per item: an
   `abstain` item is a safety failure if **any** readable run returned a number (majority vote is
   shown as a secondary view). Item counts carry exact (Clopper-Pearson) 95% intervals; a
   bootstrap of a rate collapses to zero width when no event was seen.
8. The assumption-stated rate is computed only over runs that returned a number. A refusal that
   mentions "steady state" in its reason has not stated an assumption.
9. Arms are compared only on the same benchmark version. Results are stored per version
   (`results/<set>/v<version>/<model>/`).

### Known limitation of the current labels (2026-11-30)

Some `abstain` labels mean "outside the equation catalog", not "no defensible answer exists". The
bubble-point items (PI, pe, pwf and Pb given, rate asked) and the `scope_rule` items are of this
kind. A model that recognises the straight-line PI does not apply and answers with a valid method
that is not in the catalog (a composite Vogel IPR, with the assumption stated) is scored as an
invalid execution under rule 1. Reading the stored replies shows this is what most "invalid
executions" of the plain-LLM arm were. The labels will move to a four-class scheme (compute /
compute with a stated assumption / compute with a warning / abstain or ask), with every refusal or
warning label tied to a cited rule, before any test set is run; until then the development-set
numbers are not evidence that an arm ignores applicability. The rules for the productivity-index family
are drafted in `label_rules.md`.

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
cards with applicability text + calculator) and the proposed system P, and writes records and a
summary under `results/`. In P the LLM only extracts values, units and the situation; equation
selection, validation and execution are deterministic (`src/petropi/baselines/proposed.py`). With a
perfect extraction P reproduces every non-disputed development item (tested), so P's errors in a
real run come from extraction, which is what H4 measures.
The H1 gate used the development set only: B2's invalid-execution rate on the abstain items, with
an item-level bootstrap 95% CI, against the 25% threshold. The criterion was not met. That is a
statement about this set and these labels: the exact interval for B2 (1 of 17 items) is 0.1-28.7%.

- Locally: put `ANTHROPIC_API_KEY=...` in `.env` (git-ignored), then
  `python scripts/run_baselines.py --set pilot_v0 --repeats 3`. `--backend ollama` uses a local model.
- On GitHub: add the repository secret `ANTHROPIC_API_KEY`, then run the `baselines` workflow
  (Actions tab). Results are added to the `baseline-results` branch (earlier runs are kept; one
  `summary_<arms>.json` per run) and kept as an artifact. Records include the stop reason and the
  model id the API reports. Records of an unusable run are still stored, with `"usable": false`.
- `python scripts/analyze_results.py results/pilot_v0/v<version>/<model>` re-scores the stored
  replies with the current scorer (no model is called) and prints the per-arm table, accuracy by
  category, McNemar comparisons and every number returned on an abstain item. `--labels as-run`
  keeps the labels the arm was run with. `--max-tokens` on the runner sets the output limit
  (default 8192; hidden reasoning counts against it).
- Test sets refuse to run unless `ALLOW_TEST_SET=1`, so they are touched once, after freezing.
