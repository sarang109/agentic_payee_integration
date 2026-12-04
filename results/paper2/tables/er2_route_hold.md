### E-R2: custodian hop under a payout hold (residual loss = 1 - catch)

|   f | success   |   amount | mode               |     hold_s |   residual_loss |    friction |
|----:|:----------|---------:|:-------------------|-----------:|----------------:|------------:|
|   0 | point     |      100 | HOLD (T4)          |    113.085 |       0.00035   | 0.00062825  |
|   0 | point     |     1000 | HOLD (T4)          |    144.283 |       5e-05     | 0.000801572 |
|   0 | point     |    10000 | HOLD (T4)          |    166.808 |       2e-05     | 0.000926709 |
|   0 | point     |      nan | HOLD (target 0.99) |    113.085 |       0.00035   | 0.00062825  |
|   0 | point     |      nan | HOLD fixed 3600 s  |   3600     |       0         | 0.02        |
|   0 | point     |      nan | HOLD fixed 86400 s |  86400     |       0         | 0.48        |
|   0 | certified |      100 | HOLD (T4)          |    113.085 |       0.0584847 | 0.00062825  |
|   0 | certified |     1000 | HOLD (T4)          |    144.283 |       0.0582022 | 0.000801572 |
|   0 | certified |    10000 | HOLD (T4)          |    166.808 |       0.0581739 | 0.000926709 |
|   0 | certified |      nan | HOLD (target 0.99) | 604800     |       0.0581551 | 3.36        |
|   0 | certified |      nan | HOLD fixed 3600 s  |   3600     |       0.0581551 | 0.02        |
|   0 | certified |      nan | HOLD fixed 86400 s |  86400     |       0.0581551 | 0.48        |
|   1 | point     |      100 | HOLD (T4)          |    500.939 |       0.00396   | 0.002783    |
|   1 | point     |     1000 | HOLD (T4)          |    900.799 |       0.00038   | 0.00500444  |
|   1 | point     |    10000 | HOLD (T4)          |   1190.16  |       6e-05     | 0.006612    |
|   1 | point     |      nan | HOLD (target 0.99) |    500.939 |       0.00396   | 0.002783    |
|   1 | point     |      nan | HOLD fixed 3600 s  |   3600     |       0         | 0.02        |
|   1 | point     |      nan | HOLD fixed 86400 s |  86400     |       0         | 0.48        |
|   1 | certified |      100 | HOLD (T4)          |    500.939 |       0.0618848 | 0.002783    |
|   1 | certified |     1000 | HOLD (T4)          |    871.702 |       0.0585977 | 0.00484279  |
|   1 | certified |    10000 | HOLD (T4)          |   1190.16  |       0.0582116 | 0.006612    |
|   1 | certified |      nan | HOLD (target 0.99) | 604800     |       0.0581551 | 3.36        |
|   1 | certified |      nan | HOLD fixed 3600 s  |   3600     |       0.0581551 | 0.02        |
|   1 | certified |      nan | HOLD fixed 86400 s |  86400     |       0.0581551 | 0.48        |

Onward-hop observers from config/rails.yaml (assumed); reversal latency and success as recorded in results/paper2/derived/profiles_used.json. Friction 0.02 per hour held.
