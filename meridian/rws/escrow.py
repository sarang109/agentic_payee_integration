"""Optimal escrow hold (Paper 2, T4).

An escrow on a controlled hop holds funds for a window w. The expected cost is

    J(w; kappa) = kappa * (1 - c(w)) + phi * w + F0,

with c(w) the catch (for example Pr[d_(f+1) + d_d + d_e <= w] * s_e), kappa =
lambda * a * p the expected loss at stake and phi the delay cost per second.

(a) J has decreasing differences in (w, kappa), so by Topkis the minimizer set
    is nondecreasing in kappa.
(b) A common-cause event of probability gamma that silences every report
    before any deadline caps the catch at (1 - gamma) * s_e for every w.
(c) For N iid Exp(mu) observers with f suppressed adaptively and d_d = d_e =
    0, w*(kappa) = ln(kappa s_e C(N,f) (N-f) mu / phi) / ((N-f) mu) + o(1).

This replaces the fixed 600 s escrow window of ``config/rails.yaml`` with a
computed one; ``scheduler.py`` keeps the fixed window so old results stay
reproducible.
"""

from __future__ import annotations

from math import comb, exp, log
from typing import Callable, Optional, Tuple

import numpy as np
from scipy.optimize import minimize_scalar

from .window import Sampler

Catch = Callable[[float], float]


def exp_quorum_tail(w: float, N: int, f: int, mu: float) -> float:
    """Pr[fewer than f+1 of N iid Exp(mu) delays are <= w]."""
    if w <= 0:
        return 1.0
    g = 1.0 - exp(-mu * w)
    return sum(comb(N, j) * g ** j * exp(-(N - j) * mu * w) for j in range(f + 1))


def exp_catch(N: int, f: int, mu: float, s_e: float = 1.0, gamma: float = 0.0) -> Catch:
    """c(w) for iid exponential observers, optionally under a permanent
    common-cause silence of probability gamma independent of S_e."""
    return lambda w: (1.0 - gamma) * s_e * (1.0 - exp_quorum_tail(w, N, f, mu))


def mc_catch(observers, f: int, decision: Sampler, escrow_latency: Sampler, s_e: float,
             n: int = 100_000, seed: int = 0) -> Catch:
    """c(w) = Pr[d_(f+1) + d_d + d_e <= w] * s_e from samplers, with common
    random numbers so c is nondecreasing in w."""
    rng = np.random.default_rng(seed)
    if len(observers) < f + 1:
        return lambda w: 0.0
    mat = np.sort(np.stack([o(rng, n) for o in observers], axis=1), axis=1)
    need = np.sort(mat[:, f] + decision(rng, n) + escrow_latency(rng, n))
    return lambda w: s_e * float(np.searchsorted(need, w, side="right")) / n


def delayed_catch(c: Catch, delay: float) -> Catch:
    """c shifted by a fixed delay: Pr[T + delay <= w] = c(w - delay), 0 for w < delay. Used for the finality
    horizon and fallback latency of Lemma F, which the hold must cover on top of detection and action."""
    if not delay >= 0.0:
        raise ValueError("delay must be a non-negative number")
    if delay == 0.0:
        return c
    return lambda w: c(w - delay) if w >= delay else 0.0


def cost(c: Catch, w: float, kappa: float, phi: float, F0: float = 0.0) -> float:
    return kappa * (1.0 - c(w)) + phi * w + F0


def optimal_window(c: Catch, kappa: float, phi: float, w_max: float = 86_400.0,
                   grid: int = 4001, refine: bool = True) -> Tuple[float, float]:
    """(w*, J(w*)) by a log-spaced grid over (0, w_max] plus w = 0, then a
    bounded refinement around the best grid point when c is smooth. Returns
    the least minimizer on the grid."""
    ws = np.concatenate([[0.0], np.geomspace(1e-3, w_max, grid)])
    js = np.array([cost(c, w, kappa, phi) for w in ws])
    i = int(np.argmin(js))
    w0, j0 = float(ws[i]), float(js[i])
    if refine and 0 < i < len(ws) - 1:
        r = minimize_scalar(lambda w: cost(c, w, kappa, phi), bounds=(ws[i - 1], ws[i + 1]), method="bounded",
                            options={"xatol": 1e-6})
        if r.success and r.fun <= j0:
            return float(r.x), float(r.fun)
    return w0, j0


def log_law_window(N: int, f: int, mu: float, kappa: float, phi: float, s_e: float = 1.0) -> float:
    """Leading-order w*(kappa) for iid Exp(mu) observers (T4(c))."""
    arg = kappa * s_e * comb(N, f) * (N - f) * mu / phi
    return max(0.0, log(arg) / ((N - f) * mu)) if arg > 0 else 0.0


def common_cause_cap(gamma: float, s_e: float) -> float:
    """T4(b): no hold length catches more than (1 - gamma) * s_e."""
    return (1.0 - gamma) * s_e


def target_feasible(target: float, gamma: float, s_e: float) -> bool:
    """A guarantee target 1 - eps is reachable by some hold only if the
    common-cause cap allows it."""
    return common_cause_cap(gamma, s_e) >= target


def hold_for_target(c: Catch, target: float, w_max: float = 86_400.0) -> Optional[float]:
    """Least hold (to 1e-3 s) whose catch reaches ``target``; None if no hold
    up to w_max does (for example above the common-cause cap)."""
    if c(w_max) < target:
        return None
    lo, hi = 0.0, w_max
    while hi - lo > 1e-3:
        mid = 0.5 * (lo + hi)
        lo, hi = (lo, mid) if c(mid) >= target else (mid, hi)
    return hi
