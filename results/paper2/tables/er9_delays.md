### E-R9: first-sighting delay per card-rail observer, run er9-main-1 (seconds, clock-corrected)

| observer   | host   |   payments |   silent |   negative_beyond_uncertainty |   poll_interval_s |      p50 |     p90 |    p99 |     max |
|:-----------|:-------|-----------:|---------:|------------------------------:|------------------:|---------:|--------:|-------:|--------:|
| events     | vm     |        500 |        0 |                             0 |               0.5 | 0.955986 | 1.15205 | 1.2395 | 1.46187 |
| objects    | laptop |        500 |        0 |                             0 |               0.5 | 2.66897  | 3.58406 | 4.0608 | 4.14757 |

Silent: payments never seen in the observation window. Limits: 2 observers (events, objects) on host(s) laptop, vm, so k = 2 (two pollers, no webhook); one Stripe account in test mode, so the observers share Stripe as their source and this measures their joint timing, not the independence of unrelated systems. Delays are measured from the producer's request time (an upper bound by up to one API round trip) after correcting each host's clock with its SNTP offset (worst-case residual 0.0393 s), and each is quantised by the poll interval (up to 0.5 s).
