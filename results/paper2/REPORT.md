# MERIDIAN Paper 2 results (After Authorization, ACM TOPS)

- Commit: `699e0d384ae56f75de8dadcfeb8175afcfd07130`
- Seed: 20261012; quick mode: False
- Registration (preregistration/paper2.yaml): locked, unchanged

| Step | Status | Detail |
|---|---|---|
| er1_actions | ok | {"actions": ["void", "refund", "refund_async_ok", "refund_async_fail", "transfer_reversal", "payout_cancel"]} |
| er2_route | ok | {"H12_hold_rule": "HOLD (target 0.99)", "H12_rule_settled": true, "H12_max_residual_loss": 0.0039599999999999635, "H12_supported": true, "reversal_provenance": {"provenance": "measured", "n": 50, "source": "results/paper2/raw/stripe_route.csv", "sha256": "e0095625029119e45adf3efec1df191b7e3c8e13e2a0 |
| er3_correlation | ok | {"t_late_s": 1.0, "t_late_settled": true, "H10_rejected": true, "pairs_excluding_0": 0, "pairs": 6} |
| er4_models | ok | {"rows": 12, "scenarios": ["measured (Base Sepolia RPCs)"]} |
| er5_escrow | ok | {"H13_per_profile": {"a2a_instant/f=0": true, "stablecoin/f=0": true, "stablecoin/f=1": true}, "H13_supported": true, "H13_catch_tolerance": 0.001, "H13_tolerance_settled": true} |
| er6_adversary | ok | {"rows": 5} |
| er7_certificate | ok | {"rows": 12} |
| e6_rails_v2 | ok | {"rows": 44} |

Inputs and provenance per field: `results/paper2/derived/profiles_used.json`.

### E6': residual loss by rail, diversion class, mode and correlation model

| rail        | class     | mode         |   f | scenario                     | detail                                            |   independent |      domain |     copula |     robust |
|:------------|:----------|:-------------|----:|:-----------------------------|:--------------------------------------------------|--------------:|------------:|-----------:|-----------:|
| card        | first-hop | PRE          |   0 | measured (Base Sepolia RPCs) |                                                   |   1           | 1           | 1          | 1          |
| card        | first-hop | POST         |   0 | measured (Base Sepolia RPCs) |                                                   |   0           | 0           | 0          | 0          |
| card        | custodian | no hold      |   0 | measured (Base Sepolia RPCs) | onward hop outside C (T3d)                        |   1           | 1           | 1          | 1          |
| card        | custodian | payout hold  |   0 | measured (Base Sepolia RPCs) | hold = 142.3 s                                    |   8.53666e-05 | 8.53666e-05 | 0.00045    | 0.00045    |
| card        | first-hop | PRE          |   1 | measured (Base Sepolia RPCs) |                                                   |   1           | 1           | 1          | 1          |
| card        | first-hop | POST         |   1 | measured (Base Sepolia RPCs) |                                                   |   0           | 0           | 0          | 0          |
| card        | custodian | no hold      |   1 | measured (Base Sepolia RPCs) | onward hop outside C (T3d)                        |   1           | 1           | 1          | 1          |
| card        | custodian | payout hold  |   1 | measured (Base Sepolia RPCs) | hold = 871.8 s                                    |   0.00065     | 0.00065     | 0.00061    | 0.00061    |
| psp_token   | first-hop | PRE          |   0 | measured (Base Sepolia RPCs) |                                                   |   1           | 1           | 1          | 1          |
| psp_token   | first-hop | POST         |   0 | measured (Base Sepolia RPCs) |                                                   |   0           | 0           | 0          | 0          |
| psp_token   | custodian | no hold      |   0 | measured (Base Sepolia RPCs) | onward hop outside C (T3d)                        |   1           | 1           | 1          | 1          |
| psp_token   | custodian | payout hold  |   0 | measured (Base Sepolia RPCs) | hold = 136.1 s                                    |   0.000133167 | 0.000133167 | 0.0006     | 0.0006     |
| psp_token   | first-hop | PRE          |   1 | measured (Base Sepolia RPCs) |                                                   |   1           | 1           | 1          | 1          |
| psp_token   | first-hop | POST         |   1 | measured (Base Sepolia RPCs) |                                                   |   0           | 0           | 0          | 0          |
| psp_token   | custodian | no hold      |   1 | measured (Base Sepolia RPCs) | onward hop outside C (T3d)                        |   1           | 1           | 1          | 1          |
| psp_token   | custodian | payout hold  |   1 | measured (Base Sepolia RPCs) | hold = 775.8 s                                    |   0.0007      | 0.0007      | 0.00068    | 0.00068    |
| wallet      | first-hop | PRE          |   0 | measured (Base Sepolia RPCs) |                                                   |   1           | 1           | 1          | 1          |
| wallet      | first-hop | POST         |   0 | measured (Base Sepolia RPCs) |                                                   |   0.01        | 0.01        | 0.01       | 0.01       |
| wallet      | custodian | no hold      |   0 | measured (Base Sepolia RPCs) | onward hop outside C (T3d)                        |   1           | 1           | 1          | 1          |
| wallet      | custodian | payout hold  |   0 | measured (Base Sepolia RPCs) | hold = 803.3 s                                    |   0.0007      | 0.0007      | 0.00048    | 0.00048    |
| wallet      | first-hop | PRE          |   1 | measured (Base Sepolia RPCs) |                                                   |   1           | 1           | 1          | 1          |
| wallet      | first-hop | POST         |   1 | measured (Base Sepolia RPCs) |                                                   |   0.01        | 0.01        | 0.01       | 0.01       |
| wallet      | custodian | no hold      |   1 | measured (Base Sepolia RPCs) | onward hop outside C (T3d)                        |   1           | 1           | 1          | 1          |
| wallet      | custodian | payout hold  |   1 | measured (Base Sepolia RPCs) | 1 onward-hop observer(s), fewer than f+1: L_j = 0 |   1           | 1           | 1          | 1          |
| bnpl        | first-hop | PRE          |   0 | measured (Base Sepolia RPCs) |                                                   |   1           | 1           | 1          | 1          |
| bnpl        | first-hop | POST         |   0 | measured (Base Sepolia RPCs) |                                                   |   0.0200019   | 0.0200019   | 0.0200014  | 0.0200014  |
| bnpl        | custodian | no hold      |   0 | measured (Base Sepolia RPCs) | onward hop outside C (T3d)                        |   1           | 1           | 1          | 1          |
| bnpl        | custodian | payout hold  |   0 | measured (Base Sepolia RPCs) | 0 onward-hop observer(s), fewer than f+1: L_j = 0 |   1           | 1           | 1          | 1          |
| bnpl        | first-hop | PRE          |   1 | measured (Base Sepolia RPCs) |                                                   |   1           | 1           | 1          | 1          |
| bnpl        | first-hop | POST         |   1 | measured (Base Sepolia RPCs) |                                                   |   1           | 1           | 1          | 1          |
| bnpl        | custodian | no hold      |   1 | measured (Base Sepolia RPCs) | onward hop outside C (T3d)                        |   1           | 1           | 1          | 1          |
| bnpl        | custodian | payout hold  |   1 | measured (Base Sepolia RPCs) | 0 onward-hop observer(s), fewer than f+1: L_j = 0 |   1           | 1           | 1          | 1          |
| a2a_instant | first-hop | PRE          |   0 | measured (Base Sepolia RPCs) |                                                   |   1           | 1           | 1          | 1          |
| a2a_instant | first-hop | ESCROW 600 s |   0 | measured (Base Sepolia RPCs) |                                                   |   0.001       | 0.001       | 0.001      | 0.001      |
| a2a_instant | first-hop | ESCROW T4    |   0 | measured (Base Sepolia RPCs) | w* = 21.2 s                                       |   0.00105341  | 0.00105341  | 0.00103284 | 0.00103284 |
| a2a_instant | first-hop | PRE          |   1 | measured (Base Sepolia RPCs) |                                                   |   1           | 1           | 1          | 1          |
| a2a_instant | first-hop | ESCROW 600 s |   1 | measured (Base Sepolia RPCs) |                                                   |   1           | 1           | 1          | 1          |
| a2a_instant | first-hop | ESCROW T4    |   1 | measured (Base Sepolia RPCs) | w* = 0.0 s                                        |   1           | 1           | 1          | 1          |
| stablecoin  | first-hop | PRE          |   0 | measured (Base Sepolia RPCs) |                                                   |   1           | 1           | 1          | 1          |
| stablecoin  | first-hop | ESCROW 600 s |   0 | measured (Base Sepolia RPCs) |                                                   |   0.001       | 0.001       | 0.001      | 0.001      |
| stablecoin  | first-hop | ESCROW T4    |   0 | measured (Base Sepolia RPCs) | w* = 17.1 s                                       |   0.001       | 0.001       | 0.001      | 0.001      |
| stablecoin  | first-hop | PRE          |   1 | measured (Base Sepolia RPCs) |                                                   |   1           | 1           | 1          | 1          |
| stablecoin  | first-hop | ESCROW 600 s |   1 | measured (Base Sepolia RPCs) |                                                   |   0.001       | 0.001       | 0.001      | 0.001      |
| stablecoin  | first-hop | ESCROW T4    |   1 | measured (Base Sepolia RPCs) | w* = 17.3 s                                       |   0.001       | 0.001       | 0.001      | 0.001      |

Residual loss = 1 - undo probability (window level). Inputs and their provenance in results/paper2/derived/profiles_used.json.


### E-R1: post-authorization actions in Stripe test mode

| action            |   n |   successes |   rate |   cp_lower_95 |   latency_p50_s |   latency_p90_s |   latency_p99_s |   settle_p50_s |   settle_p90_s | final_states       | settle_method         |   reported_then_failed | edge_over_reversal                                                                                          | edge_second_reversal                                                   | note                                              |
|:------------------|----:|------------:|-------:|--------------:|----------------:|----------------:|----------------:|---------------:|---------------:|:-------------------|:----------------------|-----------------------:|:------------------------------------------------------------------------------------------------------------|:-----------------------------------------------------------------------|:--------------------------------------------------|
| void              | 735 |         735 |      1 |      0.995932 |        0.408669 |         0.68955 |        0.803712 |     nan        |     nan        | canceled: 735      | poll-object-0.5s      |                    nan | nan                                                                                                         | nan                                                                    | nan                                               |
| refund            | 300 |         300 |      1 |      0.990064 |        1.05653  |         1.2156  |        1.34055  |       0.257842 |       0.321223 | succeeded: 300     | poll-object-0.5s      |                    nan | nan                                                                                                         | nan                                                                    | nan                                               |
| refund_async_ok   |  50 |          50 |      1 |      0.941845 |        1.06435  |         1.23769 |        1.26856  |     124.536    |     127.46     | succeeded: 50      | poll-refund-list-5.0s |                    nan | nan                                                                                                         | nan                                                                    | nan                                               |
| refund_async_fail |  50 |           0 |      0 |      0        |      nan        |       nan       |      nan        |     nan        |     nan        | failed: 50         | poll-refund-list-5.0s |                     50 | nan                                                                                                         | nan                                                                    | nan                                               |
| transfer_reversal | 735 |         735 |      1 |      0.995932 |        0.928802 |         1.49476 |        5.80162  |     nan        |     nan        |                    | poll-object-0.5s      |                    nan | not run: 705; refused:This transfer only has ($10.00) remaining to reverse. We cannot reverse ($10.01).: 30 | not run: 705; refused:The transfer <id> is already fully reversed.: 30 | nan                                               |
| payout_cancel     |  10 |           0 |      0 |      0        |      nan        |       nan       |      nan        |     nan        |     nan        | cancel-refused: 10 | poll-object-0.5s      |                    nan | nan                                                                                                         | nan                                                                    | not exercisable in test mode: documented-only row |

Clopper-Pearson one-sided lower bound at 95% (T5). Latency over successful trials; settle time by polling the object. Test mode certifies the sandbox, not production rails.


### E-R2: custodian hop under a payout hold (residual loss = 1 - catch)

|   f | success   |   amount | mode               |     hold_s |   residual_loss |    friction |
|----:|:----------|---------:|:-------------------|-----------:|----------------:|------------:|
|   0 | point     |      100 | HOLD (T4)          |    113.085 |       0.00035   | 0.00062825  |
|   0 | point     |     1000 | HOLD (T4)          |    144.283 |       5e-05     | 0.000801572 |
|   0 | point     |    10000 | HOLD (T4)          |    166.808 |       2e-05     | 0.000926709 |
|   0 | point     |      nan | HOLD (target 0.99) |    113.085 |       0.00035   | 0.00062825  |
|   0 | point     |      nan | HOLD fixed 3600 s  |   3600     |       0         | 0.02        |
|   0 | point     |      nan | HOLD fixed 86400 s |  86400     |       0         | 0.48        |
|   0 | certified |      100 | HOLD (T4)          |    113.085 |       0.0584847 | 0.00062825  |
|   0 | certified |     1000 | HOLD (T4)          |    144.283 |       0.0582022 | 0.000801572 |
|   0 | certified |    10000 | HOLD (T4)          |    166.808 |       0.0581739 | 0.000926709 |
|   0 | certified |      nan | HOLD (target 0.99) | 604800     |       0.0581551 | 3.36        |
|   0 | certified |      nan | HOLD fixed 3600 s  |   3600     |       0.0581551 | 0.02        |
|   0 | certified |      nan | HOLD fixed 86400 s |  86400     |       0.0581551 | 0.48        |
|   1 | point     |      100 | HOLD (T4)          |    500.939 |       0.00396   | 0.002783    |
|   1 | point     |     1000 | HOLD (T4)          |    900.799 |       0.00038   | 0.00500444  |
|   1 | point     |    10000 | HOLD (T4)          |   1190.16  |       6e-05     | 0.006612    |
|   1 | point     |      nan | HOLD (target 0.99) |    500.939 |       0.00396   | 0.002783    |
|   1 | point     |      nan | HOLD fixed 3600 s  |   3600     |       0         | 0.02        |
|   1 | point     |      nan | HOLD fixed 86400 s |  86400     |       0         | 0.48        |
|   1 | certified |      100 | HOLD (T4)          |    500.939 |       0.0618848 | 0.002783    |
|   1 | certified |     1000 | HOLD (T4)          |    871.702 |       0.0585977 | 0.00484279  |
|   1 | certified |    10000 | HOLD (T4)          |   1190.16  |       0.0582116 | 0.006612    |
|   1 | certified |      nan | HOLD (target 0.99) | 604800     |       0.0581551 | 3.36        |
|   1 | certified |      nan | HOLD fixed 3600 s  |   3600     |       0.0581551 | 0.02        |
|   1 | certified |      nan | HOLD fixed 86400 s |  86400     |       0.0581551 | 0.48        |

Onward-hop observers from config/rails.yaml (assumed); reversal latency and success as recorded in results/paper2/derived/profiles_used.json. Friction 0.02 per hour held.


### E-R2: card -> platform -> connected account -> payout (Stripe test mode)

| arm         |   n |   reversal_ok |   controllable |   controllable_rate |   cp_lower_95 |   residual_loss_measured |   reversal_p50_s |   reversal_p90_s | payout_states   |   excluded_invalid |
|:------------|----:|--------------:|---------------:|--------------------:|--------------:|-------------------------:|-----------------:|-----------------:|:----------------|-------------------:|
| manual_hold |  50 |            50 |             50 |                   1 |      0.941845 |                        0 |         0.865374 |          1.03989 | none: 50        |                  0 |
| no_hold     |  50 |            50 |              0 |                   0 |      0        |                        1 |         0.813581 |          1.01315 | pending: 50     |                  0 |

Controllable: the reversal succeeded and the connected balance ended no lower than before the transfer.


### E-R3: receipt delay per RPC observer on Base Sepolia (seconds)

| observer   |   transfers |   silent |      p50 |      p90 |      p99 |      max |
|:-----------|------------:|---------:|---------:|---------:|---------:|---------:|
| rpc0       |         500 |        0 | 0.52245  | 0.573165 | 0.945271 |  1.58161 |
| rpc1       |         500 |        0 | 0.307757 | 0.621549 | 1.03438  |  1.31868 |
| rpc2       |         500 |        0 | 0.514674 | 0.995215 | 1.486    |  3.94024 |
| rpc3       |         500 |        0 | 0.483114 | 0.556516 | 0.867001 | 10.5262  |


### E-R3: lateness correlation per pair (t_late = 1.0 s)

| pair      |   phi_lateness |    ci95_low |   ci95_high | excludes_0   |
|:----------|---------------:|------------:|------------:|:-------------|
| rpc0-rpc1 |      0.402476  | -0.00755137 |    0.773037 | False        |
| rpc0-rpc2 |      0.126769  | -0.0253863  |    0.282704 | False        |
| rpc0-rpc3 |      0.495968  | -0.0049236  |    0.893525 | False        |
| rpc1-rpc2 |      0.0920222 | -0.0336298  |    0.243992 | False        |
| rpc1-rpc3 |      0.402476  | -0.00698413 |    0.773037 | False        |
| rpc2-rpc3 |      0.204446  | -0.0133794  |    0.350438 | False        |

Percentile bootstrap over transfers, 10000 resamples, seed 20261012.


### E-R3: own availability monitor

| endpoint   |   availability |   probes |
|:-----------|---------------:|---------:|
| base_rpc0  |       0.999983 |    58069 |
| base_rpc1  |       0.999931 |    58069 |
| base_rpc2  |       0.994782 |    58069 |
| base_rpc3  |       0.999776 |    58069 |
| stripe_api |       1        |    58069 |

Rounds with every Base RPC down: 0 of 58069 (95% upper bound 5.16e-05). Coverage 100.00% of the expected rounds; longest gap 65 s; restarts 0.


### E-R3: on-time quorum at t = 1.0 s: observed, independence, T2 LP

|   f |   observed_quorum |   independent |   robust_LP_pairwise |
|----:|------------------:|--------------:|---------------------:|
|   0 |             0.996 |      1        |                0.996 |
|   1 |             0.996 |      0.999976 |                0.992 |
|   2 |             0.994 |      0.997216 |                0.986 |

Joint silence (no RPC on time) observed in 0.4000% of 500 transfers.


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


### E-R5: T4 escrow window against the fixed 600 s window

| rail        |   f |   amount |   kappa |   w_star_s |   catch_w_star |   cost_w_star |   catch_600 |   cost_600 |   cost_saving | cheaper   | catch_within_tol   |   hold_for_0.99_s |
|:------------|----:|---------:|--------:|-----------:|---------------:|--------------:|------------:|-----------:|--------------:|:----------|:-------------------|------------------:|
| a2a_instant |   0 |      100 |     0.2 |    22.1158 |       0.99897  |   0.000328859 |       0.999 | 0.00353333 |    0.00320447 | True      | True               |          12.5687  |
| a2a_instant |   0 |     1000 |     2   |    23.9789 |       0.999    |   0.00213322  |       0.999 | 0.00533333 |    0.00320012 | True      | True               |          12.5687  |
| a2a_instant |   0 |    10000 |    20   |    23.9789 |       0.999    |   0.0201332   |       0.999 | 0.0233333  |    0.00320012 | True      | True               |          12.5687  |
| a2a_instant |   0 |   100000 |   200   |    23.9789 |       0.999    |   0.200133    |       0.999 | 0.203333   |    0.00320012 | True      | True               |          12.5687  |
| stablecoin  |   0 |      100 |     0.2 |    13.2729 |       0.998975 |   0.000278733 |       0.999 | 0.00353333 |    0.0032546  | True      | True               |           8.44107 |
| stablecoin  |   0 |     1000 |     2   |    16.1654 |       0.999    |   0.00208981  |       0.999 | 0.00533333 |    0.00324353 | True      | True               |           8.44107 |
| stablecoin  |   0 |    10000 |    20   |    16.1654 |       0.999    |   0.0200898   |       0.999 | 0.0233333  |    0.00324353 | True      | True               |           8.44107 |
| stablecoin  |   0 |   100000 |   200   |    16.1654 |       0.999    |   0.20009     |       0.999 | 0.203333   |    0.00324353 | True      | True               |           8.44107 |
| stablecoin  |   1 |      100 |     0.2 |    13.751  |       0.99897  |   0.000282388 |       0.999 | 0.00353333 |    0.00325094 | True      | True               |           8.59315 |
| stablecoin  |   1 |     1000 |     2   |    15.3686 |       0.998995 |   0.00209537  |       0.999 | 0.00533333 |    0.00323796 | True      | True               |           8.59315 |
| stablecoin  |   1 |    10000 |    20   |    18.3431 |       0.999    |   0.0201019   |       0.999 | 0.0233333  |    0.00323143 | True      | True               |           8.59315 |
| stablecoin  |   1 |   100000 |   200   |    18.3431 |       0.999    |   0.200102    |       0.999 | 0.203333   |    0.00323143 | True      | True               |           8.59315 |

Friction 0.02 per hour held; kappa = amount x 0.002. Observer, decision and escrow latencies as recorded in results/paper2/derived/profiles_used.json.


### E-R6: undo probability by adversary class (T1)

| rail       | mode   |   N |   f | delays         |   L_f (realization-aware) |   P_obl (oblivious) |   T1 upper | worst fixed set             |
|:-----------|:-------|----:|----:|:---------------|--------------------------:|--------------------:|-----------:|:----------------------------|
| card       | POST   |   2 |   1 | independent    |                     1     |               1     |     1      | issuer_authorization_record |
| psp_token  | POST   |   2 |   1 | independent    |                     1     |               1     |     1      | issuer_authorization_record |
| wallet     | POST   |   2 |   1 | independent    |                     0.99  |               0.99  |     0.995  | wallet_merchant_record      |
| stablecoin | ESCROW |   5 |   1 | measured joint |                     0.999 |               0.999 |     0.9998 | base_rpc0                   |
| stablecoin | ESCROW |   5 |   2 | measured joint |                     0.999 |               0.999 |     0.9999 | base_rpc0, base_rpc1        |

P_obl is the minimum over fixed suppressed sets; T1 guarantees L_f <= P_obl <= upper.


### E-R7: reversibility certificate cost

| evidence      |   hops |   issue_ms_median |   verify_ms_median |   size_bytes |
|:--------------|-------:|------------------:|-------------------:|-------------:|
| cp_end_to_end |      1 |         0.0738335 |           0.1205   |          956 |
| cp_end_to_end |      2 |         0.0975835 |           0.143313 |         1300 |
| cp_end_to_end |      3 |         0.13075   |           0.177333 |         1688 |
| cp_end_to_end |      4 |         0.16352   |           0.208583 |         1990 |
| lp_box_N3     |      1 |         1.2784    |           1.31925  |         1035 |
| lp_box_N3     |      2 |         2.49417   |           2.54142  |         1458 |
| lp_box_N3     |      3 |         3.67844   |           3.77265  |         1925 |
| lp_box_N3     |      4 |         4.90398   |           4.98573  |         2306 |
| lp_box_N4     |      1 |         1.54008   |           1.58515  |         1099 |
| lp_box_N4     |      2 |         3.07108   |           3.11354  |         1586 |
| lp_box_N4     |      3 |         4.60083   |           4.69644  |         2117 |
| lp_box_N4     |      4 |         6.11623   |           6.14548  |         2562 |

Median of 30 runs; Ed25519; verification recomputes every per-hop bound. Timings are machine-dependent; sizes are deterministic.


Figures: `results/paper2/figures/er3_log_delay_corr.png`, `results/paper2/figures/er5_escrow_window.png`
