"""Joint observer-delay models that replace the independence assumption.

1. ``Independent``    the old model: delays mutually independent.
2. ``DomainMixture``  observers grouped into failure domains; each domain is
                      down with probability gamma_k and a down domain
                      silences its observers (delay inf), or delays them by
                      an outage-duration sampler for transient outages;
                      delays are conditionally independent given the domain
                      states. Proposition 4.4 is the one-domain case.
3. ``LogNormalCopula`` lognormal marginals joined by a Gaussian copula on the
                      log-delays, with a correlation matrix fitted to joint
                      receipt delays.

The distribution-free model is the T2 LP in ``bounds.py``; it takes the
on-time statistics that ``on_time_stats`` computes from joint trials.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from scipy.stats import norm

from .bounds import domain_count_pmf
from .window import Sampler


class JointModel:
    N: int

    def sample(self, rng: np.random.Generator, n: int) -> np.ndarray:
        """(n, N) matrix of observer delays."""
        raise NotImplementedError

    def quorum_prob(self, t: float, f: int, n: int = 200_000, seed: int = 0) -> float:
        """Monte Carlo Pr[at least f+1 delays <= t]."""
        d = self.sample(np.random.default_rng(seed), n)
        return float(np.mean((d <= t).sum(axis=1) >= f + 1))


@dataclass
class Independent(JointModel):
    observers: List[Sampler]

    def __post_init__(self) -> None:
        self.N = len(self.observers)

    def sample(self, rng: np.random.Generator, n: int) -> np.ndarray:
        return np.stack([o(rng, n) for o in self.observers], axis=1)


@dataclass
class DomainMixture(JointModel):
    observers: List[Sampler]
    domain_of: List[int]             # observer index -> domain index
    gammas: List[float]              # domain index -> probability the domain is down
    outage: Optional[Sampler] = None  # None: a down domain never reports (permanent silence)

    def __post_init__(self) -> None:
        self.N = len(self.observers)
        if len(self.domain_of) != self.N:
            raise ValueError("domain_of must name a domain for every observer")

    def sample(self, rng: np.random.Generator, n: int) -> np.ndarray:
        d = np.stack([o(rng, n) for o in self.observers], axis=1)
        down = rng.random((n, len(self.gammas))) < np.asarray(self.gammas)
        if self.outage is None:
            extra = np.where(down, np.inf, 0.0)
        else:
            extra = np.where(down, np.stack([self.outage(rng, n) for _ in self.gammas], axis=1), 0.0)
        for i, k in enumerate(self.domain_of):
            d[:, i] = d[:, i] + extra[:, k]
        return d

    def quorum_exact(self, t: float, f: int, on_time_up: Sequence[float]) -> float:
        """Exact Pr[at least f+1 on time] by a product over domains, given the
        on-time probability F_i(t) of each observer in an up domain (only for
        permanent silence)."""
        if self.outage is not None:
            raise ValueError("the exact value covers permanent silence only; use quorum_prob")
        K = len(self.gammas)
        groups = [[on_time_up[i] for i in range(self.N) if self.domain_of[i] == k] for k in range(K)]
        pmf = domain_count_pmf([len(g) for g in groups], self.gammas, groups)
        return float(pmf[f + 1:].sum())


@dataclass
class LogNormalCopula(JointModel):
    medians: Sequence[float]
    sigmas: Sequence[float]
    corr: np.ndarray

    def __post_init__(self) -> None:
        self.N = len(self.medians)
        self.corr = np.asarray(self.corr, dtype=float)
        np.linalg.cholesky(self.corr)  # must be positive definite

    def sample(self, rng: np.random.Generator, n: int) -> np.ndarray:
        z = rng.multivariate_normal(np.zeros(self.N), self.corr, size=n, method="cholesky")
        return np.asarray(self.medians) * np.exp(z * np.asarray(self.sigmas))


def equicorrelation(N: int, rho: float) -> np.ndarray:
    C = np.full((N, N), float(rho))
    np.fill_diagonal(C, 1.0)
    return C


def fit_lognormal_copula(delays: np.ndarray) -> LogNormalCopula:
    """Fit lognormal marginals (median, sigma of log) and the normal-scores
    correlation of the log-delays from an (n, N) matrix of joint delays with
    every entry finite and positive."""
    d = np.asarray(delays, dtype=float)
    if not np.all(np.isfinite(d)) or np.any(d <= 0):
        raise ValueError("fit on finite positive delays; treat silences separately as joint-silence data")
    logs = np.log(d)
    n = d.shape[0]
    ranks = np.argsort(np.argsort(logs, axis=0), axis=0) + 1
    scores = norm.ppf(ranks / (n + 1.0))
    corr = np.corrcoef(scores, rowvar=False)
    return LogNormalCopula(list(np.exp(np.median(logs, axis=0))), list(logs.std(axis=0, ddof=1)), corr)


@dataclass
class OnTimeStats:
    n: int
    p: List[float]
    P: np.ndarray                    # P[i][j] = Pr[A_i and A_j], P[i][i] = p_i
    joint_silence: float             # Pr[no observer on time]
    quorum: Dict[int, float] = field(default_factory=dict)  # f -> Pr[at least f+1 on time]

    def phi(self, i: int, j: int) -> float:
        """Correlation of the on-time indicators of observers i and j."""
        pi, pj = self.p[i], self.p[j]
        den = np.sqrt(pi * (1 - pi) * pj * (1 - pj))
        return float((self.P[i][j] - pi * pj) / den) if den > 0 else float("nan")


def on_time_stats(delays: np.ndarray, t: float) -> OnTimeStats:
    """Marginal, pairwise and joint-silence on-time statistics from joint
    trials (rows) at slack t; non-finite delays count as silent."""
    ind = np.asarray(delays, dtype=float) <= t
    n, N = ind.shape
    p = list(ind.mean(axis=0))
    P = (ind.T.astype(float) @ ind.astype(float)) / n
    cnt = ind.sum(axis=1)
    return OnTimeStats(n, p, P, float(np.mean(cnt == 0)), {f: float(np.mean(cnt >= f + 1)) for f in range(N)})


def log_delay_correlation(delays: np.ndarray) -> np.ndarray:
    """Pearson correlation of log-delays over rows where every delay is finite."""
    d = np.asarray(delays, dtype=float)
    ok = np.all(np.isfinite(d) & (d > 0), axis=1)
    return np.corrcoef(np.log(d[ok]), rowvar=False)


def pair_indices(N: int) -> List[Tuple[int, int]]:
    return list(itertools.combinations(range(N), 2))
