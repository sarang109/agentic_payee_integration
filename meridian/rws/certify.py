"""Statistical certification of undo probabilities (Paper 2, T5).

One-sided Clopper-Pearson lower bounds turn trial counts into guarantees that
hold with stated confidence. With n i.i.d. joint timing trials (k_T timing
failures, a timing failure being fewer than f+1 observers on time) and m
response trials (k_S failures), and timing independent of response success,

    L_cert = CP_low(n - k_T, n; delta1) * CP_low(m - k_S, m; delta2)

lower-bounds the realization-aware undo probability with confidence at least
1 - delta1 - delta2 (union bound). End-to-end trials that observe timing and
success together need one factor only.

Certificates name the measurement environment: test-mode trials certify the
sandbox, not production rails.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass
from math import ceil, comb, log
from typing import Dict, FrozenSet, Mapping, Sequence, Tuple

import numpy as np
from scipy.stats import beta

from .bounds import robust_quorum_box


def cp_lower(successes: int, n: int, delta: float) -> float:
    """One-sided (1 - delta) Clopper-Pearson lower bound on a success rate."""
    if n <= 0 or successes <= 0:
        return 0.0
    if successes > n:
        raise ValueError("successes > n")
    return float(beta.ppf(delta, successes, n - successes + 1))


def cp_upper(successes: int, n: int, delta: float) -> float:
    """One-sided (1 - delta) Clopper-Pearson upper bound."""
    if n <= 0 or successes >= n:
        return 1.0
    return float(beta.ppf(1.0 - delta, successes + 1, n - successes))


def cp_interval(successes: int, n: int, delta: float) -> Tuple[float, float]:
    """Two-sided (1 - delta) Clopper-Pearson interval."""
    return cp_lower(successes, n, delta / 2.0), cp_upper(successes, n, delta / 2.0)


def trials_needed(target: float, delta: float) -> int:
    """Zero-failure trials needed to certify a rate >= target at confidence
    1 - delta: the least n with target**n <= delta, i.e. n >= ln(delta) /
    ln(target)."""
    if not 0 < target < 1:
        raise ValueError("target must be in (0, 1)")
    n = ceil(log(delta) / log(target) - 1e-12)
    while cp_lower(n, n, delta) < target:
        n += 1
    return n


def trials_needed_product(target: float, delta: float, factors: int = 2) -> int:
    """Zero-failure trials per factor when the guarantee is a product of
    ``factors`` separately certified factors, the confidence split evenly."""
    return trials_needed(target ** (1.0 / factors), delta / factors)


@dataclass(frozen=True)
class Certified:
    value: float
    confidence: float
    method: str
    detail: Dict[str, object]


def certify_end_to_end(n: int, failures: int, delta: float) -> Certified:
    """Trials that observe timing and response success together."""
    v = cp_lower(n - failures, n, delta)
    return Certified(v, 1.0 - delta, "cp_end_to_end", {"n": n, "failures": failures, "delta": delta})


def certify_two_factor(n: int, k_T: int, m: int, k_S: int, delta1: float, delta2: float) -> Certified:
    """T5: timing and response certified separately (timing independent of
    response success is a hypothesis the certificate states)."""
    v = cp_lower(n - k_T, n, delta1) * cp_lower(m - k_S, m, delta2)
    return Certified(v, 1.0 - delta1 - delta2, "cp_two_factor",
                     {"n": n, "k_T": k_T, "m": m, "k_S": k_S, "delta1": delta1, "delta2": delta2})


def confidence_box(n: int, single: Sequence[int], pairs: Mapping[Tuple[int, int], int],
                   delta: float) -> Dict[FrozenSet[int], Tuple[float, float]]:
    """Simultaneous (Bonferroni) two-sided Clopper-Pearson intervals for the
    N marginal and C(N,2) pairwise on-time probabilities from n trials.
    ``single[i]`` counts trials with observer i on time and ``pairs[(i, j)]``
    trials with both on time."""
    N = len(single)
    M = N + comb(N, 2)
    box: Dict[FrozenSet[int], Tuple[float, float]] = {}
    for i in range(N):
        box[frozenset([i])] = cp_interval(single[i], n, delta / M)
    for i, j in itertools.combinations(range(N), 2):
        k = pairs[(i, j)] if (i, j) in pairs else pairs[(j, i)]
        box[frozenset([i, j])] = cp_interval(k, n, delta / M)
    return box


def certify_quorum_from_pairs(n: int, single: Sequence[int], pairs: Mapping[Tuple[int, int], int], f: int,
                              delta: float) -> Certified:
    """Lower bound on Pr[at least f+1 on time] that needs no correlation model
    when only per-observer and pairwise counts are available: the T2 LP over
    the whole confidence box. If joint trials record the quorum event itself,
    ``certify_end_to_end`` on that outcome is tighter and should be used."""
    box = confidence_box(n, single, pairs, delta)
    res = robust_quorum_box(len(single), f, box)
    pair_counts = {f"{min(i, j)},{max(i, j)}": int(k) for (i, j), k in pairs.items()}
    return Certified(res.value, 1.0 - delta, "lp_box",
                     {"n": n, "f": f, "delta": delta, "single": [int(x) for x in single], "pairs": pair_counts})


def counts_from_indicators(ind: np.ndarray) -> Tuple[int, list, Dict[Tuple[int, int], int]]:
    """(n, single counts, pair counts) from an (n, N) boolean on-time matrix."""
    ind = np.asarray(ind, dtype=bool)
    n, N = ind.shape
    single = [int(ind[:, i].sum()) for i in range(N)]
    pairs = {(i, j): int((ind[:, i] & ind[:, j]).sum()) for i, j in itertools.combinations(range(N), 2)}
    return n, single, pairs
