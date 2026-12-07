### E-R13: building and checking the extension

| protocol   |   hops | form     |   binding_ms_median |   gate_ms_median |
|:-----------|-------:|:---------|--------------------:|-----------------:|
| ap2        |      1 | embedded |              0.0102 |           0.239  |
| x402       |      1 | embedded |              0.0098 |           0.2345 |
| acp        |      1 | embedded |              0.0103 |           0.2409 |
| ap2        |      1 | hash+url |              0.0118 |           0.2297 |
| x402       |      1 | hash+url |              0.01   |           0.2269 |
| acp        |      1 | hash+url |              0.0098 |           0.2584 |
| ap2        |      2 | embedded |              0.0132 |           0.2716 |
| x402       |      2 | embedded |              0.0133 |           0.2796 |
| acp        |      2 | embedded |              0.0135 |           0.279  |
| ap2        |      2 | hash+url |              0.0131 |           0.2728 |
| x402       |      2 | hash+url |              0.0137 |           0.2808 |
| acp        |      2 | hash+url |              0.0132 |           0.2774 |
| ap2        |      4 | embedded |              0.0202 |           0.3597 |
| x402       |      4 | embedded |              0.0203 |           0.3575 |
| acp        |      4 | embedded |              0.0201 |           0.3432 |
| ap2        |      4 | hash+url |              0.0208 |           0.4139 |
| x402       |      4 | hash+url |              0.0197 |           0.3509 |
| acp        |      4 | hash+url |              0.0198 |           0.3526 |

Median of 30 runs; Ed25519; the gate recomputes every per-hop bound and checks a status snapshot. Timings are machine-dependent; sizes are deterministic. hash+url: the receiver's fetch is an in-memory lookup, so network time is not included.
