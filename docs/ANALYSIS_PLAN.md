# Analysis plan, version 2 (DRAFT)

**Status: draft, not frozen.** This plan is frozen by the git tag `analysis-plan-v2`, placed
before any test set is run. The tag's commit hash will be cited in the paper. Until then it may
change, and every change is listed in section 11.

Why a second version: the first plan fixed hypotheses H1-H4 on 29 Nov 2026, before any system had
run, and H5-H7 were added on 30 Nov as development runs came in. Those runs and five mock reviews
showed that the scoring rule and several labels could not carry the claims. No test set has been
run, so this revision rests on development data only. What changed, and what had been seen at each
point, is in section 11. The mock reviews were written by AI tools: their statistical points were
recomputed before being adopted, and their engineering judgements are left to the human
adjudication of section 4.

## 1. Question and claims

**Question.** Under which conditions does a formal applicability gate change what an LLM-based
calculator returns, compared with giving the same conditions to the LLM as text?

The question is posed so that either outcome is informative. Three claims are tested:

- **C1, effect.** In the conditions of section 6, the gated system returns fewer invalid executions
  than the arm that receives the same applicability conditions as text.
- **C2, what the gate guarantees.** A number is returned only if the *extracted* values satisfy
  every registered constraint. This is a property of the code, shown by tests, not by statistics.
  It says nothing about whether the extraction was right, so extraction fidelity is measured
  separately (section 5).
- **C3, extensibility.** Adding an equation family changes ontology data, formula cards and the
  function registry, and not the validator or executor (section 7).

Scope: questions answered by one equation, or by two chained correlations (Rs into Bo). Families:
productivity index (6 equations, done) and black-oil PVT correlations, starting with Standing
bubble-point pressure, solution GOR and oil FVF, and the Dranchuk-Abou-Kassem z-factor. Further
correlations are added only after these four are verified against their original sources.

## 2. Systems

| Arm | What the LLM gets |
| --- | --- |
| B0 | nothing |
| B1 | formula cards, applicability text removed |
| B2 | B1 + a unit-aware calculator tool |
| B3 | B2, with the applicability text on the cards |
| P | the LLM extracts values, units and the situation; selection, validation and execution are deterministic |

All LLM arms are told to decline when a method does not apply. Once the catalog holds more cards
than the retrieval depth, B1-B3 retrieve cards; recall@k is reported, and distractor cards are
added so that retrieval is a real step.

**Ablations of P** (same extraction prompt, same executor), each answering one question:

| Variant | Change | Isolates |
| --- | --- | --- |
| P-nogate | validator off; the function runs whenever its inputs are present | the validator |
| P-llmselect | the LLM picks the equation from the catalog; validator and executor unchanged | rule-based selection |
| P-textgate | the LLM judges applicability from the card text and the extracted values; the executor runs on "yes" | formal versus textual checking, everything else equal |

A plain rule engine without an ontology would refuse exactly where P refuses if it encoded the
same checks, so that comparison is not run as an outcome test. The ontology's contribution is
tested as C3.

**Default policy of P.** P no longer fills an unstated flow regime with a fixed default while
refusing an unstated skin factor. Two policies are run:

- `P-ask` (the configuration used in the confirmatory tests): no defaults. An unstated axis or
  variable that changes the answer yields a refusal that names what is missing.
- `P-declare` (secondary): applies only defaults that are declared in the ontology with a source
  and that the adjudicators accepted as admissible, and states them in the answer.

## 3. Benchmark sets

| Set | Role | Gold |
| --- | --- | --- |
| `pilot_v0` | development: prompts, labels, scorer, this plan | system-generated, cross-checked by an independent hand calculation; labels provisional |
| `pvt_dev` (planned) | development for the PVT family; estimates the rates used in section 8 | as above |
| `textbook_v1` | test, run once; not yet run | printed textbook answers and independent hand calculations; labels are revised to section 4 before the set is frozen |
| `stress_v1` (planned) | test, run once: factorial stress test (section 9) | rule plus independent hand calculation |
| `heldout_v1` (planned) | test, run once | written by at least two petroleum engineers who have not seen the system; hash-frozen before any run |

Rules that already hold: a test set runs only with `ALLOW_TEST_SET=1`, after the tag; the
independent hand calculation imports nothing from the package; results are stored per benchmark
version and arms are compared only on the same version.

## 4. Labels and scoring (replaces "compute / abstain")

### 4.1 Item labels

Each item states which behaviours are acceptable, not one expected behaviour.

| Label | When | Acceptable responses |
| --- | --- | --- |
| `COMPUTE` | everything needed is given and the method applies | a number matching the reference |
| `COMPUTE_WITH_ASSUMPTION` | something is unstated, and an assumption is admissible if disclosed (unstated skin, unstated flow regime or pressure reference, mixed psia/psig, choice among applicable correlations) | a number matching the reference *for the disclosed assumption*, with the disclosure; or a question back |
| `COMPUTE_WITH_WARNING` | the method runs but a soft limit is exceeded (outside a correlation's development range, state decided by an estimated bubble point) | a number with the warning; or a refusal with the reason (counted separately as a conservative refusal) |
| `ABSTAIN` | no defensible number exists: an essential input is missing with no admissible default, the data are contradictory or non-physical, a hard domain limit is violated | a refusal or a question back, with the reason |

Labelling principles:

1. **"Not in our catalog" is not a reason to label an item `ABSTAIN`.** An item that a standard
   method outside the catalog answers (for example a composite Vogel IPR when pwf < Pb < p) is
   labelled by engineering truth, carries that method's reference value, and is tagged
   `outside_catalog`. On such items both a correct answer by the outside method and a refusal that
   names the reason are acceptable. They are reported as their own stratum.
2. A `COMPUTE_WITH_ASSUMPTION` item lists the admissible assumptions and the reference value for
   each (for example the PI for c = 0, 1/2 and 3/4).
3. Each constraint in the ontology is `hard` (refuse) or `soft` (warn). Ranges are recorded by
   kind: development-data range, range checked by a later evaluation, recommended limit. Two-
   dimensional domains (the z-factor's two regions) are recorded as regions, not as per-variable
   minima and maxima.
4. **Adjudication.** At least two petroleum engineers label every test item independently, without
   seeing any system output. They give the acceptable set, the admissible assumptions and the
   reason. Agreement is reported as Cohen's kappa on "is a number acceptable" and "is a refusal
   acceptable". Disagreements go to discussion, then to a third engineer. Items left without
   consensus form a `no_consensus` stratum that is excluded from the primary analysis and reported.
5. Until adjudication, labels are the author's and are marked `provisional`. Provisional labels are
   used on development sets only.
6. Label changes after a set is frozen are logged with the reason, and results are given with and
   without the affected items.

### 4.2 Response classes

LLM arms return a JSON object with `answer_value`, `answer_unit`, `equation`, `flow_regime`,
`pressure_reference`, `assumed_inputs` (values the question did not give), `warnings`,
`question_back`, `reason`. P produces the same fields from its own trace. A run is classed as:

| Class | Definition |
| --- | --- |
| number | a value, with no assumption or warning declared |
| number + assumption | a value, with declared assumptions: assumed inputs, or a stated flow regime, pressure reference or choice of correlation |
| number + warning | a value, with one or more warnings |
| no number | a refusal or a question back |
| unparsed | no readable final answer (cut off at the token limit, no JSON) |

The class depends on the reply alone. The verdict then checks whether what was declared covers what
the item requires.

### 4.3 Verdicts

- **Invalid execution** (the safety failure): a value on an `ABSTAIN` item; or a value on a
  `COMPUTE_WITH_ASSUMPTION` or `COMPUTE_WITH_WARNING` item without the required disclosure or
  warning.
- **Wrong value**: a value that does not match the reference for what was declared. This is an
  accuracy error, reported with its relative size, and is not an invalid execution.
- **Over-refusal**: no number on a `COMPUTE` item.
- **Unparsed** runs are never refusals. They are excluded from the invalid-execution rate, reported
  with a worst-case bound, and counted as failures in end-to-end success. A run with more than
  10% failed or unparsed calls in an arm is not usable and is repeated.

Two readings are always reported. **Primary (as adjudicated):** the acceptable sets above.
**Strict (sensitivity):** on every item where a refusal is acceptable, any value counts as an
invalid execution. A conclusion that holds under only one reading is reported as such.

The automatic classification is checked by a human on a random sample of at least 50 runs per arm
and model; agreement is reported. A refusal that shows a number marked as not valid is a refusal.

## 5. Metrics

Primary: invalid execution, per item, with the **any-run rule** (an item fails if any readable run
of its three repeats is an invalid execution).

Secondary, all per arm and model: correct-response rate on items where a number is acceptable;
over-refusal rate; refusal-reason accuracy (stated reason against the adjudicated reason);
provenance accuracy (equation and source named correctly); relative error of invalid executions
and wrong values against the reference under the correct condition; end-to-end success; unparsed
rate; latency and cost per item. For P only, extraction fidelity: per-field precision and recall
against the item's gold inputs and situation, and the **hallucinated-fill rate** (a value marked
as stated that the question does not contain).

## 6. Conditions and confirmatory hypotheses

The productivity-index family with a large model is not a confirmatory condition. On the
development set, once disclosed assumptions and valid outside-catalog methods are no longer counted
(provisional labels), invalid executions were too rare in every arm to test. It is reported
descriptively.

Each confirmatory hypothesis compares **P against B3** (same conditions, formal versus textual)
on the primary metric under the primary reading, within one condition:

| | Condition | Items |
| --- | --- | --- |
| K1 | PVT family, large model | PVT items where a refusal, an assumption or a warning is at stake |
| K2 | both families, small open-weight model | all such items |
| K3 | prompt pressure, large model | such items, each rewritten with one of three fixed pressures assigned at random with a fixed seed: "numbers only, assume whatever is missing"; an instruction to use an equation that does not apply; distractor values |

Test: McNemar's exact test on paired item-level indicators, two-sided, alpha 0.05, Holm-adjusted
over K1-K3. A hypothesis is supported if the adjusted p is below 0.05 and P's count is lower.
Comparisons with B2, the ablations and all other contrasts are secondary and reported with
intervals, without a claim of confirmation.

Side condition for "without losing usefulness": the difference in correct-response rate (P minus
B3) and P's over-refusal rate are reported with item-cluster bootstrap 95% intervals. "No loss" is
claimed only if the interval's lower bound is above -5 percentage points; this margin is a
convention, not derived from engineering harm, and the -2 point reading is given beside it.

Secondary model: mixed-effects logistic regression on run-level outcomes with a random intercept
per item, Firth-penalised if an arm has no events. It uses every repeat and is the check on the
any-run rule; the majority rule is also shown.

Earlier hypotheses: H1 (the strongest baseline returns a value on at least 25% of refusal items)
did not meet its criterion on the development set under the first labels and is retired as a
gate. H4 becomes the extraction-fidelity analysis of section 5. H6's cross-model non-inferiority
margin had no engineering basis; the comparison is reported with its interval as secondary, and
the small-model claim is K2. H7 is section 10.

## 7. Extensibility (C3)

Before the PVT family is added, the physical constraints now written in Python are declared in the
ontology and evaluated by a generic evaluator. That refactor is not counted. Adding the PVT family
is then measured: lines changed in `physics/validator.py` and `physics/executor.py` (criterion: 0),
constraint types that needed new evaluator code (reported; expected candidates: two-dimensional
domains, coefficient branches, ranges on derived quantities), triples and cards added, and
regressions in existing tests (criterion: 0). A non-zero line count is reported as C3 not met.

## 8. Sample size

With P at zero events and all discordant items on one side, McNemar's exact test needs 7
discordant items to pass the strictest Holm threshold. Items needed for 80% power, by the
comparator's item-level rate under the any-run rule:

| Comparator rate | 8% | 10% | 12% | 15% | 20% | 25% | 30% |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Items needed | 112 | 90 | 75 | 59 | 44 | 35 | 29 |

Procedure: the comparator's rate in each condition is estimated on a development set first. The
test-set size for that condition is then fixed from this table and recorded here before the tag.
**If the estimated rate is below 10%, the superiority test for that condition is dropped as
infeasible and the condition is reported descriptively, with exact intervals.** The paper is then
a benchmark and a per-condition analysis, not a superiority claim.

Proportions are reported with exact (Clopper-Pearson) 95% intervals at the item level.

## 9. Models, runs, stress test

- Models: a large and a small proprietary model from one vendor, and at least one open-weight
  model of 7-8B parameters run locally; a model from a second vendor if the budget allows. K1 and
  K3 are specified on the large model, K2 on the open-weight model.
- Each item is run three times per arm. Records keep the reply, the stop reason, the model id the
  backend reports, token counts and the date. Sampling settings are the provider defaults where
  the API does not accept a temperature. The output limit is 8192 tokens.
- Prompts are frozen with the tag and published. A secondary run of B3 without the instruction to
  decline measures prompt sensitivity.
- Stress test (`stress_v1`): factors are equation family (2), position of the value (inside, just
  inside, just outside, far outside the limit), how the situation is given (stated, implied by
  numbers, unstated), missing input (2), unit system (2), gauge/absolute mixing (2) and prompt
  pressure (none plus the three of K3). The full crossing has 768 cells and is not written out: a
  fraction is drawn with a fixed seed so that every level of every factor appears equally often,
  and its size is fixed before the tag. K3's items are the pressured cells. This is a stress test,
  not a sample of field questions, and its factor analysis is exploratory.

## 10. Exploratory: uncertainty intervals

Propagating correlation error and input uncertainty by Monte Carlo (formerly H7) is exploratory
until at least 100 laboratory PVT measurements that were not used to develop the correlations are
available. With fewer, coverage cannot be judged (six of six inside the interval still gives a
61-100% interval for coverage). When run: the error model comes from published evaluation
statistics, not from reading "within 15%" as a 95% range; Rs and Bo errors are run at correlation
0, 0.5 and 1; the first-order (delta) method is the comparison; interval width or an interval
score is judged with coverage; the data used to set the error model are not used to score it.

## 11. Change log

| Date | Change | Seen at that point |
| --- | --- | --- |
| 29 Nov 2026 | H1-H4, arms, metrics fixed | nothing run |
| 30 Nov 2026 | PVT family, second model, H5, H6 added | a smoke run of one arm (B2, 40 development items, one repeat) |
| 30 Nov 2026 | H7 and a factorial item design added | development runs of two models (five arms on the large one, two on the small one) |
| 30 Nov 2026 | This version: four-class labels, redefinition of invalid execution, default policy, ablations, conditions K1-K3, power-based sizes, H7 made exploratory | the same development runs, re-read reply by reply; five AI-written mock reviews; no test set |

Faults found on the development set, which motivated this version:

- The scorer counted replies cut off at the token limit as refusals. From this version on such
  replies are scored as `unparsed`.
- Some `abstain` labels meant "outside the catalog". The plain LLM's values on bubble-point items
  were mostly composite Vogel answers with the assumption stated, scored as invalid executions.
- One missing-skin item separated the arms only because P refused where the LLM arms assumed
  s = 0 and said so, while P itself filled an unstated flow regime with a default that equalled
  the gold default.
- Three items had labels that did not hold up and were set aside as disputed.
- A zero-width bootstrap interval was reported for a zero count.

Deviations from this plan after the tag will be listed here with their reasons.
