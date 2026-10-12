"""E-R1: post-authorization actions in Stripe test mode.

Per action: trials, successes, success rate, one-sided Clopper-Pearson lower
bound (T5) at delta = 0.05, API latency quantiles over successful trials,
settle-time quantiles (time to the final state by polling), final states, and
for transfer reversals the edge-case outcomes. The asynchronous-failure card
row counts refunds that first reported a non-failed state and later failed.
Test-mode trials certify the sandbox, not production rails.
"""

from __future__ import annotations

import os
import re

import pandas as pd

from meridian.rws.certify import cp_lower

from .common import RAW, Skip, quantiles, write_json, write_table

ACTIONS = ("void", "refund", "refund_async_ok", "refund_async_fail", "transfer_reversal", "payout_cancel")
DELTA = 0.05


_STRIPE_ID = re.compile(r"\b(?:tr|trr|po|pi|ch|re|acct|py)_[A-Za-z0-9]+")


def _outcome(text: str) -> str:
    """Edge-case outcome with Stripe object ids replaced, so equal outcomes count together."""
    return _STRIPE_ID.sub("<id>", str(text))


def _ok(df):
    return df["ok"].astype(str).str.lower().isin(["true", "1"]) if "ok" in df else pd.Series(False, index=df.index)


def run() -> dict:
    present = [a for a in ACTIONS if os.path.exists(os.path.join(RAW, f"stripe_{a}.csv"))]
    if not present:
        raise Skip("missing measured input: results/paper2/raw/stripe_<action>.csv (experiments.measure.stripe_actions)")
    rows, detail = [], {}
    for a in present:
        df = pd.read_csv(os.path.join(RAW, f"stripe_{a}.csv"))
        ok = _ok(df)
        n, k = len(df), int(ok.sum())
        lat = quantiles(df.loc[ok, "latency_s"]) if "latency_s" in df else {}
        settle = quantiles(df.loc[ok, "settle_s"]) if "settle_s" in df else {}
        states = df["final_state"].value_counts().to_dict() if "final_state" in df else {}
        row = {"action": a, "n": n, "successes": k, "rate": k / n if n else float("nan"),
               "cp_lower_95": cp_lower(k, n, DELTA), "latency_p50_s": lat.get("p50"), "latency_p90_s": lat.get("p90"),
               "latency_p99_s": lat.get("p99"), "settle_p50_s": settle.get("p50"), "settle_p90_s": settle.get("p90"),
               "final_states": "; ".join(f"{s}: {c}" for s, c in sorted(states.items()))}
        if a == "refund_async_fail" and {"first_state", "final_state"} <= set(df.columns):
            row["reported_then_failed"] = int(((df["first_state"] != "failed") & (df["final_state"] == "failed")).sum())
        if a == "payout_cancel" and states and set(states) <= {"not-exercisable", "cancel-refused"}:
            row["note"] = "not exercisable in test mode: documented-only row"
        edges = [c for c in df.columns if c.startswith("edge_")]
        for c in edges:
            row[c] = "; ".join(f"{v}: {n_}" for v, n_ in df[c].fillna("not run").map(_outcome).value_counts().items())
        if "settle_method" in df:
            row["settle_method"] = "; ".join(sorted(df["settle_method"].dropna().unique()))
        rows.append(row)
        detail[a] = {"n": n, "successes": k, "latency": lat, "settle": settle, "final_states": states}
    t = pd.DataFrame(rows)
    write_table("er1_actions", t, "E-R1: post-authorization actions in Stripe test mode",
                note="Clopper-Pearson one-sided lower bound at 95% (T5). Latency over successful trials; "
                     "settle time by polling the object. Test mode certifies the sandbox, not production rails.")
    write_json("er1_actions", detail)
    return {"actions": present}
