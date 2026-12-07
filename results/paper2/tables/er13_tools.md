### E-R13: tool round trip, in process and over MCP stdio

| tool                         | in_process_ms_median   | mcp_stdio_ms_median   |
|:-----------------------------|:-----------------------|:----------------------|
| plan_reversibility           | 87.7701                | mcp: not available    |
| verify_certificate           | 1.5609                 | mcp: not available    |
| undo_status                  | 0.1279                 | mcp: not available    |
| serve-mcp start + initialize | -                      | mcp: not available    |

mcp: not available in this environment, so the stdio round trip was not measured. Median of 30 calls. Machine-dependent.
