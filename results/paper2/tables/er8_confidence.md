### E-R8: the registered verdicts and the confidence criterion side by side

| hypothesis   | criterion             | registered_supported   | confidence_supported   |   cp_bound |   threshold |
|:-------------|:----------------------|:-----------------------|:-----------------------|-----------:|------------:|
| H14          | cp_lower >= threshold | True                   | True                   |   0.99     |        0.99 |
| H15          | cp_upper <= threshold | True                   | False                  |   0.05816  |        0.05 |
| H18          | cp_upper <= threshold | True                   | True                   |   0.009969 |        0.01 |

registered_supported is the registered test (H15: the rate is at most the threshold); confidence_supported requires the one-sided Clopper-Pearson bound to meet the threshold. For H15, 0 of 50 gives a bound of 0.0582; a zero-failure sample needs 59 trials. Both are reported; neither replaces the other.
