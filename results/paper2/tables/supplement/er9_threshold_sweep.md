### E-R9 (exploratory): joint silence against independence by t

|   t_s |   n |   observers | p_on_time     |   silent_joint |   observed |   ci_exact_low |   ci_exact_high |   independence |   diff_boot_low |   diff_boot_high | method   | verdict   | supported   |
|------:|----:|------------:|:--------------|---------------:|-----------:|---------------:|----------------:|---------------:|----------------:|-----------------:|:---------|:----------|:------------|
|   0.5 | 500 |           2 | 0.0000;0.0000 |            500 |      1     |       0.992649 |      1          |       1        |        0        |           0      | exact    | rejected  | False       |
|   1   | 500 |           2 | 0.5920;0.0380 |            197 |      0.394 |       0.350907 |      0.438354   |       0.392496 |       -0.006808 |           0.0096 | exact    | rejected  | False       |
|   2   | 500 |           2 | 1.0000;0.2780 |              0 |      0     |       0        |      0.00735061 |       0        |        0        |           0      | exact    | rejected  | False       |
|   5   | 500 |           2 | 1.0000;1.0000 |              0 |      0     |       0        |      0.00735061 |       0        |        0        |           0      | exact    | rejected  | False       |
|  10   | 500 |           2 | 1.0000;1.0000 |              0 |      0     |       0        |      0.00735061 |       0        |        0        |           0      | exact    | rejected  | False       |
|  30   | 500 |           2 | 1.0000;1.0000 |              0 |      0     |       0        |      0.00735061 |       0        |        0        |           0      | exact    | rejected  | False       |

exploratory (Amendment 2). For choosing t before registration; the registered t is 1 s. Limits: 2 observers (events, objects) on host(s) laptop, vm, so k = 2 (two pollers, no webhook); one Stripe account in test mode, so the observers share Stripe as their source and this measures their joint timing, not the independence of unrelated systems. Delays are measured from the producer's request time (an upper bound by up to one API round trip) after correcting each host's clock with its SNTP offset (worst-case residual 0.0393 s), and each is quantised by the poll interval (up to 0.5 s).
