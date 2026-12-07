"""Statistical certification of undo probabilities (Paper 2, T5, Prop. E, T6).

One-sided Clopper-Pearson lower bounds turn trial counts into guarantees that
hold with stated confidence. With n i.i.d. joint timing trials (k_T timing
failures, a timing failure being fewer than f+1 observers on time) and m
response trials (k_S failures), and timing independent of response success,

    L_cert = CP_low(n - k_T, n; delta1) * CP_low(m - k_S, m; delta2)

lower-bounds the realization-aware undo probability with confidence at least
1 - delta1 - delta2 (union bound). End-to-end trials that observe timing and
success together need one factor only.

Proposition E (evidence budget): ``budget`` plans zero-failure trial counts
for a product of k factors; ``pool`` decides whether outcome counts from
several sources may be pooled; ``with_fallback`` is Lemma F (ii).

T6 (anytime validity). Clopper-Pearson holds for a sample size fixed in
advance. For outcomes arriving one at a time, with S successes in n outcomes
and a mixing prior Beta(alpha, 1) fixed in advance,

    M_n(p0) = alpha * B(S + alpha, n - S + 1) / (p0^S (1 - p0)^(n - S))

is a nonnegative martingale with M_0 = 1 under i.i.d. Bernoulli(p0) outcomes,
so by Ville's inequality l_n = inf{p0 : M_n(p0) < 1/delta} satisfies
Pr[exists n : p < l_n] <= delta. ``cs_lower`` computes l_n, and
``AnytimeMonitor`` re-evaluates it after every outcome (revocation rule).

Certificates name the measurement environment: test-mode trials certify the
sandbox, not production rails.
"""

from __future__ import annotations

import itertools
from collections import deque
from dataclasses import dataclass
from math import ceil, comb, exp, isfinite, log, log1p
from typing import Deque, Dict, FrozenSet, Mapping, Optional, Sequence, Tuple

import numpy as np
from scipy.optimize import brentq
from scipy.special import betaln, gammaln
from scipy.stats import beta, fisher_exact, ks_2samp

from .bounds import robust_quorum_box

POOLING_ASSUMPTIONS = (
    "identical-probability: every pooled source has the same per-trial undo probability for the context the "
    "certificate names, so the pooled count is a sample from one Bernoulli(p) and the bound is a statement about p",
    "independence-given-context: trials are independent given that context (no state shared between trials, such as "
    "one account, one day or one rate-limit window, that moves the success probability together)",
    "sampling-independent-of-outcomes: which trials were run, stopped, excluded or kept does not depend on what they "
    "returned",
    "diagnostic-only: the homogeneity tests (Fisher exact, Freeman-Halton, Kolmogorov-Smirnov) can reject the first "
    "assumption; failing to reject does not establish it or the second, and their power at a few hundred trials per "
    "source is low",
)
POOL_MC_DRAWS = 20_000      # Monte Carlo tables for the homogeneity test with three or more sources
POOL_MC_SEED = 20261204     # fixed, so a pooling decision is reproducible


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


# ------------------------------------------------- Proposition E: evidence budget

@dataclass(frozen=True)
class Budget:
    """Zero-failure Clopper-Pearson plan for a guarantee that is the product of
    ``factors`` separately certified factors (Proposition E)."""
    factors: int
    per_factor_target: float   # target ** (1 / factors)
    per_factor_delta: float    # delta / factors (Bonferroni)
    n_per_factor: int
    n_total: int               # factors * n_per_factor
    end_to_end: int            # trials for one end-to-end factor at (target, delta)


def budget(target: float, delta: float, factors: int = 1) -> Budget:
    """Proposition E: equal per-factor targets target**(1/k) minimise the total
    number of trials for a product of k factors at a Bonferroni split delta/k;
    each factor then needs about k ln(delta/k) / ln(target) zero-failure trials."""
    if not 0 < target < 1:
        raise ValueError("target must be in (0, 1)")
    if not 0 < delta < 1:
        raise ValueError("delta must be in (0, 1)")
    if isinstance(factors, bool) or not isinstance(factors, int) or factors < 1:
        raise ValueError("factors must be a positive integer")
    n = trials_needed_product(target, delta, factors)
    return Budget(factors, target ** (1.0 / factors), delta / factors, n, factors * n, trials_needed(target, delta))


@dataclass(frozen=True)
class Pooled:
    """Pooled counts and the homogeneity check behind them (Proposition E iv). ``assumptions`` states what a pooled
    bound rests on; the p-value is a diagnostic of one of them (a rejection is a reason not to pool), not evidence for
    any of them."""
    successes: int
    n: int
    homogeneity_p: float           # smallest p-value of the tests run (1.0 for a single source)
    homogeneous: bool              # no test rejected at the pre-specified level
    test: str                      # which tests were run
    sources: Dict[str, Tuple[int, int]]
    assumptions: Tuple[str, ...] = POOLING_ASSUMPTIONS    # what pooling assumes; the tests are diagnostics of the first


def _log_table_prob(s: np.ndarray, ns: np.ndarray) -> np.ndarray:
    """log prod_i C(n_i, s_i), the table probability under homogeneity up to a
    constant fixed by the margins."""
    return np.sum(gammaln(ns + 1) - gammaln(s + 1) - gammaln(ns - s + 1), axis=-1)


def pool(sources: Mapping[str, Tuple[int, int]], latencies: Optional[Mapping[str, Sequence[float]]] = None,
         alpha: float = 0.05) -> Pooled:
    """Pool success counts ``sources[name] = (successes, n)`` of one action
    observed in several contexts, with a pre-specified homogeneity check.

    Counts: the null is that every source has the same success probability
    (more precisely, that the outcomes are exchangeable across sources), tested
    conditionally on the margins. Two sources: two-sided Fisher exact test.
    Three or more: the Freeman-Halton extension (a table is at least as extreme
    as the observed one when its hypergeometric probability is not larger),
    with the p-value estimated from ``POOL_MC_DRAWS`` multivariate
    hypergeometric tables drawn with the fixed seed ``POOL_MC_SEED`` as
    (1 + #extreme) / (1 + draws).

    Latencies (optional, one sample per source): the null is that the latency
    distributions are equal; two-sample Kolmogorov-Smirnov test, two-sided, for
    every pair of sources, Bonferroni-adjusted when there are more than two.
    Non-finite latencies (timeouts) are dropped before the test.

    ``homogeneous`` is False when any p-value is below ``alpha``. Not rejecting
    does not show exchangeability: pooling stays an assumption the certificate
    records (``Pooled.assumptions`` lists what it is), and the pooled and
    unpooled certificates are reported together. The tests are diagnostics:
    they never make pooling valid, they can only argue against it."""
    if not 0 < alpha < 1:
        raise ValueError("alpha must be in (0, 1)")
    if not sources:
        raise ValueError("at least one source is needed")
    clean: Dict[str, Tuple[int, int]] = {}
    for name, (s, n) in sources.items():
        if int(s) != s or int(n) != n or not 0 <= s <= n or n < 1:
            raise ValueError(f"source {name!r}: need integers 0 <= successes <= n and n >= 1")
        clean[str(name)] = (int(s), int(n))
    names = list(clean)
    succ = np.array([clean[k][0] for k in names])
    ns = np.array([clean[k][1] for k in names])
    total_s, total_n = int(succ.sum()), int(ns.sum())
    if len(names) == 1:
        return Pooled(total_s, total_n, 1.0, True, "single_source", clean)
    if len(names) == 2:
        p_counts = float(fisher_exact([[succ[0], ns[0] - succ[0]], [succ[1], ns[1] - succ[1]]],
                                      alternative="two-sided")[1])
        tests = ["fisher_exact_two_sided"]
    else:
        rng = np.random.default_rng(POOL_MC_SEED)
        draws = rng.multivariate_hypergeometric(ns, total_s, size=POOL_MC_DRAWS)
        extreme = _log_table_prob(draws, ns) <= _log_table_prob(succ, ns) + 1e-7
        p_counts = float((1 + extreme.sum()) / (1 + POOL_MC_DRAWS))
        tests = [f"freeman_halton_mc(draws={POOL_MC_DRAWS},seed={POOL_MC_SEED})"]
    p_values = [p_counts]
    if latencies is not None:
        if set(latencies) != set(clean):
            raise ValueError("latencies must be given for every source and only for those")
        lat = {}
        for k in names:
            x = np.asarray(latencies[k], dtype=float)
            x = x[np.isfinite(x)]
            if not len(x):
                raise ValueError(f"source {k!r}: no finite latency")
            lat[k] = x
        pairs = list(itertools.combinations(names, 2))
        p_min = min(float(ks_2samp(lat[a], lat[b]).pvalue) for a, b in pairs)
        p_values.append(min(1.0, len(pairs) * p_min))
        tests.append("ks_2samp" if len(pairs) == 1 else "ks_2samp_pairwise_bonferroni")
    p = min(p_values)
    return Pooled(total_s, total_n, p, p >= alpha, "+".join(tests), clean)


# ------------------------------------------------------------------ selection and confirmation

@dataclass(frozen=True)
class SamplingPlan:
    """What was sampled and how a configuration was chosen, fixed before the confirmation data exist. Its identifier
    (``plan_id``) goes into the evidence context and the certificate (``meridian-r/3``), so a bound names the plan it
    came from.

    ``candidates`` are the configurations considered (policies, holds, fallbacks, alphas); ``selection`` states the
    rule that picks one from the development data alone; ``dev`` and ``confirm`` are the SHA-256 digests of the two
    datasets, which must differ; ``groups`` are the (account configuration, period) cells the confirmation data were
    collected in and are reported separately; ``delta`` is the confidence level of the confirmation bound."""

    candidates: Tuple[str, ...]
    selection: str
    dev: str
    confirm: str
    delta: float
    groups: Tuple[Tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        if not self.candidates or len(set(self.candidates)) != len(self.candidates):
            raise ValueError("candidates must be non-empty and distinct")
        if not self.selection.strip():
            raise ValueError("the selection rule must be stated")
        if self.dev == self.confirm:
            raise ValueError("confirmation data must be a different dataset from the development data")
        if not 0 < self.delta < 1:
            raise ValueError("delta must be in (0, 1)")

    def body(self) -> Dict[str, object]:
        return {"v": "meridian-r/sampling-plan/1", "candidates": sorted(self.candidates), "selection": self.selection,
                "dev": self.dev, "confirm": self.confirm, "delta": repr(self.delta),
                "groups": [list(g) for g in sorted(self.groups)]}

    @property
    def plan_id(self) -> str:
        from ..core.canon import digest
        return "sp-" + digest(self.body())[:16]


@dataclass(frozen=True)
class Confirmed:
    """The bound for the configuration chosen on development data, from independent confirmation data.

    ``lower`` is the one-sided Clopper-Pearson lower bound at ``delta`` for the configuration selected from the
    development data alone: valid because the confirmation data played no part in the choice. ``simultaneous_lower``
    is the same bound at ``delta / m`` (Bonferroni over the ``m`` candidates): valid for whichever candidate is
    named after looking at the confirmation data too. Report the second when the choice was not made before the
    confirmation data were seen."""

    selected: str
    successes: int
    n: int
    delta: float
    lower: float
    upper: float
    simultaneous_lower: float
    n_candidates: int
    dev_rate: float


def select_on_dev(dev: Mapping[str, Tuple[int, int]], delta: float = 0.05) -> str:
    """The candidate with the highest development lower bound (CP at ``delta``); ties go to the first name in sorted
    order. A fixed rule, so a plan can state it before any data exist."""
    if not dev:
        raise ValueError("at least one candidate is needed")
    for name, (s, n) in dev.items():
        if int(s) != s or int(n) != n or not 0 <= s <= n or n < 1:
            raise ValueError(f"candidate {name!r}: need integers 0 <= successes <= n and n >= 1")
    return max(sorted(dev), key=lambda k: cp_lower(dev[k][0], dev[k][1], delta))


def confirm_selected(dev: Mapping[str, Tuple[int, int]], confirm: Mapping[str, Tuple[int, int]], delta: float,
                     selected: Optional[str] = None, plan: Optional[SamplingPlan] = None) -> Confirmed:
    """Choose a candidate on ``dev`` (or take ``selected``, which must have been fixed before ``confirm`` existed)
    and bound its success probability from ``confirm`` alone. Both datasets map candidate -> (successes, n); the
    candidates must be the same. With a ``plan`` the plan's candidates and delta are checked (the dataset digests
    are not an input here)."""
    if not 0 < delta < 1:
        raise ValueError("delta must be in (0, 1)")
    if set(dev) != set(confirm):
        raise ValueError("development and confirmation data must cover the same candidates")
    if plan is not None and (set(plan.candidates) != set(dev) or plan.delta != delta):
        raise ValueError("the sampling plan does not match the candidates or the confidence level")
    pick = selected if selected is not None else select_on_dev(dev, delta)
    if pick not in dev:
        raise ValueError(f"selected candidate {pick!r} is not among the candidates")
    s, n = confirm[pick]
    if int(s) != s or int(n) != n or not 0 <= s <= n or n < 1:
        raise ValueError("confirmation counts must be integers with 0 <= successes <= n and n >= 1")
    m = len(dev)
    ds, dn = dev[pick]
    if int(ds) != ds or int(dn) != dn or not 0 <= ds <= dn or dn < 1:
        raise ValueError("development counts must be integers with 0 <= successes <= n and n >= 1")
    return Confirmed(pick, int(s), int(n), delta, cp_lower(s, n, delta), cp_upper(s, n, delta),
                     cp_lower(s, n, delta / m), m, ds / dn)


def group_bounds(groups: Mapping[str, Tuple[int, int]], delta: float) -> Dict[str, object]:
    """Per-group Clopper-Pearson bounds and a conservative combined statement. Each of the ``k`` groups is bounded at
    ``delta / k`` (Bonferroni), so the statement that every group's probability is at least the smallest lower bound
    holds with confidence ``1 - delta``. The combined statement is the weakest group, not a pooled estimate; whether
    the groups differ is a separate diagnostic (``pool``), reported but never used to merge them."""
    if not groups:
        raise ValueError("at least one group is needed")
    k = len(groups)
    rows = {}
    for name in sorted(groups):
        s, n = groups[name]
        if int(s) != s or int(n) != n or not 0 <= s <= n or n < 1:
            raise ValueError(f"group {name!r}: need integers 0 <= successes <= n and n >= 1")
        rows[name] = {"successes": int(s), "n": int(n), "lower": cp_lower(s, n, delta / k),
                      "upper": cp_upper(s, n, delta / k)}
    diag = pool({k_: (int(v[0]), int(v[1])) for k_, v in groups.items()}) if k > 1 else None
    return {"delta": delta, "delta_each": delta / k, "groups": rows,
            "min_lower": min(r["lower"] for r in rows.values()), "max_upper": max(r["upper"] for r in rows.values()),
            "heterogeneity_p": None if diag is None else diag.homogeneity_p,
            "heterogeneity_test": None if diag is None else diag.test}


def with_fallback(p_first: float, p_fallback_given_first_failed: float) -> float:
    """Lemma F (ii): undo probability at finality of an action followed, when
    its final outcome is a failure, by a fallback that still lands inside the
    window: p_a + (1 - p_a) * Pr[fallback succeeds | first failed]. Both inputs
    are at-finality probabilities, the second including the fallback's timing.
    Nondecreasing in both arguments, so lower bounds in give a lower bound out."""
    for name, x in (("p_first", p_first), ("p_fallback_given_first_failed", p_fallback_given_first_failed)):
        if not 0.0 <= x <= 1.0:
            raise ValueError(f"{name} must be in [0, 1]")
    return p_first + (1.0 - p_first) * p_fallback_given_first_failed


# ------------------------------------------------- T6: anytime-valid certification

def _check_cs(successes: int, n: int, delta: float, alpha: float) -> None:
    if int(n) != n or int(successes) != successes or not 0 <= successes <= n:
        raise ValueError("need integers 0 <= successes <= n")
    if not 0 < delta < 1:
        raise ValueError("delta must be in (0, 1)")
    if not (alpha > 0 and isfinite(alpha)):
        raise ValueError("alpha must be a positive finite number")


def log_mixture(successes: int, n: int, p0: float, alpha: float = 1.0) -> float:
    """log M_n(p0), the Beta(alpha, 1) mixture likelihood ratio against p0 in (0, 1)."""
    _check_cs(successes, n, 0.5, alpha)
    if not 0 < p0 < 1:
        raise ValueError("p0 must be in (0, 1)")
    return log(alpha) + betaln(successes + alpha, n - successes + 1) - successes * log(p0) \
        - (n - successes) * log1p(-p0)


def cs_lower(successes: int, n: int, delta: float, alpha: float = 1.0) -> float:
    """Anytime-valid (1 - delta) lower confidence sequence for a success
    probability (T6): l_n = inf{p0 : M_n(p0) < 1/delta} for the Beta(alpha, 1)
    mixture. Valid simultaneously over every n, so it may be re-evaluated
    after every outcome and a certificate issued at a data-dependent time.

    log M_n is convex in p0 and its minimum, at p0 = S/n, is at most 0 (a
    mixture of likelihoods is at most the maximum likelihood), so l_n is the
    unique root of log M_n(p0) = log(1/delta) in (0, S/n]. S = 0 gives 0 and
    S = n the closed form l_n = (delta * alpha / (n + alpha))^(1/n)."""
    _check_cs(successes, n, delta, alpha)
    s, n = int(successes), int(n)
    if s == 0:
        return 0.0
    if s == n:
        return exp((log(delta) + log(alpha) - log(n + alpha)) / n)
    level = -log(delta)

    def g(p0: float) -> float:
        return log_mixture(s, n, p0, alpha) - level

    hi = s / n                         # g(hi) <= -level < 0
    lo = hi / 2.0
    while g(lo) <= 0.0:                # g -> +inf as p0 -> 0 because s > 0
        lo /= 2.0
        if lo == 0.0:
            return 0.0
    return float(brentq(g, lo, hi, xtol=1e-15, rtol=1e-15, maxiter=500))


def cs_trials_needed(target: float, delta: float, alpha: float = 1.0, failures: int = 0) -> int:
    """Least n such that cs_lower(n - failures, n, delta, alpha) >= target.

    The search bisects on n; this relies on l_n being nondecreasing in n at a
    fixed number of failures, which holds for delta < 1/e (Lemma T6.1 in
    docs/paper2/proofs.md), so smaller delta only."""
    if not 0 < target < 1:
        raise ValueError("target must be in (0, 1)")
    if not 0 < delta < exp(-1):
        raise ValueError("delta must be in (0, 1/e)")
    if isinstance(failures, bool) or int(failures) != failures or failures < 0:
        raise ValueError("failures must be a nonnegative integer")
    _check_cs(0, 0, delta, alpha)
    f = int(failures)

    def ok(n: int) -> bool:
        return cs_lower(n - f, n, delta, alpha) >= target

    lo, hi = f, max(2 * f, f + 1)       # lo fails (no successes), hi is grown until it passes
    while not ok(hi):
        lo, hi = hi, 2 * hi
    while hi - lo > 1:
        mid = (lo + hi) // 2
        lo, hi = (lo, mid) if ok(mid) else (mid, hi)
    return hi


class AnytimeMonitor:
    """Certificate of value ``value`` kept under continuous monitoring (T6 ii).

    ``update`` adds an outcome (1 = undone at finality), ``lower`` is cs_lower
    over every outcome so far, or over the last ``window`` outcomes when a
    window is given, and ``revoked`` is True once at least one outcome has been
    seen and lower() < value. A monitor that has not yet reached ``value``
    reports revoked: the certificate is not (or no longer) supported.

    Validity. Without a window, Pr[exists n : p < lower() at n] <= delta for
    i.i.d. outcomes with mean p (T6): the bound may be read after every outcome
    and the certificate issued or kept at any data-dependent time. With a
    window, lower() at a time t is the same sequence restarted on the last
    ``window`` outcomes, evaluated at its own n <= window. If those outcomes are
    i.i.d. with mean p_t, Pr[p_t < lower() at t] <= delta at each fixed t (and
    time-uniformly within one non-overlapping block of ``window`` outcomes), but
    not uniformly over all t: overlapping windows are many dependent tests, so
    the chance that some window over-states its mean grows with the stream
    length. The window buys a bound that tracks drift; it gives up the
    time-uniform guarantee across windows. A window shorter than
    cs_trials_needed(value, delta, alpha) can never certify ``value``."""

    def __init__(self, value: float, delta: float, alpha: float = 1.0, window: Optional[int] = None):
        if not 0.0 <= value <= 1.0:
            raise ValueError("value must be in [0, 1]")
        _check_cs(0, 0, delta, alpha)
        if window is not None and (isinstance(window, bool) or int(window) != window or window < 1):
            raise ValueError("window must be a positive integer or None")
        self.value, self.delta, self.alpha = float(value), float(delta), float(alpha)
        self.window = None if window is None else int(window)
        self.n = 0
        self.successes = 0
        self._recent: Optional[Deque[int]] = None if window is None else deque(maxlen=self.window)
        self._recent_successes = 0

    def update(self, outcome: int) -> None:
        if outcome not in (0, 1):
            raise ValueError("outcome must be 0 or 1")
        x = int(outcome)
        self.n += 1
        self.successes += x
        if self._recent is not None:
            if len(self._recent) == self.window:
                self._recent_successes -= self._recent[0]
            self._recent.append(x)
            self._recent_successes += x

    def _counts(self) -> Tuple[int, int]:
        if self._recent is None:
            return self.successes, self.n
        return self._recent_successes, len(self._recent)

    def lower(self) -> float:
        s, n = self._counts()
        return cs_lower(s, n, self.delta, self.alpha)

    def revoked(self) -> bool:
        return self.n > 0 and self.lower() < self.value

    def issuable(self, margin: int = 0) -> bool:
        """Issue rule with a margin: the counted outcomes would still certify
        ``value`` if ``margin`` of their successes had been failures. A margin
        only delays issuance, so validity is unchanged; it lowers the chance
        that one early failure revokes a certificate on a stationary stream."""
        if isinstance(margin, bool) or int(margin) != margin or margin < 0:
            raise ValueError("margin must be a nonnegative integer")
        s, n = self._counts()
        return n > 0 and s >= margin and cs_lower(s - int(margin), n, self.delta, self.alpha) >= self.value
