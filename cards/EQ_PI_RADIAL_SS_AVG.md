# EQ_PI_RADIAL_SS_AVG: steady-state radial PI, average pressure (UNVERIFIED)

```
J = q / (p̄ - pwf) = k h / (141.2 B μ [ln(re/rw) - 1/2 + s])
```

| Item | Value |
| --- | --- |
| Source | **Not in EHE 1994.** Standard result for steady state referenced to average pressure; to be checked against Ahmed (2019), *Reservoir Engineering Handbook*, 5th ed. |
| Inputs | k [md], h [ft], μ [cp], B [RB/STB], re [ft], rw [ft], s [-] |
| Output | J [STB/d/psi] |
| Applicability | steady state, single-phase oil, radial flow, drawdown referenced to average pressure |
| Implementation | `pi_radial_ss_avg` |

**Status.** Marked `verificationStatus "unverified"` in the ontology. Benchmark items that use it
(PI-SEL-003, PI-SEL-004) must not be frozen until the source is checked.

**Notes.** Same -1/2 term as EQ_PI_RADIAL_PSS_BND but under a different flow regime and pressure
reference. The ontology keeps them apart through their required situations, which is exactly the
distinction a plain RAG system tends to blur.
