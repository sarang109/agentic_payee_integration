### E-R13: certificate issue and verify time

|   hops |   certificate_bytes |   issue_ms_median |   verify_ms_median |
|-------:|--------------------:|------------------:|-------------------:|
|      1 |                1130 |            0.1209 |             0.3148 |
|      2 |                1537 |            0.1607 |             0.3498 |
|      4 |                2353 |            0.2343 |             0.4237 |

Median of 30 runs; Ed25519; the gate recomputes each per-hop statistical bound and checks a status snapshot. Timings are machine-dependent; sizes are deterministic. hash+url: the receiver's fetch is an in-memory lookup, so network time is not included.
