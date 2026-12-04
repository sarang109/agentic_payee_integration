### E-R2: card -> platform -> connected account -> payout (Stripe test mode)

| arm         |   n |   reversal_ok |   controllable |   controllable_rate |   cp_lower_95 |   residual_loss_measured |   reversal_p50_s |   reversal_p90_s | payout_states   |   excluded_invalid |
|:------------|----:|--------------:|---------------:|--------------------:|--------------:|-------------------------:|-----------------:|-----------------:|:----------------|-------------------:|
| manual_hold |  50 |            50 |             50 |                   1 |      0.941845 |                        0 |         0.865374 |          1.03989 | none: 50        |                  0 |
| no_hold     |  50 |            50 |              0 |                   0 |      0        |                        1 |         0.813581 |          1.01315 | pending: 50     |                  0 |

Controllable: the reversal succeeded and the connected balance ended no lower than before the transfer.
