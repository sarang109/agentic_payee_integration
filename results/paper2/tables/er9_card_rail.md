### E-R9 to E-R4: card-rail first-hop guarantee with measured observers

| rail   | mode   |   f | observers                   |   N |   independent |   copula |   robust |   empirical |
|:-------|:-------|----:|:----------------------------|----:|--------------:|---------:|---------:|------------:|
| card   | POST   |   0 | assumed (config/rails.yaml) |   2 |             1 |      nan |      nan |         nan |
| card   | POST   |   1 | assumed (config/rails.yaml) |   2 |             1 |      nan |      nan |         nan |
| card   | POST   |   0 | measured (E-R9)             |   2 |             1 |        1 |        1 |           1 |
| card   | POST   |   1 | measured (E-R9)             |   2 |             1 |        1 |        1 |           1 |

POST mode, observers at level G1 replaced by the measured ones (assumed level G1, as the psp_charge_webhook of config/rails.yaml). Independent and copula draw from the measured delay laws (the copula uses the measured log-delay correlation and cannot see a common silence); robust is the T2 LP on the measured pairwise on-time frequencies; empirical is the measured joint law itself, all on the rail's slack grid. A payment an observer never saw counts as never on time. Rows labelled assumed are the unchanged config assumptions, independence only. Limits: 2 observers (events, objects) on host(s) laptop, vm, so k = 2 (two pollers, no webhook); one Stripe account in test mode, so the observers share Stripe as their source and this measures their joint timing, not the independence of unrelated systems. Delays are measured from the producer's request time (an upper bound by up to one API round trip) after correcting each host's clock with its SNTP offset (worst-case residual 0.0393 s), and each is quantised by the poll interval (up to 0.5 s).
