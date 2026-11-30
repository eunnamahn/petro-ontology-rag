# EQ_PI_RADIAL_SS_AVG: steady-state radial PI, average pressure

```
J = q / (p̄ - pwf) = k h / (141.2 B μ [ln(re/rw) - 1/2 + s])
```

| Item | Value |
| --- | --- |
| Source | Ahmed (2010), *Reservoir Engineering Handbook*, 4th ed., Eqs. (6-30) and (6-31), pp. 358-359, after Craft and Hawkins (1959). Not in EHE 1994. |
| Inputs | k [md], h [ft], μ [cp], B [RB/STB], re [ft], rw [ft], s [-] |
| Output | J [STB/d/psi] |
| Applicability | steady state, single-phase oil, radial flow, drawdown referenced to average pressure |
| Implementation | `pi_radial_ss_avg` |

**Status.** Page read (see `cards/README.md`). The source places the average pressure at about
0.61 re in steady state, so ln(0.61 re/rw) = ln(re/rw) - 0.5. The source form has no skin term and
uses 0.00708 (= 1/141.2); skin is added as in the other radial forms.

**Notes.** Same -1/2 term as EQ_PI_RADIAL_PSS_BND but under a different flow regime and pressure
reference. The ontology keeps them apart through their required situations, which is exactly the
distinction a plain RAG system tends to blur.
