# Formula cards

One card per equation in `ontology/equations_pi.ttl`. A card records what the ontology encodes
(inputs, units, applicability, source) in human-readable form, plus a worked check against the
cited textbook. Cards cite equation numbers and pages only; no textbook text is reproduced.

Primary source: Economides, M.J., Hill, A.D., Ehlig-Economides, C. (1994). *Petroleum Production
Systems*. Prentice Hall. ISBN 0-13-658683-X. Abbreviated **EHE 1994** below.

| Card | Equation | Source | Status |
| --- | --- | --- | --- |
| [EQ_PI_RADIAL_SS](EQ_PI_RADIAL_SS.md) | Steady-state radial PI, boundary pressure | EHE 1994 Eq. (2-19), p. 21 | page read, Example 2-2 reproduced |
| [EQ_PI_RADIAL_PSS_BND](EQ_PI_RADIAL_PSS_BND.md) | Pseudo-steady-state radial PI, boundary pressure | EHE 1994 Eq. (2-25), p. 23 | page read, Example 2-4 reproduced |
| [EQ_PI_RADIAL_PSS_AVG](EQ_PI_RADIAL_PSS_AVG.md) | Pseudo-steady-state radial PI, average pressure | EHE 1994 Eq. (2-30), p. 23 | page read, Example 2-4 reproduced |
| [EQ_PI_RADIAL_SS_AVG](EQ_PI_RADIAL_SS_AVG.md) | Steady-state radial PI, average pressure | Ahmed (2010) Eq. 6-31, p. 359 | page read |
| [EQ_PI_FROM_TEST](EQ_PI_FROM_TEST.md) | PI from rate and drawdown | EHE 1994 Eq. (2-19), p. 21 | page read |
| [EQ_RATE_FROM_PI](EQ_RATE_FROM_PI.md) | Rate from PI and drawdown | EHE 1994 Eq. (2-19), p. 21 | page read |

"Page read": the cited page was read from the book by an AI tool (`tool_read` in the ontology). A
card becomes "verified" when the author has confirmed the passage (`benchmark/label_rules.md`,
section 6).

Field units throughout: k in md, h in ft, μ in cp, B in RB/STB, pressures in psi, q in STB/d.
Every worked check below is an automated test in `tests/test_textbook_examples.py`.
