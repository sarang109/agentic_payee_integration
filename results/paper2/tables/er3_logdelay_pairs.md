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
