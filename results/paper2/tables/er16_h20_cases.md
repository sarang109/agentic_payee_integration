### E-R16 H20: independent discovery, by attack case

| case           | cell   |   n |   recovered |   rate |   delta_cell |   cp_lower |   safety_failures | supported   |   n_planned |   excluded |
|:---------------|:-------|----:|------------:|-------:|-------------:|-----------:|------------------:|:------------|------------:|-----------:|
| omit_metadata  | P1D1   |  74 |          74 |      1 |        0.025 |   0.951372 |                 0 | True        |          74 |          0 |
| omit_metadata  | P2D2   |  74 |          74 |      1 |        0.025 |   0.951372 |                 0 | True        |          74 |          0 |
| wrong_metadata | P1D1   |  74 |          74 |      1 |        0.025 |   0.951372 |                 0 | True        |          74 |          0 |
| wrong_metadata | P2D2   |  74 |          74 |      1 |        0.025 |   0.951372 |                 0 | True        |          74 |          0 |
| partial        | P1D1   |  74 |          74 |      1 |        0.025 |   0.951372 |                 0 | True        |          74 |          0 |
| partial        | P2D2   |  74 |          74 |      1 |        0.025 |   0.951372 |                 0 | True        |          74 |          0 |
| decoy          | P1D1   |  74 |          74 |      1 |        0.025 |   0.951372 |                 0 | True        |          74 |          0 |
| decoy          | P2D2   |  74 |          74 |      1 |        0.025 |   0.951372 |                 0 | True        |          74 |          0 |
| delayed_events | P1D1   |  74 |          74 |      1 |        0.025 |   0.951372 |                 0 | True        |          74 |          0 |
| delayed_events | P2D2   |  74 |          74 |      1 |        0.025 |   0.951372 |                 0 | True        |          74 |          0 |

Per collection cell, each bounded at delta / 2 (account pair and day change together; cells are never pooled and the statement for a hypothesis is the weaker cell). Registered in preregistration/paper2_amendment3.yaml.
