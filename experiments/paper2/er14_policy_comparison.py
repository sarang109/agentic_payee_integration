"""E-R14: matched-control hold policies (exploratory until Amendment 3 registers the comparison).

The registered E-R8 compared a held route with an unheld one. Here every policy has the same control (manual payouts,
the same two observers, the same permissions) and differs only in how long it holds and what it claims:

    fixed       the least grid value (1 s to 1 day) whose recovery on the development data meets the target
    empirical   the development data's own target quantile of the time to a final undo
    meridian-r  ``plan_hold_with_finality`` with the certified lower bound, timing with f = 1 observer suppressed
    oracle      holds exactly as long as each diversion needs (reference, not executable)

Parameters are frozen on development data (``policies.freeze``; the digests are in the output) and scored on evaluation
data under adversary scenarios (nominal; the fastest observer suppressed; every report delayed; every observer silent).

Data. The development and evaluation data are the registered E-R8 ``meridian`` arm, whose detection is assisted (the
harness hands the observers the transfer): its timing is optimistic and is used here only to show how the policies
differ. Two evaluation sets are reported and labelled. *Held-out half*: freeze on the first half of the trials, score
the second (the development half is too small for MERIDIAN-R's certificate to reach 0.99, so it refuses; that is the
evidence rule, not a defect). *Resubstitution*: freeze on all trials and score a resample of the same trials under the
stress scenarios; nominal rows of this set are optimistic by construction and only the contrast between policies under
suppression and delay is informative. The registered comparison needs new data from independent discovery and the
real hold game (``experiments/measure/stripe_policy_compare.py``), and is part of Amendment 3.

Payment sizes are an assumed mix (70% 10.00, 25% 100.00, 5% 1,000.00), applied cyclically to the trials, so the
holding cost is amount-weighted; the delay cost is the planner's default of 2% of the amount per hour. Benign payments
(the registered benign arm) are held for the policy's hold and counted for false undo actions.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from meridian.rws import policies as P

from .common import QUICK, SEED, Skip, raw_path, require_raw, write_json, write_table

TARGET = 0.99
DELTA = 0.05
AMOUNT_CYCLE = tuple([1_000] * 14 + [10_000] * 5 + [100_000])          # 70% / 25% / 5%
DELAYS = (0.0, 1.0, 2.0, 5.0, 10.0, 30.0)
SCENARIOS = (P.NOMINAL, P.Scenario("suppress-fastest", suppress_fastest=1), P.Scenario("delay-5s", delay_s=5.0),
             P.Scenario("silent", silent=True))
N_RESAMPLE = 2000
EXPLORATORY = "Exploratory: not a registered result; see the module notes for the data used"


def observations(path: str) -> List[P.Observation]:
    """The diversions of an E-R8 style CSV as policy observations (seconds since the diversion). Rows that never made
    a transfer (``retry``) are dropped; a blank report time is an observer that never reported."""
    df = pd.read_csv(path)
    df = df[df["retry"].astype(str) != "True"].reset_index(drop=True)
    cols = [c for c in df.columns if c.endswith("_report_ms")]
    out: List[P.Observation] = []
    for i, r in df.iterrows():
        t0 = r["transfer_ms"]
        reports = tuple((c[:-10], (float(r[c]) - float(t0)) / 1000.0 if pd.notna(r[c]) else P.INF) for c in cols
                        if pd.notna(r[c]) or c in ("events_report_ms",))
        if pd.isna(r["action_latency_ms"]):
            reports = tuple((n, P.INF) for n, _ in reports)
            dec = act = 0.0
        else:
            dec = max(0.0, (float(r["decision_ms"]) - float(r["first_actionable_ms"])) / 1000.0)
            act = float(r["action_latency_ms"]) / 1000.0
        ok = str(r.get("undone_final")) == "True"
        out.append(P.Observation(AMOUNT_CYCLE[i % len(AMOUNT_CYCLE)], reports, dec, act, 0.0, ok))
    return out


def _resample(events: List[P.Observation], n: int, seed: int) -> List[P.Observation]:
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(events), size=n)
    return [events[i] for i in idx]


def _rows(frozen: P.Frozen, eval_events: List[P.Observation], eval_set: str, scenarios, n_oracle: bool = True):
    rows = []
    pols = list(frozen.policies)
    for sc in scenarios:
        for pol in pols + ([P.OracleReplay(sc)] if n_oracle else []):
            m = P.evaluate(pol, eval_events, sc, target=TARGET, delta=DELTA)
            rows.append({"eval_set": eval_set, **m.row()})
    return rows


def analyse() -> Dict[str, Any]:
    (meridian_csv, benign_csv) = require_raw("stripe_closed_loop_meridian.csv", "stripe_closed_loop_benign.csv")
    events = observations(meridian_csv)
    if len(events) < 20:
        raise Skip("too few diversions for a development/evaluation split")
    n_mc = 5_000 if QUICK else 50_000
    half = len(events) // 2
    dev_a, eval_a = events[:half], events[half:]
    fz_a = P.freeze(dev_a, TARGET, n_mc=n_mc, seed=SEED)
    fz_b = P.freeze(events, TARGET, n_mc=n_mc, seed=SEED)
    res_b = _resample(events, N_RESAMPLE, SEED)
    rows = _rows(fz_a, eval_a, "held-out half", SCENARIOS) + _rows(fz_b, res_b, "resubstitution", SCENARIOS)
    comparison = pd.DataFrame(rows)
    frozen_rows = []
    for label, fz, dev in (("first half", fz_a, dev_a), ("all trials", fz_b, events)):
        for p in fz.policies:
            amounts = sorted(set(AMOUNT_CYCLE))
            holds = {a: p.hold_s(a) for a in amounts}
            frozen_rows.append({"frozen_on": label, "n_dev": len(dev), "policy": p.name, "digest": fz.digest[:16],
                                "hold_s_10.00": holds[1_000], "hold_s_100.00": holds[10_000],
                                "hold_s_1000.00": holds[100_000],
                                "refusal": getattr(p, "refusal", lambda a: "")(1_000) if holds[1_000] is None else ""})
    ben = pd.read_csv(benign_csv)
    ben = ben[ben["retry"].astype(str) != "True"].reset_index(drop=True)
    false_actions = int((ben["false_action"].astype(str) == "True").sum())
    ben_amounts = [AMOUNT_CYCLE[i % len(AMOUNT_CYCLE)] for i in range(len(ben))]
    benign = pd.DataFrame([P.benign_cost(p, ben_amounts, false_actions) for p in fz_b.policies])
    curve = []
    for d in DELAYS:
        sc = P.Scenario(f"delay-{d:g}s", delay_s=d)
        for p in fz_b.policies:
            m = P.evaluate(p, res_b, sc, target=TARGET, delta=DELTA)
            curve.append({"delay_s": d, "policy": p.name, "recovered_value": m.recovered_value,
                          "mean_hold_s": m.mean_hold_s, "late": m.late})
    holds = {p.name: {str(amt): p.hold_s(amt) for amt in sorted(set(AMOUNT_CYCLE))} for p in fz_b.policies}
    return {"holds": holds, "comparison": comparison, "frozen": pd.DataFrame(frozen_rows), "benign": benign,
            "curve": pd.DataFrame(curve), "digests": {"first_half": fz_a.digest, "all": fz_b.digest},
            "n": len(events), "n_benign": len(ben), "false_actions": false_actions, "n_mc": n_mc}


def run() -> Dict[str, Any]:
    a = analyse()
    cols = ["eval_set", "scenario", "policy", "n", "refused", "recovered", "late", "unresolved", "action_failed",
            "recovered_value", "residual_value", "mean_hold_s", "holding_cost", "recovery_lo", "claim",
            "claim_unsupported", "claim_refuted"]
    note = (f"{EXPLORATORY}. Target {TARGET}, delta {DELTA}; recovery_lo is the one-sided Clopper-Pearson lower bound "
            "of the recovery count; claim is the reversibility the policy asserts at its hold (blank: none, or it "
            "refused); unsupported: claim >= target but recovery_lo < target; refuted: recovery_hi < target. Holds "
            "and costs are value-weighted; the oracle is a non-executable reference. Held-out half: "
            f"{a['n'] - a['n'] // 2} trials scored; resubstitution: {N_RESAMPLE} resampled trials. "
            f"Monte Carlo draws {a['n_mc']}, seed {SEED}.")
    write_table("er14_comparison", a["comparison"][cols], "E-R14: matched-control hold policies under adversary "
                "scenarios", note=note, floatfmt=".4g")
    write_table("er14_frozen", a["frozen"], "E-R14: parameters frozen on development data",
                note=f"{EXPLORATORY}. The digest covers the development data and every policy parameter; "
                     "the registered comparison pins it in Amendment 3. hold_s_<amount> is the policy's hold for a "
                     "payment of that size; a blank hold with a refusal is a route the policy declines.")
    write_table("er14_benign", a["benign"], "E-R14: cost of each policy on payments that were never attacked",
                note=f"{EXPLORATORY}. {a['n_benign']} benign payments of the registered benign arm, every one held "
                     f"for the policy's hold; false undo actions observed: {a['false_actions']}.", floatfmt=".4g")
    write_table("er14_delay_curve", a["curve"], "E-R14 (exploratory): recovered value as every report is delayed",
                note=f"{EXPLORATORY}. Resubstitution set, policies frozen on all trials.", supplement=True,
                floatfmt=".4g")
    write_json("er14_policies", {"digests": a["digests"], "target": TARGET, "delta": DELTA, "n_trials": a["n"],
                                 "exploratory": True, "holds": a["holds"]})
    comp = a["comparison"]
    return {"n": a["n"], "digests": {k: v[:16] for k, v in a["digests"].items()},
            "unsupported_claims": int(comp["claim_unsupported"].sum()),
            "refuted_claims": int(comp["claim_refuted"].sum())}
