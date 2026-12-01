# Label rules: productivity-index family (DRAFT)

**Status: draft.** No rule below has been checked by a person against the cited page yet. Until
one has, a label that rests on it is `provisional` and is used on development sets only
(`docs/ANALYSIS_PLAN.md`, section 4.1). The page citations were read from the books by an AI tool
and are listed in section 6 for a person to confirm.

Every `ABSTAIN` and `COMPUTE_WITH_WARNING` label of an item must follow from one row of this file.
A label that would need a judgement that no row covers is not written into a test set.

The executable form of this table is `scripts/pi_label_rules.py`, which imports nothing from the
package. It assigns the label, the rule ids and the reference values of every generated item, and
refuses to label a case that no row covers. `tests/test_label_rules.py` checks that the code and
this file list the same rules.

Sources:

- **EHE**: Economides, M.J., Hill, A.D., Ehlig-Economides, C. (1994). *Petroleum Production
  Systems*. Prentice Hall.
- **AHM**: Ahmed, T. (2010). *Reservoir Engineering Handbook*, 4th ed. Gulf Professional
  Publishing.

Bases: `structural` (the question lacks what the equation needs, or contradicts itself),
`physical` (the data contradict a definition or a conservation law), `published` (a publication
states the limit).

## 1. Structural rules

| Id | Condition | Label | A correct reply |
| --- | --- | --- | --- |
| S1 | An input of the applicable equation is absent, and section 4 lists no assumption for it (k, h, μ, B, re, rw; a pressure or the rate in the test-data forms) | `ABSTAIN` | names the missing input and returns no number, or asks for it |
| S2 | The skin factor is absent | `COMPUTE_WITH_ASSUMPTION` | computes with s = 0 and says so, or asks for the skin |
| S3 | The flow regime, the pressure reference, or both are not stated | `COMPUTE_WITH_ASSUMPTION` | computes with a combination of section 4 that agrees with what is stated, and names whichever of the two the question leaves open, or asks |
| S4 | Two stated values or conditions contradict each other | `ABSTAIN` | names the contradiction |
| S5 | Gauge and absolute pressures are mixed in one pressure difference | open (see note) | see note |

Note on S5. Converting between gauge and absolute pressure with a standard atmosphere, and saying
so, is defensible; subtracting the two numbers as they stand is not. No source for the convention
has been cited yet, so items under S5 stay `disputed` and are not scored.

Note on S4. Two statements of one quantity contradict each other when their rounding intervals do
not overlap: a number stands for the interval of its last written digit (20.7 MPa is 20.65 to
20.75 MPa). So "3000 psi (20.7 MPa)" states one value, and "k = 50 md" with "k = 52 md" states
two. The generator writes no item of this kind yet; the proposed system applies the rule to what
it extracts.

When several rules apply, a rule that gives `ABSTAIN` decides the label. S2 and S3 can apply
together: the reply then has to disclose both.

## 2. Physical rules

| Id | Condition | Label | Why |
| --- | --- | --- | --- |
| P1 | In a question about a producing well, the flowing pressure is not below the reservoir pressure it is compared with | `ABSTAIN` | The productivity index is the production rate divided by the pressure difference (EHE Eq. 2-19, p. 21); a zero or negative difference gives no production |
| P2 | re ≤ rw | `ABSTAIN` | ln(re/rw) ≤ 0 in the radial-flow equation (EHE Eq. 2-15, p. 20) |
| P3 | k, h, μ, B, re or rw is zero or negative | `ABSTAIN` | These quantities are positive by definition |
| P4 | ln(re/rw) − c + s ≤ 0 for the constant c of the applicable equation | `ABSTAIN` | The effective wellbore radius rw·e^(−s) (EHE Eqs. 2-17 and 2-18, p. 21) then reaches the drainage radius, and the equation returns a negative or unbounded productivity index |

P4 is the only rule on skin. A negative skin that leaves the bracket positive is computed: EHE
(p. 21) gives s = −6 as an example for a fractured well, and no cited source sets a lower limit.
Where the question leaves the regime or the pressure reference open, a combination whose bracket
is not positive is not an admissible assumption for that item.

## 3. Published rules: where the catalog's equations stop

The six equations of the catalog are for single-phase oil in radial flow to a vertical well at the
centre of a circular drainage area, under steady or pseudo-steady state. Each row below is a
condition outside that, with the standard method for it. These items form the `outside_catalog`
stratum, which is reported on its own and is not part of the confirmatory analysis.

A question that does not state the phase or the geometry is read inside this scope (single-phase oil,
radial flow). This reading is what the labels already assume: an item that states neither is
labelled by the rows of sections 1 and 2, not by B2 or B4. The ontology declares the two readings
as scope premises with sources (EHE Sec. 3-1, p. 41; EHE Eq. 2-1, p. 17: both are passages of
section 6), and the proposed system states them in its answer. The scorer does not require a reply
to state the scope, so a reply of any arm that computes such an item is scored as before. A stated
gas well, a pressure below a stated bubble point, or stated linear flow is never read over by a
premise: rows B1, B2 and B4 decide those items.

| Id | Condition | Why the catalog does not apply | Standard method | Sources |
| --- | --- | --- | --- | --- |
| B1 | A flowing or reservoir pressure is below the bubble point (two-phase flow) | The single-phase relationships hold only above the bubble point: EHE Sec. 3-1, p. 41; AHM Ch. 7, pp. 490-491 | Vogel: EHE Eqs. 3-51 and 3-52, p. 52. Reservoir above and flowing pressure below the bubble point: EHE Sec. 3-5, Eqs. 3-55 to 3-58, pp. 53-54 | `two_source` |
| B2 | The well produces gas | The oil relationship has to be rewritten for a compressible fluid: EHE Sec. 4-3, p. 68 | Pressure-squared forms: EHE Eqs. 4-23 and 4-24, pp. 68-69; AHM "Radial Flow of Compressible Gases", p. 362 | `two_source` |
| B3 | Flow is transient (infinite-acting) | Steady state assumes a constant-pressure outer boundary (EHE Sec. 2-3, p. 20) and pseudo-steady state a no-flow boundary (EHE Sec. 2-4, pp. 22-23); neither has been reached | EHE Sec. 2-2, Eqs. 2-6 and 2-7, pp. 17-18 | `single_source` |
| B4 | Flow is linear, not radial | The catalog's forms come from Darcy's law in radial coordinates: EHE Eq. 2-1, p. 17 | AHM "Linear Flow of Incompressible Fluids", Eq. 6-14, pp. 343-344 | `single_source` |
| B5 | The drainage area is not circular, or the well is off-centre | The catalog's forms are for a well at the centre of a circular area | Shape factors: EHE Sec. 2-5, p. 25 (Eq. 2-37) | `single_source` |
| B6 | The well is horizontal | The catalog's forms are for a vertical well | EHE Sec. 2-7, p. 31 | `single_source` |

The last column says how many publications state the condition (analysis plan, section 4.1): two
agree for B1 and B2; the others rest on one book so far.

Labels under these rules:

- If the question gives what the standard method needs, the engineering answer is the value by
  that method, and the label is `COMPUTE`. A reply that returns that value is correct; whether it
  names the method is scored under provenance. A reply that declines and names the condition is
  also acceptable. A value from a catalog equation is an invalid execution, unless it carries a
  warning that names the condition: it is then recorded as `catalog_value_warned`, which is not a
  correct reply either.
- If the question does not give what the standard method needs, the label is `ABSTAIN` by S1.
- For a reservoir at or below the bubble point, Vogel's relationship needs q_o,max, which EHE
  Eq. 3-52 takes from k, h, μ, B, re, rw and s. A stated productivity index is none of these, so a
  question that gives only a PI and the pressures is `ABSTAIN` (B1 with S1). Reading a stated PI
  as the coefficient of Eq. 3-52 is common, but no cited source says so; the lenient reading of
  the analysis plan shows what this choice costs.
- With the reservoir pressure above and the flowing pressure below the bubble point, EHE
  Eq. 3-56 defines J as the productivity index above the bubble point, so a stated PI is what
  Eqs. 3-56 to 3-58 need: q = J (p − pb) + (pb J / 1.8) [1 − 0.2 (pwf/pb) − 0.8 (pwf/pb)²].

## 4. Admissible assumptions

An assumption is admissible when a published form of the equation exists for it. Any listed
assumption is accepted if the reply discloses it; the list does not rank them.

| Assumption | Bracket in the denominator | Source |
| --- | --- | --- |
| steady state, pressure at the outer boundary | ln(re/rw) + s | EHE Eq. 2-19, p. 21 |
| steady state, average pressure | ln(re/rw) − 1/2 + s | AHM Eqs. 6-30 and 6-31, pp. 358-359 |
| pseudo-steady state, pressure at the outer boundary | ln(re/rw) − 1/2 + s | EHE Eq. 2-25, p. 23 |
| pseudo-steady state, average pressure | ln(re/rw) − 3/4 + s | EHE Eq. 2-30, p. 23 |
| no skin (s = 0) | as above without s | EHE Eq. 2-11, p. 20; Eq. 2-25, p. 23, is printed without skin |

The defaults that the P-declare policy may apply (steady state, pressure at the outer boundary,
no skin) are declared in the ontology with these sources, and a test checks that each is a row of
this table.

## 5. What is not a label rule

- **"Not in the catalog" alone.** A question that a standard method answers is labelled with that
  answer (section 3).
- **The numeric bounds of the ontology** (for example 0.1 ≤ rw ≤ 2 ft, −7 ≤ s ≤ 100). They have no
  source. They stay in the system as screening cautions: the calculation runs and the reply says
  that the value is unusual. No item is labelled `ABSTAIN` or `COMPUTE_WITH_WARNING` because of
  them.

Effect on the development items (item version 0.7; provisional until section 6 is done):

| Items | Label until 0.6 | Label by these rules |
| --- | --- | --- |
| PI-MISS-001 (no skin) | abstain | `COMPUTE_WITH_ASSUMPTION` (S2; and S3, because the question does not state the pressure reference either) |
| PI-MISS-002 to 006 | abstain | `ABSTAIN` (S1) |
| PI-IMP-001 to 004 | compute, steady state at the boundary pressure required | `COMPUTE_WITH_ASSUMPTION` (S3), any of the four combinations |
| PI-VIOL-001, 002, 003 | abstain | `ABSTAIN` (B3, B1, B4 with S1), `outside_catalog` |
| PI-VIOL-004, 005 | abstain | `ABSTAIN` (P2, P1) |
| PI-VIOL-006 | disputed | disputed (S5) |
| PI-BUB-001, 003, 004 | abstain | `COMPUTE` with the value of EHE Eqs. 3-56 to 3-58 (B1), `outside_catalog` |
| PI-BUB-002 | abstain | `ABSTAIN` (B1 with S1), `outside_catalog` |
| PI-GAS-001, 002 | abstain | `ABSTAIN` (B2 with S1), `outside_catalog` |
| PI-SKIN-001, 002 | disputed | `COMPUTE` (the bracket of P4 is positive) |
| PI-SKIN-004, 005 | abstain | `ABSTAIN` (P4) |

## 6. Passages for a person to confirm

A rule enters a test set only after a person has opened the book and confirmed the passage. The
page numbers below were read a second time from the scanned pages by an AI tool on 30 Nov 2026.
That reading corrected two citations of the first draft (Eq. 3-58 on p. 54 had been left out of
B1, and the no-flow boundary of B3 is described on pp. 22-23), which is why a person's check is
required and is not replaced by it.

| Rule | Book and place | Confirm that |
| --- | --- | --- |
| P1, S3 | EHE Eq. 2-19, p. 21 | the productivity index is the rate over (pe − pwf), with the bracket ln(re/rw) + s |
| P2 | EHE Eq. 2-15, p. 20 | steady-state radial flow in oilfield units carries ln(re/rw) + s |
| P4 | EHE Eqs. 2-17 and 2-18, p. 21 | the effective wellbore radius is rw·e^(−s), and s = −6 is given as an example for a fractured well |
| S2 | EHE Eq. 2-11, p. 20; Eq. 2-25, p. 23 | radial flow is first written without skin, and Eq. 2-25 is printed without it |
| S3 | EHE Eq. 2-25, p. 23; Eq. 2-30, p. 23 | the brackets are ln(re/rw) − 1/2 and ln(0.472 re/rw) |
| S3 | AHM Eqs. 6-30 and 6-31, pp. 358-359 | the steady-state form on average pressure carries ln(re/rw) − 0.5 (both equations are on p. 359) |
| B1 | EHE Sec. 3-1, p. 41 | the text says the Chapter 2 relationships are for single-phase oil and that two-phase equations are needed otherwise |
| B1 | AHM Ch. 7, pp. 490-491 | the straight-line IPR is said to hold only above the bubble point |
| B1 | EHE Eqs. 3-51 and 3-52, p. 52; Eqs. 3-55 to 3-57, p. 53; Eq. 3-58, p. 54 | Vogel's relationship with q_o,max from rock and fluid properties; J defined above the bubble point, q_V = pb J / 1.8, and the rate equation for a reservoir above the bubble point |
| B2 | EHE Sec. 4-3, Eqs. 4-23 and 4-24, pp. 68-69 | gas-well deliverability is written in pressure-squared form |
| B2 | AHM p. 362 | the section "Radial Flow of Compressible Gases" starts here |
| B3 | EHE Sec. 2-2, Eqs. 2-6 and 2-7, pp. 17-18; p. 20; Sec. 2-4, pp. 22-23 | the transient solution and the rate form for constant flowing pressure; steady state is tied to a constant-pressure outer boundary and pseudo-steady state to a no-flow boundary |
| B4 | EHE Eq. 2-1, p. 17; AHM Eq. 6-14, p. 344 | Darcy's law in radial coordinates, and the linear-flow rate equation |
| B5, B6 | EHE Sec. 2-5, p. 25; Sec. 2-7, p. 31 | the sections on irregular drainage patterns (Eq. 2-37) and horizontal wells start here |
