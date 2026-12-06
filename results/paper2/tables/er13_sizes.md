### E-R13: certificate size inside AP2, x402 and ACP objects

| protocol   |   hops | form     |   certificate_bytes |   object_bytes |   object_with_extension_bytes |   overhead_bytes |
|:-----------|-------:|:---------|--------------------:|---------------:|------------------------------:|-----------------:|
| ap2        |      1 | embedded |                1109 |            353 |                          1625 |             1272 |
| x402       |      1 | embedded |                1109 |            330 |                          1623 |             1293 |
| acp        |      1 | embedded |                1109 |            484 |                          1868 |             1384 |
| ap2        |      1 | hash+url |                1109 |            353 |                           501 |              148 |
| x402       |      1 | hash+url |                1109 |            330 |                           499 |              169 |
| acp        |      1 | hash+url |                1109 |            484 |                           744 |              260 |
| ap2        |      2 | embedded |                1516 |            353 |                          2032 |             1679 |
| x402       |      2 | embedded |                1516 |            330 |                          2030 |             1700 |
| acp        |      2 | embedded |                1516 |            484 |                          2275 |             1791 |
| ap2        |      2 | hash+url |                1516 |            353 |                           501 |              148 |
| x402       |      2 | hash+url |                1516 |            330 |                           499 |              169 |
| acp        |      2 | hash+url |                1516 |            484 |                           744 |              260 |
| ap2        |      4 | embedded |                2332 |            353 |                          2848 |             2495 |
| x402       |      4 | embedded |                2332 |            330 |                          2846 |             2516 |
| acp        |      4 | embedded |                2332 |            484 |                          3091 |             2607 |
| ap2        |      4 | hash+url |                2332 |            353 |                           501 |              148 |
| x402       |      4 | hash+url |                2332 |            330 |                           499 |              169 |
| acp        |      4 | hash+url |                2332 |            484 |                           744 |              260 |

Bytes of canonical JSON. embedded: the certificate is in the object; hash+url: hash and https URL only. Evidence counts are synthetic (1,000 clean outcomes per hop).
