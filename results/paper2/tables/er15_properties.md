### E-R15: property violations per configuration (simulated)

| config               |   runs |   no_fabricated_detection |   no_duplicate_reversal |   outcome_matches_funds |   residual_reported |   outcome_verifies |
|:---------------------|-------:|--------------------------:|------------------------:|------------------------:|--------------------:|-------------------:|
| full                 |   2000 |                         0 |                       0 |                       0 |                   0 |                  0 |
| no_finality_tracking |   2000 |                         0 |                       0 |                     200 |                 200 |                  0 |
| no_fallback          |   2000 |                         0 |                       0 |                       0 |                   0 |                  0 |
| one_observer         |   2000 |                         0 |                       0 |                       0 |                   0 |                  0 |
| no_compat_checks     |   2000 |                         0 |                       0 |                       0 |                   0 |                  0 |

Exploratory and simulated: not a registered result; failures are injected on a scripted processor. Count of runs that violated each property; the full configuration must be all zeros. Removing finality tracking makes the loop claim undone for refunds that fail later.
