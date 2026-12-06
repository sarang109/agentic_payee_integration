### E-R11: miscoverage under optional stopping, anytime (T6) vs re-issued CP

|     p |   alpha |   horizon |   paths |   delta |   cs_miscoverage |   cp_reissued_miscoverage |
|------:|--------:|----------:|--------:|--------:|-----------------:|--------------------------:|
| 0.5   |       1 |      1000 |    4000 |    0.05 |          0.015   |                   0.34325 |
| 0.9   |       1 |      2000 |    4000 |    0.05 |          0.00325 |                   0.30425 |
| 0.99  |       1 |      5000 |    4000 |    0.05 |          0.0005  |                   0.22575 |
| 0.99  |     100 |      5000 |    4000 |    0.05 |          0.0255  |                   0.23575 |
| 0.999 |     100 |      5000 |    4000 |    0.05 |          0       |                   0.08    |

Fraction of i.i.d. Bernoulli(p) paths on which the lower bound exceeds p at some n up to the horizon. T6 bounds the anytime column by delta; nothing bounds the re-issued Clopper-Pearson column.
