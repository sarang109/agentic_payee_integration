### E-R7: reversibility certificate cost

| evidence      |   hops |   issue_ms_median |   verify_ms_median |   size_bytes |
|:--------------|-------:|------------------:|-------------------:|-------------:|
| cp_end_to_end |      1 |         0.0715    |           0.117146 |          956 |
| cp_end_to_end |      2 |         0.0993545 |           0.145708 |         1300 |
| cp_end_to_end |      3 |         0.129084  |           0.176271 |         1688 |
| cp_end_to_end |      4 |         0.157729  |           0.203792 |         1990 |
| lp_box_N3     |      1 |         1.26533   |           1.32342  |         1035 |
| lp_box_N3     |      2 |         2.48606   |           2.54015  |         1458 |
| lp_box_N3     |      3 |         3.68992   |           3.73929  |         1925 |
| lp_box_N3     |      4 |         4.9141    |           4.96015  |         2306 |
| lp_box_N4     |      1 |         1.56567   |           1.58575  |         1099 |
| lp_box_N4     |      2 |         3.04156   |           3.10354  |         1586 |
| lp_box_N4     |      3 |         4.70804   |           4.71429  |         2117 |
| lp_box_N4     |      4 |         6.12321   |           6.15     |         2562 |

Median of 30 runs; Ed25519; verification recomputes every per-hop bound. Timings are machine-dependent; sizes are deterministic.
