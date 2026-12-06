"""E-R9: how do the card rail's observers behave jointly, measured? (H16, Amendment 2)

Inputs (results/paper2/raw, written by experiments/measure/stripe_observers.py on one or more hosts):
  er9_producer.csv        one row per test payment: run, seq, pid_hash, created_ns, confirmed_ns, status, host
  er9_obs_<role>.csv      per observer (events, objects, webhook): run, seq, pid_hash, first_seen_ns, host
  er9_clock_<host>.csv    SNTP offsets of every host that wrote one of the files above

Each observer's delay for a payment is its first sighting minus the producer's request time, both put on common time
with the host's median SNTP offset. A host whose offset is missing or whose uncertainty exceeds ``max_clock_
uncertainty_s`` is refused (``ClockRefused``, a ``Skip``): no delay is computed for it. A payment an observer never saw
has an infinite delay (a silence). The delay origin is the request time, so each delay is an upper bound on the delay
from the payment's success by up to one API round trip.

Outputs: per-observer delay quantiles and silences; on-time statistics at the threshold t (p_i, p_ij, joint silence,
the quorum observed against independence and the T2 LP); the H16 test; the exploratory log-delay correlation; and what
the measured observers imply for the card rail in E-R4 terms.

H16 (preregistration/paper2_amendment2.yaml when it exists, otherwise the defaults below, and the output says which):
the observed frequency of fewer than f + 1 observers on time at f = 0 (joint silence at t) exceeds the independence
prediction prod_i (1 - p_i), p_i being each observer's on-time frequency in the same data. The interval is the exact
(Clopper-Pearson) two-sided 95% interval of the observed frequency, ``ci: exact``, or the percentile bootstrap interval
of the difference observed - independence over payments, ``ci: bootstrap`` (both are always reported; the registered
one decides). Supported if the interval lies above the independence value (above 0 for the bootstrap); rejected if it
includes it; not supported if it lies below. Keys read from the amendment: ``hypotheses.H16.parameters`` with ``t_s``,
``ci``, ``resamples`` and ``max_clock_uncertainty_s``.
"""

from __future__ import annotations

import dataclasses
import glob
import itertools
import os
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from meridian.core.decision import G1
from meridian.rws import bounds as B
from meridian.rws.certify import cp_interval
from meridian.rws.joint import fit_lognormal_copula, on_time_stats
from meridian.rws.rails import ObserverSpec
from meridian.rws.window import empirical

from . import engine, profiles
from .common import QUICK, RAW, ROOT, SEED, Skip, quantiles, reg_value, write_json, write_table
from .er3_correlation import log_delay_ci

DEFAULT_T_S = 1.0                    # the H10 lateness threshold; the amendment settles the E-R9 value
DEFAULT_CI = "exact"
DEFAULT_MAX_CLOCK_UNCERTAINTY_S = 0.05
DELTA = 0.05                         # 95% two-sided interval
SWEEP_T_S = (0.5, 1.0, 2.0, 5.0, 10.0, 30.0)
AMENDMENT2 = os.path.join(ROOT, "preregistration", "paper2_amendment2.yaml")
EXPLORATORY = "exploratory (Amendment 2)"
PRODUCER = "er9_producer.csv"
MIN_JOINT = 10                       # complete payments needed to fit the copula


class ClockRefused(Skip):
    """A host whose clock offset is missing or too uncertain: its delays are not computed."""


@dataclass
class HostClock:
    host: str
    offset_s: float          # add to the host's timestamps
    uncertainty_s: float     # worst record uncertainty, widened by half the spread of the records' offsets
    records: int


@dataclass
class Delays:
    run: str
    observers: List[str]
    hosts: Dict[str, str]                # observer -> host label
    poll_interval_s: Dict[str, float]
    d: np.ndarray                        # (payments, observers), seconds; inf = never seen
    seq: np.ndarray
    clocks: Dict[str, HostClock]
    producer_host: str
    origin: str
    counts: Dict[str, int]

    @property
    def clock_uncertainty_s(self) -> float:
        """Worst-case uncertainty of one delay: the observer's host plus the producer's host."""
        prod = self.clocks[self.producer_host].uncertainty_s
        return max((self.clocks[h].uncertainty_s for h in self.hosts.values()), default=0.0) + prod


# ------------------------------------------------------------------ settings

def settings(amendment_path: Optional[str] = None) -> Dict[str, Any]:
    """Threshold, interval rule and clock limit from Amendment 2, each with its source."""
    path = amendment_path or AMENDMENT2
    am: Dict[str, Any] = {}
    if os.path.exists(path):
        import yaml

        with open(path, encoding="utf-8") as fh:
            am = yaml.safe_load(fh) or {}
    out: Dict[str, Any] = {"amendment_found": bool(am)}
    for key, default in (("t_s", DEFAULT_T_S), ("ci", DEFAULT_CI), ("resamples", 10_000),
                         ("max_clock_uncertainty_s", DEFAULT_MAX_CLOCK_UNCERTAINTY_S)):
        v, settled = reg_value(am, f"hypotheses.H16.parameters.{key}", default)
        out[key], out[f"{key}_source"] = v, "amendment 2" if settled else "default (not in amendment 2)"
    out["t_s"], out["resamples"] = float(out["t_s"]), int(out["resamples"])
    if out["ci"] not in ("exact", "bootstrap"):
        raise ValueError("H16 ci must be 'exact' or 'bootstrap'")
    return out


# ------------------------------------------------------------------ loading and clock correction

def host_clock(raw_dir: str, host: str, max_uncertainty_s: float) -> HostClock:
    path = os.path.join(raw_dir, f"er9_clock_{host}.csv")
    if not os.path.exists(path):
        raise ClockRefused(f"no clock record for host {host!r} ({os.path.basename(path)}): run the clock subcommand "
                           "on that host before and after the run; its delays are not computed")
    c = pd.read_csv(path)
    if not len(c):
        raise ClockRefused(f"the clock record of host {host!r} is empty")
    off = c["offset_s"].astype(float)
    unc = max(float(c["uncertainty_s"].astype(float).max()), float(off.max() - off.min()) / 2.0)
    if not np.isfinite(unc) or unc > max_uncertainty_s:
        raise ClockRefused(f"the clock offset of host {host!r} is uncertain by {unc:.3g} s (limit "
                           f"{max_uncertainty_s:.3g} s); its delays are not computed")
    return HostClock(host, float(off.median()), unc, len(c))


def observer_files(raw_dir: str) -> Dict[str, str]:
    out = {}
    for p in sorted(glob.glob(os.path.join(raw_dir, "er9_obs_*.csv"))):
        out[os.path.basename(p)[len("er9_obs_"):-len(".csv")]] = p
    return out


def load_delays(raw_dir: str, *, max_clock_uncertainty_s: float = DEFAULT_MAX_CLOCK_UNCERTAINTY_S,
                run_id: Optional[str] = None, origin: str = "created") -> Delays:
    """Join the producer and observer files by (run, seq), check the hashes, correct every host's clock and return
    the delay matrix. ``origin`` is ``created`` (the producer's clock just before the request, the default) or
    ``confirmed`` (when the response arrived)."""
    if origin not in ("created", "confirmed"):
        raise ValueError("origin must be 'created' or 'confirmed'")
    prod_path = os.path.join(raw_dir, PRODUCER)
    files = observer_files(raw_dir)
    if not os.path.exists(prod_path):
        raise Skip(f"missing measured input: results/paper2/raw/{PRODUCER}")
    if len(files) < 2:
        raise Skip(f"E-R9 needs at least two observer files (er9_obs_<role>.csv) in {os.path.relpath(raw_dir, ROOT)}; "
                   f"found {sorted(files)}")
    prod = pd.read_csv(prod_path)
    runs = sorted(prod["run"].unique())
    if run_id is None:
        if len(runs) != 1:
            raise ValueError(f"{PRODUCER} holds runs {runs}; pass run_id")
        run_id = runs[0]
    prod = prod[prod["run"] == run_id]
    ok = (prod["status"] == "succeeded") & (prod["replayed"] == 0) & prod["pid_hash"].notna()
    counts = {"payments_recorded": int(len(prod)), "payments_used": int(ok.sum()),
              "dropped_failed": int((prod["status"] != "succeeded").sum()),
              "dropped_replayed": int((prod["replayed"] != 0).sum())}
    prod = prod[ok].drop_duplicates("seq").reset_index(drop=True)
    if not len(prod):
        raise Skip("no successful payments in the producer file")

    obs = {role: pd.read_csv(p) for role, p in files.items()}
    obs = {r: df[df["run"] == run_id] for r, df in obs.items()}
    hosts = {r: str(df["host"].iloc[0]) if len(df) else "" for r, df in obs.items()}
    if any(not h for h in hosts.values()):
        raise Skip("an observer file has no rows for this run")
    need = {str(h) for h in prod["host"].unique()} | set(hosts.values())
    clocks = {h: host_clock(raw_dir, h, max_clock_uncertainty_s) for h in sorted(need)}
    off_prod = prod["host"].map(lambda h: clocks[str(h)].offset_s).to_numpy()
    t0 = prod[f"{origin}_ns"].to_numpy(dtype=np.int64)

    roles = sorted(obs)
    d = np.full((len(prod), len(roles)), np.inf)
    mismatch = foreign = 0
    for k, role in enumerate(roles):
        df = obs[role]
        first = df.groupby("seq")["first_seen_ns"].min().to_dict()       # exact integers: float64 would round ns
        have = prod["seq"].isin(first).to_numpy()
        ns = np.array([first[s] for s in prod["seq"][have]], dtype=np.int64)
        d[have, k] = (ns - t0[have]) / 1e9 + (clocks[hosts[role]].offset_s - off_prod[have])
        foreign += int((~df["seq"].isin(prod["seq"])).sum())
        h = df.drop_duplicates("seq").set_index("seq")["pid_hash"].dropna()
        want = prod.set_index("seq")["pid_hash"]
        both = h.index.intersection(want.index)
        mismatch += int((h.loc[both].astype(str) != want.loc[both].astype(str)).sum())
    if mismatch:
        raise ValueError(f"{mismatch} observer rows carry a payment hash that differs from the producer's")
    counts["observer_rows_without_producer_payment"] = foreign
    interval = {r: float(obs[r]["poll_interval_s"].max()) for r in roles}
    return Delays(run_id, roles, hosts, interval, d, prod["seq"].to_numpy(), clocks, str(prod["host"].iloc[0]),
                  origin, counts)


# ------------------------------------------------------------------ statistics

def h16_test(d: np.ndarray, t: float, method: str = DEFAULT_CI, n_boot: int = 10_000, seed: int = SEED,
             chunk: int = 500) -> Dict[str, Any]:
    """Observed joint silence (fewer than one observer on time) against the independence prediction, at slack t."""
    if method not in ("exact", "bootstrap"):
        raise ValueError("method must be 'exact' or 'bootstrap'")
    ind = np.asarray(d, dtype=float) <= t
    n = len(ind)
    if n < 1:
        raise ValueError("no payments")
    p = ind.mean(axis=0)
    independence = float(np.prod(1.0 - p))
    k = int((~ind.any(axis=1)).sum())
    lo, hi = cp_interval(k, n, DELTA)
    rng = np.random.default_rng(seed)
    diffs = []
    for start in range(0, n_boot, chunk):
        idx = rng.integers(0, n, (min(chunk, n_boot - start), n))
        b = ind[idx]
        diffs.append((~b.any(axis=2)).mean(axis=1) - np.prod(1.0 - b.mean(axis=1), axis=1))
    diffs = np.concatenate(diffs)
    b_lo, b_hi = float(np.quantile(diffs, 0.025)), float(np.quantile(diffs, 0.975))
    if method == "exact":
        above, below = lo > independence, hi < independence
    else:
        above, below = b_lo > 0, b_hi < 0
    verdict = "supported" if above else ("not supported: observed below independence" if below else "rejected")
    return {"t_s": t, "n": n, "observers": int(ind.shape[1]), "p_on_time": p.tolist(), "silent_joint": k,
            "observed": k / n, "ci_exact_low": lo, "ci_exact_high": hi, "independence": independence,
            "diff_boot_low": b_lo, "diff_boot_high": b_hi, "method": method, "verdict": verdict,
            "supported": bool(above)}


def _corr(d: np.ndarray) -> Optional[np.ndarray]:
    """Normal-scores correlation of the log-delays over the payments every observer saw (None if too few or the
    fit is degenerate)."""
    ok = np.all(np.isfinite(d) & (d > 0), axis=1)
    if ok.sum() < MIN_JOINT or d.shape[1] < 2:
        return None
    try:
        return fit_lognormal_copula(d[ok]).corr
    except np.linalg.LinAlgError:
        return None


def card_rail_rows(dl: Delays, seed: int, n_slack: int, n_joint: int) -> List[Dict[str, Any]]:
    """First-hop guarantee of the card rail (POST mode, level G1 observers) at f = 0 and 1, in E-R4 terms. The assumed
    observers of config/rails.yaml come first, under independence (the only model assumed inputs support). The
    measured observers take the place of the G1 observers and are evaluated four ways, all averaged over the rail's
    slack grid and multiplied by the rail's response success:

      independent  each observer's measured delay law, drawn independently
      copula       the same marginals with a Gaussian copula on the log-delay correlation of the payments every
                   observer saw (silences are drawn independently, so the copula cannot see a common silence)
      robust       the T2 LP on the measured on-time p_i and p_ij of the same payments at each slack (it sees
                   joint silence through p_ij)
      empirical    the quorum frequency in the measured joint delays at each slack"""
    prof = profiles.load(write=False)
    card = prof.rails["card"]
    joint = np.clip(dl.d, 0.0, None)
    N = joint.shape[1]
    meas = [ObserverSpec(f"er9_{r}", G1, empirical(joint[:, i])) for i, r in enumerate(dl.observers)]
    variants = (("assumed (config/rails.yaml)", card),
                ("measured (E-R9)", dataclasses.replace(card, observers=meas + [o for o in card.observers
                                                                                if o.level != G1])))
    C = _corr(dl.d)
    rows: List[Dict[str, Any]] = []
    for label, rail in variants:
        mi = engine.mode_input(rail, "POST", seed, n_slack=n_slack)
        measured = label.startswith("measured")
        for f in (0, 1):
            row: Dict[str, Any] = {"rail": "card", "mode": "POST", "f": f, "observers": label,
                                   "N": len(mi.observers), "independent": engine.guarantee(mi, f, "independent")}
            if measured:
                row["copula"] = engine.guarantee(mi, f, "copula", corr=C, seed=seed, n_joint=n_joint) \
                    if C is not None else float("nan")
                lp, emp = [], []
                for t in mi.slack:
                    ind = joint <= t
                    P = (ind.T.astype(float) @ ind.astype(float)) / len(ind)
                    lp.append(B.robust_quorum(N, f, B.pairwise_data(list(ind.mean(axis=0)), P)).value)
                    emp.append(np.mean(ind.sum(axis=1) >= f + 1))
                row["robust"], row["empirical"] = float(np.mean(lp)) * mi.success, float(np.mean(emp)) * mi.success
            rows.append(row)
    return rows


# ------------------------------------------------------------------ analysis and runner

def analyse(raw_dir: Optional[str] = None, cfg: Optional[Dict[str, Any]] = None, run_id: Optional[str] = None,
            origin: str = "created", card_rail: bool = True) -> Dict[str, Any]:
    """Everything E-R9 computes, as data frames and dicts, without writing a file. ``run`` writes it under
    results/paper2; a pilot analysis can call this with the pilot directory."""
    cfg = cfg or settings()
    quick = QUICK
    n_boot = 1000 if quick else int(cfg["resamples"])
    dl = load_delays(raw_dir or RAW, max_clock_uncertainty_s=float(cfg["max_clock_uncertainty_s"]), run_id=run_id,
                     origin=origin)
    d, names, t = dl.d, dl.observers, float(cfg["t_s"])
    n, N = d.shape
    u = dl.clock_uncertainty_s
    out: Dict[str, Any] = {"settings": cfg, "run": dl.run, "n": n, "observers": names, "k": N, "origin": origin,
                           "counts": dl.counts, "clock_uncertainty_s": u,
                           "clocks": {h: dataclasses.asdict(c) for h, c in dl.clocks.items()},
                           "poll_interval_s": dl.poll_interval_s, "hosts": dl.hosts}

    out["delays"] = pd.DataFrame([{
        "observer": r, "host": dl.hosts[r], "payments": n, "silent": int(np.sum(~np.isfinite(d[:, i]))),
        "negative_beyond_uncertainty": int(np.sum(d[:, i] < -u)), "poll_interval_s": dl.poll_interval_s[r],
        **quantiles(d[:, i])} for i, r in enumerate(names)])

    st = on_time_stats(d, t)
    pairs = [{"pair": f"{names[i]}-{names[j]}", "p_ij": float(st.P[i][j]), "p_i_times_p_j": st.p[i] * st.p[j],
              "phi_on_time": st.phi(i, j)} for i, j in itertools.combinations(range(N), 2)]
    out["on_time"] = {"p": dict(zip(names, st.p)), "pairs": pairs, "joint_silence": st.joint_silence}
    out["quorum"] = pd.DataFrame([{
        "f": f, "observed_quorum": st.quorum[f], "independent": B.poisson_binomial_tail(st.p, f + 1),
        "robust_LP_pairwise": B.robust_quorum(N, f, B.pairwise_data(st.p, st.P)).value} for f in range(min(N, 3))])

    h = h16_test(d, t, cfg["ci"], n_boot, SEED)
    out["h16"] = h
    sens = [h16_test(d, max(0.0, tt), cfg["ci"], n_boot, SEED) for tt in (t - u, t, t + u)]
    out["h16_clock_sensitivity"] = pd.DataFrame(sens)
    out["h16_stable_under_clock_uncertainty"] = len({s["verdict"] for s in sens}) == 1
    sweep = [h16_test(d, tt, cfg["ci"], n_boot, SEED) for tt in sorted({*SWEEP_T_S, t})]
    out["sweep"] = pd.DataFrame([{**s, "p_on_time": ";".join(f"{x:.4f}" for x in s["p_on_time"])} for s in sweep])

    rng = np.random.default_rng(SEED)
    out["log_delay"] = pd.DataFrame([{"pair": f"{names[i]}-{names[j]}", **log_delay_ci(d, i, j, n_boot, rng),
                                      "status": EXPLORATORY} for i, j in itertools.combinations(range(N), 2)])
    if card_rail:
        n_slack, n_joint = (41, 5_000) if quick else (101, 100_000)
        out["card_rail"] = pd.DataFrame(card_rail_rows(dl, SEED, n_slack, n_joint))
    out["n_boot"] = n_boot
    return out


def _limits(a: Dict[str, Any]) -> str:
    k, hosts = a["k"], sorted(set(a["hosts"].values()))
    ci = a["clock_uncertainty_s"]
    return (f"Limits: {k} observers ({', '.join(a['observers'])}) on host(s) {', '.join(hosts)}, so k = {k}"
            f"{' (two pollers, no webhook)' if k == 2 else ''}; one Stripe account in test mode, so the observers "
            f"share Stripe as their source and this measures their joint timing, not the independence of unrelated "
            f"systems. "
            f"Delays are measured from the producer's request time (an upper bound by up to one API round trip) after "
            f"correcting each host's clock with its SNTP offset (worst-case residual {ci:.3g} s), and each is "
            f"quantised by the poll interval (up to {max(a['poll_interval_s'].values()):g} s).")


def run() -> Dict[str, Any]:
    a = analyse()
    cfg, h, t = a["settings"], a["h16"], a["settings"]["t_s"]
    limits = _limits(a)
    t_src = cfg["t_s_source"] if cfg["amendment_found"] else "default: preregistration/paper2_amendment2.yaml absent"
    write_table("er9_delays", a["delays"], f"E-R9: first-sighting delay per card-rail observer, run {a['run']} "
                "(seconds, clock-corrected)", note=f"Silent: payments never seen in the observation window. {limits}")
    write_table("er9_quorum", a["quorum"], f"E-R9: on-time quorum at t = {t:g} s: observed, independence, T2 LP",
                note=f"Joint silence (no observer on time): {a['on_time']['joint_silence']:.4%} of {a['n']} payments. "
                     f"t is {t_src}. {limits}")
    h16_row = pd.DataFrame([{k: h[k] for k in ("t_s", "n", "observers", "silent_joint", "observed", "ci_exact_low",
                                              "ci_exact_high", "independence", "diff_boot_low", "diff_boot_high",
                                              "method", "verdict")}])
    write_table("er9_h16", h16_row, "E-R9: H16, joint silence (fewer than one observer on time, f = 0) against "
                "independence",
                note=f"Registered rule: supported if the 95% interval lies above the independence value. Method "
                     f"'{h['method']}' ({cfg['ci_source']}): exact = Clopper-Pearson interval of the observed "
                     f"frequency against prod(1 - p_i); bootstrap = percentile interval of observed minus "
                     f"independence, {a['n_boot']} resamples, seed {SEED}. Both intervals are in the row. t is "
                     f"{t_src}; settings read from Amendment 2: {cfg['amendment_found']}. Verdict stable when t "
                     f"moves by the clock uncertainty: {a['h16_stable_under_clock_uncertainty']}. {limits}")
    write_table("er9_logdelay_pairs", a["log_delay"], "E-R9 (exploratory): log-delay correlation per pair",
                note=f"{EXPLORATORY}. Pearson correlation of log-delays over payments both observers saw (positive "
                     f"delays only); percentile bootstrap, {a['n_boot']} resamples, seed {SEED}. Not part of the H16 "
                     f"verdict. {limits}")
    write_table("er9_h16_clock_sensitivity", a["h16_clock_sensitivity"], "E-R9: H16 with t shifted by the clock "
                "uncertainty", note=limits, supplement=True)
    write_table("er9_threshold_sweep", a["sweep"], "E-R9 (exploratory): joint silence against independence by t",
                note=f"{EXPLORATORY}. For choosing t before registration; the registered t is {t:g} s. {limits}",
                supplement=True)
    clocks = pd.DataFrame([{"host": c["host"], "offset_s": c["offset_s"], "uncertainty_s": c["uncertainty_s"],
                            "records": c["records"]} for c in a["clocks"].values()])
    write_table("er9_clock", clocks, "E-R9: clock offsets applied (true time minus host clock)",
                note="Median of the host's SNTP records; uncertainty = worst record uncertainty widened by half the "
                     "spread of the records' offsets.", supplement=True)
    if "card_rail" in a:
        write_table("er9_card_rail", a["card_rail"], "E-R9 to E-R4: card-rail first-hop guarantee with measured "
                    "observers", note="POST mode, observers at level G1 replaced by the measured ones (assumed "
                    "level G1, as the psp_charge_webhook of config/rails.yaml). Independent and copula draw from "
                    "the measured delay laws (the copula uses the measured log-delay correlation and cannot see "
                    "a common silence); robust is the T2 LP on the measured pairwise on-time frequencies; "
                    "empirical is the measured joint law itself, all on the rail's slack grid. A payment an "
                    "observer never saw counts as never on time. Rows labelled assumed are the unchanged config "
                    f"assumptions, independence only. {limits}")
    summary = {k: v for k, v in a.items() if not isinstance(v, pd.DataFrame)}
    for name in ("delays", "quorum", "log_delay", "sweep", "h16_clock_sensitivity", "card_rail"):
        if name in a:
            summary[name] = a[name].to_dict("records")
    summary["t_source"] = t_src
    write_json("er9_card_observers", summary)
    return {"t_s": t, "t_source": t_src, "n": a["n"], "observers": a["observers"], "H16": h["verdict"],
            "observed": h["observed"], "independence": h["independence"]}
