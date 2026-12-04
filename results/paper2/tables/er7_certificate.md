### E-R7: reversibility certificate cost

| evidence      |   hops |   issue_ms_median |   verify_ms_median |   size_bytes |
|:--------------|-------:|------------------:|-------------------:|-------------:|
| cp_end_to_end |      1 |         0.0738335 |           0.1205   |          956 |
| cp_end_to_end |      2 |         0.0975835 |           0.143313 |         1300 |
| cp_end_to_end |      3 |         0.13075   |           0.177333 |         1688 |
| cp_end_to_end |      4 |         0.16352   |           0.208583 |         1990 |
| lp_box_N3     |      1 |         1.2784    |           1.31925  |         1035 |
| lp_box_N3     |      2 |         2.49417   |           2.54142  |         1458 |
| lp_box_N3     |      3 |         3.67844   |           3.77265  |         1925 |
| lp_box_N3     |      4 |         4.90398   |           4.98573  |         2306 |
| lp_box_N4     |      1 |         1.54008   |           1.58515  |         1099 |
| lp_box_N4     |      2 |         3.07108   |           3.11354  |         1586 |
| lp_box_N4     |      3 |         4.60083   |           4.69644  |         2117 |
| lp_box_N4     |      4 |         6.11623   |           6.14548  |         2562 |

Median of 30 runs; Ed25519; verification recomputes every per-hop bound. Timings are machine-dependent; sizes are deterministic.
