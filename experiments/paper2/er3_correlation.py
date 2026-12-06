"""E-R3: how correlated are observers in practice?

Inputs (results/paper2/raw):
  base_observers.csv         receipt delay per transfer at each Base Sepolia RPC (required)
  monitor.csv                own availability monitor, one row per endpoint per round (optional)
  statuspage_estimate.json   status-page outage fractions (optional; lower bounds on gamma)

Outputs: per-RPC delay quantiles and silence rate; the normal-scores
correlation of log-delays (figure); for every pair the phi coefficient of
lateness 1{d > t_late} with a percentile-bootstrap 95% CI (H10); on-time
statistics at t_late (p_i, p_ij, joint silence) with the T2 LP against
independence; joint downtime of the RPC endpoints in the monitor with a
Clopper-Pearson upper bound; and the status-page estimates.

Exploratory (Amendment 2): the Pearson correlation of log-delays for every
pair over the transfers both observers saw, with a percentile-bootstrap 95% CI
(same resample count, its own generator seeded with SEED). It is a secondary
result in its own table and does not enter the H10 verdict.
"""

from __future__ import annotations

import itertools
import json
import os

import numpy as np
import pandas as pd

from meridian.rws import bounds as B
from meridian.rws.certify import cp_upper
from meridian.rws.joint import fit_lognormal_copula, on_time_stats

from .common import QUICK, RAW, SEED, figure_path, quantiles, reg_value, registration, require_raw, write_json, \
    write_table

T_LATE_PROVISIONAL = 4.0
EXPLORATORY = "exploratory (Amendment 2)"


def lateness_phi(late: np.ndarray, i: int, j: int) -> float:
    a, b = late[:, i].astype(float), late[:, j].astype(float)
    if a.std() == 0 or b.std() == 0:
        return float("nan")
    return float(np.corrcoef(a, b)[0, 1])


def bootstrap_ci(late: np.ndarray, i: int, j: int, n_boot: int, rng) -> tuple:
    n = len(late)
    vals = []
    for _ in range(n_boot):
        v = lateness_phi(late[rng.integers(0, n, n)], i, j)
        if np.isfinite(v):
            vals.append(v)
    if not vals:
        return float("nan"), float("nan")
    return float(np.quantile(vals, 0.025)), float(np.quantile(vals, 0.975))


def log_delay_ci(d: np.ndarray, i: int, j: int, n_boot: int, rng, chunk: int = 500) -> dict:
    """Pearson correlation of log-delays of observers i and j over the transfers both saw, with a
    percentile-bootstrap 95% CI (resampling those transfers)."""
    seen = np.isfinite(d[:, i]) & np.isfinite(d[:, j]) & (d[:, i] > 0) & (d[:, j] > 0)
    x, y = np.log(d[seen, i]), np.log(d[seen, j])
    n = len(x)
    out = {"n_both": int(n), "pearson_log_delay": float("nan"), "ci95_low": float("nan"), "ci95_high": float("nan")}
    if n < 3 or x.std() == 0 or y.std() == 0:
        return out
    out["pearson_log_delay"] = float(np.corrcoef(x, y)[0, 1])
    vals = []
    for start in range(0, n_boot, chunk):
        idx = rng.integers(0, n, (min(chunk, n_boot - start), n))
        xs, ys = x[idx] - x[idx].mean(axis=1, keepdims=True), y[idx] - y[idx].mean(axis=1, keepdims=True)
        den = np.sqrt((xs ** 2).sum(axis=1) * (ys ** 2).sum(axis=1))
        ok = den > 0
        vals.append((xs * ys).sum(axis=1)[ok] / den[ok])
    vals = np.concatenate(vals)
    if len(vals):
        out["ci95_low"], out["ci95_high"] = float(np.quantile(vals, 0.025)), float(np.quantile(vals, 0.975))
    return out


def monitor_coverage(m: pd.DataFrame) -> dict:
    """Share of expected monitor rounds present and the longest gap between
    rounds (a VM restart or network loss shows up here, not hidden)."""
    t = pd.to_datetime(m["round_utc"].drop_duplicates(), utc=True).sort_values()
    sched_path = os.path.join(RAW, "monitor_schedule.json")
    interval, restarts = 60.0, 0
    if os.path.exists(sched_path):
        with open(sched_path) as fh:
            sched = json.load(fh)
        interval, restarts = float(sched.get("interval_s", 60.0)), len(sched.get("restarts_utc", []))
    if len(t) < 2:
        return {"coverage": float(len(t) > 0), "longest_gap_s": 0.0, "restarts": restarts, "interval_s": interval}
    span = (t.iloc[-1] - t.iloc[0]).total_seconds()
    gaps = t.diff().dt.total_seconds().dropna()
    # rounds are interval + up to 5 s jitter apart; expected count uses the mean spacing interval + 2.5 s
    expected = span / (interval + 2.5) + 1
    return {"coverage": min(1.0, len(t) / expected), "longest_gap_s": float(gaps.max()), "restarts": restarts,
            "interval_s": interval, "first_round_utc": str(t.iloc[0]), "last_round_utc": str(t.iloc[-1])}


def run() -> dict:
    (path,) = require_raw("base_observers.csv")
    reg = registration()
    t_late, settled = reg_value(reg, "hypotheses.H10.parameters.t_late_s", T_LATE_PROVISIONAL)
    t_late = float(t_late)
    n_boot, _ = reg_value(reg, "hypotheses.H10.parameters.resamples", 10_000)
    n_boot = 1000 if QUICK else int(n_boot)
    df = pd.read_csv(path)
    cols = sorted(c for c in df.columns if c.startswith("rpc") and c.endswith("_delay_s"))
    names = [c[: -len("_delay_s")] for c in cols]
    d = df[cols].astype(float).fillna(np.inf).to_numpy()
    N = len(names)

    per = pd.DataFrame([{"observer": n, "transfers": len(d), "silent": int(np.sum(~np.isfinite(d[:, i]))),
                         **quantiles(d[:, i])} for i, n in enumerate(names)])
    write_table("er3_delays", per, "E-R3: receipt delay per RPC observer on Base Sepolia (seconds)")

    out = {"t_late_s": t_late, "t_late_settled": settled, "observers": names, "n": int(len(d))}
    finite = np.all(np.isfinite(d) & (d > 0), axis=1)
    if finite.sum() >= 10 and N >= 2:
        corr = fit_lognormal_copula(d[finite]).corr
        out["log_delay_corr"] = corr.tolist()
        out["mean_offdiag_corr"] = float(corr[~np.eye(N, dtype=bool)].mean())
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        fig, ax = plt.subplots(figsize=(4.2, 3.6))
        im = ax.imshow(corr, vmin=-1, vmax=1, cmap="RdBu_r")
        ax.set_xticks(range(N), names, rotation=45, ha="right")
        ax.set_yticks(range(N), names)
        for i, j in itertools.product(range(N), range(N)):
            ax.text(j, i, f"{corr[i, j]:.2f}", ha="center", va="center", fontsize=8)
        fig.colorbar(im, ax=ax, shrink=0.8)
        ax.set_title("Log-delay correlation (normal scores)")
        fig.tight_layout()
        fig.savefig(figure_path("er3_log_delay_corr"), dpi=200)
        plt.close(fig)

    late = d > t_late
    rng = np.random.default_rng(SEED)
    pairs = []
    for i, j in itertools.combinations(range(N), 2):
        lo, hi = bootstrap_ci(late, i, j, n_boot, rng)
        pairs.append({"pair": f"{names[i]}-{names[j]}", "phi_lateness": lateness_phi(late, i, j),
                      "ci95_low": lo, "ci95_high": hi, "excludes_0": bool(np.isfinite(lo) and lo > 0)})
    pairs_df = pd.DataFrame(pairs)
    write_table("er3_lateness_pairs", pairs_df, f"E-R3: lateness correlation per pair (t_late = {t_late} s)",
                note=f"Percentile bootstrap over transfers, {n_boot} resamples, seed {SEED}."
                     + ("" if settled else " t_late is provisional: the registration value is not settled."))
    h10 = {"H10_rejected": bool(len(pairs) and not pairs_df["excludes_0"].any()),
           "pairs_excluding_0": int(pairs_df["excludes_0"].sum()) if len(pairs) else 0, "pairs": len(pairs)}

    rng = np.random.default_rng(SEED)
    ld = []
    for i, j in itertools.combinations(range(N), 2):
        r = log_delay_ci(d, i, j, n_boot, rng)
        ld.append({"pair": f"{names[i]}-{names[j]}", **r,
                   "excludes_0": bool(np.isfinite(r["ci95_low"]) and r["ci95_low"] > 0),
                   "status": EXPLORATORY})
    ld_df = pd.DataFrame(ld)
    write_table("er3_logdelay_pairs", ld_df, "E-R3 (exploratory): log-delay correlation per pair",
                note=f"{EXPLORATORY}. Pearson correlation of log-delays over transfers both observers saw; "
                     f"percentile bootstrap over those transfers, {n_boot} resamples, seed {SEED}. A secondary "
                     "result: it is not part of the H10 verdict, which is the lateness correlation above.")

    st = on_time_stats(d, t_late)
    rows = []
    for f in range(min(N, 3)):
        rows.append({"f": f, "observed_quorum": st.quorum[f],
                     "independent": B.poisson_binomial_tail(st.p, f + 1),
                     "robust_LP_pairwise": B.robust_quorum(N, f, B.pairwise_data(st.p, st.P)).value})
    write_table("er3_quorum", pd.DataFrame(rows),
                f"E-R3: on-time quorum at t = {t_late} s: observed, independence, T2 LP",
                note=f"Joint silence (no RPC on time) observed in {st.joint_silence:.4%} of {st.n} transfers.")
    out["log_delay_pairs"] = ld
    out.update({"p": st.p, "P": st.P.tolist(), "joint_silence": st.joint_silence, "quorum": st.quorum, **h10})

    mon = os.path.join(RAW, "monitor.csv")
    if os.path.exists(mon):
        m = pd.read_csv(mon)
        m["up"] = m["up"].astype(str).str.lower().isin(["true", "1"])
        avail = m.groupby("endpoint")["up"].agg(["mean", "count"]).reset_index()
        rounds = m[m["endpoint"].str.startswith("base_rpc")].pivot_table(index="round_utc", columns="endpoint",
                                                                         values="up", aggfunc="first")
        all_down = int((~rounds.astype(bool)).all(axis=1).sum()) if len(rounds) else 0
        out["monitor"] = {"rounds": int(len(rounds)), "all_rpc_down_rounds": all_down,
                          "joint_silence_rate": all_down / len(rounds) if len(rounds) else float("nan"),
                          "joint_silence_cp_upper_95": cp_upper(all_down, len(rounds), 0.05) if len(rounds) else 1.0,
                          **monitor_coverage(m)}
        write_table("er3_monitor", avail.rename(columns={"mean": "availability", "count": "probes"}),
                    "E-R3: own availability monitor",
                    note=f"Rounds with every Base RPC down: {all_down} of {len(rounds)} "
                         f"(95% upper bound {out['monitor']['joint_silence_cp_upper_95']:.3g}). "
                         f"Coverage {out['monitor']['coverage']:.2%} of the expected rounds; longest gap "
                         f"{out['monitor']['longest_gap_s']:.0f} s; restarts {out['monitor']['restarts']}.")
    sp = os.path.join(RAW, "statuspage_estimate.json")
    if os.path.exists(sp):
        with open(sp) as fh:
            out["statuspage"] = json.load(fh)
    write_json("er3_correlation", out)
    return {"t_late_s": t_late, "t_late_settled": settled, **h10}
