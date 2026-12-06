### E-R11: measured streams replayed through the monitor

| stream                       |   n |   successes |   cs_issue_n_margin0 |   cs_issue_n_margin1 |   cs_issue_n_window2000_margin1 |   cs_lower_final |   revocations_after_issue |   cp_fixed_n |   cp_lower_at_fixed_n |   cp_lower_final_fixed_n_only |
|:-----------------------------|----:|------------:|---------------------:|---------------------:|--------------------------------:|-----------------:|--------------------------:|-------------:|----------------------:|------------------------------:|
| stripe_void.csv              | 735 |         735 |                  472 |                  717 |                             717 |         0.993061 |                         0 |          299 |              0.990031 |                      0.995932 |
| stripe_transfer_reversal.csv | 735 |         735 |                  472 |                  717 |                             717 |         0.993061 |                         0 |          299 |              0.990031 |                      0.995932 |

`ok` column in file order; Beta(100, 1) mixture, target 0.99, delta 0.05. The fixed-n Clopper-Pearson bound is valid only at an n chosen before the data.
