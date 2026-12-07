### E-R15: payout mode drift, with and without the compatibility check (simulated)

| config               |   runs |   blocked_at_release |   executed_uncovered |   lost_runs |   lost_value |
|:---------------------|-------:|---------------------:|---------------------:|------------:|-------------:|
| full                 |   1800 |                 1800 |                    0 |           0 |            0 |
| no_finality_tracking |   1800 |                 1800 |                    0 |           0 |            0 |
| no_fallback          |   1800 |                 1800 |                    0 |           0 |            0 |
| one_observer         |   1800 |                 1800 |                    0 |           0 |            0 |
| no_compat_checks     |   1800 |                    0 |                 1800 |        1800 |            1 |

Exploratory and simulated: not a registered result; failures are injected on a scripted processor. Every scenario but the benign one, the rail paying out automatically when the payment is released; 200 seeds per scenario.
