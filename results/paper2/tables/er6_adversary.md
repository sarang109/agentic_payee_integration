### E-R6: undo probability by adversary class (T1)

| rail       | mode   |   N |   f | delays         |   L_f (realization-aware) |   P_obl (oblivious) |   T1 upper | worst fixed set             |
|:-----------|:-------|----:|----:|:---------------|--------------------------:|--------------------:|-----------:|:----------------------------|
| card       | POST   |   2 |   1 | independent    |                     1     |               1     |     1      | issuer_authorization_record |
| psp_token  | POST   |   2 |   1 | independent    |                     1     |               1     |     1      | issuer_authorization_record |
| wallet     | POST   |   2 |   1 | independent    |                     0.99  |               0.99  |     0.995  | wallet_merchant_record      |
| stablecoin | ESCROW |   5 |   1 | measured joint |                     0.999 |               0.999 |     0.9998 | base_rpc0                   |
| stablecoin | ESCROW |   5 |   2 | measured joint |                     0.999 |               0.999 |     0.9999 | base_rpc0, base_rpc1        |

P_obl is the minimum over fixed suppressed sets; T1 guarantees L_f <= P_obl <= upper.
