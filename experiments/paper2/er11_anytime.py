"""E-R11: anytime-valid certification and revocation (T6) on replayed and simulated outcome streams.

Every monitor certifies TARGET = 0.99 at DELTA = 0.05 with the Beta(ALPHA, 1)
mixture of ``certify.cs_lower``. ALPHA = 100 is fixed by a design rule, not
by data: it makes the prior mean ALPHA / (ALPHA + 1) equal the target to two
places. The values are the ones proposed for Amendment 2; nothing here is
fitted to the measured streams.

(a) Replay. The `ok` column of results/paper2/raw/stripe_void.csv and
stripe_transfer_reversal.csv, in file order, is fed to ``AnytimeMonitor``. The
issue time is the first outcome count at which the certificate may be issued
(margin 0 and the registered margin), against fixed-n Clopper-Pearson, which
is valid only at an n fixed in advance (299 for 0.99 at 95%).

(b) Simulation, fixed seeds.
  * Coverage under optional stopping: the fraction of i.i.d. Bernoulli(p)
    paths on which p < l_n at SOME n up to the horizon (any stopping rule's
    miscoverage is at most this), for cs_lower and for the Clopper-Pearson
    bound re-issued after every outcome.
  * Certificates follow an issue/revoke cycle: issued when the monitor is
    issuable with margin m, standing until lower() < TARGET (revocation), and
    issued again later if the rule allows. On stationary streams at
    p = P_PRE a revocation is false; the false-revocation rate is the fraction
    of paths with at least one revocation in STATIONARY_LENGTH outcomes. T6
    does not bound this rate (it bounds over-statement); it is measured.
  * Drift: p = P_PRE for DRIFT_AT outcomes, then P_POST. Among paths with a
    certificate standing at the drop, the number of post-drift outcomes until
    revocation (censored after POST_HORIZON).

H17 rule, pre-specified. A setting is eligible when its certificate is
issued on at least 1 - DELTA of the stationary paths and its false-revocation
rate is <= DELTA. Registered margin: the smallest m in MARGINS for which the
full-history monitor is eligible. Registered window: the smallest w in WINDOWS
eligible at that margin. H17's number: the smallest N such that, for the registered windowed monitor,
the simulated probability of revocation within N post-drift outcomes is at
least REVOKE_PROB, given a certificate standing at the drop.
"""

from __future__ import annotations

import os
from typing import Callable, Dict, List, Optional

import numpy as np
import pandas as pd
import yaml

from meridian.rws import certify as C

from ..common import ROOT
from .common import QUICK, SEED, require_raw, write_json, write_table

AMENDMENT2 = os.path.join(ROOT, "preregistration", "paper2_amendment2.yaml")

TARGET = 0.99
DELTA = 0.05
ALPHA = 100.0
P_PRE, P_POST = 0.999, 0.98
STATIONARY_LENGTH = 10_000
DRIFT_AT = 4_000
POST_HORIZON = 6_000
WINDOWS = (1000, 1500, 2000, 3000)
MARGINS = (0, 1, 2, 3)
REVOKE_PROB = 0.95
STREAMS = ("stripe_void.csv", "stripe_transfer_reversal.csv")
COVERAGE = ((0.5, 1.0, 1000), (0.9, 1.0, 2000), (0.99, 1.0, 5000), (0.99, ALPHA, 5000), (0.999, ALPHA, 5000))
TRIAL_ALPHAS = (1.0, 10.0, 30.0, 100.0, 300.0, 1000.0)
BLOCK = 250


def max_failures(n_max: int, target: float = TARGET, delta: float = DELTA, alpha: float = ALPHA) -> np.ndarray:
    """fm[n] = the most failures among n outcomes that still certify ``target``
    (-1 if none), for n = 0..n_max. By Lemma T6.1 the certifying failure
    counts at n are exactly 0..fm[n] and fm is nondecreasing, so one walk
    suffices."""
    fm = np.full(n_max + 1, -1, dtype=np.int64)
    f = -1
    for n in range(1, n_max + 1):
        while f + 1 <= n and C.cs_lower(n - f - 1, n, delta, alpha) >= target:
            f += 1
        fm[n] = f
    return fm


def crossing_thresholds(lower: Callable[[int, int], float], n_max: int, p: float) -> np.ndarray:
    """s[n] = the least success count S with lower(S, n) > p (n + 1 if none),
    for n = 1..n_max; ``lower`` must be nondecreasing in S."""
    s = np.empty(n_max, dtype=np.int64)
    cur = 1
    for n in range(1, n_max + 1):
        cur = min(cur, n + 1)
        while cur <= n and lower(cur, n) <= p:
            cur += 1
        while cur > 0 and lower(cur - 1, n) > p:
            cur -= 1
        s[n - 1] = cur
    return s


def standing(fail: np.ndarray, fm: np.ndarray, window: Optional[int], margin: int) -> np.ndarray:
    """Certificate state after each outcome, per path, under the issue/revoke
    cycle: standing at t iff the monitor has certified throughout [k, t] for
    some k <= t at which it was issuable with ``margin``. Rows are processed
    in blocks to bound memory."""
    if fail.shape[0] > BLOCK:
        return np.concatenate([standing(fail[i:i + BLOCK], fm, window, margin)
                               for i in range(0, fail.shape[0], BLOCK)])
    F = np.cumsum(fail, axis=1, dtype=np.int32)
    t = np.arange(1, fail.shape[1] + 1)
    if window is None:
        counted, limit = F, fm[t]
    else:
        counted = F.copy()
        counted[:, window:] -= F[:, :-window]
        limit = fm[np.minimum(t, window)]
    cert = counted <= limit
    issue = counted + margin <= limit
    idx = np.arange(fail.shape[1], dtype=np.int32)
    last_issue = np.maximum.accumulate(np.where(issue, idx, -1), axis=1)
    last_gap = np.maximum.accumulate(np.where(cert, -1, idx), axis=1)
    return last_issue > last_gap


def revocations(st: np.ndarray) -> np.ndarray:
    """Per path, the number of standing -> not standing transitions."""
    return (st[:, :-1] & ~st[:, 1:]).sum(axis=1)


def replay(path: str, window: int, margin: int) -> Dict[str, object]:
    ok = pd.read_csv(path)["ok"].astype(str).str.lower().map({"true": 1, "false": 0})
    if ok.isna().any():
        raise ValueError(f"{path}: `ok` must be True or False")
    outcomes = ok.astype(int).tolist()
    full, win = C.AnytimeMonitor(TARGET, DELTA, ALPHA), C.AnytimeMonitor(TARGET, DELTA, ALPHA, window=window)
    issue0 = issue_m = issue_w = None
    up, revoked_after_issue = False, 0
    for i, x in enumerate(outcomes, start=1):
        full.update(x)
        win.update(x)
        if issue0 is None and full.issuable(0):
            issue0 = i
        if issue_m is None and full.issuable(margin):
            issue_m = i
        if issue_w is None and win.issuable(margin):
            issue_w = i
        if up and win.revoked():
            revoked_after_issue += 1
        up = (up and not win.revoked()) or win.issuable(margin)
    n, s = len(outcomes), int(sum(outcomes))
    n_cp = C.trials_needed(TARGET, DELTA)
    return {"stream": path.rsplit("/", 1)[-1], "n": n, "successes": s,
            "cs_issue_n_margin0": issue0, f"cs_issue_n_margin{margin}": issue_m,
            f"cs_issue_n_window{window}_margin{margin}": issue_w,
            "cs_lower_final": full.lower(), "revocations_after_issue": revoked_after_issue,
            "cp_fixed_n": n_cp, "cp_lower_at_fixed_n": C.cp_lower(sum(outcomes[:n_cp]), n_cp, DELTA) if n >= n_cp
            else None, "cp_lower_final_fixed_n_only": C.cp_lower(s, n, DELTA)}


def coverage(p: float, alpha: float, horizon: int, paths: int, rng: np.random.Generator) -> Dict[str, object]:
    S = np.cumsum(rng.random((paths, horizon)) < p, axis=1, dtype=np.int32)
    cs = crossing_thresholds(lambda s, n: C.cs_lower(s, n, DELTA, alpha), horizon, p)
    cp = crossing_thresholds(lambda s, n: C.cp_lower(s, n, DELTA), horizon, p)
    return {"p": p, "alpha": alpha, "horizon": horizon, "paths": paths, "delta": DELTA,
            "cs_miscoverage": float((S >= cs).any(axis=1).mean()),
            "cp_reissued_miscoverage": float((S >= cp).any(axis=1).mean())}


def _first_n(times: np.ndarray, prob: float) -> Optional[int]:
    """Smallest N with mean(times <= N) >= prob, or None within the horizon."""
    finite = np.sort(times[np.isfinite(times)])
    k = int(np.ceil(prob * len(times)))
    return int(finite[k - 1]) if 0 < k <= len(finite) else None


def _cp_trials(failures: int) -> int:
    n = failures + 1
    while C.cp_lower(n - failures, n, DELTA) < TARGET:
        n += 1
    return n


def registered_h17(path: Optional[str] = None) -> Optional[Dict[str, object]]:
    """H17's parameters from Amendment 2 (``hypotheses.H17.parameters``), or None when it is absent."""
    path = path or AMENDMENT2
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as fh:
        doc = yaml.safe_load(fh) or {}
    return ((doc.get("hypotheses") or {}).get("H17") or {}).get("parameters") or None


def confirm_h17(params: Dict[str, object], paths: int) -> Dict[str, object]:
    """Confirmatory H17 test with the registered numbers on a FRESH seed (SEED + seed_offset): the registered window
    and margin are applied as given, not re-derived. Kill rule (Amendment 2): not supported if the two-sided 95%
    Clopper-Pearson interval for the fraction of standing certificates revoked within ``n_post_drift`` outcomes of
    the drop lies entirely below 0.95, or if the interval for the stationary false-revocation rate lies entirely
    above delta."""
    value, alpha = float(params["value"]), float(params["alpha"])
    margin, window, n_post = int(params["margin"]), int(params["window"]), int(params["n_post_drift"])
    p_pre, p_post = float(params["stationary_p"]), float(params["drifted_p"])
    length, drift_at = int(params["stationary_length"]), int(params["drift_point"])
    seed = SEED + int(params["seed_offset"])
    if drift_at < window:
        raise ValueError("drift_point must be at least the window so the window is full at the drop")
    fm = max_failures(max(length, drift_at + n_post), value, DELTA, alpha)
    rng = np.random.default_rng(seed)
    stat = rng.random((paths, length)) >= p_pre
    drift = np.concatenate([rng.random((paths, drift_at)) >= p_pre, rng.random((paths, n_post)) >= p_post], axis=1)
    false_rev = int((revocations(standing(stat, fm, window, margin)) > 0).sum())
    sd = standing(drift, fm, window, margin)
    up = sd[:, drift_at - 1]
    revoked = int((up & (~sd[:, drift_at:]).any(axis=1)).sum())
    standing_n = int(up.sum())
    ci_rev = C.cp_interval(revoked, standing_n, 0.05) if standing_n else (0.0, 1.0)
    ci_false = C.cp_interval(false_rev, paths, 0.05)
    supported = bool(standing_n) and not ci_rev[1] < REVOKE_PROB and not ci_false[0] > DELTA
    return {"seed": seed, "paths": paths, "window": window, "margin": margin, "alpha": alpha,
            "n_post_drift": n_post, "standing_at_drop": standing_n, "revoked_within_n": revoked,
            "revoked_fraction": revoked / standing_n if standing_n else None,
            "revoked_ci95": list(ci_rev), "false_revocations": false_rev, "false_revocation_rate": false_rev / paths,
            "false_revocation_ci95": list(ci_false), "supported": supported}


def run() -> dict:
    paths = 200 if QUICK else 2000
    cov_paths = 400 if QUICK else 4000
    rng_stat = np.random.default_rng(SEED + 11)
    rng_drift = np.random.default_rng(SEED + 12)
    fm = max_failures(max(STATIONARY_LENGTH, DRIFT_AT + POST_HORIZON))

    stat = rng_stat.random((paths, STATIONARY_LENGTH)) >= P_PRE
    drift = np.concatenate([rng_drift.random((paths, DRIFT_AT)) >= P_PRE,
                            rng_drift.random((paths, POST_HORIZON)) >= P_POST], axis=1)
    rows: List[Dict[str, object]] = []
    for window in (None,) + WINDOWS:
        for margin in MARGINS:
            st = standing(stat, fm, window, margin)
            issued = st.any(axis=1)
            sd = standing(drift, fm, window, margin)
            up = sd[:, DRIFT_AT - 1]
            down = ~sd[:, DRIFT_AT:]
            t_rev = np.where(down.any(axis=1), down.argmax(axis=1) + 1.0, np.inf)[up]
            rows.append({"window": "full" if window is None else window, "margin": margin,
                         "stationary_false_revocation": float((revocations(st) > 0).mean()),
                         "stationary_issued": float(issued.mean()),
                         "issue_n_median": float(np.median(st.argmax(axis=1)[issued] + 1)) if issued.any() else None,
                         "standing_at_drop": float(up.mean()),
                         "revoke_p50": _first_n(t_rev, 0.5), "revoke_p90": _first_n(t_rev, 0.9),
                         f"revoke_within_p{int(REVOKE_PROB * 100)}": _first_n(t_rev, REVOKE_PROB),
                         "not_revoked_in_horizon": float(np.mean(~np.isfinite(t_rev))) if len(t_rev) else None})
    rev = pd.DataFrame(rows)
    key = f"revoke_within_p{int(REVOKE_PROB * 100)}"
    eligible = (rev["stationary_issued"] >= 1 - DELTA) & (rev["stationary_false_revocation"] <= DELTA)
    full_ok = rev[eligible & (rev["window"] == "full")]
    margin = int(full_ok["margin"].min()) if len(full_ok) else None
    win_ok = rev[eligible & (rev["window"] != "full") & (rev["margin"] == margin)]
    window = int(win_ok["window"].min()) if len(win_ok) else None
    h17_n = None
    if window is not None:
        h17_n = rev[(rev["window"] == window) & (rev["margin"] == margin)][key].iloc[0]
        h17_n = None if pd.isna(h17_n) else int(h17_n)
    rev["registered"] = (rev["window"] == window) & (rev["margin"] == margin)
    write_table("er11_revocation", rev, "E-R11: revocation on stationary and drifting streams (T6)",
                note=f"Target {TARGET}, delta {DELTA}, Beta({ALPHA:g}, 1) mixture; {paths} paths per row. Stationary: "
                     f"p = {P_PRE}, {STATIONARY_LENGTH} outcomes. Drift: p = {P_PRE} for {DRIFT_AT} outcomes, then "
                     f"{P_POST}; revocation times count post-drift outcomes among paths with a certificate standing "
                     f"at the drop, censored after {POST_HORIZON}. Full-history times depend on the drift point. "
                     f"Eligible: issued on >= {1 - DELTA:g} of stationary paths and false revocation <= {DELTA}. "
                     "Registered row: smallest eligible full-history margin, then smallest eligible window at it.")

    rng_cov = np.random.default_rng(SEED + 13)
    cov = pd.DataFrame([coverage(p, a, h, cov_paths, rng_cov) for p, a, h in COVERAGE])
    write_table("er11_coverage", cov, "E-R11: miscoverage under optional stopping, anytime (T6) vs re-issued CP",
                note="Fraction of i.i.d. Bernoulli(p) paths on which the lower bound exceeds p at some n up to the "
                     "horizon. T6 bounds the anytime column by delta; nothing bounds the re-issued Clopper-Pearson "
                     "column.")

    trials = pd.DataFrame([{"alpha": a, **{f"failures_{f}": C.cs_trials_needed(TARGET, DELTA, a, f) for f in range(4)}}
                           for a in TRIAL_ALPHAS])
    trials.loc[len(trials)] = {"alpha": "fixed-n CP", **{f"failures_{f}": _cp_trials(f) for f in range(4)}}
    write_table("er11_trials", trials, "E-R11: trials to certify 0.99 at 95%, anytime-valid vs fixed n",
                note="Least n whose lower bound with the given number of failures reaches the target.")

    replays = [replay(p, window or max(WINDOWS), margin or 0) for p in require_raw(*STREAMS)]
    write_table("er11_replay", pd.DataFrame(replays), "E-R11: measured streams replayed through the monitor",
                note=f"`ok` column in file order; Beta({ALPHA:g}, 1) mixture, target {TARGET}, delta {DELTA}. The "
                     "fixed-n Clopper-Pearson bound is valid only at an n chosen before the data.")

    out = {"parameters": {"target": TARGET, "delta": DELTA, "alpha": ALPHA, "p_pre": P_PRE, "p_post": P_POST,
                          "stationary_length": STATIONARY_LENGTH, "drift_at": DRIFT_AT, "post_horizon": POST_HORIZON,
                          "windows": list(WINDOWS), "margins": list(MARGINS), "revoke_prob": REVOKE_PROB,
                          "paths": paths, "coverage_paths": cov_paths, "seed": SEED, "quick": QUICK},
           "h17": {"margin": margin, "window": window, "revoke_within": h17_n},
           "revocation": rev.to_dict("records"), "coverage": cov.to_dict("records"),
           "trials": trials.to_dict("records"), "replay": replays}
    registered = registered_h17()
    verdict = None
    if registered:
        verdict = confirm_h17(registered, paths=paths if QUICK else int(registered.get("paths", paths)))
        write_table("er11_h17_confirmation", pd.DataFrame([verdict]).drop(columns=["revoked_ci95",
                    "false_revocation_ci95"]).assign(revoked_ci95=str([round(x, 4) for x in verdict["revoked_ci95"]]),
                    false_revocation_ci95=str([round(x, 4) for x in verdict["false_revocation_ci95"]])),
                    "E-R11: H17 confirmation with the registered parameters on a fresh seed",
                    note="Parameters read from preregistration/paper2_amendment2.yaml (hypotheses.H17.parameters); "
                         f"seed SEED + {registered.get('seed_offset')}. Supported unless the 95% interval of the "
                         f"revoked fraction lies below {REVOKE_PROB} or that of the stationary false-revocation rate "
                         f"lies above {DELTA}. The windowed monitor's validity is pointwise in time (a heuristic).")
    out["h17_confirmation"] = verdict
    write_json("er11_anytime", out)
    return {"h17_margin": margin, "h17_window": window, "h17_revoke_within": h17_n,
            "max_cs_miscoverage": float(cov["cs_miscoverage"].max()),
            "h17_confirmed": None if verdict is None else verdict["supported"]}

