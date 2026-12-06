"""Window guarantee of a rail mode under each correlation model (E-R4, E-R6, E6').

For a rail and mode the slack is t = W - d_d - d_v (POST: the rail's window,
decision and void latency; ESCROW: the escrow window, decision and escrow
latency), drawn independently of the observer delays. The guarantee is

    Pr[at least f+1 observers on time] * s

under four models of the observer delays:

  independent  delays drawn independently from each observer's law
  domain       a common-cause domain silences every observer with prob gamma
               (Proposition 4.4 / T2' with one domain), independent otherwise
  copula       Gaussian copula with the observers' own marginals and a
               correlation matrix (measured when E-R3 data exist)
  robust       T2 LP at every t: the least quorum probability over all joint
               laws with the copula model's marginal and pairwise on-time
               probabilities (distribution-free given those statistics; a
               common cause enters only through the data, not through gamma)

Slack and delays are evaluated on a grid of slack quantiles, so the numbers
are deterministic for a fixed seed.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence

import numpy as np
from scipy.stats import norm

from meridian.rws import bounds as B
from meridian.rws.rails import RailProfile
from meridian.rws.window import Sampler, constant

MODELS = ("independent", "domain", "copula", "robust")
ESCROW_SUCCESS = 0.999  # escrow release/refund success, as in meridian.rws.scheduler


@dataclass
class ModeInput:
    rail: str
    mode: str                    # POST | ESCROW
    observers: List[str]
    marginals: np.ndarray        # (n_marg, N) sorted marginal samples per observer
    slack: np.ndarray            # slack quantile grid
    success: float


def _marginal_samples(samplers: Sequence[Sampler], rng: np.random.Generator, n: int) -> np.ndarray:
    return np.sort(np.stack([s(rng, n) for s in samplers], axis=1), axis=0)


def mode_input(p: RailProfile, mode: str, seed: int, n_marg: int = 20_000, n_slack: int = 101,
               escrow_window: Optional[float] = None) -> Optional[ModeInput]:
    rng = np.random.default_rng(seed)
    if mode == "POST":
        level = 1 if p.observers_at(1) else min(o.level for o in p.observers)
        obs = p.observers_at(level)
        w, d_v, s = p.window, p.void, p.void_success
    else:
        if not p.escrow_supported:
            return None
        obs = list(p.observers)
        w, d_v, s = constant(p.escrow_window if escrow_window is None else escrow_window), p.escrow_latency, \
            ESCROW_SUCCESS
    if not obs:
        return None
    n = 200_000
    slack = w(rng, n) - p.decision(rng, n) - d_v(rng, n)
    grid = np.quantile(slack, (np.arange(n_slack) + 0.5) / n_slack)
    return ModeInput(p.name, mode, [o.name for o in obs], _marginal_samples([o.latency for o in obs], rng, n_marg),
                     grid, s)


def on_time_marginals(mi: ModeInput) -> np.ndarray:
    """(n_slack, N): F_i(t) for each slack grid point."""
    n = mi.marginals.shape[0]
    return np.stack([np.searchsorted(mi.marginals[:, i], mi.slack, side="right") / n
                     for i in range(mi.marginals.shape[1])], axis=1)


def copula_delays(mi: ModeInput, corr: np.ndarray, rng: np.random.Generator, n: int) -> np.ndarray:
    """Joint delays with the observers' empirical marginals and a Gaussian copula."""
    N = mi.marginals.shape[1]
    z = rng.multivariate_normal(np.zeros(N), corr, size=n, method="cholesky")
    idx = np.clip((norm.cdf(z) * mi.marginals.shape[0]).astype(int), 0, mi.marginals.shape[0] - 1)
    return np.take_along_axis(mi.marginals, idx, axis=0)


def guarantee(mi: ModeInput, f: int, model: str, gamma: float = 0.0, corr: Optional[np.ndarray] = None,
              seed: int = 0, n_joint: int = 20_000) -> float:
    N = mi.marginals.shape[1]
    if N < f + 1:
        return 0.0
    q = on_time_marginals(mi)
    if model == "independent":
        v = np.mean([B.poisson_binomial_tail(row, f + 1) for row in q])
    elif model == "domain":
        v = (1.0 - gamma) * np.mean([B.poisson_binomial_tail(row, f + 1) for row in q])
    elif model in ("copula", "robust"):
        C = np.eye(N) if corr is None else np.asarray(corr)
        d = copula_delays(mi, C, np.random.default_rng(seed), n_joint)
        vals = []
        for t in mi.slack:
            ind = d <= t
            if model == "copula":
                vals.append(np.mean(ind.sum(axis=1) >= f + 1))
            else:
                p = ind.mean(axis=0)
                P = (ind.T.astype(float) @ ind.astype(float)) / len(ind)
                vals.append(B.robust_quorum(N, f, B.pairwise_data(p, P)).value)
        v = float(np.mean(vals))
    else:
        raise ValueError(model)
    return float(v) * mi.success


def adversary_gap(mi: ModeInput, f: int, joint: Optional[np.ndarray] = None, seed: int = 0,
                  n_joint: int = 20_000) -> Dict[str, float]:
    """T1 on a profile: L_f (realization-aware), P_obl (worst fixed set) and the
    upper end, from joint delays (independent draws unless ``joint`` rows are given)."""
    N = mi.marginals.shape[1]
    rng = np.random.default_rng(seed)
    if joint is None:
        d = copula_delays(mi, np.eye(N), rng, n_joint)
    else:
        d = joint[rng.integers(0, len(joint), n_joint)]
    t = mi.slack[rng.integers(0, len(mi.slack), n_joint)]
    srt = np.sort(d, axis=1)
    L = float(np.mean(srt[:, f] <= t)) * mi.success
    worst, arg = np.inf, ()
    for F in itertools.combinations(range(N), f):
        keep = [i for i in range(N) if i not in F]
        v = float(np.mean(d[:, keep].min(axis=1) <= t)) * mi.success
        if v < worst:
            worst, arg = v, F
    return {"L_f": L, "P_obl": worst, "upper": B.sandwich_upper(L, N, f), "worst_F": [mi.observers[i] for i in arg]}


def n_min(mi: ModeInput, f: int, model: str, target: float = 0.99, gamma: float = 0.0, rho: float = 0.0,
          n_max: int = 12, seed: int = 0) -> Optional[int]:
    """Least number of identical copies of the rail's fastest observer that
    reaches ``target`` under a model (None if no N <= n_max does)."""
    q = on_time_marginals(mi)
    best = int(np.argmax(q.mean(axis=0)))
    for N in range(f + 1, n_max + 1):
        sub = ModeInput(mi.rail, mi.mode, [mi.observers[best]] * N, np.repeat(mi.marginals[:, [best]], N, axis=1),
                        mi.slack, mi.success)
        C = np.full((N, N), rho)
        np.fill_diagonal(C, 1.0)
        if model == "robust":
            # exchangeable copies: the moment LP is exact (T2 iii); pairwise from the copula
            d = copula_delays(sub, C, np.random.default_rng(seed), 20_000)
            vals = []
            for t in sub.slack:
                ind = d <= t
                p = float(ind.mean())
                pij = float(np.mean(ind[:, 0] & ind[:, 1])) if N > 1 else p
                vals.append(B.moment_lp(N, f, N * p, N * (N - 1) / 2 * pij))
            v = float(np.mean(vals)) * sub.success
        else:
            v = guarantee(sub, f, model, gamma=gamma, corr=C, seed=seed)
        if v >= target:
            return N
    return None


def custom_input(rail: str, mode: str, names: List[str], samplers: Sequence[Sampler], window: float,
                 decision: Sampler, latency: Sampler, success: float, seed: int, n_marg: int = 20_000,
                 n_slack: int = 101) -> ModeInput:
    """A mode with an explicit hold or window length (escrow, payout hold)."""
    rng = np.random.default_rng(seed)
    n = 200_000
    slack = window - decision(rng, n) - latency(rng, n)
    grid = np.quantile(slack, (np.arange(n_slack) + 0.5) / n_slack)
    return ModeInput(rail, mode, list(names), _marginal_samples(samplers, rng, n_marg), grid, success)


ASSUMED_SCENARIOS = [
    {"label": "assumed rho=0.3 gamma=0.001", "rho": 0.3, "gamma": 0.001, "provenance": "assumed"},
    {"label": "assumed rho=0.6 gamma=0.01", "rho": 0.6, "gamma": 0.01, "provenance": "assumed"},
]


def correlation_scenarios() -> List[Dict]:
    """Measured correlation and joint silence from E-R3 when available (the
    Base Sepolia RPC observers), else the assumed sensitivity grid."""
    import json
    import os

    from .common import DERIVED

    p = os.path.join(DERIVED, "er3_correlation.json")
    if not os.path.exists(p):
        return [dict(s) for s in ASSUMED_SCENARIOS]
    with open(p) as fh:
        er3 = json.load(fh)
    rho = float(np.clip(er3.get("mean_offdiag_corr", 0.0), 0.0, 0.95))
    gamma = er3.get("monitor", {}).get("joint_silence_rate", er3.get("joint_silence", 0.0))
    return [{"label": "measured (Base Sepolia RPCs)", "rho": rho, "gamma": float(gamma), "provenance": "measured",
             "corr": er3.get("log_delay_corr"), "corr_observers": er3.get("observers")}]


STRUCTURAL = "structural"  # observers_provenance of a row that uses no observers (PRE, no payout hold)


def main_rows(rows: List[Dict], key_cols: Sequence[str], value_cols: Sequence[str], scen: List[Dict],
              independent_cols: Sequence[str]) -> List[Dict]:
    """One row per ``key_cols`` group from a model x scenario grid, for the main table.

    Where the group's observers are measured: the row of the measured scenario (all models). Otherwise the
    inputs are assumed (or the row uses no observers), the correlation models add no information beyond the
    assumption, so only the independent-model point value is kept and the other ``value_cols`` are blank.
    ``model_spread`` (largest minus smallest of the four model values; blank where they were not all computed)
    shows how far the models separate, so identical columns read as an agreement, not as a repeated column."""
    measured = {s["label"] for s in scen if s["provenance"] == "measured"}
    groups: Dict[tuple, List[Dict]] = {}
    for r in rows:
        groups.setdefault(tuple(r[k] for k in key_cols), []).append(r)
    out = []
    for g in groups.values():
        prov = g[0]["observers_provenance"]
        if prov == "measured":
            pick = dict(next((r for r in g if r["scenario"] in measured), g[0]))
            vals = [pick[m] for m in MODELS]
            pick["model_spread"] = max(vals) - min(vals)
            out.append(pick)
            continue
        r = dict(g[0])
        r.update({c: None for c in value_cols if c not in independent_cols})
        r["model_spread"] = None
        r["scenario"] = "independent model, assumed observers" if prov == "assumed" else "n/a, no observers used"
        out.append(r)
    return out


def corr_for(mi: ModeInput, sc: Dict) -> np.ndarray:
    """Correlation matrix for a mode: the measured matrix among measured RPC
    observers (others uncorrelated with them), else equicorrelation rho."""
    N = len(mi.observers)
    if sc.get("corr") and any(o.startswith("base_rpc") for o in mi.observers):
        C = np.eye(N)
        idx = {f"base_{n}": k for k, n in enumerate(sc["corr_observers"])}
        M = np.asarray(sc["corr"])
        for a, oa in enumerate(mi.observers):
            for b, ob in enumerate(mi.observers):
                if a != b and oa in idx and ob in idx:
                    C[a, b] = M[idx[oa], idx[ob]]
        w, V = np.linalg.eigh(C)  # keep it positive definite
        C = (V * np.clip(w, 1e-6, None)) @ V.T
        dg = np.sqrt(np.diag(C))
        return C / np.outer(dg, dg)
    C = np.full((N, N), sc["rho"])
    np.fill_diagonal(C, 1.0)
    return C
