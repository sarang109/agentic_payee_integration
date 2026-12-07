"""E-R8: closed-loop diversion and undo in Stripe test mode (H14, H15, H18).

Input: the three CSVs of ``experiments.measure.stripe_closed_loop`` (results/paper2/raw/stripe_closed_loop_<arm>.csv).
An injected diversion (arms ``meridian`` and ``no_hold``) is detected by real observers and undone by MERIDIAN-R's
undo loop; ``benign`` payments are observed under the same loop to count false undo actions.

A trial is *undone at finality* (``undone_final``) when the loop's outcome is ``undone`` (the action's final state, not
its first report: Lemma F) and the funds are back under the platform's control (the transfer fully reversed and no
payout of it out). Trials that failed before any transfer was made (``retry``) moved no money and are excluded and
counted; for the ``no_hold`` arm a trial whose injected payout was refused never ran the onward hop and is excluded and
counted too (as in E-R2). The last row of a trial counts. Every other trial counts as one, a failure included.

Per arm: n, undone at finality, the one-sided Clopper-Pearson lower bound at delta = 0.05 (T5) and, for comparison and
labelled, the anytime-valid lower bound (T6, Beta(alpha, 1) mixture, alpha = 100). The benign arm reports the false
undo actions (an action taken, or any part of the transfer reversed) with the Clopper-Pearson upper bound. Latencies in
seconds: diversion to the first actionable report (detection), to the decision, the action's API round trip, and
diversion to finality; plus each observer's first-report delay.

Hypotheses with the thresholds of Amendment 2 (preregistration/paper2_amendment2.yaml) when that file exists, else the
the default thresholds, and the output says which:
    H14  meridian arm, CP lower bound >= 0.99         (hypotheses.H14.threshold, hypotheses.H14.delta)
    H15  no_hold arm, undone at finality <= 0.05      (hypotheses.H15.threshold)
    H18  benign arm, false-undo CP upper bound <= 0.01 (hypotheses.H18.threshold, hypotheses.H18.delta)
    analysis.cs_alpha                                 mixing parameter of the anytime-valid comparison (default 100)

The registered verdicts above are descriptive for H15: ``undone_rate <= threshold`` (0 of 50 is a rate of 0). A
confidence statement is stricter, and is reported next to them in ``er8_confidence`` and never in place of them:
``confidence_supported`` is true when the one-sided Clopper-Pearson upper bound is at most the threshold. For H15 with
0 of 50 that bound is 5.82%, above 5%, so the registered result stands and the confidence criterion is not met by this
sample; a zero-failure sample needs 59 trials (``required_trials_for_confidence``), and Amendment 3 proposes a separate
confirmation. H14 and H18 are confidence criteria already. ``er8_groups`` reports each (account configuration, period)
group separately, with a conservative combined statement and a heterogeneity diagnostic that is never used to merge
groups; the registered data predate those columns and form one unlabelled group.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import yaml

from meridian.rws.certify import (cp_lower, cp_upper, cs_lower, cs_trials_needed, group_bounds, trials_needed,
                                  POOLING_ASSUMPTIONS)

from ..common import ROOT
from .common import quantiles, require_raw, write_json, write_table

ARMS = ("meridian", "no_hold", "benign")
FILES = {arm: f"stripe_closed_loop_{arm}.csv" for arm in ARMS}
AMENDMENT2 = os.path.join(ROOT, "preregistration", "paper2_amendment2.yaml")
DEFAULTS = {"H14.threshold": 0.99, "H14.delta": 0.05, "H15.threshold": 0.05, "H18.threshold": 0.01,
            "H18.delta": 0.05, "cs_alpha": 100.0}
ONWARD = ("pending", "in_transit", "paid")       # a payout in one of these states has left the platform
ANYTIME = "anytime-valid (T6, Beta(alpha, 1) mixture), for comparison"


def thresholds(path: Optional[str] = None) -> Tuple[Dict[str, float], Dict[str, Any]]:
    """(values, source). Each value comes from Amendment 2 when the file has it, else the built-in default; the source
    names the file and lists the keys that fell back."""
    path = path or AMENDMENT2
    doc: Dict[str, Any] = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            doc = yaml.safe_load(fh) or {}
    out, defaulted = {}, []
    for key, default in DEFAULTS.items():
        cur: Any = doc.get("analysis", {}).get("cs_alpha") if key == "cs_alpha" else \
            ((doc.get("hypotheses") or {}).get(key.split(".")[0]) or {}).get(key.split(".")[1])
        if isinstance(cur, (int, float)) and not isinstance(cur, bool):
            out[key] = float(cur)
        else:
            out[key] = default
            defaulted.append(key)
    source = {"amendment2": os.path.exists(path), "file": "preregistration/paper2_amendment2.yaml",
              "defaults_used": defaulted,
              "statement": ("thresholds from Amendment 2" if os.path.exists(path) and not defaulted else
                            "default thresholds (Amendment 2 not found)" if not os.path.exists(path) else
                            "Amendment 2 where it gives a value; default thresholds for " + ", ".join(defaulted))}
    return out, source


def _true(s: pd.Series) -> pd.Series:
    return s.astype(str).str.lower().isin(["true", "1"])


def _num(df: pd.DataFrame, col: str) -> pd.Series:
    return pd.to_numeric(df[col], errors="coerce") if col in df else pd.Series(np.nan, index=df.index)


def load_arm(path: str, arm: str) -> Tuple[pd.DataFrame, Dict[str, int]]:
    """The trials that count (last row per trial) and how many were excluded and why."""
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    if "trial" not in df:
        raise ValueError(f"{path} has no trial column")
    df = df.drop_duplicates("trial", keep="last")
    setup = _true(df["retry"]) if "retry" in df else pd.Series(False, index=df.index)
    invalid = pd.Series(False, index=df.index)
    if arm == "no_hold":
        invalid = ~setup & ~df["payout_state"].isin(ONWARD) if "payout_state" in df else ~setup
    keep = df[~setup & ~invalid].copy()
    return keep, {"rows": len(df), "excluded_setup_errors": int(setup.sum()), "excluded_invalid": int(invalid.sum())}


def _lat(df: pd.DataFrame, end: str, start: str = "transfer_ms") -> Optional[pd.Series]:
    if end not in df:
        return None
    d = (_num(df, end) - _num(df, start)) / 1000.0
    return d[np.isfinite(d)]


def latency_rows(df: pd.DataFrame, arm: str) -> List[Dict[str, Any]]:
    """Latency quantiles in seconds for the metrics that exist in the arm."""
    metrics = {
        "detection_s": _lat(df, "first_actionable_ms"),
        "decision_s": _lat(df, "decision_ms"),
        "action_api_s": (_num(df, "action_latency_ms") / 1000.0).dropna() if "action_latency_ms" in df else None,
        "finality_s": _lat(df, "finality_ms"),
        "finality_after_action_s": ((_num(df, "finality_ms") - _num(df, "action_ms")) / 1000.0).dropna()
        if "action_ms" in df else None,
        "events_first_report_s": _lat(df, "events_report_ms"),
        "object_first_report_s": _lat(df, "object_report_ms"),
    }
    rows = []
    for name, series in metrics.items():
        if series is None or not len(series):
            continue
        rows.append({"arm": arm, "metric": name, "n": len(series), **quantiles(series)})
    return rows


def summarize(df: pd.DataFrame, arm: str, excluded: Dict[str, int], th: Dict[str, float]) -> Dict[str, Any]:
    n = len(df)
    delta, alpha = th["H14.delta"], th["cs_alpha"]
    status = df["status"].value_counts().to_dict() if "status" in df else {}
    out: Dict[str, Any] = {"arm": arm, "n": n, **excluded, "status": status,
                           "detected": int(_true(df["detected"]).sum()) if "detected" in df else 0,
                           "first_actionable_source": df["first_actionable_source"].replace("", np.nan).dropna()
                           .value_counts().to_dict() if "first_actionable_source" in df else {},
                           "fallback_used": int(_true(df["fallback_used"]).sum()) if "fallback_used" in df else 0,
                           "errors": int((df["error"] != "").sum()) if "error" in df else 0}
    if arm == "benign":
        false = int(_true(df["false_action"]).sum()) if "false_action" in df else 0
        d = th["H18.delta"]
        out.update(false_undo=false, false_undo_rate=false / n if n else float("nan"), delta=d,
                   false_undo_cp_upper=cp_upper(false, n, d) if n else float("nan"),
                   required_n_for_threshold=trials_needed(1.0 - th["H18.threshold"], d))
        return out
    undone = int(_true(df["undone_final"]).sum()) if "undone_final" in df else 0
    out.update(undone=undone, undone_rate=undone / n if n else float("nan"), delta=delta,
               cp_lower=cp_lower(undone, n, delta), cs_lower=cs_lower(undone, n, delta, alpha), cs_alpha=alpha,
               cp_upper=cp_upper(undone, n, delta) if n else float("nan"),
               loop_undone=int((df["status"] == "undone").sum()) if "status" in df else 0,
               undone_but_funds_out=int(((df["status"] == "undone") & ~_true(df["undone_final"])).sum())
               if {"status", "undone_final"} <= set(df) else 0,
               fallback_undone=int((_true(df["fallback_used"]) & _true(df["undone_final"])).sum())
               if {"fallback_used", "undone_final"} <= set(df) else 0)
    return out


def verdicts(summ: Dict[str, Dict[str, Any]], th: Dict[str, float], source: Dict[str, Any]) -> Dict[str, Any]:
    m, h, b = summ["meridian"], summ["no_hold"], summ["benign"]
    note = source["statement"]
    return {
        "H14": {"statement": f"meridian arm: CP lower bound at {1 - m['delta']:.0%} on undo at finality >= "
                             f"{th['H14.threshold']}", "n": m["n"], "undone": m["undone"], "cp_lower": m["cp_lower"],
                "supported": bool(m["n"] and m["cp_lower"] >= th["H14.threshold"]), "thresholds": note},
        "H15": {"statement": f"no_hold arm: undone at finality <= {th['H15.threshold']}", "n": h["n"],
                "undone": h["undone"], "undone_rate": h["undone_rate"], "cp_upper": h["cp_upper"],
                "supported": bool(h["n"] and h["undone_rate"] <= th["H15.threshold"]), "thresholds": note},
        "H18": {"statement": f"benign arm: false-undo CP upper bound at {1 - b['delta']:.0%} <= {th['H18.threshold']}",
                "n": b["n"], "false_undo": b["false_undo"], "cp_upper": b["false_undo_cp_upper"],
                "supported": bool(b["n"] and b["false_undo_cp_upper"] <= th["H18.threshold"]), "thresholds": note}}


def confidence_verdicts(summ: Dict[str, Dict[str, Any]], th: Dict[str, float]) -> Dict[str, Any]:
    """The confidence version of each hypothesis next to the registered one: H14 CP lower >= threshold (as registered),
    H15 CP upper <= threshold (the registered test is on the rate), H18 CP upper <= threshold (as registered)."""
    m, h, b = summ["meridian"], summ["no_hold"], summ["benign"]
    d15 = h["delta"]
    need = next((n for n in range(1, 10_000) if cp_upper(0, n, d15) <= th["H15.threshold"]), None)
    return {
        "H14": {"criterion": "cp_lower >= threshold", "cp_lower": m["cp_lower"],
                "confidence_supported": bool(m["n"] and m["cp_lower"] >= th["H14.threshold"]),
                "registered_supported": bool(m["n"] and m["cp_lower"] >= th["H14.threshold"])},
        "H15": {"criterion": "cp_upper <= threshold", "n": h["n"], "undone": h["undone"], "cp_upper": h["cp_upper"],
                "threshold": th["H15.threshold"], "delta": d15,
                "confidence_supported": bool(h["n"] and h["cp_upper"] <= th["H15.threshold"]),
                "registered_supported": bool(h["n"] and h["undone_rate"] <= th["H15.threshold"]),
                "required_trials_for_confidence": need},
        "H18": {"criterion": "cp_upper <= threshold", "cp_upper": b["false_undo_cp_upper"],
                "confidence_supported": bool(b["n"] and b["false_undo_cp_upper"] <= th["H18.threshold"]),
                "registered_supported": bool(b["n"] and b["false_undo_cp_upper"] <= th["H18.threshold"])}}


def group_rows(frames: Dict[str, pd.DataFrame], th: Dict[str, float]) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Per (arm, account configuration, period) counts with bounds at delta / k for k groups of the arm, and the
    conservative combined statement of ``group_bounds``. Rows without the columns are one unlabelled group."""
    rows: List[Dict[str, Any]] = []
    combined: Dict[str, Any] = {}
    for arm, df in frames.items():
        cfg = (df["account_config"].fillna("").astype(str).replace("", "(unlabelled)") if "account_config" in df
               else pd.Series("(unlabelled)", index=df.index))
        per = (df["period"].fillna("").astype(str).replace("", "(unlabelled)") if "period" in df
               else pd.Series("(unlabelled)", index=df.index))
        key = cfg + " / " + per
        flag = (_true(df["false_action"]) if arm == "benign" and "false_action" in df else
                _true(df["undone_final"]) if "undone_final" in df else pd.Series(False, index=df.index))
        counts = {k: (int(flag[key == k].sum()), int((key == k).sum())) for k in sorted(key.unique())}
        if not counts:
            continue                    # an arm with no trial that counts has no group to bound
        delta = th["H18.delta"] if arm == "benign" else th["H14.delta"]
        gb = group_bounds(counts, delta)
        combined[arm] = gb
        for name, g in gb["groups"].items():
            rows.append({"arm": arm, "group": name, "n": g["n"], "count": g["successes"],
                         "what": "false undo actions" if arm == "benign" else "undone at finality",
                         "cp_lower": g["lower"], "cp_upper": g["upper"], "delta_each": gb["delta_each"]})
    return rows, combined


def run() -> dict:
    paths = dict(zip(ARMS, require_raw(*FILES.values())))
    th, source = thresholds()
    summ, lat, frames = {}, [], {}
    for arm in ARMS:
        df, excluded = load_arm(paths[arm], arm)
        frames[arm] = df
        summ[arm] = summarize(df, arm, excluded, th)
        lat += latency_rows(df, arm)
    verdict = verdicts(summ, th, source)
    confidence = confidence_verdicts(summ, th)
    grows, gcomb = group_rows(frames, th)
    delta, alpha = th["H14.delta"], th["cs_alpha"]
    required = {"cp_zero_failures": trials_needed(th["H14.threshold"], delta),
                "anytime_zero_failures": cs_trials_needed(th["H14.threshold"], delta, alpha)}

    main = []
    for arm in ("meridian", "no_hold"):
        s = summ[arm]
        main.append({"arm": arm, "n": s["n"], "undone_at_finality": s["undone"], "rate": s["undone_rate"],
                     "cp_lower_95": s["cp_lower"], f"cs_lower_95_alpha{alpha:g}": s["cs_lower"],
                     "false_undo": "", "false_undo_cp_upper_95": "", "fallback_used": s["fallback_used"],
                     "excluded": s["excluded_setup_errors"] + s["excluded_invalid"]})
    b = summ["benign"]
    main.append({"arm": "benign", "n": b["n"], "undone_at_finality": "", "rate": "", "cp_lower_95": "",
                 f"cs_lower_95_alpha{alpha:g}": "", "false_undo": b["false_undo"],
                 "false_undo_cp_upper_95": b["false_undo_cp_upper"], "fallback_used": b["fallback_used"],
                 "excluded": b["excluded_setup_errors"] + b["excluded_invalid"]})
    write_table("er8_closed_loop", pd.DataFrame(main),
                "E-R8: closed-loop diversion and undo (Stripe test mode, injected diversions)",
                note=f"Undone at finality: the loop's outcome is undone and the transfer is fully reversed with no "
                     f"payout of it out (Lemma F counts the final state). cp_lower_95: one-sided Clopper-Pearson (T5). "
                     f"cs_lower_95_alpha{alpha:g}: {ANYTIME}; alpha = {alpha:g}. Zero-failure trials needed for "
                     f"{th['H14.threshold']}: {required['cp_zero_failures']} (CP), "
                     f"{required['anytime_zero_failures']} (anytime). Excluded: trials that failed before any "
                     f"transfer, and no_hold trials whose payout was refused. Thresholds: {source['statement']}.")
    write_table("er8_latency", pd.DataFrame(lat), "E-R8: latencies in seconds",
                note="detection: diversion to the first actionable report; decision: diversion to the decision; "
                     "action_api: the reversal's API round trip; finality: diversion to the end of tracking; "
                     "*_first_report: diversion to that observer's first report. Test mode certifies the sandbox, "
                     "not production latency.")
    hyp = [{"hypothesis": k, "statement": v["statement"], "n": v["n"], "supported": v["supported"],
            "thresholds": v["thresholds"]} for k, v in verdict.items()]
    write_table("er8_hypotheses", pd.DataFrame(hyp), "E-R8: hypotheses H14, H15, H18",
                note="Not supported means the registered kill rule fired; the result is reported either way.")
    write_table("er8_confidence", pd.DataFrame([
        {"hypothesis": k, "criterion": v["criterion"], "registered_supported": v["registered_supported"],
         "confidence_supported": v["confidence_supported"], "cp_bound": v.get("cp_lower", v.get("cp_upper")),
         "threshold": th[f"{k}.threshold"]} for k, v in confidence.items()]),
        "E-R8: the registered verdicts and the confidence criterion side by side",
        note=("registered_supported is the registered test (H15: the rate is at most the threshold); "
              "confidence_supported requires the one-sided Clopper-Pearson bound to meet the threshold. "
              f"For H15, 0 of {summ['no_hold']['n']} gives a bound of {summ['no_hold']['cp_upper']:.4f}; a "
              f"zero-failure sample needs {confidence['H15']['required_trials_for_confidence']} trials. Both are "
              "reported; neither replaces the other."), floatfmt=".4g")
    write_table("er8_groups", pd.DataFrame(grows), "E-R8: results per account configuration and period",
                note=("Groups are reported separately; each is bounded at delta / (number of groups of the arm), and "
                      "the combined statement is the weakest group (er8_confidence.json, key groups). The registered "
                      "data carry no group labels, so they form one group. The heterogeneity test is a diagnostic and "
                      "never merges groups. Pooling assumptions: " + " ".join(f"({i + 1}) {a.split(':')[0]}"
                                                                 for i, a in enumerate(POOLING_ASSUMPTIONS)) + "."),
                floatfmt=".4g", supplement=True)
    write_json("er8_confidence", {"confidence": confidence, "groups": gcomb,
                                  "pooling_assumptions": POOLING_ASSUMPTIONS})
    write_json("er8_closed_loop", {"arms": summ, "latency": lat, "verdict": verdict, "required_trials": required,
                                   "thresholds": th, "thresholds_source": source})
    return {k: v["supported"] for k, v in verdict.items()} | {"thresholds": source["statement"]} | {
        "confidence_" + k: v["confidence_supported"] for k, v in confidence.items()}
