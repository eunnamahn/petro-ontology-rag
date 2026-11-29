# EQ_PI_RADIAL_SS: steady-state radial PI, boundary pressure

```
J = q / (pe - pwf) = k h / (141.2 B μ [ln(re/rw) + s])
```

| Item | Value |
| --- | --- |
| Source | EHE 1994, Sec. 2-3, Eq. (2-19), p. 21 (from Eq. 2-15, p. 20) |
| Inputs | k [md], h [ft], μ [cp], B [RB/STB], re [ft], rw [ft], s [-] |
| Output | J [STB/d/psi] |
| Applicability | steady state (constant pressure pe at re), single-phase oil, radial flow, drawdown referenced to pe |
| Implementation | `pi_radial_ss` |

**Worked check (Example 2-2, p. 21).** Appendix A well: k = 8.2 md, h = 53 ft, B = 1.1, μ = 1.7 cp,
re = 2980 ft (640 acres), rw = 0.328 ft, s = 10, pe = 5651 psi, pwf = 4500 psi.
The book reports q = 100 STB/d; the executor gives 99.1 STB/d (the book rounds).
Second part: the skin needed for a 50 % rate increase at the same drawdown is s = 3.6 (book) / 3.63.

**Worked check (Table 2-1, p. 22).** With s = 0, rate ratios relative to 40-acre spacing are
0.96, 0.92 and 0.85 for 80, 160 and 640 acres; reproduced exactly.

**Notes.** The constant 141.2 is the book's; 1/141.2 = 0.0070822 (the exact conversion gives
0.0070819). Do not confuse with the pseudo-steady-state forms, which the book warns look similar
(p. 24).
