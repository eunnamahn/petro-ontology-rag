# EQ_RATE_FROM_PI: rate from PI and drawdown

```
q = J (pe - pwf)
```

| Item | Value |
| --- | --- |
| Source | Rearrangement of EHE 1994, Eq. (2-19), p. 21 |
| Inputs | J [STB/d/psi], pe [psi], pwf [psi] |
| Output | q [STB/d] |
| Applicability | the pressure reference of pe must match the one J was defined with |
| Implementation | `rate_from_pi` |

**Worked check.** Example 2-2: J = 0.0869 STB/d/psi at 1151 psi drawdown returns q = 100 STB/d.

**Notes.** A J computed with the average-pressure equation must be multiplied by p̄ - pwf, not
pe - pwf. Tracking that link is future work for the agent's trace.
