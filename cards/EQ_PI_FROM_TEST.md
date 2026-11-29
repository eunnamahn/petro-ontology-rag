# EQ_PI_FROM_TEST: PI from rate and drawdown

```
J = q / (pe - pwf)
```

| Item | Value |
| --- | --- |
| Source | EHE 1994, Sec. 2-3, Eq. (2-19), p. 21 (definition: production rate divided by pressure difference) |
| Inputs | q [STB/d], pe [psi], pwf [psi] |
| Output | J [STB/d/psi] |
| Applicability | any flow regime, as long as the pressure difference matches how the rate was measured |
| Implementation | `pi_from_test` |

**Worked check.** Example 2-2: q = 100 STB/d at pe - pwf = 1151 psi gives J = 0.0869 STB/d/psi.

**Notes.** No reservoir properties are needed, so this is the right choice when a question gives
only test data. The validator still requires pwf < pe and consistent pressure references
(no psia/psig mixing).
