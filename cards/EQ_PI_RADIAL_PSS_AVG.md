# EQ_PI_RADIAL_PSS_AVG: pseudo-steady-state radial PI, average pressure

```
J = q / (p̄ - pwf) = k h / (141.2 B μ [ln(0.472 re/rw) + s]) ≈ k h / (141.2 B μ [ln(re/rw) - 3/4 + s])
```

| Item | Value |
| --- | --- |
| Source | EHE 1994, Sec. 2-4, Eq. (2-30), p. 23 (from Eq. 2-29) |
| Inputs | k [md], h [ft], μ [cp], B [RB/STB], re [ft], rw [ft], s [-] |
| Output | J [STB/d/psi] |
| Applicability | pseudo-steady state (no-flow outer boundary), single-phase oil, radial flow, drawdown referenced to volumetric average pressure p̄ |
| Implementation | `pi_radial_pss_avg` |

**Worked check (Example 2-4, p. 24).** See EQ_PI_RADIAL_PSS_BND: p̄ = 5913 psi and rate ratio
0.66 are reproduced from the ratio of the two equations, Eq. (2-31).

**Notes.** ln 0.472 = -0.751, so the book's 0.472 form and the -3/4 form differ by 0.001 in the
log term; the implementation uses -3/4 as in Eq. (2-29). For non-circular drainage areas the
book generalises with the Dietz shape factor C_A, Eq. (2-37); not yet in the ontology.
