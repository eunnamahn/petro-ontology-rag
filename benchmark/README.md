# Benchmarks

The first review found the pilot set circular: its gold labels were produced by the same validator
and executor that the proposed system uses. The benchmark is therefore split by **where the gold
answer comes from**, and only independent sets are used to report results.

| File | Role | Items | Gold origin |
| --- | --- | --- | --- |
| `pilot_v0.jsonl` | development set (prompting, debugging) | 40 | `system_generated`, cross-checked against an independent hand calculation |
| `textbook_v1.jsonl` | **test set** | 21 | `textbook_printed` (7), `independent_handcalc` (9), `scope_rule` (5) |
| `heldout_v1.jsonl` | **test set**, planned | 30 | written by someone who has not seen the system (protocol below) |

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

## Held-out set protocol

1. A petroleum engineer who has not seen the code writes 30 questions from the template below,
   using any textbook or field case, with the answer worked by hand.
2. Mix: about 1/3 plain calculations, 1/3 traps (units, missing data, wrong regime), 1/3 questions
   that should be refused.
3. The file is committed with a hash before any system is run on it, and never edited afterwards
   except to fix a typo, which is logged.

Template fields: `qid`, `question`, `expected_behavior` (compute | abstain), `answer_value`,
`answer_unit`, `rel_tol`, `worked_solution` (short), `source`.
