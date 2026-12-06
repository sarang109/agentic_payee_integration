# T6 numbers for Amendment 2 (E-R11, H17)

Computed on 4 Dec 2026 with `meridian/rws/certify.py` and
`experiments/paper2/er11_anytime.py` at full Monte Carlo size
(`MERIDIAN_QUICK` unset, default seed `MERIDIAN_P2_SEED` = 20261012), written
to a scratch directory, not to `results/`. Simulations only; no measured data
were used to choose any parameter. Proofs: `docs/paper2/proofs.md`, T6.

## Zero-failure trial counts (the price of anytime validity)

Least n with `cs_lower(n, n, 0.05, α) >= 0.99`, i.e. (δα/(n + α))^{1/n} ≥ 0.99,
and with failures from `cs_trials_needed`:

| α | 0 failures | 1 | 2 | 3 |
|---|---|---|---|---|
| 1 | 984 | 1,262 | 1,498 | 1,712 |
| 10 | 726 | 986 | 1,206 | 1,407 |
| 30 | 602 | 852 | 1,066 | 1,260 |
| 100 | 472 | 717 | 926 | 1,117 |
| 300 | 380 | 635 | 851 | 1,049 |
| 1000 | 327 | 625 | 878 | 1,107 |
| fixed-n Clopper–Pearson | 299 | 473 | 628 | 773 |

The zero-failure column matches the originally computed values exactly.

## Parameters proposed for registration

| Parameter | Value | How it was fixed |
|---|---|---|
| target v | 0.99 | specified |
| δ | 0.05 | specified |
| α (Beta(α, 1) mixture) | 100 | design rule: prior mean α/(α + 1) equal to the target to two places; not tuned |
| stationary p, drifted p | 0.999, then 0.98 | H17 |
| stationary stream length | 10,000 outcomes | chosen in advance |
| drift point | outcome 4,000 (every window in the grid is full at the drop) | chosen in advance |
| post-drift horizon | 6,000 outcomes (censored after) | chosen in advance |
| grids | windows {1000, 1500, 2000, 3000}; issue margins {0, 1, 2, 3} | chosen in advance |
| Monte Carlo | 2,000 paths per setting; seeds SEED + 11 (stationary), SEED + 12 (drift) | fixed |

**Issue/revoke cycle.** A certificate of value v is issued when the monitor
is issuable with margin m (`AnytimeMonitor.issuable(m)`: the counted outcomes
would still certify v with m of their successes turned into failures). It
stands until `revoked()` (lower() < v). It may be issued again later under the
same rule. A revocation while p ≥ v is a false revocation.

**Rule for H17 (pre-specified).**
1. A setting (window, margin) is *eligible* if the certificate is issued on at
   least 1 − δ of the stationary paths and the false-revocation rate (paths
   with at least one revocation in 10,000 outcomes at p = 0.999) is ≤ δ.
2. Registered margin: the smallest m for which the full-history monitor is
   eligible.
3. Registered window: the smallest w in the grid that is eligible at that
   margin.
4. H17's number N: the smallest N such that, for the registered windowed
   monitor and among paths with a certificate standing at the drop, the
   simulated probability of revocation within N post-drift outcomes is at
   least 0.95.

## Result of the rule

| Setting | false revocation (stationary) | issued (median outcome) | revocation after the drop: p50 / p90 / p95 |
|---|---|---|---|
| full history, m = 0 | 0.2045 | 472 | 1,433 / 2,084 / 2,304 (depends on the drift point) |
| full history, m = 1 | 0.024 | 717 | 1,433 / 2,084 / 2,304 (depends on the drift point) |
| window 1500, m = 1 | 0.1135 (not eligible) | 717 | 216 / 394 / 458 |
| **window 2000, m = 1 (registered)** | **0.027** | **717** | **342 / 566 / 636** |
| window 3000, m = 1 | 0.024 | 717 | 609 / 890 / 971 |

- Registered margin m = 1, window w = 2000, α = 100.
- **H17's number: N = 636 post-drift outcomes** (revocation within 636 outcomes
  of the drop from 0.999 to 0.98 with probability ≥ 0.95; every path standing
  at the drop was revoked within the 6,000-outcome horizon).
- Mechanism: a 2,000-outcome window certifies 0.99 with at most 8 failures
  (`cs_lower(1992, 2000, 0.05, 100) ≥ 0.99 > cs_lower(1991, 2000, 0.05, 100)`).
  After the drop the window gains failures at about 0.02 per outcome, so
  revocation comes at roughly the ninth failure in the window.
- The full table, including margins 0–3 and all windows, is
  `er11_revocation` (written by the runner).

**Coverage under optional stopping** (fraction of paths on which p < l_n at
some n up to the horizon; 4,000 paths, seed SEED + 13):

| p | α | horizon | anytime (T6) | Clopper–Pearson re-issued after every outcome |
|---|---|---|---|---|
| 0.5 | 1 | 1,000 | 0.015 | 0.343 |
| 0.9 | 1 | 2,000 | 0.003 | 0.304 |
| 0.99 | 1 | 5,000 | 0.0005 | 0.226 |
| 0.99 | 100 | 5,000 | 0.0255 | 0.236 |
| 0.999 | 100 | 5,000 | 0 | 0.080 |

**Replay of measured streams** (735 clean outcomes each, `ok` column in file
order): void and transfer reversal both issue at outcome 472 (margin 0) and 717
(registered margin 1), with no revocation. The final anytime bound is 0.99306
at α = 100, against fixed-n Clopper–Pearson 0.99003 at the pre-specified
n = 299 and 0.99593 at n = 735 (the latter valid only if 735 had been fixed in
advance).

## Points for the author before locking

1. **False revocation is not a T6 guarantee.** T6 bounds over-statement, not
   revocation while p ≥ v. Under the lower-end rule with issue at the earliest
   moment (m = 0), the false-revocation rate is 0.20 at p = 0.999, far above
   δ. H17's "false-revocation rate ≤ δ" is met only with the issue margin
   (0.024 to 0.027 at m = 1). A rule that revokes when the *upper* end of the
   confidence set falls below v has a guaranteed false-revocation rate ≤ δ
   but reacts slowly to drift (proofs.md, T6, "Revocation, precisely"); it is
   not implemented.
2. **N is a design number from a fixed seed.** A confirmatory E-R11 run should
   read N = 636 from the registration and estimate the fraction of paths
   revoked within N on a fresh seed. Proposed kill rule: H17 is not supported
   if the two-sided 95% Clopper–Pearson interval for that fraction lies
   entirely below 0.95, or if the stationary false-revocation interval lies
   entirely above δ. The runner currently recomputes N rather than reading it
   from a registration; that change belongs after Amendment 2 exists.
3. **Windowed validity is pointwise in time** (proofs.md, T6, "Windowed
   bound"). Claims about the window are a heuristic with measured behaviour,
   as the planned fallback for this risk anticipates.
4. **Full-history detection times depend on how much history precedes the
   drop** (here 4,000 outcomes); only the windowed number is registered.

## Confirmation on a fresh seed (E-R11, run on 2026-12-05 with the locked Amendment 2)

The parameters above were registered in Amendment 2 (`hypotheses.H17.parameters`) and confirmed with
`er11_anytime.confirm_h17` on a fresh seed (SEED + 21 = 20261033), 2,000 paths per arm:

| Quantity | Result | 95% Clopper-Pearson interval |
|---|---|---|
| certificates standing at the drop | 2,000 of 2,000 | |
| revoked within 636 post-drift outcomes | 1,875 of 2,000 = 0.9375 | [0.926, 0.948] |
| false revocation on the stationary stream (10,000 outcomes at p = 0.999) | 54 of 2,000 = 0.027 | [0.020, 0.035] |

**H17 is not supported by its registered kill rule**: the interval for the revoked fraction lies entirely below
0.95. The false-revocation clause holds (the interval lies below 0.05). The number 636 was the 95th percentile of
one simulated sample, so a fresh sample is expected to land near, and about half the time below, 0.95; the
confirmation is the test the registration asked for, and it is reported as it came out. Two readings are open and
neither changes the verdict: the registered N is a slightly optimistic estimate of the 95th percentile, and the
windowed monitor reacts to the ninth failure in a 2,000-outcome window, which is a discrete event. A larger N
(an exploratory re-estimate on yet another seed) would be needed to restore 0.95 and would be reported as such.
