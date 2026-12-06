### E-R9: clock offsets applied (true time minus host clock)

| host   |    offset_s |   uncertainty_s |   records |
|:-------|------------:|----------------:|----------:|
| laptop |  0.00708784 |       0.0196654 |         2 |
| vm     | -0.00126614 |       0.0146034 |         2 |

Median of the host's SNTP records; uncertainty = worst record uncertainty widened by half the spread of the records' offsets.
