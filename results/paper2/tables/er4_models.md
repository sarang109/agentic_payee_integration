### E-R4: guarantee and N_min by correlation model

| rail        | mode   |   f |   N | scenario                     | observers   |   independent |   domain |   copula |   robust |   N_min_independent |   N_min_domain |   N_min_copula |   N_min_robust |
|:------------|:-------|----:|----:|:-----------------------------|:------------|--------------:|---------:|---------:|---------:|--------------------:|---------------:|---------------:|---------------:|
| card        | POST   |   0 |   2 | measured (Base Sepolia RPCs) | assumed     |      1        | 1        | 1        | 1        |                   1 |              1 |              1 |              1 |
| card        | POST   |   1 |   2 | measured (Base Sepolia RPCs) | assumed     |      1        | 1        | 1        | 1        |                   2 |              2 |              2 |              2 |
| psp_token   | POST   |   0 |   2 | measured (Base Sepolia RPCs) | assumed     |      1        | 1        | 1        | 1        |                   1 |              1 |              1 |              1 |
| psp_token   | POST   |   1 |   2 | measured (Base Sepolia RPCs) | assumed     |      1        | 1        | 1        | 1        |                   2 |              2 |              2 |              2 |
| wallet      | POST   |   0 |   2 | measured (Base Sepolia RPCs) | assumed     |      0.99     | 0.99     | 0.99     | 0.99     |                   1 |              1 |              1 |              1 |
| wallet      | POST   |   1 |   2 | measured (Base Sepolia RPCs) | assumed     |      0.99     | 0.99     | 0.99     | 0.99     |                   2 |              2 |              2 |              2 |
| bnpl        | POST   |   0 |   1 | measured (Base Sepolia RPCs) | assumed     |      0.979998 | 0.979998 | 0.979999 | 0.979999 |                 nan |            nan |            nan |            nan |
| bnpl        | POST   |   1 |   1 | measured (Base Sepolia RPCs) | assumed     |      0        | 0        | 0        | 0        |                 nan |            nan |            nan |            nan |
| a2a_instant | ESCROW |   0 |   1 | measured (Base Sepolia RPCs) | assumed     |      0.999    | 0.999    | 0.999    | 0.999    |                   1 |              1 |              1 |              1 |
| a2a_instant | ESCROW |   1 |   1 | measured (Base Sepolia RPCs) | assumed     |      0        | 0        | 0        | 0        |                   2 |              2 |              2 |              2 |
| stablecoin  | ESCROW |   0 |   5 | measured (Base Sepolia RPCs) | measured    |      0.999    | 0.999    | 0.999    | 0.999    |                   1 |              1 |              1 |              1 |
| stablecoin  | ESCROW |   1 |   5 | measured (Base Sepolia RPCs) | measured    |      0.999    | 0.999    | 0.999    | 0.999    |                   2 |              2 |              2 |              2 |

Guarantee = Pr[at least f+1 observers on time] x response success, averaged over the slack distribution. N_min: copies of the fastest observer to reach 0.99 (blank: not reachable with 12). Domain model: one common cause of probability gamma. Robust: T2 LP on the copula model's marginal and pairwise on-time probabilities.
