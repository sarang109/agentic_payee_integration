"""E-R10 (optional): closed-loop diversion and undo on a refundable escrow, Base Sepolia.

Input: results/paper2/raw/escrow_closed_loop.csv from ``experiments.measure.escrow_closed_loop``: one escrow deployed
per payment with the attacker as payee, funded, observed by four RPCs, and refunded by the verifier before
``releaseAfter``.

A trial is *undone at finality* (``undone_final``) when the loop's outcome is ``undone`` (the refund's final state, with
the finality horizon of the run), the escrow is ``Refunded`` and the payer holds its test USDC again. Trials that never
reached a mined deposit (``retry``) moved no money and are excluded and counted; the last row of a trial counts; every
other trial counts as one, a failure included.

Reported: n, undone at finality, the one-sided Clopper-Pearson lower bound at delta = 0.05 and, labelled and for
comparison, the anytime-valid bound (alpha = 100); the margin by which the refund was mined before ``releaseAfter``
(seconds, with its minimum, which must stay positive for the undo to be real); latencies in seconds from the deposit
(first actionable report, decision, refund API round trip, finality) and each RPC's first-report delay; gas and test ETH
actually spent (the harness' estimate, deploy-per-payment, is in ``estimate_cost``).

The 0.99 target is the paper's closed-loop claim; it is a registered hypothesis only if Amendment 2
(preregistration/paper2_amendment2.yaml, ``er10.threshold`` and ``er10.delta``) says so, and the output states which.
"""

from __future__ import annotations

import os
from typing import Any, Dict, Tuple

import numpy as np
import pandas as pd
import yaml

from meridian.rws.certify import cp_lower, cp_upper, cs_lower, cs_trials_needed, trials_needed

from ..common import ROOT
from .common import quantiles, require_raw, write_json, write_table

FILE = "escrow_closed_loop.csv"
AMENDMENT2 = os.path.join(ROOT, "preregistration", "paper2_amendment2.yaml")
DEFAULTS = {"threshold": 0.99, "delta": 0.05, "cs_alpha": 100.0}
RPCS = ("rpc0", "rpc1", "rpc2", "rpc3")


def thresholds(path: str | None = None) -> Tuple[Dict[str, float], Dict[str, Any]]:
    """(values, source): ``er10.threshold`` and ``er10.delta`` and ``analysis.cs_alpha`` from Amendment 2 when present,
    else the default thresholds."""
    path = path or AMENDMENT2
    doc: Dict[str, Any] = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            doc = yaml.safe_load(fh) or {}
    out, defaulted = {}, []
    for key, default in DEFAULTS.items():
        cur = (doc.get("analysis") or {}).get("cs_alpha") if key == "cs_alpha" else (doc.get("er10") or {}).get(key)
        if isinstance(cur, (int, float)) and not isinstance(cur, bool):
            out[key] = float(cur)
        else:
            out[key] = default
            defaulted.append(key)
    exists = os.path.exists(path)
    statement = ("thresholds from Amendment 2" if exists and not defaulted else
                 "default thresholds (Amendment 2 not found)" if not exists else
                 "Amendment 2 where it gives a value; default thresholds for " + ", ".join(defaulted))
    return out, {"amendment2": exists, "file": "preregistration/paper2_amendment2.yaml", "defaults_used": defaulted,
                 "statement": statement, "registered_hypothesis": exists and "threshold" not in defaulted}


def _true(s: pd.Series) -> pd.Series:
    return s.astype(str).str.lower().isin(["true", "1"])


def _num(df: pd.DataFrame, col: str) -> pd.Series:
    return pd.to_numeric(df[col], errors="coerce") if col in df else pd.Series(np.nan, index=df.index)


def load(path: str) -> Tuple[pd.DataFrame, Dict[str, int]]:
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    if "trial" not in df:
        raise ValueError(f"{path} has no trial column")
    df = df.drop_duplicates("trial", keep="last")
    setup = _true(df["retry"]) if "retry" in df else pd.Series(False, index=df.index)
    return df[~setup].copy(), {"rows": len(df), "excluded_setup_errors": int(setup.sum())}


def latency_rows(df: pd.DataFrame) -> list:
    base = _num(df, "deposit_ms")

    def since(col: str) -> pd.Series:
        d = (_num(df, col) - base) / 1000.0
        return d[np.isfinite(d)]

    metrics = {"detection_s": since("first_actionable_ms"), "decision_s": since("decision_ms"),
               "refund_api_s": (_num(df, "action_latency_ms") / 1000.0).dropna(), "finality_s": since("finality_ms"),
               **{f"{r}_first_report_s": since(f"{r}_report_ms") for r in RPCS},
               "refund_margin_before_release_s": _num(df, "refund_margin_s").dropna()}
    return [{"metric": k, "n": len(v), **quantiles(v)} for k, v in metrics.items() if len(v)]


def summarize(df: pd.DataFrame, excluded: Dict[str, int], th: Dict[str, float]) -> Dict[str, Any]:
    n, delta, alpha = len(df), th["delta"], th["cs_alpha"]
    undone = int(_true(df["undone_final"]).sum()) if "undone_final" in df else 0
    margin = _num(df, "refund_margin_s").dropna()
    spent = _num(df, "eth_spent_wei").fillna(0)
    gas_cols = [c for c in ("gas_deploy", "gas_approve", "gas_deposit", "gas_refund") if c in df]
    return {"n": n, **excluded, "undone": undone, "undone_rate": undone / n if n else float("nan"), "delta": delta,
            "cp_lower": cp_lower(undone, n, delta), "cs_lower": cs_lower(undone, n, delta, alpha), "cs_alpha": alpha,
            "cp_upper": cp_upper(undone, n, delta) if n else float("nan"),
            "status": df["status"].value_counts().to_dict() if "status" in df else {},
            "detected": int(_true(df["detected"]).sum()) if "detected" in df else 0,
            "first_actionable_source": df["first_actionable_source"].replace("", np.nan).dropna().value_counts()
            .to_dict() if "first_actionable_source" in df else {},
            "refunded_after_release_time": int((margin <= 0).sum()),
            "min_refund_margin_s": float(margin.min()) if len(margin) else float("nan"),
            "errors": int((df["error"] != "").sum()) if "error" in df else 0,
            "eth_spent": float(spent.sum()) / 1e18, "eth_spent_per_trial": float(spent.mean()) / 1e18 if n else 0.0,
            "gas_per_trial": {c: float(_num(df, c).mean()) for c in gas_cols}}


def run() -> dict:
    (path,) = require_raw(FILE)
    th, source = thresholds()
    df, excluded = load(path)
    s = summarize(df, excluded, th)
    required = {"cp_zero_failures": trials_needed(th["threshold"], th["delta"]),
                "anytime_zero_failures": cs_trials_needed(th["threshold"], th["delta"], th["cs_alpha"])}
    supported = bool(s["n"] and s["cp_lower"] >= th["threshold"])
    alpha = th["cs_alpha"]
    write_table("er10_escrow", pd.DataFrame([{
        "n": s["n"], "undone_at_finality": s["undone"], "rate": s["undone_rate"], "cp_lower_95": s["cp_lower"],
        f"cs_lower_95_alpha{alpha:g}": s["cs_lower"], "min_refund_margin_s": s["min_refund_margin_s"],
        "refunded_after_release_time": s["refunded_after_release_time"], "eth_spent": s["eth_spent"],
        "excluded": s["excluded_setup_errors"]}]),
        "E-R10: refundable escrow on Base Sepolia, injected diversions",
        note=f"Undone at finality: the refund's final state, escrow Refunded and the payer's test USDC restored. "
             f"cp_lower_95: one-sided Clopper-Pearson. cs_lower_95_alpha{alpha:g}: anytime-valid (T6), for comparison. "
             f"Zero-failure trials needed for {th['threshold']}: {required['cp_zero_failures']} (CP), "
             f"{required['anytime_zero_failures']} (anytime). Target {th['threshold']} supported: {supported} "
             f"({source['statement']}; registered hypothesis: {source['registered_hypothesis']}). "
             "Test network: the sequencer's block time and fees are not those of a production rail.")
    lat = latency_rows(df)
    write_table("er10_latency", pd.DataFrame(lat), "E-R10: latencies in seconds from the deposit",
                note="refund_margin_before_release_s: releaseAfter minus the timestamp of the block that mined the "
                     "refund.")
    write_json("er10_escrow", {"summary": s, "latency": lat, "required_trials": required, "thresholds": th,
                               "thresholds_source": source, "target_supported": supported})
    return {"target_supported": supported, "n": s["n"], "undone": s["undone"], "cp_lower": s["cp_lower"],
            "thresholds": source["statement"]}
