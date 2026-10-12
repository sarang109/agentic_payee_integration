"""Undo-probability bounds by adversary class and by dependence model (Paper 2).

Notation (Paper 2, Section 4): N relevant observers with delays d_i, a
suppression budget f, slack t = W - d_d - d_v, response success S, on-time
events A_i = {d_i <= t}, and

    L_f = Pr[{d_(f+1) <= t} and S].

T1 (sandwich). P_ad is the worst-case undo probability against an adversary
that suppresses f reports after seeing the delays, P_obl against one that
fixes the suppressed set F before they are realized:

    P_ad = L_f <= P_obl <= 1 - (1 - L_f) / C(N, f).

T2 (correlation-robust quorum). R_f is the least value of Pr[sum_i 1{A_i} >=
f+1] over all laws on {0,1}^N with the given marginal and pairwise on-time
probabilities. It is the value of a linear program over the 2^N atoms; the
binomial-moment relaxation only uses S1 = sum p_i and S2 = sum p_ij, and for
f = 0 the Dawson-Sankoff inequality is its closed form.

T2' (failure domains). Observers sit in independent failure domains; a down
domain silences all of its observers.

Discrete joint laws are lists of atoms ``(prob, delays, t, s)`` with
``delays`` a length-N sequence (``inf`` = never on time) and ``s`` in {0, 1}.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass
from math import comb, floor, inf
from typing import Dict, FrozenSet, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np
from scipy.optimize import linprog

Atom = Tuple[float, Sequence[float], float, int]


# ---------------------------------------------------------------- T1 sandwich

def sandwich_upper(L: float, N: int, f: int) -> float:
    """Right end of T1: 1 - (1 - L_f) / C(N, f)."""
    if N < f + 1:
        raise ValueError("T1 needs at least f+1 relevant observers")
    return 1.0 - (1.0 - L) / comb(N, f)


def sandwich_gap_max(L: float, N: int, f: int) -> float:
    """Largest possible P_obl - P_ad for a given L_f: (1 - L_f)(1 - 1/C(N,f))."""
    return (1.0 - L) * (1.0 - 1.0 / comb(N, f))


def _kth(delays: Sequence[float], k: int) -> float:
    s = sorted(delays)
    return s[k - 1] if k <= len(s) else inf


def p_adaptive(law: Iterable[Atom], f: int) -> float:
    """P_ad = L_f for a discrete joint law."""
    return float(sum(p for p, d, t, s in law if s and _kth(d, f + 1) <= t))


def p_fixed_set(law: Iterable[Atom], F: FrozenSet[int]) -> float:
    """Undo probability when the reports of the observers in F are suppressed:
    Pr[{H_F <= t} and S] with H_F = min_{i not in F} d_i."""
    out = 0.0
    for p, d, t, s in law:
        rest = [x for i, x in enumerate(d) if i not in F]
        if s and rest and min(rest) <= t:
            out += p
    return out


def p_oblivious(law: Sequence[Atom], N: int, f: int) -> Tuple[float, FrozenSet[int]]:
    """P_obl and a worst set F. A randomized choice of F independent of the
    delays is a mixture over pure sets, so the minimum over pure sets is the
    worst case."""
    best, arg = inf, frozenset()
    for F in itertools.combinations(range(N), f):
        v = p_fixed_set(law, frozenset(F))
        if v < best:
            best, arg = v, frozenset(F)
    return best, arg


def p_oblivious_independent(on_time: np.ndarray, s: np.ndarray | float, f: int) -> float:
    """P_obl when d_1..d_N are mutually independent, independent of (t, S) and
    totally ordered by first-order stochastic dominance. ``on_time`` holds
    F_i(t) per draw of t, shape (n_t, N) or (N,); the worst F removes the f
    largest F_i(t), the same set for every t under the ordering, and
    P_obl = E[1_S (1 - prod_{i not in F*} (1 - F_i(t)))]."""
    q = np.atleast_2d(np.asarray(on_time, dtype=float))
    order = np.argsort(-q.mean(axis=0), kind="stable")
    keep = np.sort(order[f:])
    val = 1.0 - np.prod(1.0 - q[:, keep], axis=1)
    return float(np.mean(np.asarray(s, dtype=float) * val))


def tight_oblivious_law(N: int, f: int, L: float) -> List[Atom]:
    """A law attaining the right end of T1 for a given L_f: with weight L all
    observers are on time; with weight 1 - L a uniformly random f-subset is on
    time (delay 0) and the rest are never on time."""
    law: List[Atom] = []
    if L > 0:
        law.append((L, [0.0] * N, 0.0, 1))
    subsets = list(itertools.combinations(range(N), f))
    for sub in subsets:
        d = [0.0 if i in sub else inf for i in range(N)]
        law.append(((1.0 - L) / len(subsets), d, 0.0, 1))
    return law


def random_discrete_law(rng: np.random.Generator, N: int, n_atoms: int = 6) -> List[Atom]:
    grid = np.array([0.0, 1.0, 2.0, 3.0, 5.0, inf])
    w = rng.dirichlet(np.ones(n_atoms))
    return [(float(w[a]), list(rng.choice(grid, size=N)), float(rng.choice([0.5, 1.5, 2.5, 4.0])),
             int(rng.random() < 0.9)) for a in range(n_atoms)]


# ------------------------------------------------- independence (reference)

def poisson_binomial_pmf(p: Sequence[float]) -> np.ndarray:
    pmf = np.array([1.0])
    for x in p:
        pmf = np.convolve(pmf, [1.0 - x, x])
    return pmf


def poisson_binomial_tail(p: Sequence[float], k: int) -> float:
    """Pr[at least k of independent events with probabilities p occur]."""
    return float(poisson_binomial_pmf(p)[k:].sum())


# ------------------------------------------------------------ T2 robust LP

def _atom_matrix(N: int) -> np.ndarray:
    """Rows are the 2^N atoms of {0,1}^N (bit i = A_i occurs)."""
    return np.array(list(itertools.product([0, 1], repeat=N)), dtype=np.int8)[:, ::-1]


@dataclass
class LPResult:
    value: float
    law: Dict[Tuple[int, ...], float]  # extremal law on {0,1}^N, atoms with mass > 1e-12
    status: str


def event_lp(N: int, target: Sequence[int], eq: Sequence[Tuple[np.ndarray, float]] = (),
             box: Sequence[Tuple[np.ndarray, float, float]] = (), maximize: bool = False) -> LPResult:
    """Extreme value of Pr[target atoms] over laws on {0,1}^N.

    ``target`` is a 0/1 vector over atoms; ``eq`` holds (indicator, prob)
    equalities and ``box`` (indicator, lo, hi) bounds, each indicator a 0/1
    vector over atoms. Atoms are ordered as in ``_atom_matrix``."""
    n = 2 ** N
    c = np.asarray(target, dtype=float) * (-1.0 if maximize else 1.0)
    A_eq = [np.ones(n)] + [np.asarray(a, dtype=float) for a, _ in eq]
    b_eq = [1.0] + [float(v) for _, v in eq]
    A_ub, b_ub = [], []
    for a, lo, hi in box:
        a = np.asarray(a, dtype=float)
        A_ub += [a, -a]
        b_ub += [float(hi), -float(lo)]
    res = linprog(c, A_ub=np.array(A_ub) if A_ub else None, b_ub=np.array(b_ub) if b_ub else None,
                  A_eq=np.array(A_eq), b_eq=np.array(b_eq), bounds=[(0, None)] * n, method="highs")
    if res.status != 0:
        return LPResult(float("nan"), {}, res.message)
    atoms = _atom_matrix(N)
    law = {tuple(int(b) for b in atoms[i]): float(x) for i, x in enumerate(res.x) if x > 1e-12}
    val = float(np.dot(np.asarray(target, dtype=float), res.x))
    return LPResult(val, law, "optimal")


def _intersections(N: int, data: Mapping[FrozenSet[int], float]) -> List[Tuple[np.ndarray, float]]:
    atoms = _atom_matrix(N)
    return [(atoms[:, sorted(S)].all(axis=1).astype(float), v) for S, v in data.items()]


def pairwise_data(p: Sequence[float], P: np.ndarray) -> Dict[FrozenSet[int], float]:
    """Intersection data {i}: p_i and {i,j}: p_ij from a symmetric matrix P."""
    N = len(p)
    out: Dict[FrozenSet[int], float] = {frozenset([i]): float(p[i]) for i in range(N)}
    for i, j in itertools.combinations(range(N), 2):
        out[frozenset([i, j])] = float(P[i][j])
    return out


def quorum_target(N: int, f: int) -> np.ndarray:
    return (_atom_matrix(N).sum(axis=1) >= f + 1).astype(float)


def robust_quorum(N: int, f: int, data: Mapping[FrozenSet[int], float],
                  joint_silence: Optional[float] = None) -> LPResult:
    """R_f: least Pr[at least f+1 on time] over laws matching the intersection
    data (any order: marginals, pairs, triples, ...), optionally also the
    joint-silence probability Pr[no observer on time]."""
    eq = _intersections(N, data)
    if joint_silence is not None:
        eq.append(((_atom_matrix(N).sum(axis=1) == 0).astype(float), joint_silence))
    return event_lp(N, quorum_target(N, f), eq)


def robust_quorum_box(N: int, f: int, box: Mapping[FrozenSet[int], Tuple[float, float]]) -> LPResult:
    """R_f over every law whose intersection probabilities lie in the given
    intervals (the confidence box of T5). Box constraints keep it an LP."""
    atoms = _atom_matrix(N)
    rows = [(atoms[:, sorted(S)].all(axis=1).astype(float), lo, hi) for S, (lo, hi) in box.items()]
    return event_lp(N, quorum_target(N, f), box=rows)


def robust_undo_lp(N: int, f: int, data: Mapping[FrozenSet[int], float], s_v: float,
                   joint_with_s: Optional[Mapping[FrozenSet[int], float]] = None) -> float:
    """T2(ii). If S is independent of the on-time vector the realization-aware
    undo probability is at least R_f * s_v. Otherwise S is observer N (an extra
    event) and ``joint_with_s`` gives Pr[A_i and S] (and any other
    intersections involving index N); the LP then bounds Pr[quorum and S]."""
    if joint_with_s is None:
        return robust_quorum(N, f, data).value * s_v
    M = N + 1
    atoms = _atom_matrix(M)
    target = ((atoms[:, :N].sum(axis=1) >= f + 1) & (atoms[:, N] == 1)).astype(float)
    eq = _intersections(M, {**data, frozenset([N]): s_v, **joint_with_s})
    return event_lp(M, target, eq).value


def exchangeable_data(N: int, q: float, rho: float) -> Tuple[List[float], np.ndarray]:
    """Marginals q and pairwise p_ij = q^2 + rho q (1 - q): rho is the
    correlation between on-time indicators."""
    pij = q * q + rho * q * (1.0 - q)
    P = np.full((N, N), pij)
    np.fill_diagonal(P, q)
    return [q] * N, P


def binomial_moments(p: Sequence[float], P: np.ndarray) -> Tuple[float, float]:
    N = len(p)
    return float(sum(p)), float(sum(P[i][j] for i, j in itertools.combinations(range(N), 2)))


def moment_lp(N: int, f: int, S1: float, S2: float) -> float:
    """R_f^BM: the binomial-moment relaxation (Boros-Prekopa discrete moment
    problem). Variables v_k = Pr[exactly k on time], k = 0..N."""
    k = np.arange(N + 1)
    A_eq = np.vstack([np.ones(N + 1), k, k * (k - 1) / 2.0])
    res = linprog((k >= f + 1).astype(float), A_eq=A_eq, b_eq=[1.0, S1, S2], bounds=[(0, None)] * (N + 1),
                  method="highs")
    return float(res.fun) if res.status == 0 else float("nan")


def dawson_sankoff(S1: float, S2: float) -> float:
    """Dawson-Sankoff lower bound on Pr[union of events]: with k = 1 +
    floor(2 S2 / S1), 2 S1/(k+1) - 2 S2/(k(k+1)). This is R_0^BM."""
    if S1 <= 0:
        return 0.0
    k = 1 + floor(2.0 * S2 / S1 + 1e-12)
    return max(0.0, 2.0 * S1 / (k + 1) - 2.0 * S2 / (k * (k + 1)))


# ------------------------------------------------------ T2' failure domains

def domain_count_pmf(sizes: Sequence[int], gammas: Sequence[float], q: float | Sequence[Sequence[float]]) -> np.ndarray:
    """Distribution of the number of on-time observers. Domain k holds
    sizes[k] observers and is down with probability gammas[k]; inside an up
    domain observers are conditionally independent and on time with
    probability q (a scalar, or one list of probabilities per domain)."""
    pmf = np.array([1.0])
    for k, n_k in enumerate(sizes):
        if n_k == 0:
            continue
        qs = [q] * n_k if np.isscalar(q) else list(q[k])  # type: ignore[index]
        up = poisson_binomial_pmf(qs)
        dom = (1.0 - gammas[k]) * up
        dom[0] += gammas[k]
        pmf = np.convolve(pmf, dom)
    return pmf


def domain_quorum(sizes: Sequence[int], gammas: Sequence[float], q, r: int) -> float:
    """Pr[at least r observers on time] under the failure-domain model."""
    return float(domain_count_pmf(sizes, gammas, q)[r:].sum())


def compositions(N: int, K: int) -> Iterable[Tuple[int, ...]]:
    """Allocations of N observers to K domains (empty domains allowed)."""
    for cut in itertools.combinations(range(N + K - 1), K - 1):
        prev, parts = -1, []
        for c in cut + (N + K - 1,):
            parts.append(c - prev - 1)
            prev = c
        yield tuple(parts)


def best_allocation(N: int, gammas: Sequence[float], q: float, r: int) -> Tuple[Tuple[int, ...], float]:
    """Exhaustive search over allocations (practical for N <= 12)."""
    best, arg = -1.0, ()
    for alloc in compositions(N, len(gammas)):
        v = domain_quorum(alloc, gammas, q, r)
        if v > best + 1e-15:
            best, arg = v, alloc
    return arg, best
