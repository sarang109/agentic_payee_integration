### E-R8: latencies in seconds

| arm      | metric                  |   n |    p50 |    p90 |     p99 |   max |
|:---------|:------------------------|----:|-------:|-------:|--------:|------:|
| meridian | detection_s             | 299 | 0.136  | 0.1916 | 0.23722 | 0.251 |
| meridian | decision_s              | 299 | 0.136  | 0.1916 | 0.23722 | 0.251 |
| meridian | action_api_s            | 299 | 0.782  | 0.9452 | 1.73182 | 3.554 |
| meridian | finality_s              | 299 | 0.927  | 1.1086 | 1.87268 | 3.685 |
| meridian | finality_after_action_s | 299 | 0.782  | 0.9452 | 1.73182 | 3.554 |
| meridian | events_first_report_s   | 299 | 0.136  | 0.1916 | 0.23722 | 0.251 |
| meridian | object_first_report_s   | 299 | 1.176  | 1.4182 | 2.1442  | 3.917 |
| no_hold  | detection_s             |  50 | 1.0955 | 1.2503 | 1.60208 | 1.753 |
| no_hold  | decision_s              |  50 | 1.0955 | 1.2503 | 1.60208 | 1.753 |
| no_hold  | action_api_s            |  50 | 0.7585 | 0.9337 | 1.09851 | 1.148 |
| no_hold  | finality_s              |  50 | 1.899  | 2.0991 | 2.48214 | 2.489 |
| no_hold  | finality_after_action_s |  50 | 0.7585 | 0.9337 | 1.09902 | 1.149 |
| no_hold  | events_first_report_s   |  50 | 1.0955 | 1.2503 | 1.60208 | 1.753 |
| no_hold  | object_first_report_s   |  50 | 2.3275 | 2.6179 | 2.94181 | 3.055 |
| benign   | events_first_report_s   | 299 | 0.141  | 0.19   | 0.28812 | 0.368 |
| benign   | object_first_report_s   | 299 | 0.263  | 0.3382 | 0.47404 | 0.836 |

detection: diversion to the first actionable report; decision: diversion to the decision; action_api: the reversal's API round trip; finality: diversion to the end of tracking; *_first_report: diversion to that observer's first report. Test mode certifies the sandbox, not production latency.
