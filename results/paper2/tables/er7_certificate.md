### E-R7: reversibility certificate cost

| evidence      |   hops |   issue_ms_median |   verify_ms_median |   size_bytes |
|:--------------|-------:|------------------:|-------------------:|-------------:|
| cp_end_to_end |      1 |          0.075896 |           0.123917 |          956 |
| cp_end_to_end |      2 |          0.100229 |           0.148333 |         1300 |
| cp_end_to_end |      3 |          0.132938 |           0.17927  |         1688 |
| cp_end_to_end |      4 |          0.161104 |           0.207396 |         1990 |
| lp_box_N3     |      1 |          1.29935  |           1.33967  |         1035 |
| lp_box_N3     |      2 |          2.49098  |           2.52879  |         1458 |
| lp_box_N3     |      3 |          3.73606  |           3.77575  |         1925 |
| lp_box_N3     |      4 |          4.94337  |           5.00823  |         2306 |
| lp_box_N4     |      1 |          1.57496  |           1.61104  |         1099 |
| lp_box_N4     |      2 |          3.102    |           3.14075  |         1586 |
| lp_box_N4     |      3 |          4.6699   |           4.74654  |         2117 |
| lp_box_N4     |      4 |          6.1436   |           6.22583  |         2562 |

Median of 30 runs; Ed25519; verification recomputes each per-hop statistical bound. Timings are machine-dependent; sizes are deterministic.
