### E-R7: reversibility certificate cost

| evidence      |   hops |   issue_ms_median |   verify_ms_median |   size_bytes |
|:--------------|-------:|------------------:|-------------------:|-------------:|
| cp_end_to_end |      1 |         0.0739375 |           0.121042 |          956 |
| cp_end_to_end |      2 |         0.099541  |           0.146187 |         1300 |
| cp_end_to_end |      3 |         0.130625  |           0.17725  |         1688 |
| cp_end_to_end |      4 |         0.158042  |           0.202562 |         1990 |
| lp_box_N3     |      1 |         1.27281   |           1.30425  |         1035 |
| lp_box_N3     |      2 |         2.45873   |           2.49863  |         1458 |
| lp_box_N3     |      3 |         3.65625   |           3.69429  |         1925 |
| lp_box_N3     |      4 |         4.9041    |           4.98371  |         2306 |
| lp_box_N4     |      1 |         1.5376    |           1.58954  |         1099 |
| lp_box_N4     |      2 |         3.03712   |           3.11394  |         1586 |
| lp_box_N4     |      3 |         4.61602   |           4.6411   |         2117 |
| lp_box_N4     |      4 |         6.05429   |           6.09708  |         2562 |

Median of 30 runs; Ed25519; verification recomputes every per-hop bound. Timings are machine-dependent; sizes are deterministic.
