### E-R8: results per account configuration and period

| arm      | group                       |   n |   count | what               |   cp_lower |   cp_upper |   delta_each |
|:---------|:----------------------------|----:|--------:|:-------------------|-----------:|-----------:|-------------:|
| meridian | (unlabelled) / (unlabelled) | 299 |     299 | undone at finality |       0.99 |   1        |         0.05 |
| no_hold  | (unlabelled) / (unlabelled) |  50 |       0 | undone at finality |       0    |   0.05816  |         0.05 |
| benign   | (unlabelled) / (unlabelled) | 299 |       0 | false undo actions |       0    |   0.009969 |         0.05 |

Groups are reported separately; each is bounded at delta / (number of groups of the arm), and the combined statement is the weakest group (er8_confidence.json, key groups). The registered data carry no group labels, so they form one group. The heterogeneity test is a diagnostic and never merges groups. Pooling assumptions: (1) identical-probability (2) independence-given-context (3) sampling-independent-of-outcomes (4) diagnostic-only.
