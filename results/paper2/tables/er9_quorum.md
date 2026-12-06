### E-R9: on-time quorum at t = 1 s: observed, independence, T2 LP

|   f |   observed_quorum |   independent |   robust_LP_pairwise |
|----:|------------------:|--------------:|---------------------:|
|   0 |             0.606 |      0.607504 |                0.606 |
|   1 |             0.024 |      0.022496 |                0.024 |

Joint silence (no observer on time): 39.4000% of 500 payments. t is amendment 2. Limits: 2 observers (events, objects) on host(s) laptop, vm, so k = 2 (two pollers, no webhook); one Stripe account in test mode, so the observers share Stripe as their source and this measures their joint timing, not the independence of unrelated systems. Delays are measured from the producer's request time (an upper bound by up to one API round trip) after correcting each host's clock with its SNTP offset (worst-case residual 0.0393 s), and each is quantised by the poll interval (up to 0.5 s).
