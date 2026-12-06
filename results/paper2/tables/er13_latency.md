### E-R13: building and checking the extension

| protocol   |   hops | form     |   binding_ms_median |   gate_ms_median |
|:-----------|-------:|:---------|--------------------:|-----------------:|
| ap2        |      1 | embedded |              0.0102 |           0.2844 |
| x402       |      1 | embedded |              0.0099 |           0.2862 |
| acp        |      1 | embedded |              0.01   |           0.2823 |
| ap2        |      1 | hash+url |              0.0098 |           0.2897 |
| x402       |      1 | hash+url |              0.0102 |           0.2275 |
| acp        |      1 | hash+url |              0.0099 |           0.2256 |
| ap2        |      2 | embedded |              0.0135 |           0.2779 |
| x402       |      2 | embedded |              0.0135 |           0.2766 |
| acp        |      2 | embedded |              0.0134 |           0.3242 |
| ap2        |      2 | hash+url |              0.0131 |           0.3324 |
| x402       |      2 | hash+url |              0.0136 |           0.3373 |
| acp        |      2 | hash+url |              0.0144 |           0.3695 |
| ap2        |      4 | embedded |              0.0197 |           0.3475 |
| x402       |      4 | embedded |              0.02   |           0.3514 |
| acp        |      4 | embedded |              0.0206 |           0.3521 |
| ap2        |      4 | hash+url |              0.0203 |           0.3534 |
| x402       |      4 | hash+url |              0.0205 |           0.3979 |
| acp        |      4 | hash+url |              0.02   |           0.4102 |

Median of 30 runs; Ed25519; the gate recomputes every per-hop bound and checks a status snapshot. Timings are machine-dependent; sizes are deterministic. hash+url: the receiver's fetch is an in-memory lookup, so network time is not included.
