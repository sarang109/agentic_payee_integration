### E-R9: H16 with t shifted by the clock uncertainty

|      t_s |   n |   observers | p_on_time      |   silent_joint |   observed |   ci_exact_low |   ci_exact_high |   independence |   diff_boot_low |   diff_boot_high | method   | verdict   | supported   |
|---------:|----:|------------:|:---------------|---------------:|-----------:|---------------:|----------------:|---------------:|----------------:|-----------------:|:---------|:----------|:------------|
| 0.960669 | 500 |           2 | [0.51, 0.028]  |            239 |      0.478 |       0.433459 |        0.522803 |       0.47628  |       -0.005364 |         0.008844 | exact    | rejected  | False       |
| 1        | 500 |           2 | [0.592, 0.038] |            197 |      0.394 |       0.350907 |        0.438354 |       0.392496 |       -0.006808 |         0.0096   | exact    | rejected  | False       |
| 1.03933  | 500 |           2 | [0.688, 0.05]  |            147 |      0.294 |       0.254386 |        0.33607  |       0.2964   |       -0.01188  |         0.006444 | exact    | rejected  | False       |

Limits: 2 observers (events, objects) on host(s) laptop, vm, so k = 2 (two pollers, no webhook); one Stripe account in test mode, so the observers share Stripe as their source and this measures their joint timing, not the independence of unrelated systems. Delays are measured from the producer's request time (an upper bound by up to one API round trip) after correcting each host's clock with its SNTP offset (worst-case residual 0.0393 s), and each is quantised by the poll interval (up to 0.5 s).
