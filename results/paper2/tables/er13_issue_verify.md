### E-R13: certificate issue and verify time

|   hops |   certificate_bytes |   issue_ms_median |   verify_ms_median |
|-------:|--------------------:|------------------:|-------------------:|
|      1 |                1130 |            0.118  |             0.2114 |
|      2 |                1537 |            0.16   |             0.2533 |
|      4 |                2353 |            0.2362 |             0.3264 |

Median of 30 runs; Ed25519; the gate recomputes every per-hop bound and checks a status snapshot. Timings are machine-dependent; sizes are deterministic. hash+url: the receiver's fetch is an in-memory lookup, so network time is not included.
