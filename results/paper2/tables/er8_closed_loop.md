### E-R8: closed-loop diversion and undo (Stripe test mode, injected diversions)

| arm      |   n |   undone_at_finality |   rate |   cp_lower_95 |   cs_lower_95_alpha100 |   false_undo |   false_undo_cp_upper_95 |   fallback_used |   excluded |
|:---------|----:|---------------------:|-------:|--------------:|-----------------------:|-------------:|-------------------------:|----------------:|-----------:|
| meridian | 299 |                  299 |      1 |      0.990031 |                0.98546 |              |                          |               0 |          0 |
| no_hold  |  50 |                    0 |      0 |      0        |                0       |              |                          |               0 |          0 |
| benign   | 299 |                      |        |               |                        |            0 |               0.00996915 |               0 |          0 |

Undone at finality: the loop's outcome is undone and the transfer is fully reversed with no payout of it out (Lemma F counts the final state). cp_lower_95: one-sided Clopper-Pearson (T5). cs_lower_95_alpha100: anytime-valid (T6, Beta(alpha, 1) mixture), for comparison; alpha = 100. Zero-failure trials needed for 0.99: 299 (CP), 472 (anytime). Excluded: trials that failed before any transfer, and no_hold trials whose payout was refused. Thresholds: thresholds from Amendment 2.
