# EQ_PI_RADIAL_PSS_BND: pseudo-steady-state radial PI, outer-boundary pressure

```
J = q / (pe - pwf) = k h / (141.2 B μ [ln(re/rw) - 1/2 + s])
```

| Item | Value |
| --- | --- |
| Source | EHE 1994, Sec. 2-4, Eq. (2-25), p. 23 |
| Inputs | k [md], h [ft], μ [cp], B [RB/STB], re [ft], rw [ft], s [-] |
| Output | J [STB/d/psi] |
| Applicability | pseudo-steady state (no-flow outer boundary), single-phase oil, radial flow, drawdown referenced to the pressure at re |
| Implementation | `pi_radial_pss_bnd` |

**Worked check (Example 2-4, p. 24).** pe = 6000 psi, pwf = 3000 psi, 640 acres (re = 2980 ft),
rw = 0.328 ft, s = 0. Combining this equation with EQ_PI_RADIAL_PSS_AVG (Eq. 2-31) gives the
average pressure p̄ = 5913 psi (book) / 5912.9; after p̄ drops by 1000 psi the rate ratio is
0.66 (book) / 0.657.

**Notes.** Eq. (2-25) is written without skin; skin is added the same way as in Eq. (2-30). The
book notes this form is of limited practical use because pe is not known under pseudo-steady
state (p. 23). It is in the ontology so that a question giving the boundary pressure under
pseudo-steady state is routed to the right equation instead of the average-pressure one.
