### E-R14: parameters frozen on development data

| frozen_on   |   n_dev | policy     | digest           |   hold_s_10.00 |   hold_s_100.00 |   hold_s_1000.00 | refusal          |
|:------------|--------:|:-----------|:-----------------|---------------:|----------------:|-----------------:|:-----------------|
| first half  |     149 | fixed      | 7cd19c0c71e0a5ca |        3       |         3       |          3       |                  |
| first half  |     149 | empirical  | 7cd19c0c71e0a5ca |        2.362   |         2.362   |          2.362   |                  |
| first half  |     149 | meridian-r | 7cd19c0c71e0a5ca |      nan       |       nan       |        nan       | evidence-limited |
| all trials  |     299 | fixed      | ca2fd65308c5123e |        3       |         3       |          3       |                  |
| all trials  |     299 | empirical  | ca2fd65308c5123e |        2.102   |         2.102   |          2.102   |                  |
| all trials  |     299 | meridian-r | ca2fd65308c5123e |        7.47113 |         7.47113 |          7.47113 |                  |

Exploratory: not a registered result; see the module notes for the data used. The digest covers the development data and every policy parameter; the registered comparison pins it in Amendment 3. hold_s_<amount> is the policy's hold for a payment of that size; a blank hold with a refusal is a route the policy declines.
