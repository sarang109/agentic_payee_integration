### E-R9 (exploratory): log-delay correlation per pair

| pair           |   n_both |   pearson_log_delay |   ci95_low |   ci95_high | status                    |
|:---------------|---------:|--------------------:|-----------:|------------:|:--------------------------|
| events-objects |      500 |          -0.0504427 |  -0.140049 |   0.0388955 | exploratory (Amendment 2) |

exploratory (Amendment 2). Pearson correlation of log-delays over payments both observers saw (positive delays only); percentile bootstrap, 10000 resamples, seed 20261012. Not part of the H16 verdict. Limits: 2 observers (events, objects) on host(s) laptop, vm, so k = 2 (two pollers, no webhook); one Stripe account in test mode, so the observers share Stripe as their source and this measures their joint timing, not the independence of unrelated systems. Delays are measured from the producer's request time (an upper bound by up to one API round trip) after correcting each host's clock with its SNTP offset (worst-case residual 0.0393 s), and each is quantised by the poll interval (up to 0.5 s).
