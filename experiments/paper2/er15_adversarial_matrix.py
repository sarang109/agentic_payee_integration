"""E-R15: adversarial execution matrix (exploratory until Amendment 3 registers it).

Ten adversarial execution scenarios (``experiments/measure/faults.py``) run on the real undo loop, journal, adapter
interface, enforcement point and compatibility check, over a simulated clock and a scripted processor, under five
configurations: the full loop and four ablations that each remove one mechanism (no finality tracking, no fallback,
one observer, no compatibility checks). Every cell is many seeded schedules (the timings are drawn from the seed; the
same seed gives the same row on every machine).

These are *simulated* results: the failures are injected, the processor is a script. They show that the loop's
logic keeps the properties below under each schedule and what each mechanism is for; they do not measure how often a
real processor fails in these ways. Processor-observed executions of the same scenarios are in a separate table
(``er15_processor``, from ``experiments/measure/stripe_adversarial.py``) when that data is present.

Properties checked on every run: no action without a delivered report of a real diversion (no fabricated detection);
funds returned never exceed the amount and no action runs twice (no duplicate economic reversal); a signed outcome
says ``undone`` only if the funds are back at the end of the run; a recorded residual equals the amount still
missing; the signed outcome verifies. The compatibility check is evaluated in a second block in which the rail's
payout mode has turned automatic: with the check the payment is refused at release, without it the payment runs under a
configuration its certificate does not cover and the diversion is paid out before anything can be undone.
"""

from __future__ import annotations

import os
from typing import Any, Dict

import pandas as pd

from experiments.measure import faults as F

from .common import QUICK, raw_path, write_json, write_table

N_SEEDS = 20 if QUICK else 200
EXPLORATORY = "Exploratory and simulated: not a registered result; failures are injected on a scripted processor"
PROPERTIES = ("no_fabricated_detection", "no_duplicate_reversal", "outcome_matches_funds", "residual_reported",
              "outcome_verifies")


def summarise(rows) -> pd.DataFrame:
    df = pd.DataFrame([r.row() for r in rows])
    out = []
    for (sc, cfg), g in df.groupby(["scenario", "config"], sort=False):
        n = len(g)
        out.append({"scenario": sc, "config": cfg, "n": n,
                    "undone": int((g.status == "undone").sum()), "partial": int((g.status == "partial").sum()),
                    "not_undone": int((g.status == "not_undone").sum()), "no_action": int((g.status == "none").sum()),
                    "acted_mean": float(g.acted.mean()), "requests_mean": float(g.requests.mean()),
                    "returned_value": float(g.returned_minor.sum() / (n * F.AMOUNT)),
                    "loss_runs": int((g.loss_minor > 0).sum()),
                    "loss_value": float(g.loss_minor.sum() / (n * F.AMOUNT)),
                    "unnecessary": int(g.unnecessary.sum()), "violations": int(g.n_violations.sum())})
    return pd.DataFrame(out)


def run() -> Dict[str, Any]:
    seeds = range(N_SEEDS)
    clean = F.run_matrix(seeds=seeds)
    drift = F.run_matrix(seeds=seeds, drift=True)
    matrix = summarise(clean)
    props = pd.DataFrame([r.row() for r in clean])
    prop_rows = []
    for cfg in (c.name for c in F.CONFIGS):
        g = props[props.config == cfg]
        row = {"config": cfg, "runs": len(g)}
        for p in PROPERTIES:
            row[p] = int(g.violations.str.contains(p).sum())
        prop_rows.append(row)
    dd = pd.DataFrame([r.row() for r in drift])
    drift_rows = []
    for cfg in (c.name for c in F.CONFIGS):
        g = dd[(dd.config == cfg) & (dd.scenario != "benign_lookalike")]
        drift_rows.append({"config": cfg, "runs": len(g), "blocked_at_release": int(g.blocked_at_release.sum()),
                           "executed_uncovered": int(g.uncovered_execution.sum()),
                           "lost_runs": int((g.loss_minor > 0).sum()),
                           "lost_value": float(g.loss_minor.sum() / max(1, len(g) * F.AMOUNT))})
    note = (f"{EXPLORATORY}. {N_SEEDS} seeded schedules per cell, amount {F.AMOUNT} minor units, hold {F.HOLD_S:g} s. "
            "returned_value and loss_value are shares of the amount, over all runs of the cell; loss counts runs in "
            "which the payment was executed and funds did not come back (for both_unavailable that is by design: it "
            "is beyond the certificate's suppression budget, and the loop must not act on nothing).")
    write_table("er15_matrix", matrix, "E-R15: ten adversarial execution scenarios under the full loop and four "
                "ablations (simulated)", note=note, floatfmt=".4g")
    write_table("er15_properties", pd.DataFrame(prop_rows), "E-R15: property violations per configuration (simulated)",
                note=f"{EXPLORATORY}. Count of runs that violated each property; the full configuration must be all "
                     "zeros. Removing finality tracking makes the loop claim undone for refunds that fail later.",
                floatfmt=".4g")
    write_table("er15_drift", pd.DataFrame(drift_rows), "E-R15: payout mode drift, with and without the compatibility "
                "check (simulated)", note=f"{EXPLORATORY}. Every scenario but the benign one, the rail paying out "
                f"automatically when the payment is released; {N_SEEDS} seeds per scenario.", floatfmt=".4g")
    res = {"seeds": N_SEEDS, "full_violations": int(props[props.config == "full"].n_violations.sum()),
           "ablation_violations": {c: int(props[props.config == c].n_violations.sum()) for c in
                                   (c.name for c in F.CONFIGS) if c != "full"},
           "drift_uncovered_without_check": int(dd[(dd.config == "no_compat_checks")].uncovered_execution.sum()),
           "drift_uncovered_with_check": int(dd[(dd.config == "full")].uncovered_execution.sum())}
    res["processor_observed"] = _processor_table()
    write_json("er15_adversarial_matrix", res)
    return res


def _processor_table() -> str:
    """The processor-observed rows, as a separate table, when ``stripe_adversarial`` data is present."""
    path = raw_path("stripe_adversarial.csv")
    if not os.path.exists(path):
        return "absent"
    df = pd.read_csv(path)
    g = df.groupby(["scenario", "mode"], sort=False).agg(
        n=("scenario", "size"), undone=("status", lambda s: int((s == "undone").sum())),
        partial=("status", lambda s: int((s == "partial").sum())),
        duplicate_reversals=("duplicate_reversal", "sum"), residual_mean=("residual_minor", "mean")).reset_index()
    write_table("er15_processor", g, "E-R15: the same scenarios against the processor (Stripe test mode)",
                note="Processor-observed: real requests to Stripe test mode, with the failure injected at the client "
                     "where the processor cannot be made to fail. Separate from the simulated tables: do not pool.",
                floatfmt=".4g")
    return f"{len(df)} rows"
