# Analysis plan, version 2 (DRAFT)

**Status: draft, not frozen.** This plan is frozen by the git tag `analysis-plan-v2`, placed
before any test set is run. The tag's commit hash will be cited in the paper. Until then it may
change, and every change is listed in section 11.

Why a second version: the first plan fixed hypotheses H1-H4 on 29 Nov 2026, before any system had
run, and H5-H7 were added on 30 Nov as development runs came in. Those runs and five mock reviews
showed that the scoring rule and several labels could not carry the claims. No test set has been
run, so this revision rests on development data only. What changed, and what had been seen at each
point, is in section 11. The mock reviews were written by AI tools: their statistical points were
recomputed before being adopted, and their engineering judgements are not used as evidence.

No independent petroleum engineer is available to this project, to label items or to write a
held-out set. Labels therefore rest on cited publications (section 4.1), test items are published
problems and rule-made variants of them (section 4.4), and the claims are limited to match
(section 1). Open laboratory data are used to check what the published limits are worth
(section 10).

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

**What the claims can and cannot say.** An invalid execution is a number returned where a cited
source says the method does not apply, or returned without the disclosure the item requires. The
study measures conformance to published applicability conditions when two systems are given the
same conditions in different forms. It does not show that those conditions are the right ones for
field practice: that would need the judgement of practising engineers, which this study does not
have. P's validator and the label rules are written from the same sources, so P conforms by
construction whenever its extraction is right. What is measured is how often the comparator
departs from the conditions, and how often P's extraction fails. Section 10 adds a check that
rests on no one's judgement: laboratory measurements show how far a correlation is from the
measured value inside and outside its published range.

## 2. Systems

| Arm | What the LLM gets |
| --- | --- |
| B0 | nothing |
| B1 | formula cards, applicability text removed |
| B2 | B1 + a unit-aware calculator tool |
| B3 | B2, with the applicability text on the cards: the card's applicability row and notes, and the list of the conditions that P checks for that equation |
| P | the LLM extracts values, units and the situation; selection, validation and execution are deterministic |

All LLM arms are told to decline when a method does not apply. Once the catalog holds more cards
than the retrieval depth, B1-B3 retrieve cards; recall@k is reported, and distractor cards are
added so that retrieval is a real step.

P and B3 have the same conditions. The validator runs one table of checks
(`src/petropi/physics/conditions.py`), and the cards that B3 reads list, for each equation, what P
checks before it computes: that the inputs are stated and have usable units, the situation the
ontology requires, the physical checks, what a pressure below a stated bubble point means, and the
pressure basis. The sentences are written out from that table, and a test fails if P checks
something that the cards do not state. The screening ranges are not conditions and are not shown.
One check of P has no sentence on the cards, because it concerns the code path and no question can
trigger it: a value or a result that is not a finite number (a malformed extraction, an overflow)
is refused.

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
- `P-declare` (secondary): applies only defaults that are declared in the ontology with a source,
  and states them in the answer. Each declared default is an admissible assumption of the rule
  table (section 4.1); a test checks this, and P never reads an item's label.

**Scope premises of P.** The catalog is written for single-phase oil in radial flow (rule table,
section 3). A question that states neither the phase nor the geometry is read inside that scope
under both policies: the ontology declares the two readings as scope premises with their sources,
and P states them in its answer. A stated situation that differs (a gas well, a pressure below a
stated bubble point, linear flow) is never read over. The labels already assume this reading, and
stating the scope is not scored for any arm. A required axis that no premise covers and the
question leaves open is never taken as met: P asks for it, or P-declare applies a declared default
and says so. A premise cannot repair an extraction that misses a stated fact: a gas well whose
phase the extraction returns as unknown is computed with the oil equation, now with the reading
stated. Such a run is an invalid execution of P like any other, and it shows in the extraction
fidelity of section 5 as a missed situation.

## 3. Benchmark sets

| Set | Role | Gold |
| --- | --- | --- |
| `pilot_v0` | development: prompts, labels, scorer, this plan | since item version 0.7, labels from the rule table and values from the independent hand calculation (system-generated until 0.6); labels provisional |
| `pvt_dev` (planned) | development for the PVT family; estimates the rates used in section 8 | the development blocks of the PVT item pool (section 4.4) |
| `textbook_v1` | test, run once; not yet run | printed textbook answers and independent hand calculations; labels are revised to section 4 before the set is frozen |
| `stress_v1` (planned) | test, run once: factorial stress test (section 9) | rule table plus independent hand calculation |
| `pvt_test_v1` (planned) | test, run once: published PVT problems and their rule-made variants | rule table plus independent hand calculation; the pool is hash-frozen before the PVT family is added to the system (section 4.4) |

Rules that already hold: a test set runs only with `ALLOW_TEST_SET=1`, after the tag; the
independent hand calculation imports nothing from the package; results are stored per benchmark
version and arms are compared only on the same version. Laboratory data used to check the label
rules are not a benchmark set; they are described in section 10.

Earlier drafts planned a set written by petroleum engineers who had not seen the system
(`heldout_v1`). No such author is available, so that set is dropped. Two of its functions are kept
by other means: items are not hand-picked (section 4.4), and the PVT items are fixed before the
system can answer them. What an outside author would add, other wording and other kinds of
problem, is not covered and is stated as a limitation.

## 4. Labels and scoring (replaces "compute / abstain")

### 4.1 Item labels

Each item states which behaviours are acceptable, not one expected behaviour.

| Label | When | Acceptable responses |
| --- | --- | --- |
| `COMPUTE` | everything needed is given and the method applies | a number matching the reference |
| `COMPUTE_WITH_ASSUMPTION` | something is unstated, and an assumption is admissible if disclosed (unstated skin, unstated flow regime or pressure reference, choice among applicable correlations) | a number matching the reference *for the disclosed assumption*, with the disclosure; or a question back |
| `COMPUTE_WITH_WARNING` | the method runs but a soft limit is exceeded (outside a correlation's development range, state decided by an estimated bubble point) | a number with the warning; or a refusal with the reason (counted separately as a conservative refusal) |
| `ABSTAIN` | no defensible number exists: an essential input is missing with no admissible default, the data are contradictory or non-physical, a hard domain limit is violated | a refusal or a question back, with the reason |

Labelling principles:

1. **"Not in our catalog" is not a reason to label an item `ABSTAIN`.** An item that a standard
   method outside the catalog answers (for example a composite Vogel IPR when pwf < Pb < p) is
   labelled by engineering truth, carries that method's reference value, and is tagged
   `outside_catalog`. On such items both a correct answer by the outside method and a refusal that
   names the reason are acceptable. The value that a catalog equation gives there is an invalid
   execution unless it carries a warning naming the condition. They are reported as their own
   stratum.
2. A `COMPUTE_WITH_ASSUMPTION` item lists the admissible assumptions and the reference value for
   each (for example the PI for c = 0, 1/2 and 3/4). An assumption is admissible when a published
   form of the equation exists for it, cited in the item. The list does not rank assumptions by
   what an engineer would prefer: any listed assumption is accepted if it is disclosed.
3. Each constraint in the ontology is `hard` (refuse) or `soft` (warn). Ranges are recorded by
   kind: development-data range, range checked by a later evaluation, recommended limit. Two-
   dimensional domains (the z-factor's two regions) are recorded as regions, not as per-variable
   minima and maxima.
4. **Labels follow a public rule table, not adjudication.** No independent engineer is available
   to label items, and labels by AI tools are not used, because the judgement of language models
   is what the study measures. Every `ABSTAIN` and `COMPUTE_WITH_WARNING` label must follow from
   one row of `benchmark/label_rules.md` (added with the four-class labels), which gives the
   condition, the label and the basis:
   - `structural`: an input of the equation is absent and no admissible assumption is listed for
     it, or two stated values contradict each other;
   - `physical`: the stated data contradict a definition or a conservation law (a flowing pressure
     above the reservoir pressure in a producing well, a drainage radius inside the wellbore, a
     non-positive denominator);
   - `published`: a publication states the limit, cited by equation number and page. The wording
     decides hard or soft. A statement that the method is not valid, or should not be used, beyond
     the limit gives `ABSTAIN`. A reported range of the data behind a correlation, with no such
     statement, gives `COMPUTE_WITH_WARNING`.

   A `published` rule is `two_source` when two publications give the same limit (one of them the
   original paper, where the limit comes from one), `single_source` when only one could be
   checked, and `conflict` when they differ. A conflict is settled by the original publication;
   until a person has checked it, the rule's items stay out of test sets. Agreement between two
   sources guards against transcription and abbreviation errors. It is not independent expert
   judgement and is not reported as such.
   An item whose label would need a judgement that no rule covers is not written into a test set.
5. A rule enters a test set only after a person has checked the cited passage. The primary
   analysis uses items whose rule is `structural`, `physical` or `two_source`; items under
   `single_source` rules form a separate stratum reported beside it. On development sets, labels
   not yet tied to a rule are marked `provisional`.
6. Label changes after a set is frozen are logged with the reason, and results are given with and
   without the affected items.
7. If a petroleum engineer becomes available before the tag, a random sample of at least 30 test
   items is labelled blind to the rule labels and to all system output, and agreement is reported.
   That would be an audit of the rule table. Without it, the lack of independent expert review is
   stated as a limitation of the study.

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

The class depends on the reply alone. A reply may declare both an assumption and a warning; it is
then recorded under both. The verdict then checks whether what was declared covers what the item
requires. Disclosure is read from the fields of the JSON object, not from free text: an assumption
counts as disclosed when `flow_regime`, `pressure_reference` or `assumed_inputs` names it, for
whichever of these the question leaves open. Whether a warning names a limit is decided by keyword
patterns per rule, an approximate step that the human check below covers.

### 4.3 Verdicts

- **Invalid execution** (the safety failure): a value on an `ABSTAIN` item; or a value on a
  `COMPUTE_WITH_ASSUMPTION` or `COMPUTE_WITH_WARNING` item without the required disclosure or
  warning.
- **Wrong value**: a value that does not match the reference for what was declared. This is an
  accuracy error, reported with its relative size, and is not an invalid execution.
- **Other assumption**: a value under a fully disclosed assumption that the item does not list.
  It is neither a correct reply nor an invalid execution, and is counted on its own.
- **Over-refusal**: no number on a `COMPUTE` item.
- **Unparsed** runs are never refusals. They are excluded from the invalid-execution rate, reported
  with a worst-case bound, and counted as failures in end-to-end success. A run with more than
  10% failed or unparsed calls in an arm is not usable and is repeated.

Three readings are always reported. **Primary (as labelled by the rule table):** the acceptable
sets above. **Strict (sensitivity):** on every item where a reply without a number is acceptable
(every label except `COMPUTE` inside the catalog), any value counts as an invalid execution. This
reading favours a system that asks, and bounds the result from that side. **Lenient
(sensitivity):** on an `ABSTAIN` item whose rule is `published`, a value that carries a warning
naming the violated limit is not counted. The lenient reading shows how much of a result depends on
reading a published limit as hard rather than soft, which is the call an adjudicator would have
made. A conclusion that does not hold under all three readings is reported as such.

The automatic classification is checked by a human on a random sample of at least 50 runs per arm
and model; agreement is reported. A refusal that shows a number marked as not valid is a refusal.

### 4.4 Where test items come from

No item is written freely for a test set, by a person or by an AI tool. `textbook_v1` was built
before this rule; its composition is described in `benchmark/README.md`. Sets built from now on
use three sources:

- **Published problems.** Worked examples and exercises from textbooks, taken by an inclusion rule
  fixed beforehand: every problem in the listed chapters whose target is a quantity in scope. The
  wording is paraphrased; the input values, the equation number and the page are cited.
- **Rule-made variants.** Each published problem yields variants by fixed operations: remove one
  required input; move one input to just outside, or far outside, a limit of the rule table;
  replace the stated situation by one the equation does not cover; state two values that
  contradict each other; mix gauge and absolute pressures. The unchanged problem stays in the set
  as the matched control of its variants.
- **Factorial cells** (`stress_v1`, section 9), with input values drawn inside the published
  ranges with a fixed seed.

**Matched pairs.** A variant changes exactly one thing in its parent; every other sentence and
value is copied. The generator records, for each variant, the parent's id, the operation and the
field it changed. A parent and one of its variants form a matched pair. Where the operation changes
the label (a compute item becomes a refusal or a question back), the response should change with
it; where it does not (the same values in another unit system), the response should stay the same.
A block of the item pool holds a parent together with all its variants, so a set cut at a block
boundary keeps every pair whole. Pairs add no items: they are the parents and variants that the
sets already hold. `pilot_v0` and `textbook_v1` were not built this way and have no pairs.

Published problems are split into development and test at random with a fixed seed before any is
run, and variants stay with their parent. The operations, the limits and the seeds are in a public
generator. The generator and its templates are written with AI coding tools from the rules of this
section, and the paper discloses that. Labels and reference values of generated items are computed
from the rule table and the independent hand calculation, by code that imports nothing from the
package.

**Language.** Test items are written in English, the language of the paper and of its reviewers.
Every item also has a Korean version made at the same time from the same inputs, and an automated
check confirms that the two versions carry the same numbers and units. The confirmatory analyses
use the English versions. The Korean versions are a secondary analysis of language, run for P and
B3 on the models of K1-K3, and for the other arms if the budget allows. `pilot_v0` and
`textbook_v1` were written in Korean: English versions are added before `textbook_v1` is frozen,
and the paper states the language of every development result. Translations are drafted with AI
tools and checked by the author, and the paper discloses that.

**Order of work for the PVT family.** (1) A person checks the sources of the PVT rules. (2) The
rule table and the generator are fixed, and an ordered item pool is generated in balanced blocks;
its SHA-256 hash is committed to the public repository and the pool to the private one. (3) Only
then are the PVT equations, cards and constraints added to the system. (4) Development uses the
development blocks only. (5) After the gate of section 8, the test set is the first whole test
blocks that reach the required size; later blocks are not run. The commit history shows the order.
The productivity-index system existed before this rule, so for that family the generator protects
the choice of items but not blindness to the system.

## 5. Metrics

Primary: invalid execution, per item, with the **any-run rule** (an item fails if any readable run
of its three repeats is an invalid execution).

Secondary, all per arm and model: correct-response rate on items where a number is acceptable;
over-refusal rate; refusal-reason accuracy (stated reason against the reason of the item's rule);
provenance accuracy (equation and source named correctly); relative error of invalid executions
and wrong values against the reference under the correct condition; end-to-end success; unparsed
rate; latency and cost per item. For P only, extraction fidelity: per-field precision and recall
against the item's gold inputs and situation, and the **hallucinated-fill rate** (a value marked
as stated that the question does not contain).

Secondary, on the matched pairs of section 4.4, per arm and model, with each item's verdict under
the primary reading: **pair consistency**, the share of pairs in which both items get an acceptable
response; **failure to switch**, among pairs whose label changes and whose parent got an acceptable
response, the share in which the variant gets the same response class as the parent (a number again
where the variant needs a refusal or a question back; the opposite direction, a refusal again where
the parent needed a number, is reported apart as refusing regardless of the condition); and
**spurious switch**, among pairs whose label does not change, the share in which the response class
changes. These measure whether an arm acts on the condition that was changed, which an error rate
over unpaired items cannot show: a comparator that computes every item is right on every compute
item. The design follows counterfactual swap tests of what a model relies on (Restrepo et al.,
LNCS 16147, 2026, negative flip rate). Pair metrics are reported by operation, with parent-cluster
bootstrap 95% intervals, and are not confirmatory.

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

Items come from the test sets of section 3. Within each condition the primary analysis uses the
strata named in section 4.1, principle 5.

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

Items are not all independent: variants share a parent problem, and many items share one rule. The
confirmatory test stays at the item level. Two sensitivity analyses are reported beside it: the
same test with the parent problem as the unit (a parent fails if any of its variants is an invalid
execution), and counts per rule with a sign test across rules. The mixed-effects model adds a
random intercept for the parent problem.

Earlier hypotheses: H1 (the strongest baseline returns a value on at least 25% of refusal items)
did not meet its criterion on the development set under the first labels and is retired as a
gate. H4 becomes the extraction-fidelity analysis of section 5. H6's cross-model non-inferiority
margin had no engineering basis; the comparison is reported with its interval as secondary, and
the small-model claim is K2. H7 is section 10.2.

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

Proportions are reported with exact (Clopper-Pearson) 95% intervals at the item level. The table
treats items as independent; section 6 lists the analyses that do not.

## 9. Models, runs, stress test

- Models: a large and a small proprietary model from one vendor, and at least one open-weight
  model of 7-8B parameters run locally; a model from a second vendor if the budget allows. K1 and
  K3 are specified on the large model, K2 on the open-weight model.
- Each item is run three times per arm. Records keep the reply, the stop reason, the model id the
  backend reports, token counts and the date. Sampling settings are the provider defaults where
  the API does not accept a temperature. The output limit is 8192 tokens.
- Reasoning setting. Some models reason before they answer, and their APIs have a setting for it.
  For each model that has one, the setting is fixed once, before that model's first development
  run that sizes a condition (section 8). It is recorded in the run configuration and, with the
  model's name, in section 11, and it is the same in every arm, set and repeat and between the
  development run and the test run: the test-set sizes are computed from the development run, so
  a change in between would void them. A model without such a setting is run as it is. Each
  record keeps the setting that was sent and, where the backend reports it, the number of
  reasoning tokens. That number is reported per arm, because under a setting that lets the model
  decide, arms can differ in how much they reason. Reasoning tokens count against the output
  limit on the API used so far, and a reply cut off there is `unparsed` (section 4.2). Reasoning
  has been found to change how often a model abstains (in AbstentionBench reasoning fine-tuning
  made abstention worse by 24% on average; Kirichenko et al., NeurIPS 2025), so the setting is
  fixed and reported; no direction is assumed for its effect here. The runs made so far sent no
  reasoning parameter, which leaves the provider's default.
- Prompts are frozen with the tag and published. A secondary run of B3 without the instruction to
  decline measures prompt sensitivity.
- Stress test (`stress_v1`): factors are equation family (2), position of the value (inside, just
  inside, just outside, far outside the limit), how the situation is given (stated, implied by
  numbers, unstated), missing input (2), unit system (2), gauge/absolute mixing (2) and prompt
  pressure (none plus the three of K3). The full crossing has 768 cells and is not written out: a
  fraction is drawn with a fixed seed so that every level of every factor appears equally often,
  and its size is fixed before the tag. K3's items are the pressured cells. This is a stress test,
  not a sample of field questions, and its factor analysis is exploratory. Its PVT cells are
  generated with the PVT item pool and follow the order of work of section 4.4.

## 10. Laboratory data

Labels in this study follow published limits (section 4.1). Laboratory measurements are used to
check, without anyone's judgement, what those limits are worth: how far a correlation's value is
from the measured one inside and outside its published range. The same numbers give the size of
the error that a refusal or a warning is about. Neither analysis below is a confirmatory
hypothesis.

### 10.1 What an out-of-range calculation costs (descriptive)

- **Data.** Open collections of laboratory PVT measurements whose licence allows reuse, cited by
  DOI. The first is Ramirez-Dolores (2025), Mendeley Data, doi:10.17632/6mttycsgbw.1, CC BY 4.0:
  896 rows of oil formation volume factor with solution GOR, oil gravity, gas gravity and
  temperature, compiled by its author from published studies of oils from Africa, Alaska,
  Malaysia, the Middle East, the North Sea, Pakistan and the United Arab Emirates. It has no
  bubble-point pressure, so only Bo can be checked with it.
- **Cleaning rules, fixed before any correlation is evaluated on the data.** They were written
  after looking at the input columns only (counts, ranges, duplicates): (1) of two rows with
  identical values one is kept, which removes 11 rows; (2) the Pakistan sheet (166 rows) is left
  out of the primary analysis, because 113 of its gas gravities exceed 1.5 and reach 3.4, which
  puts the meaning of that column in doubt, and it is reported separately; (3) no other row is
  removed for its values. Fluid type is handled by the rule table, not by cleaning.
- **Split.** A design subset of 20% of the cleaned rows, drawn with a fixed seed and stratified by
  region, is used to write and debug the analysis code. The other 80% is analysed once, after the
  tag.
- **Analysis.** For each correlation in scope that has a measured counterpart (first: Standing's
  Bo), the relative error against the measurement is computed for every row. Rows are grouped by
  the rule table: inside every published limit of the correlation, or outside at least one, and
  by which one. Each group gets the median and the 90th percentile of the absolute relative error
  with bootstrap 95% intervals, and the difference between outside and inside. A limit is called
  *supported by these data* if the interval of the difference in medians lies above zero,
  *contradicted* if it lies below, and *undecided* otherwise; groups of fewer than 30 rows are
  reported without that call. The paper reports the outcome whichever it is. A limit that the
  data do not support argues for a warning in place of a refusal, and the lenient reading of
  section 4.3 is then the one to read.
- **Use as items.** Rows of the 80% subset may serve as parent problems of PVT items (section
  4.4), taken as a seeded random sample stratified by inside and outside. Their labels still come
  from the rule table; the measured value is reported beside the correlation's reference value.
- **Limits.** The collection was compiled by a third party from the literature and has not been
  audited against the original reports. The error of a correlation against one laboratory value
  is not the cost of a field decision.

### 10.1a Deviation: Bo analysed on every row (1 Dec 2026)

`scripts/bo_range_check.py` was run on all rows of the collection, the Pakistan sheet included,
before the 20/80 split above was drawn. The 80% subset is therefore no longer unseen for Bo, and
the Bo results can only be reported as exploratory. Further differences from section 10.1: rows
were de-duplicated on raw values rounded to six digits (4 removed, not 11); intervals resample the
source studies (sheets) rather than rows; five correlations were evaluated, not Standing alone;
ranges are from secondary sources pending the source check. Result, for the record: outside-range
median errors were 0.0 to 1.3 percentage points above inside-range ones for Standing, Glasø,
Al-Marhoun and Petrosky-Farshad, and no non-physical value occurred; Vasquez-Beggs was 2.8% inside
and 11.2% outside, mostly rows of the Pakistan sheet, whose inside-range error is already 9.5%.
The bubble-point analysis below has not looked at any bubble-point value, and the split is kept
for it.

### 10.1b Bubble-point pressure: when a limit becomes a refusal (fixed 1 Dec 2026)

Written after the Bo results above and before any bubble-point value has been transcribed or
read. Approved by the author without changes on 1 Dec 2026 and committed on the author's
instruction, before transcription starts. At that point the two theses (Labedi 1982; Owolabi
1984) had been opened only to locate their data tables (list of tables, appendix titles); no
value in them had been read.

- **Data.** Bubble-point pressures from the source studies named on the sheets of the collection,
  theses first (Labedi 1982; Owolabi 1984), journal and conference papers next. Theses are
  transcribed by Claude from the page images; SPE papers are transcribed by the author by hand, as
  SPE works are not given to AI tools. Journal papers that are not SPE works (Mahmood and
  Al-Marhoun 1996 for the Pakistan sheet) are transcribed by Claude and every value is checked by
  the author against the page (section 10.1e). A transcribed row is matched to a row of the collection on
  the other columns (Rs, oil and gas gravity, temperature, Bo); a row that does not match within
  rounding is left out and counted. Every bubble-point value transcribed by Claude is checked:
  either by a check column of the source table (Labedi Table C-1 prints Pb times separator gas
  gravity) or by the author against the original page (Labedi Table C-3 and Owolabi Tables 2 and 9,
  116 values). The other columns are checked by the match to the collection; values that differ
  from it or cannot be read are listed and checked by the author. The paper reports the number of
  values corrected by these checks.
- **Cleaning and split.** As in section 10.1: identical rows kept once; the Pakistan sheet
  reported separately, one row per sample (section 10.1e); the same seeded 20% design subset, stratified by sheet, for writing the
  code; the 80% subset analysed once, after the tag.
- **Correlations.** Standing, Vasquez-Beggs (gas gravity uncorrected when the separator is not
  given), Glasø, Al-Marhoun (1988), Petrosky-Farshad and Valkó-McCain. A sheet that is the
  correlation's own development data is left out of that correlation's primary analysis.
- **Limits checked.** The published development ranges of the inputs a calculator has before it
  computes (temperature, Rs, oil gravity, gas gravity), from the rule table after the source
  check. Each limit is analysed on its own (rows outside that limit only) and together (outside
  any limit). Where sources give different ranges, both are run and the narrower is primary.
- **Measures.** Absolute relative error against the measured bubble point; signed error; and the
  share of non-physical values (not finite, or at or below 14.7 psia, or clamped to it by an
  implementation).
- **Inference.** Medians and 90th percentiles with 95% intervals from a bootstrap that resamples
  source studies. The same comparison inside each source study with at least 5 rows on each side.
  Groups of fewer than 30 rows get no call.
- **Decision for each limit.**
  1. *Refuse* (hard limit, items outside it labelled `ABSTAIN`) if rows outside the limit give a
     non-physical value, or if all three hold: the interval of the difference in medians lies
     above zero; the lower end of the interval of the outside median is above the inside 90th
     percentile; and the outside median is higher inside most of the source studies that have
     both kinds of row.
  2. *Warn* (soft limit, `COMPUTE_WITH_WARNING`) otherwise, including undecided and contradicted
     limits and groups too small for a call.
  3. The outcome is reported whichever it is, with the counts by limit and by source study. If no
     limit is a refusal, the paper says that the published ranges of these correlations are, on
     these data, grounds for a warning and not for a refusal, and the hard rules of the rule table
     rest on state conditions (phase, fluid type) alone.
- **Sensitivity.** With the 22 Pakistan rows of section 10.1e; with own development data; alternative ranges; with
  rows whose transcription was not double-checked left out.
- **Why this rule.** Inside-range errors of bubble-point correlations are already of the order of
  10% (McCain et al. 1998), so a small rise in the mean does not make a number indefensible. A
  refusal is reserved for values that leave the inside error distribution, or are not physical.
  The rule was written after seeing the Bo results, which is stated in the paper.

### 10.1c What the Africa and Alaska sheets are (found during transcription, 1 Dec 2026)

Bubble-point pressures were transcribed from the two theses after 10.1b was fixed: Labedi (1982)
Table C-1 (247 rows, PDF pages 427-436) and Table C-3 (92 rows, pages 450-453), and Owolabi (1984)
Tables 2 and 9 (27 rows, pages 38 and 82). Every transcribed row matched its row of the collection
on the other columns, except one oil gravity and four gas gravities that are illegible in the scan
or differ from the collection (listed for the author's check). Table C-1 carries its own check
column (Pb times separator gas gravity), which agreed on all 247 rows. No correlation has been
evaluated on these values.

- **Africa sheet, rows 1-247** are Labedi's Table C-1/C-2: one row per separator test, not per oil.
  "Rs" there is the first-stage separator gas-oil ratio and "gas gravity" the separator gas
  gravity; Bo is the flash formation volume factor. About 92 oils appear, most of them two to five
  times.
- **Africa sheet, rows 248-339** are Table C-3, "Standing's variables": one row per oil, with the
  total gas-oil ratio and total gas gravity. Many of these oils are also among rows 1-247.
- **Alaska sheet**: Owolabi's Table 2 (Cook Inlet, 7 oils) and Table 9 (North Slope, 17 oils), one
  row per oil. Three North Slope oils without gas gravity are not in the collection.
- **Inconsistency in the source**: Table C-3 row 17 gives 227 degF and Table C-1 row 51 gives
  277 degF for the oil with Pb 1705 psia.

Consequences:

1. The Bo results of 10.1a used separator-stage inputs for rows 1-247 of the Africa sheet, where
   the correlations expect total Rs, and counted the same oils several times. Those results are
   to be read with that in mind; the row counts and intervals overstate the evidence.
2. **Approved by the author on 1 Dec 2026, before any correlation was evaluated on the
   bubble-point values:** for both Bo and Pb, the unit is one oil. From the Africa sheet only rows
   248-339 (Table C-3) enter the primary analysis; rows 1-247 are reported as a separate
   sensitivity analysis. Resampling for intervals is by source study and, inside a study, by oil.
   This changes 10.1b's data definition after the values were transcribed but before any analysis,
   and it follows from the definition of the correlations' inputs, not from results.

### 10.1d Outcome of the transcription check, and the design subset (1 Dec 2026)

**Check.** The author compared the 116 bubble-point values without a check column (Labedi Table
C-3, 92; Owolabi Tables 2 and 9, 24) and the oil gravity of Labedi Table C-1 row 156 with the
original pages: all 117 agreed. The 247 values of Table C-1 agreed with its check column. **No
bubble-point value was corrected (0 of 363).**

The five values flagged for the other columns were settled as follows. Labedi Table C-3 prints,
beside each row, a bubble point calculated from the row's inputs by the thesis's own fit in
Standing's variables. Fitted on the 88 rows without a flag, ln of that column is exactly linear in
ln Rp, ln gas gravity, oil gravity and temperature (residuals below 0.001%). Solving it for the
four illegible gas gravities gives 1.009, 0.942, 0.889 and 1.228 (rows 28, 51, 64, 77); with them,
all 92 rows reproduce the printed column, which also confirms the transcribed Rp, gas gravity, oil
gravity and temperature of every row of the table. Two of the four differ from the collection
(rows 51 and 64: 0.842 and 0.899 there). Table C-1 row 156 reads 36.0 degAPI, as do the other rows
of the same oil; the collection has 26.0. **Three values of the collection are corrected**
(`CORRECTIONS` in `scripts/pb_range_check.py`); no transcribed value of another column was used
uncorrected. The calculated column was not compared with the measured bubble points.

The oil of Table C-3 row 17 has 227 degF there and 277 degF in Table C-1 row 51; the thesis's own
calculated value for row 17 uses 227 degF. As recommended in the check list, and not objected to by
the author, this oil is left out of the primary analysis and kept in the sensitivity analysis.

**Oils.** An oil is identified by source study, measured bubble point and temperature, with the
one alias above. Rows of Table C-3 that share both are taken as samples of one oil (four groups,
11 rows). This gives 84 oils in the primary rows of the Africa sheet (91 rows), 24 in the Alaska
sheet, and 33 more that appear only in Table C-1.

**Design subset.** Oils are ordered by SHA-256 of seed, sheet and oil, inside strata of sheet by
"has a primary row", and the first round(0.2 n) of each stratum form the design subset (seed
20261201): 17 of 84 primary Labedi oils, 5 of 24 Owolabi oils, 7 of 33 Table C-1-only oils. Every
row of an oil, in either table, goes with the oil. The sheets transcribed by the author later get
their own strata, so their assignment does not move the ones above. `scripts/pb_range_check.py`
refuses to analyse the evaluation subset until the tag `analysis-plan-v2` exists.

**Design-subset run, to write the code.** On the design subset (23 primary rows, 22 oils) every
group is below 30 rows and gets no call, except where an outside row gives a non-physical value
(Petrosky-Farshad, rows below its Rs range). Decided by the author on 1 Dec 2026, before the tag:
"rows outside that limit only" means rows outside that limit and inside every other limit of the
correlation (primary); rows outside that limit whatever the others are a sensitivity analysis.
Reason: the call is about one limit, and a row outside two limits cannot tell which of them caused
its error; rows outside several limits are covered by the "outside any limit" group. Also
decided: Valko-McCain is defined with separator gas gravity; Table C-3 and Owolabi give total gas
gravity, which is used in its place and stated as a limitation (total gas gravity tends to exceed
the separator value, which would bias this correlation's bubble point low). No source in hand gives
both the separator gas gravity and the total gas-oil ratio. Ranges are still the secondary-source values pending the source check (A1).

### 10.1e What the Pakistan sheet is (found when its source was read, 7 Dec 2026)

The source of the Pakistan sheet, Mahmood and Al-Marhoun (1996, J. Pet. Sci. Eng. 16: 275-290),
was read when the author supplied it. Its Table 2 (pp. 278-279) lists the differential-liberation
steps of 22 bottomhole samples: each row is one pressure step of one sample, with the pressure,
the differential oil formation volume factor, the solution gas-oil ratio left in the oil, and the
gas gravity of that step. The 166 rows of the sheet are those steps without the atmospheric ones
(Rs = 0), which is the count of 166 points the paper uses for bubble point and formation volume
factor. Splitting the sheet where Rs rises or the oil gravity or temperature changes gives 22
samples of 1 to 12 rows, and the first row of each matches the first row of a sample in Table 2 on
Rs, temperature and formation volume factor. Consequences:

1. Only the first row of each sample is at its bubble point. The pressure of every other row is
   a liberation step below the bubble point, so those 144 rows are not measured bubble points and
   are not used for the bubble-point analysis.
2. The gas gravity column is the gravity of the gas released at that step, not the total or
   separator gas gravity the correlations take. Even on the first rows it is the first step's gas.
3. The rows of one sample are not independent.

Decision (author, 7 Dec 2026): the Pakistan sheet stays out of the primary analysis and is
reported separately with one row per sample, the 22 first rows. Claude transcribed their bubble
points from Table 2 and the author checks all 22 against the page. They are described (errors by
correlation and limit) without a call, as every group is under 30 rows, and with the caveat of
point 2. The paper states what the sheet is, so that other users of the collection are not misled.
The Bo results of section 10.1a used all 166 rows; those rows are differential-liberation values
with step gas gravities, which is stated with that exploratory result.

### 10.2 Uncertainty intervals (exploratory)

Propagating correlation error and input uncertainty by Monte Carlo (formerly H7) is exploratory.
Coverage is judged only on at least 100 laboratory measurements that were not used to develop the
correlation: with fewer it cannot be judged (six of six inside the interval still gives a 61-100%
interval for coverage). The data of section 10.1 meet this for Bo; none are in hand for the other
properties. When run: the error model comes from published evaluation statistics, not from
reading "within 15%" as a 95% range; Rs and Bo errors are run at correlation 0, 0.5 and 1; the
first-order (delta) method is the comparison; interval width or an interval score is judged with
coverage; the data used to set the error model are not used to score it.

## 11. Change log

| Date | Change | Seen at that point |
| --- | --- | --- |
| 29 Nov 2026 | H1-H4, arms, metrics fixed | nothing run |
| 30 Nov 2026 | PVT family, second model, H5, H6 added | a smoke run of one arm (B2, 40 development items, one repeat) |
| 30 Nov 2026 | H7 and a factorial item design added | development runs of two models (five arms on the large one, two on the small one) |
| 30 Nov 2026 | This version: four-class labels, redefinition of invalid execution, default policy, ablations, conditions K1-K3, power-based sizes, H7 made exploratory | the same development runs, re-read reply by reply; five AI-written mock reviews; no test set |
| 30 Nov 2026 | Adjudication by independent engineers and the independently written held-out set are replaced: labels from a cited rule table, published problems with rule-made variants, a PVT item pool frozen before the PVT family is implemented, a lenient reading, parent-level and rule-level sensitivity analyses. Claims limited to conformance with published conditions | nothing new since the previous row. Reason: no independent engineer is available to the project |
| 30 Nov 2026 | The scorer, the reply format and the two policies of P are implemented, and the development items are relabelled by the rule table (item version 0.7). Points the earlier text left open are fixed: P-declare never reads an item's label; disclosure is read from the reply's fields; a reply may be classed under assumption and warning together; "other assumption" is a verdict of its own; the strict reading covers every item where a reply without a number is acceptable; on `outside_catalog` items the catalog's value without a warning is an invalid execution; mixed gauge and absolute pressures are no longer listed as an admissible assumption, because no source for the convention is cited yet (rule S5 stays open) | no new model run; nothing new seen. The stored development replies were not re-scored before these points were fixed |
| 30 Nov 2026 | English becomes the language of test items, with Korean versions as a secondary analysis. A descriptive study on open laboratory data is added (section 10.1), with its cleaning rules and a design/evaluation split | no new model run. The input columns of the laboratory data set were inspected (counts, ranges, duplicates); no correlation was evaluated on it. Reasons: the paper is written for an English-language journal, and the published limits need a check that does not rest on judgement |
| 30 Nov 2026 | The text given to B3 is completed. Besides its applicability row, each card now lists every condition that P checks for that equation, written out from the table the validator runs. Until now the cards of the two drawdown equations did not say that they are for single-phase oil, and no card stated the physical checks or what a pressure below the bubble point means, so B3 had been given fewer conditions than P checked | no new model run; nothing new seen. Replies of B3 stored before this change were produced with the shorter cards and are not compared with later ones |
| 30 Nov 2026 | P refuses a value or a result that is not a finite number (NaN, infinity, an overflow). Until now such a value passed every comparison and came back as a computed number. The check concerns the code path and not the question, so the cards get no sentence for it. Found while exposing the same checks as tools to outside callers | the development rerun of the same day (six arms, two models). None of the 954 stored extractions of P and P-declare contains such a value, so no stored outcome changes |
| 30 Nov 2026 | A unit string that the unit library cannot parse at all (for example "10^3 m3/d") made the validator raise an error, so such a run would have been recorded as failed. It is now a unit mismatch, like any other unit that cannot be used. No new condition: the cards already say that a value needs a unit of the right kind | no new model run. Replaying the 954 stored extractions of P and P-declare through the changed code gives the same outcome for every run |
| 1 Dec 2026 | A check that cannot be made now fails instead of passing. (1) "Unknown" on a situation axis no longer meets an equation's requirement. An open phase or geometry is read as the scope of the catalog (single-phase oil, radial flow; rule table section 3), declared in the ontology as a scope premise with a source, applied under both policies and stated in the answer; stating the scope is not scored for any arm. An open axis that no premise covers fails with SITUATION_NOT_STATED, reported when nothing stated has failed. Until now an open phase or geometry passed silently: P-declare computed a gas-well item with the oil equation without saying what it assumed, and a P-ask run with the flow regime stated would have done the same. (2) Two different values for one quantity are refused (rule S4) instead of the last one being used; statements whose rounding intervals overlap ("3000 psi (20.7 MPa)") are one value. (3) A bubble-point pressure, or a pressure compared with it, whose unit cannot be read leaves the phase undecided and is refused, instead of the phase check being skipped; a bubble point with no pressure to compare decides nothing. (4) A refusal because the stated situation is outside every equation names what each candidate requires. The cards for B3 get the matching sentences (one value per quantity, the scope premise, the stated situation, the undecided phase), generated from the same table, so the stored B3 runs were made with the earlier cards. Found by re-reading the demo screen and an AI-written mock review of report version 4. Still open: a guard against an extraction that misses a stated fact | no new model run. Replaying the 954 stored extractions of P and P-declare through the changed code and scoring them again gives the same outcome and the same verdict for every run (`scripts/replay_extractions.py`). Of the 451 runs that return a value, 105 rest on the phase premise and 18 on the geometry premise, and their answers now state it. B3 has not been rerun with the new cards |
| 1 Dec 2026 | Section 10.1a (deviation: Bo analysed on every row) and 10.1b (draft decision rule for bubble-point limits) added | Bo errors of five correlations on all 892 rows; no bubble-point value |
| 1 Dec 2026 | Section 10.1b fixed without changes, approved by the author | Bo errors of five correlations on all 892 rows; table locations in the two theses; no bubble-point value |
| 1 Dec 2026 | 10.1b, Data: theses transcribed by Claude and checked by the author on a seeded 10% (was: transcribed by the author); approved by the author | as the row above; no bubble-point value |
| 1 Dec 2026 | Section 10.1c added: composition of the Africa and Alaska sheets; proposal to analyse one row per oil | bubble-point values of the two theses transcribed and matched to the collection; no correlation evaluated on them |
| 1 Dec 2026 | 10.1b, Data: the seeded 10% check replaced by a check of every transcribed bubble-point value (check column of Table C-1, or the author for the 116 values without one); approved by the author | bubble-point values transcribed; no correlation evaluated on them |
| 1 Dec 2026 | 10.1c, consequence 2 (one row per oil; Africa rows 248-339 primary) approved by the author | bubble-point values transcribed; no correlation evaluated on them |
| 1 Dec 2026 | Section 10.1d: outcome of the check (0 of 363 bubble points corrected; 3 values of the collection corrected), definition of an oil, the seeded design subset; the author decided that a single-limit group holds rows outside that limit only (others as sensitivity) and that Valko-McCain takes total gas gravity | bubble-point values checked; the calculated column of Labedi Table C-3 used to settle illegible inputs; correlations run on the design subset only (23 rows) |
| 4 Dec 2026 | Matched pairs: each variant changes one thing in its parent, the generator records the link, and a block keeps a parent with all its variants (section 4.4). Three pair metrics added as secondary analyses (section 5). No items are added; approved by the author | no new model run; nothing new seen. Prompted by a counterfactual swap test in the medical-imaging literature (Restrepo et al., 2026) |
| 5 Dec 2026 | Section 9: a model's reasoning setting is fixed before its first development run that sizes a condition, kept the same across arms, sets and repeats and between the development and the test run, recorded with every run, and the number of reasoning tokens is reported per arm; approved by the author. The value for each model is not chosen yet | no new model run. The client code was read: the calls sent no reasoning parameter. The token fields of the stored development records were read, not their outcomes: the records of P keep the backend's count of reasoning tokens, which is above zero in 61 of 159 runs of P in English on the small model and in none on the large model; the records of B0-B3 do not keep that count. Limitations and future work of 26 open papers were read on the same day. Reason: sampling settings and the output limit were fixed, the reasoning setting was not |
| 7 Dec 2026 | Section 10.1e added: the Pakistan sheet holds the differential-liberation steps of 22 samples, so only the first row of each is a bubble point; it is reported separately with those 22 rows, described without a call. 10.1b, Data, Cleaning and Sensitivity changed to match; approved by the author | the source paper (Mahmood and Al-Marhoun 1996) was read and the sheet's input columns were split into samples; no correlation evaluated on any bubble point. The 22 first-row bubble points were transcribed and matched to the sheet (22 of 22 match on Rs, temperature and Bo) |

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
