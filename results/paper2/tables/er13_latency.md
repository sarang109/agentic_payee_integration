### E-R13: building and checking the extension

| protocol   |   hops | form     |   binding_ms_median |   gate_ms_median |
|:-----------|-------:|:---------|--------------------:|-----------------:|
| ap2        |      1 | embedded |              0.0098 |           0.2393 |
| x402       |      1 | embedded |              0.0098 |           0.2352 |
| acp        |      1 | embedded |              0.0102 |           0.2341 |
| ap2        |      1 | hash+url |              0.0098 |           0.2272 |
| x402       |      1 | hash+url |              0.0098 |           0.2315 |
| acp        |      1 | hash+url |              0.0098 |           0.3262 |
| ap2        |      2 | embedded |              0.0135 |           0.3702 |
| x402       |      2 | embedded |              0.0135 |           0.3683 |
| acp        |      2 | embedded |              0.0134 |           0.2747 |
| ap2        |      2 | hash+url |              0.0135 |           0.3621 |
| x402       |      2 | hash+url |              0.0135 |           0.3703 |
| acp        |      2 | hash+url |              0.0135 |           0.268  |
| ap2        |      4 | embedded |              0.0204 |           0.3572 |
| x402       |      4 | embedded |              0.0206 |           0.3569 |
| acp        |      4 | embedded |              0.0199 |           0.3549 |
| ap2        |      4 | hash+url |              0.0203 |           0.353  |
| x402       |      4 | hash+url |              0.021  |           0.374  |
| acp        |      4 | hash+url |              0.0207 |           0.4497 |

Median of 30 runs; Ed25519; the gate recomputes each per-hop statistical bound and checks a status snapshot. Timings are machine-dependent; sizes are deterministic. hash+url: the receiver's fetch is an in-memory lookup, so network time is not included.
