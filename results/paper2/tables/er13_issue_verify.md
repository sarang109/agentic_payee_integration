### E-R13: certificate issue and verify time

|   hops |   certificate_bytes |   issue_ms_median |   verify_ms_median |
|-------:|--------------------:|------------------:|-------------------:|
|      1 |                1130 |            0.1192 |             0.2195 |
|      2 |                1537 |            0.1583 |             0.2467 |
|      4 |                2353 |            0.2321 |             0.3254 |

Median of 30 runs; Ed25519; the gate recomputes every per-hop bound and checks a status snapshot. Timings are machine-dependent; sizes are deterministic. hash+url: the receiver's fetch is an in-memory lookup, so network time is not included.
