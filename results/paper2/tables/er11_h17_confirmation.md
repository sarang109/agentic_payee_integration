### E-R11: H17 confirmation with the registered parameters on a fresh seed

|     seed |   paths |   window |   margin |   alpha |   n_post_drift |   standing_at_drop |   revoked_within_n |   revoked_fraction |   false_revocations |   false_revocation_rate | supported   | revoked_ci95    | false_revocation_ci95   |
|---------:|--------:|---------:|---------:|--------:|---------------:|-------------------:|-------------------:|-------------------:|--------------------:|------------------------:|:------------|:----------------|:------------------------|
| 20261033 |    2000 |     2000 |        1 |     100 |            636 |               2000 |               1875 |             0.9375 |                  54 |                   0.027 | False       | [0.926, 0.9477] | [0.0203, 0.0351]        |

Parameters read from preregistration/paper2_amendment2.yaml (hypotheses.H17.parameters); seed SEED + 21. Supported unless the 95% interval of the revoked fraction lies below 0.95 or that of the stationary false-revocation rate lies above 0.05. The windowed monitor's validity is pointwise in time (a heuristic).
