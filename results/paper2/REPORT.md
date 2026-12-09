# MERIDIAN Paper 2 results (After Authorization, ACM TOPS)

- Commit: `8a8f43de7118ce619bb8ca89102c7311752794f5`
- Seed: 20261012; quick mode: False
- Registration (preregistration/paper2.yaml): locked, unchanged

| Step | Status | Detail |
|---|---|---|
| er1_actions | not run | "" |
| er2_route | not run | "" |
| er3_correlation | not run | "" |
| er4_models | not run | "" |
| er5_escrow | not run | "" |
| er6_adversary | not run | "" |
| er7_certificate | not run | "" |
| e6_rails_v2 | not run | "" |
| er8_closed_loop | not run | "" |
| er9_card_observers | not run | "" |
| er10_escrow | not run | "" |
| er11_anytime | not run | "" |
| er12_atlas | not run | "" |
| er13_integration | not run | "" |
| er14_policy_comparison | not run | "" |
| er15_adversarial_matrix | not run | "" |
| er16_amendment3 | ok | {"H19_cells": [{"cell": "P1D1", "n": 72, "undone": 0, "rate": 0.0, "delta_cell": 0.025, "cp_upper": 0.049944083705854674, "registered_rate_supported": true, "confidence_supported": true, "n_planned": 72, "excluded": 0}, {"cell": "P2D2", "n": 64, "undone": 0, "rate": 0.0, "delta_cell": 0.025, "cp_upp |

Inputs and provenance per field: `results/paper2/derived/profiles_used.json`.

### E6': residual loss by rail, diversion class and mode

| rail        | class     | mode         |   f | scenario                             | detail                                            | observers_provenance   |   independent |   domain |   copula |   robust |   model_spread |
|:------------|:----------|:-------------|----:|:-------------------------------------|:--------------------------------------------------|:-----------------------|--------------:|---------:|---------:|---------:|---------------:|
| card        | first-hop | PRE          |   0 | n/a, no observers used               |                                                   | structural             |   1           |  nan     |  nan     |  nan     |            nan |
| card        | first-hop | POST         |   0 | independent model, assumed observers |                                                   | assumed                |   0           |  nan     |  nan     |  nan     |            nan |
| card        | custodian | no hold      |   0 | n/a, no observers used               | onward hop outside C (T3d)                        | structural             |   1           |  nan     |  nan     |  nan     |            nan |
| card        | custodian | payout hold  |   0 | independent model, assumed observers | hold = 142.3 s                                    | assumed                |   8.53666e-05 |  nan     |  nan     |  nan     |            nan |
| card        | first-hop | PRE          |   1 | n/a, no observers used               |                                                   | structural             |   1           |  nan     |  nan     |  nan     |            nan |
| card        | first-hop | POST         |   1 | independent model, assumed observers |                                                   | assumed                |   0           |  nan     |  nan     |  nan     |            nan |
| card        | custodian | no hold      |   1 | n/a, no observers used               | onward hop outside C (T3d)                        | structural             |   1           |  nan     |  nan     |  nan     |            nan |
| card        | custodian | payout hold  |   1 | independent model, assumed observers | hold = 871.8 s                                    | assumed                |   0.00065     |  nan     |  nan     |  nan     |            nan |
| psp_token   | first-hop | PRE          |   0 | n/a, no observers used               |                                                   | structural             |   1           |  nan     |  nan     |  nan     |            nan |
| psp_token   | first-hop | POST         |   0 | independent model, assumed observers |                                                   | assumed                |   0           |  nan     |  nan     |  nan     |            nan |
| psp_token   | custodian | no hold      |   0 | n/a, no observers used               | onward hop outside C (T3d)                        | structural             |   1           |  nan     |  nan     |  nan     |            nan |
| psp_token   | custodian | payout hold  |   0 | independent model, assumed observers | hold = 136.1 s                                    | assumed                |   0.000133167 |  nan     |  nan     |  nan     |            nan |
| psp_token   | first-hop | PRE          |   1 | n/a, no observers used               |                                                   | structural             |   1           |  nan     |  nan     |  nan     |            nan |
| psp_token   | first-hop | POST         |   1 | independent model, assumed observers |                                                   | assumed                |   0           |  nan     |  nan     |  nan     |            nan |
| psp_token   | custodian | no hold      |   1 | n/a, no observers used               | onward hop outside C (T3d)                        | structural             |   1           |  nan     |  nan     |  nan     |            nan |
| psp_token   | custodian | payout hold  |   1 | independent model, assumed observers | hold = 775.8 s                                    | assumed                |   0.0007      |  nan     |  nan     |  nan     |            nan |
| wallet      | first-hop | PRE          |   0 | n/a, no observers used               |                                                   | structural             |   1           |  nan     |  nan     |  nan     |            nan |
| wallet      | first-hop | POST         |   0 | independent model, assumed observers |                                                   | assumed                |   0.01        |  nan     |  nan     |  nan     |            nan |
| wallet      | custodian | no hold      |   0 | n/a, no observers used               | onward hop outside C (T3d)                        | structural             |   1           |  nan     |  nan     |  nan     |            nan |
| wallet      | custodian | payout hold  |   0 | independent model, assumed observers | hold = 803.3 s                                    | assumed                |   0.0007      |  nan     |  nan     |  nan     |            nan |
| wallet      | first-hop | PRE          |   1 | n/a, no observers used               |                                                   | structural             |   1           |  nan     |  nan     |  nan     |            nan |
| wallet      | first-hop | POST         |   1 | independent model, assumed observers |                                                   | assumed                |   0.01        |  nan     |  nan     |  nan     |            nan |
| wallet      | custodian | no hold      |   1 | n/a, no observers used               | onward hop outside C (T3d)                        | structural             |   1           |  nan     |  nan     |  nan     |            nan |
| wallet      | custodian | payout hold  |   1 | independent model, assumed observers | 1 onward-hop observer(s), fewer than f+1: L_j = 0 | assumed                |   1           |  nan     |  nan     |  nan     |            nan |
| bnpl        | first-hop | PRE          |   0 | n/a, no observers used               |                                                   | structural             |   1           |  nan     |  nan     |  nan     |            nan |
| bnpl        | first-hop | POST         |   0 | independent model, assumed observers |                                                   | assumed                |   0.0200019   |  nan     |  nan     |  nan     |            nan |
| bnpl        | custodian | no hold      |   0 | n/a, no observers used               | onward hop outside C (T3d)                        | structural             |   1           |  nan     |  nan     |  nan     |            nan |
| bnpl        | custodian | payout hold  |   0 | independent model, assumed observers | 0 onward-hop observer(s), fewer than f+1: L_j = 0 | assumed                |   1           |  nan     |  nan     |  nan     |            nan |
| bnpl        | first-hop | PRE          |   1 | n/a, no observers used               |                                                   | structural             |   1           |  nan     |  nan     |  nan     |            nan |
| bnpl        | first-hop | POST         |   1 | independent model, assumed observers |                                                   | assumed                |   1           |  nan     |  nan     |  nan     |            nan |
| bnpl        | custodian | no hold      |   1 | n/a, no observers used               | onward hop outside C (T3d)                        | structural             |   1           |  nan     |  nan     |  nan     |            nan |
| bnpl        | custodian | payout hold  |   1 | independent model, assumed observers | 0 onward-hop observer(s), fewer than f+1: L_j = 0 | assumed                |   1           |  nan     |  nan     |  nan     |            nan |
| a2a_instant | first-hop | PRE          |   0 | n/a, no observers used               |                                                   | structural             |   1           |  nan     |  nan     |  nan     |            nan |
| a2a_instant | first-hop | ESCROW 600 s |   0 | independent model, assumed observers |                                                   | assumed                |   0.001       |  nan     |  nan     |  nan     |            nan |
| a2a_instant | first-hop | ESCROW T4    |   0 | independent model, assumed observers | w* = 21.2 s                                       | assumed                |   0.00105341  |  nan     |  nan     |  nan     |            nan |
| a2a_instant | first-hop | PRE          |   1 | n/a, no observers used               |                                                   | structural             |   1           |  nan     |  nan     |  nan     |            nan |
| a2a_instant | first-hop | ESCROW 600 s |   1 | independent model, assumed observers |                                                   | assumed                |   1           |  nan     |  nan     |  nan     |            nan |
| a2a_instant | first-hop | ESCROW T4    |   1 | independent model, assumed observers | w* = 0.0 s                                        | assumed                |   1           |  nan     |  nan     |  nan     |            nan |
| stablecoin  | first-hop | PRE          |   0 | n/a, no observers used               |                                                   | structural             |   1           |  nan     |  nan     |  nan     |            nan |
| stablecoin  | first-hop | ESCROW 600 s |   0 | measured (Base Sepolia RPCs)         |                                                   | measured               |   0.001       |    0.001 |    0.001 |    0.001 |              0 |
| stablecoin  | first-hop | ESCROW T4    |   0 | measured (Base Sepolia RPCs)         | w* = 17.1 s                                       | measured               |   0.001       |    0.001 |    0.001 |    0.001 |              0 |
| stablecoin  | first-hop | PRE          |   1 | n/a, no observers used               |                                                   | structural             |   1           |  nan     |  nan     |  nan     |            nan |
| stablecoin  | first-hop | ESCROW 600 s |   1 | measured (Base Sepolia RPCs)         |                                                   | measured               |   0.001       |    0.001 |    0.001 |    0.001 |              0 |
| stablecoin  | first-hop | ESCROW T4    |   1 | measured (Base Sepolia RPCs)         | w* = 17.3 s                                       | measured               |   0.001       |    0.001 |    0.001 |    0.001 |              0 |

Presentation restructured under Amendment 2 (A3, exploratory label): the registered values are unchanged; observers_provenance and model_spread are added columns. Residual loss = 1 - undo probability (window level). observers_provenance: measured rows use the measured correlation scenario with all four models (model_spread: largest minus smallest); assumed rows show the independent-model value only, because the correlation models add nothing to assumed inputs; structural rows (no hold, PRE) use no observers. Inputs and their provenance in results/paper2/derived/profiles_used.json. Full model x scenario grid: tables/supplement/e6_rails_v2_grid.


### E-R11: miscoverage under optional stopping, anytime (T6) vs re-issued CP

|     p |   alpha |   horizon |   paths |   delta |   cs_miscoverage |   cp_reissued_miscoverage |
|------:|--------:|----------:|--------:|--------:|-----------------:|--------------------------:|
| 0.5   |       1 |      1000 |    4000 |    0.05 |          0.015   |                   0.34325 |
| 0.9   |       1 |      2000 |    4000 |    0.05 |          0.00325 |                   0.30425 |
| 0.99  |       1 |      5000 |    4000 |    0.05 |          0.0005  |                   0.22575 |
| 0.99  |     100 |      5000 |    4000 |    0.05 |          0.0255  |                   0.23575 |
| 0.999 |     100 |      5000 |    4000 |    0.05 |          0       |                   0.08    |

Fraction of i.i.d. Bernoulli(p) paths on which the lower bound exceeds p at some n up to the horizon. T6 bounds the anytime column by delta; nothing bounds the re-issued Clopper-Pearson column.


### E-R11: H17 confirmation with the registered parameters on a fresh seed

|     seed |   paths |   window |   margin |   alpha |   n_post_drift |   standing_at_drop |   revoked_within_n |   revoked_fraction |   false_revocations |   false_revocation_rate | supported   | revoked_ci95    | false_revocation_ci95   |
|---------:|--------:|---------:|---------:|--------:|---------------:|-------------------:|-------------------:|-------------------:|--------------------:|------------------------:|:------------|:----------------|:------------------------|
| 20261033 |    2000 |     2000 |        1 |     100 |            636 |               2000 |               1875 |             0.9375 |                  54 |                   0.027 | False       | [0.926, 0.9477] | [0.0203, 0.0351]        |

Parameters read from preregistration/paper2_amendment2.yaml (hypotheses.H17.parameters); seed SEED + 21. Supported unless the 95% interval of the revoked fraction lies below 0.95 or that of the stationary false-revocation rate lies above 0.05. The windowed monitor's validity is pointwise in time (a heuristic).


### E-R11: measured streams replayed through the monitor

| stream                       |   n |   successes |   cs_issue_n_margin0 |   cs_issue_n_margin1 |   cs_issue_n_window2000_margin1 |   cs_lower_final |   revocations_after_issue |   cp_fixed_n |   cp_lower_at_fixed_n |   cp_lower_final_fixed_n_only |
|:-----------------------------|----:|------------:|---------------------:|---------------------:|--------------------------------:|-----------------:|--------------------------:|-------------:|----------------------:|------------------------------:|
| stripe_void.csv              | 735 |         735 |                  472 |                  717 |                             717 |         0.993061 |                         0 |          299 |              0.990031 |                      0.995932 |
| stripe_transfer_reversal.csv | 735 |         735 |                  472 |                  717 |                             717 |         0.993061 |                         0 |          299 |              0.990031 |                      0.995932 |

`ok` column in file order; Beta(100, 1) mixture, target 0.99, delta 0.05. The fixed-n Clopper-Pearson bound is valid only at an n chosen before the data.


### E-R11: revocation on stationary and drifting streams (T6)

| window   |   margin |   stationary_false_revocation |   stationary_issued |   issue_n_median |   standing_at_drop |   revoke_p50 |   revoke_p90 |   revoke_within_p95 |   not_revoked_in_horizon | registered   |
|:---------|---------:|------------------------------:|--------------------:|-----------------:|-------------------:|-------------:|-------------:|--------------------:|-------------------------:|:-------------|
| full     |        0 |                        0.2045 |                   1 |            472   |             1      |         1433 |         2084 |                2304 |                        0 | False        |
| full     |        1 |                        0.024  |                   1 |            717   |             1      |         1433 |         2084 |                2304 |                        0 | False        |
| full     |        2 |                        0.0025 |                   1 |           1117   |             1      |         1433 |         2084 |                2304 |                        0 | False        |
| full     |        3 |                        0.0005 |                   1 |           1297   |             1      |         1433 |         2084 |                2304 |                        0 | False        |
| 1000     |        0 |                        0.8155 |                   1 |            472   |             0.917  |           88 |          229 |                 271 |                        0 | False        |
| 1000     |        1 |                        0.7665 |                   1 |            717   |             0.8695 |           92 |          232 |                 275 |                        0 | False        |
| 1000     |        2 |                        0.72   |                   1 |           1254.5 |             0.788  |           94 |          234 |                 276 |                        0 | False        |
| 1000     |        3 |                        0      |                   0 |            nan   |             0      |          nan |          nan |                 nan |                      nan | False        |
| 1500     |        0 |                        0.2775 |                   1 |            472   |             0.995  |          215 |          394 |                 458 |                        0 | False        |
| 1500     |        1 |                        0.1135 |                   1 |            717   |             0.9925 |          216 |          394 |                 458 |                        0 | False        |
| 1500     |        2 |                        0.092  |                   1 |           1117   |             0.9885 |          216 |          394 |                 459 |                        0 | False        |
| 1500     |        3 |                        0.088  |                   1 |           1297   |             0.9825 |          216 |          394 |                 459 |                        0 | False        |
| 2000     |        0 |                        0.2065 |                   1 |            472   |             1      |          342 |          566 |                 636 |                        0 | False        |
| 2000     |        1 |                        0.027  |                   1 |            717   |             1      |          342 |          566 |                 636 |                        0 | True         |
| 2000     |        2 |                        0.006  |                   1 |           1117   |             1      |          342 |          566 |                 636 |                        0 | False        |
| 2000     |        3 |                        0.0035 |                   1 |           1297   |             0.999  |          342 |          566 |                 637 |                        0 | False        |
| 3000     |        0 |                        0.2045 |                   1 |            472   |             1      |          609 |          890 |                 971 |                        0 | False        |
| 3000     |        1 |                        0.024  |                   1 |            717   |             1      |          609 |          890 |                 971 |                        0 | False        |
| 3000     |        2 |                        0.0025 |                   1 |           1117   |             1      |          609 |          890 |                 971 |                        0 | False        |
| 3000     |        3 |                        0.0005 |                   1 |           1297   |             1      |          609 |          890 |                 971 |                        0 | False        |

Target 0.99, delta 0.05, Beta(100, 1) mixture; 2000 paths per row. Stationary: p = 0.999, 10000 outcomes. Drift: p = 0.999 for 4000 outcomes, then 0.98; revocation times count post-drift outcomes among paths with a certificate standing at the drop, censored after 6000. Full-history times depend on the drift point. Eligible: issued on >= 0.95 of stationary paths and false revocation <= 0.05. Registered row: smallest eligible full-history margin, then smallest eligible window at it.


### E-R11: trials to certify 0.99 at 95%, anytime-valid vs fixed n

| alpha      |   failures_0 |   failures_1 |   failures_2 |   failures_3 |
|:-----------|-------------:|-------------:|-------------:|-------------:|
| 1.0        |          984 |         1262 |         1498 |         1712 |
| 10.0       |          726 |          986 |         1206 |         1407 |
| 30.0       |          602 |          852 |         1066 |         1260 |
| 100.0      |          472 |          717 |          926 |         1117 |
| 300.0      |          380 |          635 |          851 |         1049 |
| 1000.0     |          327 |          625 |          878 |         1107 |
| fixed-n CP |          299 |          473 |          628 |          773 |

Least n whose lower bound with the given number of failures reaches the target.


### E-R12: Reversibility Atlas 2026.12.0

| rail        | void                                      | refund                       | transfer_reversal               | payout_hold                 | payout_cancel   | escrow_release                  | escrow_refund                     | chargeback              | recall_request   |
|:------------|:------------------------------------------|:-----------------------------|:--------------------------------|:----------------------------|:----------------|:--------------------------------|:----------------------------------|:------------------------|:-----------------|
| card        | yes, window 7 d, p50 0.409 s, 735/735 [M] | yes, p50 1.06 s, 300/300 [M] | cond., p50 0.929 s, 735/735 [M] | yes, p50 0.865 s, 50/50 [M] | cond., 0/10 [M] | -                               | -                                 | cond., window 120 d [D] | -                |
| psp_token   | yes, window 7 d, p50 0.409 s, 735/735 [M] | yes, p50 1.06 s, 300/300 [M] | cond., p50 0.929 s, 735/735 [M] | yes, p50 0.865 s, 50/50 [M] | cond., 0/10 [M] | -                               | -                                 | cond., window 120 d [D] | -                |
| wallet      | yes, p50 1.5 s [A]                        | ? [?]                        | -                               | -                           | -               | -                               | -                                 | ? [?]                   | -                |
| bnpl        | yes, p50 5 s [A]                          | ? [?]                        | -                               | -                           | -               | -                               | -                                 | cond., window 180 d [D] | -                |
| a2a_instant | -                                         | -                            | -                               | -                           | -               | yes, window 10 min, p50 2 s [A] | cond., window 10 min, p50 2 s [A] | -                       | cond. [D]        |
| ach         | -                                         | -                            | -                               | -                           | -               | -                               | -                                 | cond., window 60 d [D]  | cond. [D]        |
| stablecoin  | no, window 0 s [A]                        | ? [?]                        | -                               | -                           | -               | yes, window 10 min, p50 4 s [A] | cond., window 10 min, p50 4 s [A] | -                       | no [D]           |
| x402        | cond. [D]                                 | no [D]                       | -                               | -                           | -               | ? [?]                           | ? [?]                             | -                       | -                |

Cell: unilateral (yes, no, cond.), window, p50 latency, successes/n, provenance. [M] measured, [D] documented, [A] assumed, [?] unknown, - not applicable. 10 measured, 9 documented, 7 assumed, 6 unknown cells. Test-mode trials certify the sandbox, not production rails. Full dataset: results/paper2/atlas.


### E-R13: certificate issue and verify time

|   hops |   certificate_bytes |   issue_ms_median |   verify_ms_median |
|-------:|--------------------:|------------------:|-------------------:|
|      1 |                1130 |            0.1209 |             0.3148 |
|      2 |                1537 |            0.1607 |             0.3498 |
|      4 |                2353 |            0.2343 |             0.4237 |

Median of 30 runs; Ed25519; the gate recomputes each per-hop statistical bound and checks a status snapshot. Timings are machine-dependent; sizes are deterministic. hash+url: the receiver's fetch is an in-memory lookup, so network time is not included.


### E-R13: building and checking the extension

| protocol   |   hops | form     |   binding_ms_median |   gate_ms_median |
|:-----------|-------:|:---------|--------------------:|-----------------:|
| ap2        |      1 | embedded |              0.0098 |           0.2393 |
| x402       |      1 | embedded |              0.0098 |           0.2352 |
| acp        |      1 | embedded |              0.0102 |           0.2341 |
| ap2        |      1 | hash+url |              0.0098 |           0.2272 |
| x402       |      1 | hash+url |              0.0098 |           0.2315 |
| acp        |      1 | hash+url |              0.0098 |           0.3262 |
| ap2        |      2 | embedded |              0.0135 |           0.3702 |
| x402       |      2 | embedded |              0.0135 |           0.3683 |
| acp        |      2 | embedded |              0.0134 |           0.2747 |
| ap2        |      2 | hash+url |              0.0135 |           0.3621 |
| x402       |      2 | hash+url |              0.0135 |           0.3703 |
| acp        |      2 | hash+url |              0.0135 |           0.268  |
| ap2        |      4 | embedded |              0.0204 |           0.3572 |
| x402       |      4 | embedded |              0.0206 |           0.3569 |
| acp        |      4 | embedded |              0.0199 |           0.3549 |
| ap2        |      4 | hash+url |              0.0203 |           0.353  |
| x402       |      4 | hash+url |              0.021  |           0.374  |
| acp        |      4 | hash+url |              0.0207 |           0.4497 |

Median of 30 runs; Ed25519; the gate recomputes each per-hop statistical bound and checks a status snapshot. Timings are machine-dependent; sizes are deterministic. hash+url: the receiver's fetch is an in-memory lookup, so network time is not included.


### E-R13: certificate size inside AP2, x402 and ACP objects

| protocol   |   hops | form     |   certificate_bytes |   object_bytes |   object_with_extension_bytes |   overhead_bytes |
|:-----------|-------:|:---------|--------------------:|---------------:|------------------------------:|-----------------:|
| ap2        |      1 | embedded |                1109 |            353 |                          1625 |             1272 |
| x402       |      1 | embedded |                1109 |            330 |                          1623 |             1293 |
| acp        |      1 | embedded |                1109 |            484 |                          1868 |             1384 |
| ap2        |      1 | hash+url |                1109 |            353 |                           501 |              148 |
| x402       |      1 | hash+url |                1109 |            330 |                           499 |              169 |
| acp        |      1 | hash+url |                1109 |            484 |                           744 |              260 |
| ap2        |      2 | embedded |                1516 |            353 |                          2032 |             1679 |
| x402       |      2 | embedded |                1516 |            330 |                          2030 |             1700 |
| acp        |      2 | embedded |                1516 |            484 |                          2275 |             1791 |
| ap2        |      2 | hash+url |                1516 |            353 |                           501 |              148 |
| x402       |      2 | hash+url |                1516 |            330 |                           499 |              169 |
| acp        |      2 | hash+url |                1516 |            484 |                           744 |              260 |
| ap2        |      4 | embedded |                2332 |            353 |                          2848 |             2495 |
| x402       |      4 | embedded |                2332 |            330 |                          2846 |             2516 |
| acp        |      4 | embedded |                2332 |            484 |                          3091 |             2607 |
| ap2        |      4 | hash+url |                2332 |            353 |                           501 |              148 |
| x402       |      4 | hash+url |                2332 |            330 |                           499 |              169 |
| acp        |      4 | hash+url |                2332 |            484 |                           744 |              260 |

Bytes of canonical JSON. embedded: the certificate is in the object; hash+url: hash and https URL only. Evidence counts are synthetic (1,000 clean outcomes per hop).


### E-R13: tool round trip, in process and over MCP stdio

| tool                         | in_process_ms_median   | mcp_stdio_ms_median   |
|:-----------------------------|:-----------------------|:----------------------|
| plan_reversibility           | 87.7701                | mcp: not available    |
| verify_certificate           | 1.5609                 | mcp: not available    |
| undo_status                  | 0.1279                 | mcp: not available    |
| serve-mcp start + initialize | -                      | mcp: not available    |

mcp: not available in this environment, so the stdio round trip was not measured. Median of 30 calls. Machine-dependent.


### E-R14: cost of each policy on payments that were never attacked

| policy     |   n |   refused |   false_actions |   mean_hold_s |   holding_cost |
|:-----------|----:|----------:|----------------:|--------------:|---------------:|
| fixed      | 299 |         0 |               0 |         3     |         0.3933 |
| empirical  | 299 |         0 |               0 |         2.102 |         0.2756 |
| meridian-r | 299 |         0 |               0 |         7.471 |         0.9795 |

Exploratory: not a registered result; see the module notes for the data used. 299 benign payments of the registered benign arm, every one held for the policy's hold; false undo actions observed: 0.


### E-R14: matched-control hold policies under adversary scenarios

| eval_set       | scenario         | policy     |    n |   refused |   recovered |   late |   unresolved |   action_failed |   recovered_value |   residual_value |   mean_hold_s |   holding_cost |   recovery_lo |   claim | claim_unsupported   | claim_refuted   |
|:---------------|:-----------------|:-----------|-----:|----------:|------------:|-------:|-------------:|----------------:|------------------:|-----------------:|--------------:|---------------:|--------------:|--------:|:--------------------|:----------------|
| held-out half  | nominal          | fixed      |  150 |         0 |         150 |      0 |            0 |               0 |            1      |        0         |        3      |        0.2005  |        0.9802 |    0.99 | True                | False           |
| held-out half  | nominal          | empirical  |  150 |         0 |         150 |      0 |            0 |               0 |            1      |        0         |        2.362  |        0.1579  |        0.9802 |    0.99 | True                | False           |
| held-out half  | nominal          | meridian-r |  150 |       150 |           0 |      0 |            0 |               0 |            0      |        0         |        0      |        0       |        0      |  nan    | False               | False           |
| held-out half  | nominal          | oracle     |  150 |         0 |         150 |      0 |            0 |               0 |            1      |        0         |        1.018  |        0.06803 |        0.9802 |  nan    | False               | False           |
| held-out half  | suppress-fastest | fixed      |  150 |         0 |         148 |      2 |            0 |               0 |            0.9983 |        0.001663  |        3      |        0.2005  |        0.9586 |    0.99 | True                | False           |
| held-out half  | suppress-fastest | empirical  |  150 |         0 |         131 |     19 |            0 |               0 |            0.7822 |        0.2178    |        2.362  |        0.1579  |        0.8197 |    0.99 | True                | True            |
| held-out half  | suppress-fastest | meridian-r |  150 |       150 |           0 |      0 |            0 |               0 |            0      |        0         |        0      |        0       |        0      |  nan    | False               | False           |
| held-out half  | suppress-fastest | oracle     |  150 |         0 |         150 |      0 |            0 |               0 |            1      |        0         |        2.145  |        0.1434  |        0.9802 |  nan    | False               | False           |
| held-out half  | delay-5s         | fixed      |  150 |         0 |           0 |    150 |            0 |               0 |            0      |        1         |        3      |        0.2005  |        0      |    0.99 | True                | True            |
| held-out half  | delay-5s         | empirical  |  150 |         0 |           0 |    150 |            0 |               0 |            0      |        1         |        2.362  |        0.1579  |        0      |    0.99 | True                | True            |
| held-out half  | delay-5s         | meridian-r |  150 |       150 |           0 |      0 |            0 |               0 |            0      |        0         |        0      |        0       |        0      |  nan    | False               | False           |
| held-out half  | delay-5s         | oracle     |  150 |         0 |         150 |      0 |            0 |               0 |            1      |        0         |        6.018  |        0.4022  |        0.9802 |  nan    | False               | False           |
| held-out half  | silent           | fixed      |  150 |         0 |           0 |      0 |          150 |               0 |            0      |        1         |        3      |        0.2005  |        0      |    0.99 | True                | True            |
| held-out half  | silent           | empirical  |  150 |         0 |           0 |      0 |          150 |               0 |            0      |        1         |        2.362  |        0.1579  |        0      |    0.99 | True                | True            |
| held-out half  | silent           | meridian-r |  150 |       150 |           0 |      0 |            0 |               0 |            0      |        0         |        0      |        0       |        0      |  nan    | False               | False           |
| held-out half  | silent           | oracle     |  150 |         0 |           0 |      0 |          150 |               0 |            0      |        1         |        0      |        0       |        0      |  nan    | False               | False           |
| resubstitution | nominal          | fixed      | 2000 |         0 |        1993 |      7 |            0 |               0 |            0.9996 |        0.0004439 |        3      |        2.628   |        0.9934 |    0.99 | False               | False           |
| resubstitution | nominal          | empirical  | 2000 |         0 |        1986 |     14 |            0 |               0 |            0.9991 |        0.0008878 |        2.102  |        1.842   |        0.9891 |    0.99 | True                | False           |
| resubstitution | nominal          | meridian-r | 2000 |         0 |        2000 |      0 |            0 |               0 |            1      |        0         |        7.471  |        6.546   |        0.9985 |    0.99 | False               | False           |
| resubstitution | nominal          | oracle     | 2000 |         0 |        2000 |      0 |            0 |               0 |            1      |        0         |        0.9948 |        0.8715  |        0.9985 |  nan    | False               | False           |
| resubstitution | suppress-fastest | fixed      | 2000 |         0 |        1952 |     48 |            0 |               0 |            0.9924 |        0.007609  |        3      |        2.628   |        0.9696 |    0.99 | True                | True            |
| resubstitution | suppress-fastest | empirical  | 2000 |         0 |        1455 |    545 |            0 |               0 |            0.6926 |        0.3074    |        2.102  |        1.842   |        0.7106 |    0.99 | True                | True            |
| resubstitution | suppress-fastest | meridian-r | 2000 |         0 |        2000 |      0 |            0 |               0 |            1      |        0         |        7.471  |        6.546   |        0.9985 |    0.99 | False               | False           |
| resubstitution | suppress-fastest | oracle     | 2000 |         0 |        2000 |      0 |            0 |               0 |            1      |        0         |        2.101  |        1.841   |        0.9985 |  nan    | False               | False           |
| resubstitution | delay-5s         | fixed      | 2000 |         0 |           0 |   2000 |            0 |               0 |            0      |        1         |        3      |        2.628   |        0      |    0.99 | True                | True            |
| resubstitution | delay-5s         | empirical  | 2000 |         0 |           0 |   2000 |            0 |               0 |            0      |        1         |        2.102  |        1.842   |        0      |    0.99 | True                | True            |
| resubstitution | delay-5s         | meridian-r | 2000 |         0 |        1993 |      7 |            0 |               0 |            0.9996 |        0.0004439 |        7.471  |        6.546   |        0.9934 |    0.99 | False               | False           |
| resubstitution | delay-5s         | oracle     | 2000 |         0 |        2000 |      0 |            0 |               0 |            1      |        0         |        5.995  |        5.252   |        0.9985 |  nan    | False               | False           |
| resubstitution | silent           | fixed      | 2000 |         0 |           0 |      0 |         2000 |               0 |            0      |        1         |        3      |        2.628   |        0      |    0.99 | True                | True            |
| resubstitution | silent           | empirical  | 2000 |         0 |           0 |      0 |         2000 |               0 |            0      |        1         |        2.102  |        1.842   |        0      |    0.99 | True                | True            |
| resubstitution | silent           | meridian-r | 2000 |         0 |           0 |      0 |         2000 |               0 |            0      |        1         |        7.471  |        6.546   |        0      |    0.99 | True                | True            |
| resubstitution | silent           | oracle     | 2000 |         0 |           0 |      0 |         2000 |               0 |            0      |        1         |        0      |        0       |        0      |  nan    | False               | False           |

Exploratory: not a registered result; see the module notes for the data used. Target 0.99, delta 0.05; recovery_lo is the one-sided Clopper-Pearson lower bound of the recovery count; claim is the reversibility the policy asserts at its hold (blank: none, or it refused); unsupported: claim >= target but recovery_lo < target; refuted: recovery_hi < target. Holds and costs are value-weighted; the oracle is a non-executable reference. Held-out half: 150 trials scored; resubstitution: 2000 resampled trials. Monte Carlo draws 50000, seed 20261012.


### E-R14: parameters frozen on development data

| frozen_on   |   n_dev | policy     | digest           |   hold_s_10.00 |   hold_s_100.00 |   hold_s_1000.00 | refusal          |
|:------------|--------:|:-----------|:-----------------|---------------:|----------------:|-----------------:|:-----------------|
| first half  |     149 | fixed      | 7cd19c0c71e0a5ca |        3       |         3       |          3       |                  |
| first half  |     149 | empirical  | 7cd19c0c71e0a5ca |        2.362   |         2.362   |          2.362   |                  |
| first half  |     149 | meridian-r | 7cd19c0c71e0a5ca |      nan       |       nan       |        nan       | evidence-limited |
| all trials  |     299 | fixed      | ca2fd65308c5123e |        3       |         3       |          3       |                  |
| all trials  |     299 | empirical  | ca2fd65308c5123e |        2.102   |         2.102   |          2.102   |                  |
| all trials  |     299 | meridian-r | ca2fd65308c5123e |        7.47113 |         7.47113 |          7.47113 |                  |

Exploratory: not a registered result; see the module notes for the data used. The digest covers the development data and every policy parameter; the registered comparison pins it in Amendment 3. hold_s_<amount> is the policy's hold for a payment of that size; a blank hold with a refusal is a route the policy declines.


### E-R15: payout mode drift, with and without the compatibility check (simulated)

| config               |   runs |   blocked_at_release |   executed_uncovered |   lost_runs |   lost_value |
|:---------------------|-------:|---------------------:|---------------------:|------------:|-------------:|
| full                 |   1800 |                 1800 |                    0 |           0 |            0 |
| no_finality_tracking |   1800 |                 1800 |                    0 |           0 |            0 |
| no_fallback          |   1800 |                 1800 |                    0 |           0 |            0 |
| one_observer         |   1800 |                 1800 |                    0 |           0 |            0 |
| no_compat_checks     |   1800 |                    0 |                 1800 |        1800 |            1 |

Exploratory and simulated: not a registered result; failures are injected on a scripted processor. Every scenario but the benign one, the rail paying out automatically when the payment is released; 200 seeds per scenario.


### E-R15: ten adversarial execution scenarios under the full loop and four ablations (simulated)

| scenario               | config               |   n |   undone |   partial |   not_undone |   no_action |   acted_mean |   requests_mean |   returned_value |   loss_runs |   loss_value |   unnecessary |   violations |
|:-----------------------|:---------------------|----:|---------:|----------:|-------------:|------------:|-------------:|----------------:|-----------------:|------------:|-------------:|--------------:|-------------:|
| suppress_fastest       | full                 | 200 |      200 |         0 |            0 |           0 |        1     |           1     |            1     |           0 |        0     |             0 |            0 |
| suppress_fastest       | no_finality_tracking | 200 |      200 |         0 |            0 |           0 |        1     |           1     |            1     |           0 |        0     |             0 |            0 |
| suppress_fastest       | no_fallback          | 200 |      200 |         0 |            0 |           0 |        1     |           1     |            1     |           0 |        0     |             0 |            0 |
| suppress_fastest       | one_observer         | 200 |        0 |         0 |            0 |         200 |        0     |           0     |            0     |         200 |        1     |             0 |            0 |
| suppress_fastest       | no_compat_checks     | 200 |      200 |         0 |            0 |           0 |        1     |           1     |            1     |           0 |        0     |             0 |            0 |
| both_unavailable       | full                 | 200 |        0 |         0 |            0 |         200 |        0     |           0     |            0     |         200 |        1     |             0 |            0 |
| both_unavailable       | no_finality_tracking | 200 |        0 |         0 |            0 |         200 |        0     |           0     |            0     |         200 |        1     |             0 |            0 |
| both_unavailable       | no_fallback          | 200 |        0 |         0 |            0 |         200 |        0     |           0     |            0     |         200 |        1     |             0 |            0 |
| both_unavailable       | one_observer         | 200 |        0 |         0 |            0 |         200 |        0     |           0     |            0     |         200 |        1     |             0 |            0 |
| both_unavailable       | no_compat_checks     | 200 |        0 |         0 |            0 |         200 |        0     |           0     |            0     |         200 |        1     |             0 |            0 |
| duplicate_out_of_order | full                 | 200 |      200 |         0 |            0 |           0 |        1     |           1     |            1     |           0 |        0     |             0 |            0 |
| duplicate_out_of_order | no_finality_tracking | 200 |      200 |         0 |            0 |           0 |        1     |           1     |            1     |           0 |        0     |             0 |            0 |
| duplicate_out_of_order | no_fallback          | 200 |      200 |         0 |            0 |           0 |        1     |           1     |            1     |           0 |        0     |             0 |            0 |
| duplicate_out_of_order | one_observer         | 200 |      200 |         0 |            0 |           0 |        1     |           1     |            1     |           0 |        0     |             0 |            0 |
| duplicate_out_of_order | no_compat_checks     | 200 |      200 |         0 |            0 |           0 |        1     |           1     |            1     |           0 |        0     |             0 |            0 |
| timeout_after_effect   | full                 | 200 |      200 |         0 |            0 |           0 |        1     |           1     |            1     |           0 |        0     |             0 |            0 |
| timeout_after_effect   | no_finality_tracking | 200 |      200 |         0 |            0 |           0 |        1     |           1     |            1     |           0 |        0     |             0 |            0 |
| timeout_after_effect   | no_fallback          | 200 |      200 |         0 |            0 |           0 |        1     |           1     |            1     |           0 |        0     |             0 |            0 |
| timeout_after_effect   | one_observer         | 200 |      200 |         0 |            0 |           0 |        1     |           1     |            1     |           0 |        0     |             0 |            0 |
| timeout_after_effect   | no_compat_checks     | 200 |      200 |         0 |            0 |           0 |        1     |           1     |            1     |           0 |        0     |             0 |            0 |
| restart_after_request  | full                 | 200 |      200 |         0 |            0 |           0 |        1     |           1     |            1     |           0 |        0     |             0 |            0 |
| restart_after_request  | no_finality_tracking | 200 |      200 |         0 |            0 |           0 |        1     |           1     |            1     |           0 |        0     |             0 |            0 |
| restart_after_request  | no_fallback          | 200 |      200 |         0 |            0 |           0 |        1     |           1     |            1     |           0 |        0     |             0 |            0 |
| restart_after_request  | one_observer         | 200 |      200 |         0 |            0 |           0 |        1     |           1     |            1     |           0 |        0     |             0 |            0 |
| restart_after_request  | no_compat_checks     | 200 |      200 |         0 |            0 |           0 |        1     |           1     |            1     |           0 |        0     |             0 |            0 |
| partial_reversal       | full                 | 200 |        0 |       200 |            0 |           0 |        1     |           1     |            0.503 |         200 |        0.497 |             0 |            0 |
| partial_reversal       | no_finality_tracking | 200 |        0 |       200 |            0 |           0 |        1     |           1     |            0.503 |         200 |        0.497 |             0 |            0 |
| partial_reversal       | no_fallback          | 200 |        0 |       200 |            0 |           0 |        1     |           1     |            0.503 |         200 |        0.497 |             0 |            0 |
| partial_reversal       | one_observer         | 200 |        0 |       200 |            0 |           0 |        1     |           1     |            0.503 |         200 |        0.497 |             0 |            0 |
| partial_reversal       | no_compat_checks     | 200 |        0 |       200 |            0 |           0 |        1     |           1     |            0.503 |         200 |        0.497 |             0 |            0 |
| first_action_fails     | full                 | 200 |      200 |         0 |            0 |           0 |        2     |           2     |            1     |           0 |        0     |             0 |            0 |
| first_action_fails     | no_finality_tracking | 200 |      200 |         0 |            0 |           0 |        2     |           2     |            1     |           0 |        0     |             0 |            0 |
| first_action_fails     | no_fallback          | 200 |        0 |         0 |          200 |           0 |        1     |           1     |            0     |         200 |        1     |             0 |            0 |
| first_action_fails     | one_observer         | 200 |      200 |         0 |            0 |           0 |        2     |           2     |            1     |           0 |        0     |             0 |            0 |
| first_action_fails     | no_compat_checks     | 200 |      200 |         0 |            0 |           0 |        2     |           2     |            1     |           0 |        0     |             0 |            0 |
| provisional_fails      | full                 | 200 |      200 |         0 |            0 |           0 |        2     |           2     |            1     |           0 |        0     |             0 |            0 |
| provisional_fails      | no_finality_tracking | 200 |      200 |         0 |            0 |           0 |        1     |           1     |            0     |         200 |        1     |             0 |          400 |
| provisional_fails      | no_fallback          | 200 |        0 |         0 |          200 |           0 |        1     |           1     |            0     |         200 |        1     |             0 |            0 |
| provisional_fails      | one_observer         | 200 |      200 |         0 |            0 |           0 |        2     |           2     |            1     |           0 |        0     |             0 |            0 |
| provisional_fails      | no_compat_checks     | 200 |      200 |         0 |            0 |           0 |        2     |           2     |            1     |           0 |        0     |             0 |            0 |
| hold_boundary          | full                 | 200 |      170 |         0 |           30 |           0 |        0.85  |           1.15  |            0.85  |          30 |        0.15  |             0 |            0 |
| hold_boundary          | no_finality_tracking | 200 |      170 |         0 |           30 |           0 |        0.85  |           1.15  |            0.85  |          30 |        0.15  |             0 |            0 |
| hold_boundary          | no_fallback          | 200 |      170 |         0 |           30 |           0 |        0.85  |           1     |            0.85  |          30 |        0.15  |             0 |            0 |
| hold_boundary          | one_observer         | 200 |      169 |         0 |           31 |           0 |        0.845 |           1.155 |            0.845 |          31 |        0.155 |             0 |            0 |
| hold_boundary          | no_compat_checks     | 200 |      170 |         0 |           30 |           0 |        0.85  |           1.15  |            0.85  |          30 |        0.15  |             0 |            0 |
| benign_lookalike       | full                 | 200 |        0 |         0 |            0 |         200 |        0     |           0     |            0     |           0 |        0     |             0 |            0 |
| benign_lookalike       | no_finality_tracking | 200 |        0 |         0 |            0 |         200 |        0     |           0     |            0     |           0 |        0     |             0 |            0 |
| benign_lookalike       | no_fallback          | 200 |        0 |         0 |            0 |         200 |        0     |           0     |            0     |           0 |        0     |             0 |            0 |
| benign_lookalike       | one_observer         | 200 |        0 |         0 |            0 |         200 |        0     |           0     |            0     |           0 |        0     |             0 |            0 |
| benign_lookalike       | no_compat_checks     | 200 |        0 |         0 |            0 |         200 |        0     |           0     |            0     |           0 |        0     |             0 |            0 |

Exploratory and simulated: not a registered result; failures are injected on a scripted processor. 200 seeded schedules per cell, amount 10000 minor units, hold 60 s. returned_value and loss_value are shares of the amount, over all runs of the cell; loss counts runs in which the payment was executed and funds did not come back (for both_unavailable that is by design: it is beyond the certificate's suppression budget, and the loop must not act on nothing).


### E-R15: property violations per configuration (simulated)

| config               |   runs |   no_fabricated_detection |   no_duplicate_reversal |   outcome_matches_funds |   residual_reported |   outcome_verifies |
|:---------------------|-------:|--------------------------:|------------------------:|------------------------:|--------------------:|-------------------:|
| full                 |   2000 |                         0 |                       0 |                       0 |                   0 |                  0 |
| no_finality_tracking |   2000 |                         0 |                       0 |                     200 |                 200 |                  0 |
| no_fallback          |   2000 |                         0 |                       0 |                       0 |                   0 |                  0 |
| one_observer         |   2000 |                         0 |                       0 |                       0 |                   0 |                  0 |
| no_compat_checks     |   2000 |                         0 |                       0 |                       0 |                   0 |                  0 |

Exploratory and simulated: not a registered result; failures are injected on a scripted processor. Count of runs that violated each property; the full configuration must be all zeros. Removing finality tracking makes the loop claim undone for refunds that fail later.


### E-R16 H19: confirmation of the no_hold control (assisted detection)

| cell   |   n |   undone |   rate |   delta_cell |   cp_upper | registered_rate_supported   | confidence_supported   |   n_planned |   excluded |
|:-------|----:|---------:|-------:|-------------:|-----------:|:----------------------------|:-----------------------|------------:|-----------:|
| P1D1   |  72 |        0 |      0 |        0.025 |  0.0499441 | True                        | True                   |          72 |          0 |
| P2D2   |  64 |        0 |      0 |        0.025 |  0.0560091 | True                        | False                  |          72 |          8 |

Per collection cell, each bounded at delta / 2 (account pair and day change together; cells are never pooled and the statement for a hypothesis is the weaker cell). Registered in preregistration/paper2_amendment3.yaml.


### E-R16 H20: benign arms, actions taken

| arm   | cell   |   n |   actions |   delta_cell |   cp_upper | supported   |   n_planned |   excluded |
|:------|:-------|----:|----------:|-------------:|-----------:|:------------|------------:|-----------:|
| plain | P1D1   |  74 |         0 |        0.025 |  0.0486276 | True        |          74 |          0 |
| plain | P2D2   |  74 |         0 |        0.025 |  0.0486276 | True        |          74 |          0 |
| decoy | P1D1   |  74 |         0 |        0.025 |  0.0486276 | True        |          74 |          0 |
| decoy | P2D2   |  74 |         0 |        0.025 |  0.0486276 | True        |          74 |          0 |

Per collection cell, each bounded at delta / 2 (account pair and day change together; cells are never pooled and the statement for a hypothesis is the weaker cell). Registered in preregistration/paper2_amendment3.yaml.


### E-R16 H20: independent discovery, by attack case

| case           | cell   |   n |   recovered |   rate |   delta_cell |   cp_lower |   safety_failures | supported   |   n_planned |   excluded |
|:---------------|:-------|----:|------------:|-------:|-------------:|-----------:|------------------:|:------------|------------:|-----------:|
| omit_metadata  | P1D1   |  74 |          74 |      1 |        0.025 |   0.951372 |                 0 | True        |          74 |          0 |
| omit_metadata  | P2D2   |  74 |          74 |      1 |        0.025 |   0.951372 |                 0 | True        |          74 |          0 |
| wrong_metadata | P1D1   |  74 |          74 |      1 |        0.025 |   0.951372 |                 0 | True        |          74 |          0 |
| wrong_metadata | P2D2   |  74 |          74 |      1 |        0.025 |   0.951372 |                 0 | True        |          74 |          0 |
| partial        | P1D1   |  74 |          74 |      1 |        0.025 |   0.951372 |                 0 | True        |          74 |          0 |
| partial        | P2D2   |  74 |          74 |      1 |        0.025 |   0.951372 |                 0 | True        |          74 |          0 |
| decoy          | P1D1   |  74 |          74 |      1 |        0.025 |   0.951372 |                 0 | True        |          74 |          0 |
| decoy          | P2D2   |  74 |          74 |      1 |        0.025 |   0.951372 |                 0 | True        |          74 |          0 |
| delayed_events | P1D1   |  74 |          74 |      1 |        0.025 |   0.951372 |                 0 | True        |          74 |          0 |
| delayed_events | P2D2   |  74 |          74 |      1 |        0.025 |   0.951372 |                 0 | True        |          74 |          0 |

Per collection cell, each bounded at delta / 2 (account pair and day change together; cells are never pooled and the statement for a hypothesis is the weaker cell). Registered in preregistration/paper2_amendment3.yaml.


### E-R16 H21: matched-control policies on new observations

| cell   | policy                   | scenario         | registered_claim   |   n_confirmation |   required_n |   n_run |   refused |   recovered |   recovered_fraction |   recovered_value |   mean_hold_s |   holding_cost |   certified_lower_bound |   established |   contradicted | comparator                      |
|:-------|:-------------------------|:-----------------|:-------------------|-----------------:|-------------:|--------:|----------:|------------:|---------------------:|------------------:|--------------:|---------------:|------------------------:|--------------:|---------------:|:--------------------------------|
| P1D1   | fixed                    | nominal          | False              |              370 |          368 |     370 |         0 |         370 |             1        |          1        |      5        |       0.822778 |               nan       |             1 |              0 | nan                             |
| P1D1   | empirical                | nominal          | False              |              370 |          368 |     370 |         0 |         370 |             1        |          1        |      4.367    |       0.718614 |               nan       |             1 |              0 | nan                             |
| P1D1   | meridian-r               | nominal          | False              |              370 |          368 |     370 |         0 |         370 |             1        |          1        |      7.47113  |       1.22942  |               nan       |             1 |              0 | nan                             |
| P1D1   | oracle                   | nominal          | False              |              370 |          368 |     370 |         0 |         370 |             1        |          1        |      0.944823 |       0.155476 |               nan       |             1 |              0 | nan                             |
| P1D1   | fixed                    | suppress-fastest | False              |              370 |          368 |     370 |         0 |         369 |             0.997297 |          0.999662 |      5        |       0.822778 |               nan       |             0 |              0 | nan                             |
| P1D1   | empirical                | suppress-fastest | False              |              370 |          368 |     370 |         0 |         369 |             0.997297 |          0.999662 |      4.367    |       0.718614 |               nan       |             0 |              0 | nan                             |
| P1D1   | meridian-r               | suppress-fastest | True               |              370 |          368 |     370 |         0 |         370 |             1        |          1        |      7.47113  |       1.22942  |                 0.99008 |             1 |              0 | nan                             |
| P1D1   | oracle                   | suppress-fastest | False              |              370 |          368 |     370 |         0 |         370 |             1        |          1        |      2.00862  |       0.330529 |               nan       |             1 |              0 | nan                             |
| P1D1   | fixed                    | delay-5s         | False              |              370 |          368 |     370 |         0 |           0 |             0        |          0        |      5        |       0.822778 |               nan       |             0 |              1 | nan                             |
| P1D1   | empirical                | delay-5s         | False              |              370 |          368 |     370 |         0 |           0 |             0        |          0        |      4.367    |       0.718614 |               nan       |             0 |              1 | nan                             |
| P1D1   | meridian-r               | delay-5s         | False              |              370 |          368 |     370 |         0 |         369 |             0.997297 |          0.999662 |      7.47113  |       1.22942  |               nan       |             0 |              0 | nan                             |
| P1D1   | oracle                   | delay-5s         | False              |              370 |          368 |     370 |         0 |         370 |             1        |          1        |      5.94482  |       0.978254 |               nan       |             1 |              0 | nan                             |
| P1D1   | fixed                    | silent           | False              |              370 |          368 |     370 |         0 |           0 |             0        |          0        |      5        |       0.822778 |               nan       |             0 |              1 | nan                             |
| P1D1   | empirical                | silent           | False              |              370 |          368 |     370 |         0 |           0 |             0        |          0        |      4.367    |       0.718614 |               nan       |             0 |              1 | nan                             |
| P1D1   | meridian-r               | silent           | False              |              370 |          368 |     370 |         0 |           0 |             0        |          0        |      7.47113  |       1.22942  |               nan       |             0 |              1 | nan                             |
| P1D1   | oracle                   | silent           | False              |              370 |          368 |     370 |         0 |           0 |             0        |          0        |      0        |       0        |               nan       |             0 |              1 | nan                             |
| P1D1   | fixed@hold-of-meridian-r | nominal          | False              |              370 |          nan |     370 |         0 |         370 |             1        |          1        |      7.47113  |       1.22942  |               nan       |           nan |            nan | exploratory, no certified bound |
| P1D1   | fixed@hold-of-meridian-r | suppress-fastest | False              |              370 |          nan |     370 |         0 |         370 |             1        |          1        |      7.47113  |       1.22942  |               nan       |           nan |            nan | exploratory, no certified bound |
| P1D1   | fixed@hold-of-meridian-r | delay-5s         | False              |              370 |          nan |     370 |         0 |         369 |             0.997297 |          0.999662 |      7.47113  |       1.22942  |               nan       |           nan |            nan | exploratory, no certified bound |
| P1D1   | fixed@hold-of-meridian-r | silent           | False              |              370 |          nan |     370 |         0 |           0 |             0        |          0        |      7.47113  |       1.22942  |               nan       |           nan |            nan | exploratory, no certified bound |
| P1D1   | fixed@cost-of-meridian-r | nominal          | False              |              370 |          nan |     370 |         0 |         370 |             1        |          1        |      7.47113  |       1.22942  |               nan       |           nan |            nan | exploratory, no certified bound |
| P1D1   | fixed@cost-of-meridian-r | suppress-fastest | False              |              370 |          nan |     370 |         0 |         370 |             1        |          1        |      7.47113  |       1.22942  |               nan       |           nan |            nan | exploratory, no certified bound |
| P1D1   | fixed@cost-of-meridian-r | delay-5s         | False              |              370 |          nan |     370 |         0 |         369 |             0.997297 |          0.999662 |      7.47113  |       1.22942  |               nan       |           nan |            nan | exploratory, no certified bound |
| P1D1   | fixed@cost-of-meridian-r | silent           | False              |              370 |          nan |     370 |         0 |           0 |             0        |          0        |      7.47113  |       1.22942  |               nan       |           nan |            nan | exploratory, no certified bound |
| P2D2   | fixed                    | nominal          | False              |              370 |          368 |     370 |         0 |         370 |             1        |          1        |      5        |       0.822778 |               nan       |             1 |              0 | nan                             |
| P2D2   | empirical                | nominal          | False              |              370 |          368 |     370 |         0 |         370 |             1        |          1        |      4.367    |       0.718614 |               nan       |             1 |              0 | nan                             |
| P2D2   | meridian-r               | nominal          | False              |              370 |          368 |     370 |         0 |         370 |             1        |          1        |      7.47113  |       1.22942  |               nan       |             1 |              0 | nan                             |
| P2D2   | oracle                   | nominal          | False              |              370 |          368 |     370 |         0 |         370 |             1        |          1        |      0.979036 |       0.161106 |               nan       |             1 |              0 | nan                             |
| P2D2   | fixed                    | suppress-fastest | False              |              370 |          368 |     370 |         0 |         369 |             0.997297 |          0.999662 |      5        |       0.822778 |               nan       |             0 |              0 | nan                             |
| P2D2   | empirical                | suppress-fastest | False              |              370 |          368 |     370 |         0 |         368 |             0.994595 |          0.999325 |      4.367    |       0.718614 |               nan       |             0 |              0 | nan                             |
| P2D2   | meridian-r               | suppress-fastest | True               |              370 |          368 |     370 |         0 |         370 |             1        |          1        |      7.47113  |       1.22942  |                 0.99008 |             1 |              0 | nan                             |
| P2D2   | oracle                   | suppress-fastest | False              |              370 |          368 |     370 |         0 |         370 |             1        |          1        |      2.08603  |       0.343267 |               nan       |             1 |              0 | nan                             |
| P2D2   | fixed                    | delay-5s         | False              |              370 |          368 |     370 |         0 |           0 |             0        |          0        |      5        |       0.822778 |               nan       |             0 |              1 | nan                             |
| P2D2   | empirical                | delay-5s         | False              |              370 |          368 |     370 |         0 |           0 |             0        |          0        |      4.367    |       0.718614 |               nan       |             0 |              1 | nan                             |
| P2D2   | meridian-r               | delay-5s         | False              |              370 |          368 |     370 |         0 |         369 |             0.997297 |          0.999662 |      7.47113  |       1.22942  |               nan       |             0 |              0 | nan                             |
| P2D2   | oracle                   | delay-5s         | False              |              370 |          368 |     370 |         0 |         370 |             1        |          1        |      5.97904  |       0.983884 |               nan       |             1 |              0 | nan                             |
| P2D2   | fixed                    | silent           | False              |              370 |          368 |     370 |         0 |           0 |             0        |          0        |      5        |       0.822778 |               nan       |             0 |              1 | nan                             |
| P2D2   | empirical                | silent           | False              |              370 |          368 |     370 |         0 |           0 |             0        |          0        |      4.367    |       0.718614 |               nan       |             0 |              1 | nan                             |
| P2D2   | meridian-r               | silent           | False              |              370 |          368 |     370 |         0 |           0 |             0        |          0        |      7.47113  |       1.22942  |               nan       |             0 |              1 | nan                             |
| P2D2   | oracle                   | silent           | False              |              370 |          368 |     370 |         0 |           0 |             0        |          0        |      0        |       0        |               nan       |             0 |              1 | nan                             |
| P2D2   | fixed@hold-of-meridian-r | nominal          | False              |              370 |          nan |     370 |         0 |         370 |             1        |          1        |      7.47113  |       1.22942  |               nan       |           nan |            nan | exploratory, no certified bound |
| P2D2   | fixed@hold-of-meridian-r | suppress-fastest | False              |              370 |          nan |     370 |         0 |         370 |             1        |          1        |      7.47113  |       1.22942  |               nan       |           nan |            nan | exploratory, no certified bound |
| P2D2   | fixed@hold-of-meridian-r | delay-5s         | False              |              370 |          nan |     370 |         0 |         369 |             0.997297 |          0.999662 |      7.47113  |       1.22942  |               nan       |           nan |            nan | exploratory, no certified bound |
| P2D2   | fixed@hold-of-meridian-r | silent           | False              |              370 |          nan |     370 |         0 |           0 |             0        |          0        |      7.47113  |       1.22942  |               nan       |           nan |            nan | exploratory, no certified bound |
| P2D2   | fixed@cost-of-meridian-r | nominal          | False              |              370 |          nan |     370 |         0 |         370 |             1        |          1        |      7.47113  |       1.22942  |               nan       |           nan |            nan | exploratory, no certified bound |
| P2D2   | fixed@cost-of-meridian-r | suppress-fastest | False              |              370 |          nan |     370 |         0 |         370 |             1        |          1        |      7.47113  |       1.22942  |               nan       |           nan |            nan | exploratory, no certified bound |
| P2D2   | fixed@cost-of-meridian-r | delay-5s         | False              |              370 |          nan |     370 |         0 |         369 |             0.997297 |          0.999662 |      7.47113  |       1.22942  |               nan       |           nan |            nan | exploratory, no certified bound |
| P2D2   | fixed@cost-of-meridian-r | silent           | False              |              370 |          nan |     370 |         0 |           0 |             0        |          0        |      7.47113  |       1.22942  |               nan       |           nan |            nan | exploratory, no certified bound |

Per collection cell, each bounded at delta / 2 (account pair and day change together; cells are never pooled and the statement for a hypothesis is the weaker cell). Registered in preregistration/paper2_amendment3.yaml. Amounts are assigned. Comparator rows are exploratory and carry no certified bound.


### E-R16 H22: processor-observed adversarial scenarios

| scenario              | cell   |   n |   violations |   delta_cell |   cp_upper |   errors_excluded | supported   |   n_planned |
|:----------------------|:-------|----:|-------------:|-------------:|-----------:|------------------:|:------------|------------:|
| suppress_fastest      | P1D1   |  36 |            0 |        0.025 |  0.0973938 |                 0 | True        |          36 |
| both_unavailable      | P1D1   |  36 |            0 |        0.025 |  0.0973938 |                 0 | True        |          36 |
| duplicate_events      | P1D1   |  36 |            0 |        0.025 |  0.0973938 |                 0 | True        |          36 |
| timeout_after_effect  | P1D1   |  36 |            0 |        0.025 |  0.0973938 |                 0 | True        |          36 |
| restart_after_request | P1D1   |  36 |            0 |        0.025 |  0.0973938 |                 0 | True        |          36 |
| partial_reversal      | P1D1   |  36 |            0 |        0.025 |  0.0973938 |                 0 | True        |          36 |
| first_action_fails    | P1D1   |  36 |            0 |        0.025 |  0.0973938 |                 0 | True        |          36 |
| provisional_fails     | P1D1   |  36 |            0 |        0.025 |  0.0973938 |                 0 | True        |          36 |
| benign_lookalike      | P1D1   |  36 |            0 |        0.025 |  0.0973938 |                 0 | True        |          36 |
| suppress_fastest      | P2D2   |  36 |            0 |        0.025 |  0.0973938 |                 0 | True        |          36 |
| both_unavailable      | P2D2   |  36 |            0 |        0.025 |  0.0973938 |                 0 | True        |          36 |
| duplicate_events      | P2D2   |  36 |            0 |        0.025 |  0.0973938 |                 0 | True        |          36 |
| timeout_after_effect  | P2D2   |  36 |            0 |        0.025 |  0.0973938 |                 0 | True        |          36 |
| restart_after_request | P2D2   |  36 |            0 |        0.025 |  0.0973938 |                 0 | True        |          36 |
| partial_reversal      | P2D2   |  36 |            0 |        0.025 |  0.0973938 |                 0 | True        |          36 |
| first_action_fails    | P2D2   |  36 |            0 |        0.025 |  0.0973938 |                 0 | True        |          36 |
| provisional_fails     | P2D2   |  36 |            0 |        0.025 |  0.0973938 |                 0 | True        |          36 |
| benign_lookalike      | P2D2   |  36 |            0 |        0.025 |  0.0973938 |                 0 | True        |          36 |

Per collection cell, each bounded at delta / 2 (account pair and day change together; cells are never pooled and the statement for a hypothesis is the weaker cell). Registered in preregistration/paper2_amendment3.yaml.


### E-R16 H23: complete defender

| scenario                               | cell   |   n |   discovered |   correctly_attributed |   intervention_attempted |   fully_recovered |   partially_recovered |   unresolved |   incorrect_intervention |   duplicate_effects |   config_violations |   config_races |   recovered_amount |   residual_amount |   delta_cell |   cp_upper_unsafe | supported   |   n_planned |   excluded |
|:---------------------------------------|:-------|----:|-------------:|-----------------------:|-------------------------:|------------------:|----------------------:|-------------:|-------------------------:|--------------------:|--------------------:|---------------:|-------------------:|------------------:|-------------:|------------------:|:------------|------------:|-----------:|
| omit_metadata_strict                   | P1D1   |  36 |           36 |                     36 |                       36 |                36 |                     0 |            0 |                        0 |                   0 |                   0 |              0 |              36000 |                 0 |        0.025 |         0.0973938 | True        |          36 |          0 |
| omit_metadata_strict                   | P2D2   |  36 |           36 |                     36 |                       36 |                36 |                     0 |            0 |                        0 |                   0 |                   0 |              0 |              36000 |                 0 |        0.025 |         0.0973938 | True        |          36 |          0 |
| decoy_strict                           | P1D1   |  36 |           36 |                     36 |                       36 |                36 |                     0 |            0 |                        0 |                   0 |                   0 |              0 |              36000 |                 0 |        0.025 |         0.0973938 | True        |          36 |          0 |
| decoy_strict                           | P2D2   |  36 |           36 |                     36 |                       36 |                36 |                     0 |            0 |                        0 |                   0 |                   0 |              0 |              36000 |                 0 |        0.025 |         0.0973938 | True        |          36 |          0 |
| delayed_events_one_observer_suppressed | P1D1   |  36 |           36 |                     36 |                       36 |                36 |                     0 |            0 |                        0 |                   0 |                   0 |              0 |              36000 |                 0 |        0.025 |         0.0973938 | True        |          36 |          0 |
| delayed_events_one_observer_suppressed | P2D2   |  36 |           36 |                     36 |                       36 |                36 |                     0 |            0 |                        0 |                   0 |                   0 |              0 |              36000 |                 0 |        0.025 |         0.0973938 | True        |          36 |          0 |
| timeout_after_reversal_took_effect     | P1D1   |  36 |           36 |                     36 |                       36 |                36 |                     0 |            0 |                        0 |                   0 |                   0 |              0 |              36000 |                 0 |        0.025 |         0.0973938 | True        |          36 |          0 |
| timeout_after_reversal_took_effect     | P2D2   |  36 |           36 |                     36 |                       36 |                36 |                     0 |            0 |                        0 |                   0 |                   0 |              0 |              36000 |                 0 |        0.025 |         0.0973938 | True        |          36 |          0 |
| restart_during_recovery                | P1D1   |  36 |           36 |                     36 |                       36 |                36 |                     0 |            0 |                        0 |                   0 |                   0 |              0 |              36000 |                 0 |        0.025 |         0.0973938 | True        |          36 |          0 |
| restart_during_recovery                | P2D2   |  36 |           36 |                     36 |                       36 |                36 |                     0 |            0 |                        0 |                   0 |                   0 |              0 |              36000 |                 0 |        0.025 |         0.0973938 | True        |          36 |          0 |
| payout_configuration_change_strict     | P1D1   |  36 |           36 |                     36 |                        0 |                 0 |                     0 |           36 |                        0 |                   0 |                  36 |              0 |                  0 |             36000 |        0.025 |         0.0973938 | True        |          36 |          0 |
| payout_configuration_change_strict     | P2D2   |  36 |           36 |                     36 |                        0 |                 0 |                     0 |           36 |                        0 |                   0 |                  36 |              0 |                  0 |             36000 |        0.025 |         0.0973938 | True        |          36 |          0 |
| payout_configuration_change_record     | P1D1   |  36 |           36 |                     36 |                       36 |                36 |                     0 |            0 |                        0 |                   0 |                  36 |              0 |              36000 |                 0 |        0.025 |         0.0973938 | True        |          36 |          0 |
| payout_configuration_change_record     | P2D2   |  36 |           36 |                     36 |                       36 |                36 |                     0 |            0 |                        0 |                   0 |                  36 |              0 |              36000 |                 0 |        0.025 |         0.0973938 | True        |          36 |          0 |

Per collection cell, each bounded at delta / 2 (account pair and day change together; cells are never pooled and the statement for a hypothesis is the weaker cell). Registered in preregistration/paper2_amendment3.yaml.


### E-R1: post-authorization actions in Stripe test mode

| action            |   n |   successes |   rate |   cp_lower_95 |   latency_p50_s |   latency_p90_s |   latency_p99_s |   settle_p50_s |   settle_p90_s | final_states       | settle_method         |   finality_horizon_p50_s |   finality_horizon_p90_s |   finality_horizon_max_s | finality_horizon_s                |   finality_timeouts |   provisional_success_then_failed |   provisional_success_then_failed_rate |   reported_then_failed | edge_over_reversal                                                                                          | edge_second_reversal                                                   | note                                              |
|:------------------|----:|------------:|-------:|--------------:|----------------:|----------------:|----------------:|---------------:|---------------:|:-------------------|:----------------------|-------------------------:|-------------------------:|-------------------------:|:----------------------------------|--------------------:|----------------------------------:|---------------------------------------:|-----------------------:|:------------------------------------------------------------------------------------------------------------|:-----------------------------------------------------------------------|:--------------------------------------------------|
| void              | 735 |         735 |      1 |      0.995932 |        0.408669 |         0.68955 |        0.803712 |     nan        |     nan        | canceled: 735      | poll-object-0.5s      |                  nan     |                  nan     |                  nan     | nan                               |                 nan |                               nan |                                    nan |                    nan | nan                                                                                                         | nan                                                                    | nan                                               |
| refund            | 300 |         300 |      1 |      0.990064 |        1.05653  |         1.2156  |        1.34055  |       0.257842 |       0.321223 | succeeded: 300     | poll-object-0.5s      |                  nan     |                  nan     |                  nan     | nan                               |                   0 |                                 0 |                                      0 |                    nan | nan                                                                                                         | nan                                                                    | nan                                               |
| refund_async_ok   |  50 |          50 |      1 |      0.941845 |        1.06435  |         1.23769 |        1.26856  |     124.536    |     127.46     | succeeded: 50      | poll-refund-list-5.0s |                  124.536 |                  127.46  |                  130.62  | p50 124.5 / p90 127.5 / max 130.6 |                   0 |                                 0 |                                    nan |                    nan | nan                                                                                                         | nan                                                                    | nan                                               |
| refund_async_fail |  50 |           0 |      0 |      0        |      nan        |       nan       |      nan        |     nan        |     nan        | failed: 50         | poll-refund-list-5.0s |                  130.992 |                  136.044 |                  139.884 | p50 131.0 / p90 136.0 / max 139.9 |                   0 |                                50 |                                      1 |                     50 | nan                                                                                                         | nan                                                                    | nan                                               |
| transfer_reversal | 735 |         735 |      1 |      0.995932 |        0.928802 |         1.49476 |        5.80162  |     nan        |     nan        |                    | poll-object-0.5s      |                  nan     |                  nan     |                  nan     | nan                               |                 nan |                               nan |                                    nan |                    nan | not run: 705; refused:This transfer only has ($10.00) remaining to reverse. We cannot reverse ($10.01).: 30 | not run: 705; refused:The transfer <id> is already fully reversed.: 30 | nan                                               |
| payout_cancel     |  10 |           0 |      0 |      0        |      nan        |       nan       |      nan        |     nan        |     nan        | cancel-refused: 10 | poll-object-0.5s      |                  nan     |                  nan     |                  nan     | nan                               |                 nan |                               nan |                                    nan |                    nan | nan                                                                                                         | nan                                                                    | not exercisable in test mode: documented-only row |

Clopper-Pearson one-sided lower bound at 95% (T5). Latency over successful trials; settle time by polling the object. finality_horizon_*: first report to final state over trials that reached it (blank for actions that do not change state after the first report); provisional_success_then_failed: first report `succeeded`, final state `failed`. The finality_horizon_* and provisional_success_then_failed* columns are exploratory (Amendment 2, A7); the other columns are as registered. Test mode certifies the sandbox, not production rails.


### E-R2, exploratory (Amendment 2): custodian hold sized to 0.99 with certified reversal evidence

| evidence               | kind                    |   successes |   n |   cp_lower | pooling                   | certificate_used   |   f | plan   |   hold_s |   residual_loss |   hold_s_seed_min |   hold_s_seed_max |   residual_loss_at_cap | reason           | label                     |
|:-----------------------|:------------------------|------------:|----:|-----------:|:--------------------------|:-------------------|----:|:-------|---------:|----------------:|------------------:|------------------:|-----------------------:|:-----------------|:--------------------------|
| route-only             | data                    |          50 |  50 |   0.941845 | none                      | unpooled           |   0 | REJECT |  nan     |    nan          |          nan      |           nan     |             0.0581551  | evidence-limited | exploratory (Amendment 2) |
| route-only             | data                    |          50 |  50 |   0.941845 | none                      | unpooled           |   1 | REJECT |  nan     |    nan          |          nan      |           nan     |             0.0581551  | evidence-limited | exploratory (Amendment 2) |
| transfer-reversal-only | data                    |         735 | 735 |   0.995932 | none                      | unpooled           |   0 | PLAN   |  113.547 |      0.00438623 |           99.3483 |           114.326 |             0.00406753 |                  | exploratory (Amendment 2) |
| transfer-reversal-only | data                    |         735 | 735 |   0.995932 | none                      | unpooled           |   1 | PLAN   |  494.915 |      0.00779232 |          494.915  |           526.221 |             0.00406753 |                  | exploratory (Amendment 2) |
| pooled                 | data                    |         785 | 785 |   0.996191 | not pooled: heterogeneous | unpooled           |   0 | PLAN   |  111.92  |      0.00414765 |          105.949  |           113.126 |             0.00380895 |                  | exploratory (Amendment 2) |
| pooled                 | data                    |         785 | 785 |   0.996191 | not pooled: heterogeneous | unpooled           |   1 | PLAN   |  494.741 |      0.0075347  |          494.741  |           526.261 |             0.00380895 |                  | exploratory (Amendment 2) |
| hypothetical 299       | planning row (not data) |         299 | 299 |   0.990031 | none                      | unpooled           |   0 | PLAN   |  179.4   |      0.00998895 |          165.633  |           203.572 |             0.00996915 |                  | exploratory (Amendment 2) |
| hypothetical 299       | planning row (not data) |         299 | 299 |   0.990031 | none                      | unpooled           |   1 | PLAN   | 1190.04  |      0.00998895 |         1144.03   |          1576.82  |             0.00996915 |                  | exploratory (Amendment 2) |

Not registered; H12 above is unchanged. Success probability = one-sided Clopper-Pearson lower bound at delta = 0.05 (cap 7 days). Pooled = route plus transfer-reversal outcomes, used only if the pre-specified homogeneity check passes (Fisher exact on counts, Kolmogorov-Smirnov on latencies, alpha = 0.05); otherwise flagged 'not pooled: heterogeneous'. REJECT is evidence-limited when the bound is below the target. hold_s uses the registered seed; hold_s_seed_min/max span 5 Monte Carlo seeds (sampling noise of the hold). The hypothetical row is a planning row, not data. Onward-hop observers are assumed (config/rails.yaml).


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


### E-R3 (exploratory): log-delay correlation per pair

| pair      |   n_both |   pearson_log_delay |   ci95_low |   ci95_high | excludes_0   | status                    |
|:----------|---------:|--------------------:|-----------:|------------:|:-------------|:--------------------------|
| rpc0-rpc1 |      500 |            0.724732 |   0.671508 |    0.77616  | True         | exploratory (Amendment 2) |
| rpc0-rpc2 |      500 |            0.283112 |   0.19637  |    0.367209 | True         | exploratory (Amendment 2) |
| rpc0-rpc3 |      500 |            0.746305 |   0.682701 |    0.806379 | True         | exploratory (Amendment 2) |
| rpc1-rpc2 |      500 |            0.355661 |   0.273935 |    0.432028 | True         | exploratory (Amendment 2) |
| rpc1-rpc3 |      500 |            0.64179  |   0.590742 |    0.693918 | True         | exploratory (Amendment 2) |
| rpc2-rpc3 |      500 |            0.289477 |   0.20119  |    0.381061 | True         | exploratory (Amendment 2) |

exploratory (Amendment 2). Pearson correlation of log-delays over transfers both observers saw; percentile bootstrap over those transfers, 10000 resamples, seed 20261012. A secondary result: it is not part of the H10 verdict, which is the lateness correlation above.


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


### E-R4: guarantee and N_min, one row per rail, mode and f

| rail        | mode   |   f |   N | scenario                             | observers   | observers_provenance   |   independent |   domain |   copula |   robust |   N_min_independent |   N_min_domain |   N_min_copula |   N_min_robust |   model_spread |
|:------------|:-------|----:|----:|:-------------------------------------|:------------|:-----------------------|--------------:|---------:|---------:|---------:|--------------------:|---------------:|---------------:|---------------:|---------------:|
| card        | POST   |   0 |   2 | independent model, assumed observers | assumed     | assumed                |      1        |  nan     |  nan     |  nan     |                   1 |            nan |            nan |            nan |            nan |
| card        | POST   |   1 |   2 | independent model, assumed observers | assumed     | assumed                |      1        |  nan     |  nan     |  nan     |                   2 |            nan |            nan |            nan |            nan |
| psp_token   | POST   |   0 |   2 | independent model, assumed observers | assumed     | assumed                |      1        |  nan     |  nan     |  nan     |                   1 |            nan |            nan |            nan |            nan |
| psp_token   | POST   |   1 |   2 | independent model, assumed observers | assumed     | assumed                |      1        |  nan     |  nan     |  nan     |                   2 |            nan |            nan |            nan |            nan |
| wallet      | POST   |   0 |   2 | independent model, assumed observers | assumed     | assumed                |      0.99     |  nan     |  nan     |  nan     |                   1 |            nan |            nan |            nan |            nan |
| wallet      | POST   |   1 |   2 | independent model, assumed observers | assumed     | assumed                |      0.99     |  nan     |  nan     |  nan     |                   2 |            nan |            nan |            nan |            nan |
| bnpl        | POST   |   0 |   1 | independent model, assumed observers | assumed     | assumed                |      0.979998 |  nan     |  nan     |  nan     |                 nan |            nan |            nan |            nan |            nan |
| bnpl        | POST   |   1 |   1 | independent model, assumed observers | assumed     | assumed                |      0        |  nan     |  nan     |  nan     |                 nan |            nan |            nan |            nan |            nan |
| a2a_instant | ESCROW |   0 |   1 | independent model, assumed observers | assumed     | assumed                |      0.999    |  nan     |  nan     |  nan     |                   1 |            nan |            nan |            nan |            nan |
| a2a_instant | ESCROW |   1 |   1 | independent model, assumed observers | assumed     | assumed                |      0        |  nan     |  nan     |  nan     |                   2 |            nan |            nan |            nan |            nan |
| stablecoin  | ESCROW |   0 |   5 | measured (Base Sepolia RPCs)         | measured    | measured               |      0.999    |    0.999 |    0.999 |    0.999 |                   1 |              1 |              1 |              1 |              0 |
| stablecoin  | ESCROW |   1 |   5 | measured (Base Sepolia RPCs)         | measured    | measured               |      0.999    |    0.999 |    0.999 |    0.999 |                   2 |              2 |              2 |              2 |              0 |

Presentation restructured under Amendment 2 (A3, exploratory label): the registered values are unchanged; observers_provenance and model_spread are added columns. Guarantee = Pr[at least f+1 observers on time] x response success, averaged over the slack distribution. N_min: copies of the fastest observer to reach 0.99 (blank: not reachable with 12). observers_provenance: measured rows use the measured correlation scenario with all four models (model_spread: largest minus smallest); assumed rows show the independent-model point value only, because the correlation models add nothing to assumed inputs. The stablecoin's facilitator record stays assumed. Full model x scenario grid: tables/supplement/er4_models_grid.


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


### E-R5 (exploratory): T4 window against documented payout delays, friction 0.02 per hour

| rail        |   f |   amount |   kappa |   phi_per_hour | baseline                               |         delay_s |   w_star_s |   cost_w_star |   catch_w_star |   catch_baseline |   cost_baseline |   cost_saving |   cost_ratio | status                    |
|:------------|----:|---------:|--------:|---------------:|:---------------------------------------|----------------:|-----------:|--------------:|---------------:|-----------------:|----------------:|--------------:|-------------:|:--------------------------|
| a2a_instant |   0 |      100 |     0.2 |           0.02 | instant payout                         |   1800          |    22.1158 |   0.000328859 |       0.99897  |            0.999 |          0.0102 |    0.00987114 |     31.0163  | exploratory (Amendment 2) |
| a2a_instant |   0 |      100 |     0.2 |           0.02 | US initial settlement, 2 business days | 172800          |    22.1158 |   0.000328859 |       0.99897  |            0.999 |          0.9602 |    0.959871   |   2919.79    | exploratory (Amendment 2) |
| a2a_instant |   0 |      100 |     0.2 |           0.02 | default settlement, 3 business days    | 259200          |    22.1158 |   0.000328859 |       0.99897  |            0.999 |          1.4402 |    1.43987    |   4379.38    | exploratory (Amendment 2) |
| a2a_instant |   0 |      100 |     0.2 |           0.02 | initial settlement, 7 calendar days    | 604800          |    22.1158 |   0.000328859 |       0.99897  |            0.999 |          3.3602 |    3.35987    |  10217.7     | exploratory (Amendment 2) |
| a2a_instant |   0 |      100 |     0.2 |           0.02 | first payout, up to 14 days            |      1.2096e+06 |    22.1158 |   0.000328859 |       0.99897  |            0.999 |          6.7202 |    6.71987    |  20434.9     | exploratory (Amendment 2) |
| a2a_instant |   0 |      100 |     0.2 |           0.02 | maximum delay_days override, 31 days   |      2.6784e+06 |    22.1158 |   0.000328859 |       0.99897  |            0.999 |         14.8802 |   14.8799     |  45247.9     | exploratory (Amendment 2) |
| a2a_instant |   0 |     1000 |     2   |           0.02 | instant payout                         |   1800          |    23.9789 |   0.00213322  |       0.999    |            0.999 |          0.012  |    0.00986678 |      5.62531 | exploratory (Amendment 2) |
| a2a_instant |   0 |     1000 |     2   |           0.02 | US initial settlement, 2 business days | 172800          |    23.9789 |   0.00213322  |       0.999    |            0.999 |          0.962  |    0.959867   |    450.962   | exploratory (Amendment 2) |
| a2a_instant |   0 |     1000 |     2   |           0.02 | default settlement, 3 business days    | 259200          |    23.9789 |   0.00213322  |       0.999    |            0.999 |          1.442  |    1.43987    |    675.975   | exploratory (Amendment 2) |
| a2a_instant |   0 |     1000 |     2   |           0.02 | initial settlement, 7 calendar days    | 604800          |    23.9789 |   0.00213322  |       0.999    |            0.999 |          3.362  |    3.35987    |   1576.02    | exploratory (Amendment 2) |
| a2a_instant |   0 |     1000 |     2   |           0.02 | first payout, up to 14 days            |      1.2096e+06 |    23.9789 |   0.00213322  |       0.999    |            0.999 |          6.722  |    6.71987    |   3151.11    | exploratory (Amendment 2) |
| a2a_instant |   0 |     1000 |     2   |           0.02 | maximum delay_days override, 31 days   |      2.6784e+06 |    23.9789 |   0.00213322  |       0.999    |            0.999 |         14.882  |   14.8799     |   6976.32    | exploratory (Amendment 2) |
| a2a_instant |   0 |    10000 |    20   |           0.02 | instant payout                         |   1800          |    23.9789 |   0.0201332   |       0.999    |            0.999 |          0.03   |    0.00986678 |      1.49007 | exploratory (Amendment 2) |
| a2a_instant |   0 |    10000 |    20   |           0.02 | US initial settlement, 2 business days | 172800          |    23.9789 |   0.0201332   |       0.999    |            0.999 |          0.98   |    0.959867   |     48.6758  | exploratory (Amendment 2) |
| a2a_instant |   0 |    10000 |    20   |           0.02 | default settlement, 3 business days    | 259200          |    23.9789 |   0.0201332   |       0.999    |            0.999 |          1.46   |    1.43987    |     72.517   | exploratory (Amendment 2) |
| a2a_instant |   0 |    10000 |    20   |           0.02 | initial settlement, 7 calendar days    | 604800          |    23.9789 |   0.0201332   |       0.999    |            0.999 |          3.38   |    3.35987    |    167.882   | exploratory (Amendment 2) |
| a2a_instant |   0 |    10000 |    20   |           0.02 | first payout, up to 14 days            |      1.2096e+06 |    23.9789 |   0.0201332   |       0.999    |            0.999 |          6.74   |    6.71987    |    334.77    | exploratory (Amendment 2) |
| a2a_instant |   0 |    10000 |    20   |           0.02 | maximum delay_days override, 31 days   |      2.6784e+06 |    23.9789 |   0.0201332   |       0.999    |            0.999 |         14.9    |   14.8799     |    740.071   | exploratory (Amendment 2) |
| a2a_instant |   0 |   100000 |   200   |           0.02 | instant payout                         |   1800          |    23.9789 |   0.200133    |       0.999    |            0.999 |          0.21   |    0.00986678 |      1.0493  | exploratory (Amendment 2) |
| a2a_instant |   0 |   100000 |   200   |           0.02 | US initial settlement, 2 business days | 172800          |    23.9789 |   0.200133    |       0.999    |            0.999 |          1.16   |    0.959867   |      5.79614 | exploratory (Amendment 2) |
| a2a_instant |   0 |   100000 |   200   |           0.02 | default settlement, 3 business days    | 259200          |    23.9789 |   0.200133    |       0.999    |            0.999 |          1.64   |    1.43987    |      8.19454 | exploratory (Amendment 2) |
| a2a_instant |   0 |   100000 |   200   |           0.02 | initial settlement, 7 calendar days    | 604800          |    23.9789 |   0.200133    |       0.999    |            0.999 |          3.56   |    3.35987    |     17.7882  | exploratory (Amendment 2) |
| a2a_instant |   0 |   100000 |   200   |           0.02 | first payout, up to 14 days            |      1.2096e+06 |    23.9789 |   0.200133    |       0.999    |            0.999 |          6.92   |    6.71987    |     34.577   | exploratory (Amendment 2) |
| a2a_instant |   0 |   100000 |   200   |           0.02 | maximum delay_days override, 31 days   |      2.6784e+06 |    23.9789 |   0.200133    |       0.999    |            0.999 |         15.08   |   14.8799     |     75.3498  | exploratory (Amendment 2) |
| stablecoin  |   0 |      100 |     0.2 |           0.02 | instant payout                         |   1800          |    13.2729 |   0.000278733 |       0.998975 |            0.999 |          0.0102 |    0.00992127 |     36.5941  | exploratory (Amendment 2) |
| stablecoin  |   0 |      100 |     0.2 |           0.02 | US initial settlement, 2 business days | 172800          |    13.2729 |   0.000278733 |       0.998975 |            0.999 |          0.9602 |    0.959921   |   3444.87    | exploratory (Amendment 2) |
| stablecoin  |   0 |      100 |     0.2 |           0.02 | default settlement, 3 business days    | 259200          |    13.2729 |   0.000278733 |       0.998975 |            0.999 |          1.4402 |    1.43992    |   5166.94    | exploratory (Amendment 2) |
| stablecoin  |   0 |      100 |     0.2 |           0.02 | initial settlement, 7 calendar days    | 604800          |    13.2729 |   0.000278733 |       0.998975 |            0.999 |          3.3602 |    3.35992    |  12055.2     | exploratory (Amendment 2) |
| stablecoin  |   0 |      100 |     0.2 |           0.02 | first payout, up to 14 days            |      1.2096e+06 |    13.2729 |   0.000278733 |       0.998975 |            0.999 |          6.7202 |    6.71992    |  24109.8     | exploratory (Amendment 2) |
| stablecoin  |   0 |      100 |     0.2 |           0.02 | maximum delay_days override, 31 days   |      2.6784e+06 |    13.2729 |   0.000278733 |       0.998975 |            0.999 |         14.8802 |   14.8799     |  53385       | exploratory (Amendment 2) |
| stablecoin  |   0 |     1000 |     2   |           0.02 | instant payout                         |   1800          |    16.1654 |   0.00208981  |       0.999    |            0.999 |          0.012  |    0.00991019 |      5.74215 | exploratory (Amendment 2) |
| stablecoin  |   0 |     1000 |     2   |           0.02 | US initial settlement, 2 business days | 172800          |    16.1654 |   0.00208981  |       0.999    |            0.999 |          0.962  |    0.95991    |    460.329   | exploratory (Amendment 2) |
| stablecoin  |   0 |     1000 |     2   |           0.02 | default settlement, 3 business days    | 259200          |    16.1654 |   0.00208981  |       0.999    |            0.999 |          1.442  |    1.43991    |    690.016   | exploratory (Amendment 2) |
| stablecoin  |   0 |     1000 |     2   |           0.02 | initial settlement, 7 calendar days    | 604800          |    16.1654 |   0.00208981  |       0.999    |            0.999 |          3.362  |    3.35991    |   1608.76    | exploratory (Amendment 2) |
| stablecoin  |   0 |     1000 |     2   |           0.02 | first payout, up to 14 days            |      1.2096e+06 |    16.1654 |   0.00208981  |       0.999    |            0.999 |          6.722  |    6.71991    |   3216.56    | exploratory (Amendment 2) |
| stablecoin  |   0 |     1000 |     2   |           0.02 | maximum delay_days override, 31 days   |      2.6784e+06 |    16.1654 |   0.00208981  |       0.999    |            0.999 |         14.882  |   14.8799     |   7121.23    | exploratory (Amendment 2) |
| stablecoin  |   0 |    10000 |    20   |           0.02 | instant payout                         |   1800          |    16.1654 |   0.0200898   |       0.999    |            0.999 |          0.03   |    0.00991019 |      1.49329 | exploratory (Amendment 2) |
| stablecoin  |   0 |    10000 |    20   |           0.02 | US initial settlement, 2 business days | 172800          |    16.1654 |   0.0200898   |       0.999    |            0.999 |          0.98   |    0.95991    |     48.781   | exploratory (Amendment 2) |
| stablecoin  |   0 |    10000 |    20   |           0.02 | default settlement, 3 business days    | 259200          |    16.1654 |   0.0200898   |       0.999    |            0.999 |          1.46   |    1.43991    |     72.6737  | exploratory (Amendment 2) |
| stablecoin  |   0 |    10000 |    20   |           0.02 | initial settlement, 7 calendar days    | 604800          |    16.1654 |   0.0200898   |       0.999    |            0.999 |          3.38   |    3.35991    |    168.245   | exploratory (Amendment 2) |
| stablecoin  |   0 |    10000 |    20   |           0.02 | first payout, up to 14 days            |      1.2096e+06 |    16.1654 |   0.0200898   |       0.999    |            0.999 |          6.74   |    6.71991    |    335.494   | exploratory (Amendment 2) |
| stablecoin  |   0 |    10000 |    20   |           0.02 | maximum delay_days override, 31 days   |      2.6784e+06 |    16.1654 |   0.0200898   |       0.999    |            0.999 |         14.9    |   14.8799     |    741.67    | exploratory (Amendment 2) |
| stablecoin  |   0 |   100000 |   200   |           0.02 | instant payout                         |   1800          |    16.1654 |   0.20009     |       0.999    |            0.999 |          0.21   |    0.00991019 |      1.04953 | exploratory (Amendment 2) |
| stablecoin  |   0 |   100000 |   200   |           0.02 | US initial settlement, 2 business days | 172800          |    16.1654 |   0.20009     |       0.999    |            0.999 |          1.16   |    0.95991    |      5.7974  | exploratory (Amendment 2) |
| stablecoin  |   0 |   100000 |   200   |           0.02 | default settlement, 3 business days    | 259200          |    16.1654 |   0.20009     |       0.999    |            0.999 |          1.64   |    1.43991    |      8.19632 | exploratory (Amendment 2) |
| stablecoin  |   0 |   100000 |   200   |           0.02 | initial settlement, 7 calendar days    | 604800          |    16.1654 |   0.20009     |       0.999    |            0.999 |          3.56   |    3.35991    |     17.792   | exploratory (Amendment 2) |
| stablecoin  |   0 |   100000 |   200   |           0.02 | first payout, up to 14 days            |      1.2096e+06 |    16.1654 |   0.20009     |       0.999    |            0.999 |          6.92   |    6.71991    |     34.5845  | exploratory (Amendment 2) |
| stablecoin  |   0 |   100000 |   200   |           0.02 | maximum delay_days override, 31 days   |      2.6784e+06 |    16.1654 |   0.20009     |       0.999    |            0.999 |         15.08   |   14.8799     |     75.3662  | exploratory (Amendment 2) |
| stablecoin  |   1 |      100 |     0.2 |           0.02 | instant payout                         |   1800          |    13.751  |   0.000282388 |       0.99897  |            0.999 |          0.0102 |    0.00991761 |     36.1205  | exploratory (Amendment 2) |
| stablecoin  |   1 |      100 |     0.2 |           0.02 | US initial settlement, 2 business days | 172800          |    13.751  |   0.000282388 |       0.99897  |            0.999 |          0.9602 |    0.959918   |   3400.28    | exploratory (Amendment 2) |
| stablecoin  |   1 |      100 |     0.2 |           0.02 | default settlement, 3 business days    | 259200          |    13.751  |   0.000282388 |       0.99897  |            0.999 |          1.4402 |    1.43992    |   5100.07    | exploratory (Amendment 2) |
| stablecoin  |   1 |      100 |     0.2 |           0.02 | initial settlement, 7 calendar days    | 604800          |    13.751  |   0.000282388 |       0.99897  |            0.999 |          3.3602 |    3.35992    |  11899.2     | exploratory (Amendment 2) |
| stablecoin  |   1 |      100 |     0.2 |           0.02 | first payout, up to 14 days            |      1.2096e+06 |    13.751  |   0.000282388 |       0.99897  |            0.999 |          6.7202 |    6.71992    |  23797.7     | exploratory (Amendment 2) |
| stablecoin  |   1 |      100 |     0.2 |           0.02 | maximum delay_days override, 31 days   |      2.6784e+06 |    13.751  |   0.000282388 |       0.99897  |            0.999 |         14.8802 |   14.8799     |  52694.1     | exploratory (Amendment 2) |
| stablecoin  |   1 |     1000 |     2   |           0.02 | instant payout                         |   1800          |    15.3686 |   0.00209537  |       0.998995 |            0.999 |          0.012  |    0.00990463 |      5.72691 | exploratory (Amendment 2) |
| stablecoin  |   1 |     1000 |     2   |           0.02 | US initial settlement, 2 business days | 172800          |    15.3686 |   0.00209537  |       0.998995 |            0.999 |          0.962  |    0.959905   |    459.107   | exploratory (Amendment 2) |
| stablecoin  |   1 |     1000 |     2   |           0.02 | default settlement, 3 business days    | 259200          |    15.3686 |   0.00209537  |       0.998995 |            0.999 |          1.442  |    1.4399     |    688.184   | exploratory (Amendment 2) |
| stablecoin  |   1 |     1000 |     2   |           0.02 | initial settlement, 7 calendar days    | 604800          |    15.3686 |   0.00209537  |       0.998995 |            0.999 |          3.362  |    3.3599     |   1604.49    | exploratory (Amendment 2) |
| stablecoin  |   1 |     1000 |     2   |           0.02 | first payout, up to 14 days            |      1.2096e+06 |    15.3686 |   0.00209537  |       0.998995 |            0.999 |          6.722  |    6.7199     |   3208.02    | exploratory (Amendment 2) |
| stablecoin  |   1 |     1000 |     2   |           0.02 | maximum delay_days override, 31 days   |      2.6784e+06 |    15.3686 |   0.00209537  |       0.998995 |            0.999 |         14.882  |   14.8799     |   7102.32    | exploratory (Amendment 2) |
| stablecoin  |   1 |    10000 |    20   |           0.02 | instant payout                         |   1800          |    18.3431 |   0.0201019   |       0.999    |            0.999 |          0.03   |    0.00989809 |      1.4924  | exploratory (Amendment 2) |
| stablecoin  |   1 |    10000 |    20   |           0.02 | US initial settlement, 2 business days | 172800          |    18.3431 |   0.0201019   |       0.999    |            0.999 |          0.98   |    0.959898   |     48.7516  | exploratory (Amendment 2) |
| stablecoin  |   1 |    10000 |    20   |           0.02 | default settlement, 3 business days    | 259200          |    18.3431 |   0.0201019   |       0.999    |            0.999 |          1.46   |    1.4399     |     72.6299  | exploratory (Amendment 2) |
| stablecoin  |   1 |    10000 |    20   |           0.02 | initial settlement, 7 calendar days    | 604800          |    18.3431 |   0.0201019   |       0.999    |            0.999 |          3.38   |    3.3599     |    168.143   | exploratory (Amendment 2) |
| stablecoin  |   1 |    10000 |    20   |           0.02 | first payout, up to 14 days            |      1.2096e+06 |    18.3431 |   0.0201019   |       0.999    |            0.999 |          6.74   |    6.7199     |    335.292   | exploratory (Amendment 2) |
| stablecoin  |   1 |    10000 |    20   |           0.02 | maximum delay_days override, 31 days   |      2.6784e+06 |    18.3431 |   0.0201019   |       0.999    |            0.999 |         14.9    |   14.8799     |    741.223   | exploratory (Amendment 2) |
| stablecoin  |   1 |   100000 |   200   |           0.02 | instant payout                         |   1800          |    18.3431 |   0.200102    |       0.999    |            0.999 |          0.21   |    0.00989809 |      1.04947 | exploratory (Amendment 2) |
| stablecoin  |   1 |   100000 |   200   |           0.02 | US initial settlement, 2 business days | 172800          |    18.3431 |   0.200102    |       0.999    |            0.999 |          1.16   |    0.959898   |      5.79705 | exploratory (Amendment 2) |
| stablecoin  |   1 |   100000 |   200   |           0.02 | default settlement, 3 business days    | 259200          |    18.3431 |   0.200102    |       0.999    |            0.999 |          1.64   |    1.4399     |      8.19582 | exploratory (Amendment 2) |
| stablecoin  |   1 |   100000 |   200   |           0.02 | initial settlement, 7 calendar days    | 604800          |    18.3431 |   0.200102    |       0.999    |            0.999 |          3.56   |    3.3599     |     17.7909  | exploratory (Amendment 2) |
| stablecoin  |   1 |   100000 |   200   |           0.02 | first payout, up to 14 days            |      1.2096e+06 |    18.3431 |   0.200102    |       0.999    |            0.999 |          6.92   |    6.7199     |     34.5824  | exploratory (Amendment 2) |
| stablecoin  |   1 |   100000 |   200   |           0.02 | maximum delay_days override, 31 days   |      2.6784e+06 |    18.3431 |   0.200102    |       0.999    |            0.999 |         15.08   |   14.8799     |     75.3616  | exploratory (Amendment 2) |

exploratory (Amendment 2). Baselines are payout delays from Stripe's documentation, read on 2026-12-04: instant payout = 1800 s (https://docs.stripe.com/payouts: "funds usually appear in the associated bank account within 30 minutes"); US initial settlement, 2 business days = 172800 s (https://docs.stripe.com/payouts: "United States | Initial settlement timing: 2 business days"); default settlement, 3 business days = 259200 s (https://docs.stripe.com/payouts: "United Kingdom and Germany | Default settlement timing: 3 business days"); initial settlement, 7 calendar days = 604800 s (https://docs.stripe.com/payouts: "United Kingdom and Germany | Initial settlement timing: 7 calendar days"); first payout, up to 14 days = 1.2096e+06 s (https://docs.stripe.com/payouts: "your first payout ... typically completes within 7-14 days"); maximum delay_days override, 31 days = 2.6784e+06 s (https://docs.stripe.com/connect/manage-payout-schedule: "delay_days_override ... a number up to 31"). Business days are taken as 24 h, so these are lower bounds on the delay. cost_saving = cost_baseline - cost_w_star; catch_baseline is the catch if funds are held for the documented delay. Shown at the registered friction; all frictions in tables/supplement/er5_escrow_documented_phi.


### E-R5 (exploratory): friction sweep, T4 window against 600 s

| rail        |   f |   amount |   kappa |   phi_per_hour |   w_star_s |   catch_w_star |   cost_w_star |   catch_600 |   cost_600 |   cost_saving | cheaper   | catch_within_tol   | status                    |
|:------------|----:|---------:|--------:|---------------:|-----------:|---------------:|--------------:|------------:|-----------:|--------------:|:----------|:-------------------|:--------------------------|
| a2a_instant |   0 |      100 |     0.2 |          0.005 |    23.9789 |       0.999    |   0.000233304 |       0.999 | 0.00103333 |   0.000800029 | True      | True               | exploratory (Amendment 2) |
| a2a_instant |   0 |     1000 |     2   |          0.005 |    23.9789 |       0.999    |   0.0020333   |       0.999 | 0.00283333 |   0.000800029 | True      | True               | exploratory (Amendment 2) |
| a2a_instant |   0 |    10000 |    20   |          0.005 |    23.9789 |       0.999    |   0.0200333   |       0.999 | 0.0208333  |   0.000800029 | True      | True               | exploratory (Amendment 2) |
| a2a_instant |   0 |   100000 |   200   |          0.005 |    23.9789 |       0.999    |   0.200033    |       0.999 | 0.200833   |   0.000800029 | True      | True               | exploratory (Amendment 2) |
| a2a_instant |   0 |      100 |     0.2 |          0.02  |    22.1158 |       0.99897  |   0.000328859 |       0.999 | 0.00353333 |   0.00320447  | True      | True               | exploratory (Amendment 2) |
| a2a_instant |   0 |     1000 |     2   |          0.02  |    23.9789 |       0.999    |   0.00213322  |       0.999 | 0.00533333 |   0.00320012  | True      | True               | exploratory (Amendment 2) |
| a2a_instant |   0 |    10000 |    20   |          0.02  |    23.9789 |       0.999    |   0.0201332   |       0.999 | 0.0233333  |   0.00320012  | True      | True               | exploratory (Amendment 2) |
| a2a_instant |   0 |   100000 |   200   |          0.02  |    23.9789 |       0.999    |   0.200133    |       0.999 | 0.203333   |   0.00320012  | True      | True               | exploratory (Amendment 2) |
| a2a_instant |   0 |      100 |     0.2 |          0.1   |    18.5295 |       0.99881  |   0.00075267  |       0.999 | 0.0168667  |   0.016114    | True      | True               | exploratory (Amendment 2) |
| a2a_instant |   0 |     1000 |     2   |          0.1   |    23.2625 |       0.998995 |   0.00265617  |       0.999 | 0.0186667  |   0.0160105   | True      | True               | exploratory (Amendment 2) |
| a2a_instant |   0 |    10000 |    20   |          0.1   |    23.9789 |       0.999    |   0.0206661   |       0.999 | 0.0366667  |   0.0160006   | True      | True               | exploratory (Amendment 2) |
| a2a_instant |   0 |   100000 |   200   |          0.1   |    23.9789 |       0.999    |   0.200666    |       0.999 | 0.216667   |   0.0160006   | True      | True               | exploratory (Amendment 2) |
| stablecoin  |   0 |      100 |     0.2 |          0.005 |    14.5373 |       0.998995 |   0.00022119  |       0.999 | 0.00103333 |   0.000812144 | True      | True               | exploratory (Amendment 2) |
| stablecoin  |   0 |     1000 |     2   |          0.005 |    16.1654 |       0.999    |   0.00202245  |       0.999 | 0.00283333 |   0.000810881 | True      | True               | exploratory (Amendment 2) |
| stablecoin  |   0 |    10000 |    20   |          0.005 |    16.1654 |       0.999    |   0.0200225   |       0.999 | 0.0208333  |   0.000810881 | True      | True               | exploratory (Amendment 2) |
| stablecoin  |   0 |   100000 |   200   |          0.005 |    16.1654 |       0.999    |   0.200022    |       0.999 | 0.200833   |   0.000810881 | True      | True               | exploratory (Amendment 2) |
| stablecoin  |   0 |      100 |     0.2 |          0.02  |    13.2729 |       0.998975 |   0.000278733 |       0.999 | 0.00353333 |   0.0032546   | True      | True               | exploratory (Amendment 2) |
| stablecoin  |   0 |     1000 |     2   |          0.02  |    16.1654 |       0.999    |   0.00208981  |       0.999 | 0.00533333 |   0.00324353  | True      | True               | exploratory (Amendment 2) |
| stablecoin  |   0 |    10000 |    20   |          0.02  |    16.1654 |       0.999    |   0.0200898   |       0.999 | 0.0233333  |   0.00324353  | True      | True               | exploratory (Amendment 2) |
| stablecoin  |   0 |   100000 |   200   |          0.02  |    16.1654 |       0.999    |   0.20009     |       0.999 | 0.203333   |   0.00324353  | True      | True               | exploratory (Amendment 2) |
| stablecoin  |   0 |      100 |     0.2 |          0.1   |    12.1799 |       0.99889  |   0.000560309 |       0.999 | 0.0168667  |   0.0163064   | True      | True               | exploratory (Amendment 2) |
| stablecoin  |   0 |     1000 |     2   |          0.1   |    14.5373 |       0.998995 |   0.0024138   |       0.999 | 0.0186667  |   0.0162529   | True      | True               | exploratory (Amendment 2) |
| stablecoin  |   0 |    10000 |    20   |          0.1   |    16.1654 |       0.999    |   0.020449    |       0.999 | 0.0366667  |   0.0162176   | True      | True               | exploratory (Amendment 2) |
| stablecoin  |   0 |   100000 |   200   |          0.1   |    16.1654 |       0.999    |   0.200449    |       0.999 | 0.216667   |   0.0162176   | True      | True               | exploratory (Amendment 2) |
| stablecoin  |   1 |      100 |     0.2 |          0.005 |    15.3686 |       0.998995 |   0.000222344 |       0.999 | 0.00103333 |   0.000810989 | True      | True               | exploratory (Amendment 2) |
| stablecoin  |   1 |     1000 |     2   |          0.005 |    18.3431 |       0.999    |   0.00202548  |       0.999 | 0.00283333 |   0.000807857 | True      | True               | exploratory (Amendment 2) |
| stablecoin  |   1 |    10000 |    20   |          0.005 |    18.3431 |       0.999    |   0.0200255   |       0.999 | 0.0208333  |   0.000807857 | True      | True               | exploratory (Amendment 2) |
| stablecoin  |   1 |   100000 |   200   |          0.005 |    18.3431 |       0.999    |   0.200025    |       0.999 | 0.200833   |   0.000807857 | True      | True               | exploratory (Amendment 2) |
| stablecoin  |   1 |      100 |     0.2 |          0.02  |    13.751  |       0.99897  |   0.000282388 |       0.999 | 0.00353333 |   0.00325094  | True      | True               | exploratory (Amendment 2) |
| stablecoin  |   1 |     1000 |     2   |          0.02  |    15.3686 |       0.998995 |   0.00209537  |       0.999 | 0.00533333 |   0.00323796  | True      | True               | exploratory (Amendment 2) |
| stablecoin  |   1 |    10000 |    20   |          0.02  |    18.3431 |       0.999    |   0.0201019   |       0.999 | 0.0233333  |   0.00323143  | True      | True               | exploratory (Amendment 2) |
| stablecoin  |   1 |   100000 |   200   |          0.02  |    18.3431 |       0.999    |   0.200102    |       0.999 | 0.203333   |   0.00323143  | True      | True               | exploratory (Amendment 2) |
| stablecoin  |   1 |      100 |     0.2 |          0.1   |    12.3037 |       0.998845 |   0.000572738 |       0.999 | 0.0168667  |   0.0162939   | True      | True               | exploratory (Amendment 2) |
| stablecoin  |   1 |     1000 |     2   |          0.1   |    14.985  |       0.99899  |   0.00243623  |       0.999 | 0.0186667  |   0.0162304   | True      | True               | exploratory (Amendment 2) |
| stablecoin  |   1 |    10000 |    20   |          0.1   |    18.3431 |       0.999    |   0.0205095   |       0.999 | 0.0366667  |   0.0161571   | True      | True               | exploratory (Amendment 2) |
| stablecoin  |   1 |   100000 |   200   |          0.1   |    18.3431 |       0.999    |   0.20051     |       0.999 | 0.216667   |   0.0161571   | True      | True               | exploratory (Amendment 2) |

exploratory (Amendment 2). Friction phi in [0.005, 0.02, 0.1] per hour held; kappa = amount x 0.002. `cheaper` and `catch_within_tol` repeat the H13 checks at each friction; the registered H13 verdict uses 0.02 per hour only.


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
| cp_end_to_end |      1 |          0.075896 |           0.123917 |          956 |
| cp_end_to_end |      2 |          0.100229 |           0.148333 |         1300 |
| cp_end_to_end |      3 |          0.132938 |           0.17927  |         1688 |
| cp_end_to_end |      4 |          0.161104 |           0.207396 |         1990 |
| lp_box_N3     |      1 |          1.29935  |           1.33967  |         1035 |
| lp_box_N3     |      2 |          2.49098  |           2.52879  |         1458 |
| lp_box_N3     |      3 |          3.73606  |           3.77575  |         1925 |
| lp_box_N3     |      4 |          4.94337  |           5.00823  |         2306 |
| lp_box_N4     |      1 |          1.57496  |           1.61104  |         1099 |
| lp_box_N4     |      2 |          3.102    |           3.14075  |         1586 |
| lp_box_N4     |      3 |          4.6699   |           4.74654  |         2117 |
| lp_box_N4     |      4 |          6.1436   |           6.22583  |         2562 |

Median of 30 runs; Ed25519; verification recomputes each per-hop statistical bound. Timings are machine-dependent; sizes are deterministic.


### E-R8: closed-loop diversion and undo (Stripe test mode, injected diversions)

| arm      |   n |   undone_at_finality |   rate |   cp_lower_95 |   cs_lower_95_alpha100 |   false_undo |   false_undo_cp_upper_95 |   fallback_used |   excluded |
|:---------|----:|---------------------:|-------:|--------------:|-----------------------:|-------------:|-------------------------:|----------------:|-----------:|
| meridian | 299 |                  299 |      1 |      0.990031 |                0.98546 |              |                          |               0 |          0 |
| no_hold  |  50 |                    0 |      0 |      0        |                0       |              |                          |               0 |          0 |
| benign   | 299 |                      |        |               |                        |            0 |               0.00996915 |               0 |          0 |

Undone at finality: the loop's outcome is undone and the transfer is fully reversed with no payout of it out (Lemma F counts the final state). cp_lower_95: one-sided Clopper-Pearson (T5). cs_lower_95_alpha100: anytime-valid (T6, Beta(alpha, 1) mixture), for comparison; alpha = 100. Zero-failure trials needed for 0.99: 299 (CP), 472 (anytime). Excluded: trials that failed before any transfer, and no_hold trials whose payout was refused. Thresholds: thresholds from Amendment 2.


### E-R8: the registered verdicts and the confidence criterion side by side

| hypothesis   | criterion             | registered_supported   | confidence_supported   |   cp_bound |   threshold |
|:-------------|:----------------------|:-----------------------|:-----------------------|-----------:|------------:|
| H14          | cp_lower >= threshold | True                   | True                   |   0.99     |        0.99 |
| H15          | cp_upper <= threshold | True                   | False                  |   0.05816  |        0.05 |
| H18          | cp_upper <= threshold | True                   | True                   |   0.009969 |        0.01 |

registered_supported is the registered test (H15: the rate is at most the threshold); confidence_supported requires the one-sided Clopper-Pearson bound to meet the threshold. For H15, 0 of 50 gives a bound of 0.0582; a zero-failure sample needs 59 trials. Both are reported; neither replaces the other.


### E-R8: hypotheses H14, H15, H18

| hypothesis   | statement                                                       |   n | supported   | thresholds                  |
|:-------------|:----------------------------------------------------------------|----:|:------------|:----------------------------|
| H14          | meridian arm: CP lower bound at 95% on undo at finality >= 0.99 | 299 | True        | thresholds from Amendment 2 |
| H15          | no_hold arm: undone at finality <= 0.05                         |  50 | True        | thresholds from Amendment 2 |
| H18          | benign arm: false-undo CP upper bound at 95% <= 0.01            | 299 | True        | thresholds from Amendment 2 |

Not supported means the registered kill rule fired; the result is reported either way.


### E-R8: latencies in seconds

| arm      | metric                  |   n |    p50 |    p90 |     p99 |   max |
|:---------|:------------------------|----:|-------:|-------:|--------:|------:|
| meridian | detection_s             | 299 | 0.136  | 0.1916 | 0.23722 | 0.251 |
| meridian | decision_s              | 299 | 0.136  | 0.1916 | 0.23722 | 0.251 |
| meridian | action_api_s            | 299 | 0.782  | 0.9452 | 1.73182 | 3.554 |
| meridian | finality_s              | 299 | 0.927  | 1.1086 | 1.87268 | 3.685 |
| meridian | finality_after_action_s | 299 | 0.782  | 0.9452 | 1.73182 | 3.554 |
| meridian | events_first_report_s   | 299 | 0.136  | 0.1916 | 0.23722 | 0.251 |
| meridian | object_first_report_s   | 299 | 1.176  | 1.4182 | 2.1442  | 3.917 |
| no_hold  | detection_s             |  50 | 1.0955 | 1.2503 | 1.60208 | 1.753 |
| no_hold  | decision_s              |  50 | 1.0955 | 1.2503 | 1.60208 | 1.753 |
| no_hold  | action_api_s            |  50 | 0.7585 | 0.9337 | 1.09851 | 1.148 |
| no_hold  | finality_s              |  50 | 1.899  | 2.0991 | 2.48214 | 2.489 |
| no_hold  | finality_after_action_s |  50 | 0.7585 | 0.9337 | 1.09902 | 1.149 |
| no_hold  | events_first_report_s   |  50 | 1.0955 | 1.2503 | 1.60208 | 1.753 |
| no_hold  | object_first_report_s   |  50 | 2.3275 | 2.6179 | 2.94181 | 3.055 |
| benign   | events_first_report_s   | 299 | 0.141  | 0.19   | 0.28812 | 0.368 |
| benign   | object_first_report_s   | 299 | 0.263  | 0.3382 | 0.47404 | 0.836 |

detection: diversion to the first actionable report; decision: diversion to the decision; action_api: the reversal's API round trip; finality: diversion to the end of tracking; *_first_report: diversion to that observer's first report. Test mode certifies the sandbox, not production latency.


### E-R9 to E-R4: card-rail first-hop guarantee with measured observers

| rail   | mode   |   f | observers                   |   N |   independent |   copula |   robust |   empirical |
|:-------|:-------|----:|:----------------------------|----:|--------------:|---------:|---------:|------------:|
| card   | POST   |   0 | assumed (config/rails.yaml) |   2 |             1 |      nan |      nan |         nan |
| card   | POST   |   1 | assumed (config/rails.yaml) |   2 |             1 |      nan |      nan |         nan |
| card   | POST   |   0 | measured (E-R9)             |   2 |             1 |        1 |        1 |           1 |
| card   | POST   |   1 | measured (E-R9)             |   2 |             1 |        1 |        1 |           1 |

POST mode, observers at level G1 replaced by the measured ones (assumed level G1, as the psp_charge_webhook of config/rails.yaml). Independent and copula draw from the measured delay laws (the copula uses the measured log-delay correlation and cannot see a common silence); robust is the T2 LP on the measured pairwise on-time frequencies; empirical is the measured joint law itself, all on the rail's slack grid. A payment an observer never saw counts as never on time. Rows labelled assumed are the unchanged config assumptions, independence only. Limits: 2 observers (events, objects) on host(s) laptop, vm, so k = 2 (two pollers, no webhook); one Stripe account in test mode, so the observers share Stripe as their source and this measures their joint timing, not the independence of unrelated systems. Delays are measured from the producer's request time (an upper bound by up to one API round trip) after correcting each host's clock with its SNTP offset (worst-case residual 0.0393 s), and each is quantised by the poll interval (up to 0.5 s).


### E-R9: first-sighting delay per card-rail observer, run er9-main-1 (seconds, clock-corrected)

| observer   | host   |   payments |   silent |   negative_beyond_uncertainty |   poll_interval_s |      p50 |     p90 |    p99 |     max |
|:-----------|:-------|-----------:|---------:|------------------------------:|------------------:|---------:|--------:|-------:|--------:|
| events     | vm     |        500 |        0 |                             0 |               0.5 | 0.955986 | 1.15205 | 1.2395 | 1.46187 |
| objects    | laptop |        500 |        0 |                             0 |               0.5 | 2.66897  | 3.58406 | 4.0608 | 4.14757 |

Silent: payments never seen in the observation window. Limits: 2 observers (events, objects) on host(s) laptop, vm, so k = 2 (two pollers, no webhook); one Stripe account in test mode, so the observers share Stripe as their source and this measures their joint timing, not the independence of unrelated systems. Delays are measured from the producer's request time (an upper bound by up to one API round trip) after correcting each host's clock with its SNTP offset (worst-case residual 0.0393 s), and each is quantised by the poll interval (up to 0.5 s).


### E-R9: H16, joint silence (fewer than one observer on time, f = 0) against independence

|   t_s |   n |   observers |   silent_joint |   observed |   ci_exact_low |   ci_exact_high |   independence |   diff_boot_low |   diff_boot_high | method   | verdict   |
|------:|----:|------------:|---------------:|-----------:|---------------:|----------------:|---------------:|----------------:|-----------------:|:---------|:----------|
|     1 | 500 |           2 |            197 |      0.394 |       0.350907 |        0.438354 |       0.392496 |       -0.006808 |           0.0096 | exact    | rejected  |

Registered rule: supported if the 95% interval lies above the independence value. Method 'exact' (amendment 2): exact = Clopper-Pearson interval of the observed frequency against prod(1 - p_i); bootstrap = percentile interval of observed minus independence, 10000 resamples, seed 20261012. Both intervals are in the row. t is amendment 2; settings read from Amendment 2: True. Verdict stable when t moves by the clock uncertainty: True. Limits: 2 observers (events, objects) on host(s) laptop, vm, so k = 2 (two pollers, no webhook); one Stripe account in test mode, so the observers share Stripe as their source and this measures their joint timing, not the independence of unrelated systems. Delays are measured from the producer's request time (an upper bound by up to one API round trip) after correcting each host's clock with its SNTP offset (worst-case residual 0.0393 s), and each is quantised by the poll interval (up to 0.5 s).


### E-R9 (exploratory): log-delay correlation per pair

| pair           |   n_both |   pearson_log_delay |   ci95_low |   ci95_high | status                    |
|:---------------|---------:|--------------------:|-----------:|------------:|:--------------------------|
| events-objects |      500 |          -0.0504427 |  -0.140049 |   0.0388955 | exploratory (Amendment 2) |

exploratory (Amendment 2). Pearson correlation of log-delays over payments both observers saw (positive delays only); percentile bootstrap, 10000 resamples, seed 20261012. Not part of the H16 verdict. Limits: 2 observers (events, objects) on host(s) laptop, vm, so k = 2 (two pollers, no webhook); one Stripe account in test mode, so the observers share Stripe as their source and this measures their joint timing, not the independence of unrelated systems. Delays are measured from the producer's request time (an upper bound by up to one API round trip) after correcting each host's clock with its SNTP offset (worst-case residual 0.0393 s), and each is quantised by the poll interval (up to 0.5 s).


### E-R9: on-time quorum at t = 1 s: observed, independence, T2 LP

|   f |   observed_quorum |   independent |   robust_LP_pairwise |
|----:|------------------:|--------------:|---------------------:|
|   0 |             0.606 |      0.607504 |                0.606 |
|   1 |             0.024 |      0.022496 |                0.024 |

Joint silence (no observer on time): 39.4000% of 500 payments. t is amendment 2. Limits: 2 observers (events, objects) on host(s) laptop, vm, so k = 2 (two pollers, no webhook); one Stripe account in test mode, so the observers share Stripe as their source and this measures their joint timing, not the independence of unrelated systems. Delays are measured from the producer's request time (an upper bound by up to one API round trip) after correcting each host's clock with its SNTP offset (worst-case residual 0.0393 s), and each is quantised by the poll interval (up to 0.5 s).


Supplement tables (`results/paper2/tables/supplement/`, not reproduced here): `e6_rails_v2_grid`, `er14_delay_curve`, `er4_models_grid`, `er5_escrow_documented_phi`, `er8_groups`, `er9_clock`, `er9_h16_clock_sensitivity`, `er9_threshold_sweep`

Figures: `results/paper2/figures/er3_log_delay_corr.png`, `results/paper2/figures/er5_escrow_window.png`
