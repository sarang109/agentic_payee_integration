"""E-R1: post-authorization actions in Stripe test mode.

Per action: trials, successes, success rate, one-sided Clopper-Pearson lower
bound (T5) at delta = 0.05, API latency quantiles over successful trials,
settle-time quantiles (time to the final state by polling), final states, and
for transfer reversals the edge-case outcomes. The asynchronous-failure card
row counts refunds that first reported a non-failed state and later failed.
Test-mode trials certify the sandbox, not production rails.

Finality horizon (Lemma F input): for actions whose first report differs from
the final state (refund_async_ok pending -> succeeded, refund_async_fail
succeeded -> failed), the p50, p90 and max time from the first report to the
final state over the trials that reached it; trials that hit the polling
timeout are counted apart (``finality_timeouts``), not in the quantiles.
``provisional_success_then_failed`` counts refunds whose first report was
`succeeded` and whose final state is `failed`; its rate is over the trials
whose first report was `succeeded`.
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


def finality(df: pd.DataFrame) -> dict:
    """Finality statistics for an action that records first and final states, or {} if it does not."""
    if not {"first_state", "final_state", "settle_s"} <= set(df.columns):
        return {}
    first, final = df["first_state"].astype(str), df["final_state"].astype(str)
    timeout = final.str.startswith("timeout:")
    changed = (first != final) & ~timeout & df["first_state"].notna()
    settle = pd.to_numeric(df.loc[changed, "settle_s"], errors="coerce").dropna()
    q = quantiles(settle, qs=(0.5, 0.9)) if len(settle) else None
    provisional = first == "succeeded"
    then_failed = int((provisional & (final == "failed")).sum())
    return {"horizon": {"p50": q["p50"], "p90": q["p90"], "max": q["max"]} if q else None,
            "changed": int(changed.sum()), "timeouts": int(timeout.sum()),
            "provisional": int(provisional.sum()), "provisional_then_failed": then_failed,
            "provisional_rate": then_failed / int(provisional.sum()) if provisional.any() else None}


def run() -> dict:
    present = [a for a in ACTIONS if os.path.exists(os.path.join(RAW, f"stripe_{a}.csv"))]
    if not present:
        raise Skip("missing measured input: results/paper2/raw/stripe_<action>.csv "
                   "(experiments.measure.stripe_actions)")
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
        fin = finality(df)
        if fin:
            h = fin["horizon"]
            row.update({"finality_horizon_p50_s": h and h["p50"], "finality_horizon_p90_s": h and h["p90"],
                        "finality_horizon_max_s": h and h["max"],
                        "finality_horizon_s": f"p50 {h['p50']:.1f} / p90 {h['p90']:.1f} / max {h['max']:.1f}"
                        if h else None,
                        "finality_timeouts": fin["timeouts"],
                        "provisional_success_then_failed": fin["provisional_then_failed"],
                        "provisional_success_then_failed_rate": fin["provisional_rate"]})
        if a == "payout_cancel" and states and set(states) <= {"not-exercisable", "cancel-refused"}:
            row["note"] = "not exercisable in test mode: documented-only row"
        edges = [c for c in df.columns if c.startswith("edge_")]
        for c in edges:
            row[c] = "; ".join(f"{v}: {n_}" for v, n_ in df[c].fillna("not run").map(_outcome).value_counts().items())
        if "settle_method" in df:
            row["settle_method"] = "; ".join(sorted(df["settle_method"].dropna().unique()))
        rows.append(row)
        detail[a] = {"n": n, "successes": k, "latency": lat, "settle": settle, "final_states": states,
                     "finality_horizon_s": fin.get("horizon")}
        if fin:
            detail[a].update({"finality_timeouts": fin["timeouts"],
                              "provisional_success_then_failed": {"count": fin["provisional_then_failed"],
                                                                  "rate": fin["provisional_rate"],
                                                                  "provisional_successes": fin["provisional"]}})
    t = pd.DataFrame(rows)
    write_table("er1_actions", t, "E-R1: post-authorization actions in Stripe test mode",
                note="Clopper-Pearson one-sided lower bound at 95% (T5). Latency over successful trials; "
                     "settle time by polling the object. finality_horizon_*: first report to final state over "
                     "trials that reached it (blank for actions that do not change state after the first report); "
                     "provisional_success_then_failed: first report `succeeded`, final state `failed`. "
                     "The finality_horizon_* and provisional_success_then_failed* columns are exploratory (Amendment "
                     "2, A7); the other columns are as registered. "
                     "Test mode certifies the sandbox, not production rails.")
    write_json("er1_actions", detail)
    return {"actions": present}
