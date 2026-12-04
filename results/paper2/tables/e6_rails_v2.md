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
