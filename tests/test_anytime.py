"""Anytime-valid certification (Paper 2, T6), evidence budget (Prop. E), pooling and Lemma F (ii)."""

from math import exp, log

import numpy as np
import pytest
from scipy import integrate

from meridian.rws import certify as C


def _mixture_direct(s, n, p0, alpha):
    """M_n(p0) by numerical integration of the Beta(alpha, 1) mixture of likelihood ratios."""
    def f(q):
        return alpha * q ** (alpha - 1) * exp(s * log(q / p0) + (n - s) * log((1 - q) / (1 - p0)))
    pts = [s / n] if 0 < s < n else None
    return integrate.quad(f, 0, 1, points=pts, limit=500, epsabs=0, epsrel=1e-10)[0]


@pytest.mark.parametrize("s,n,alpha", [(5, 10, 1.0), (95, 100, 1.0), (990, 1000, 100.0), (1, 50, 3.0),
                                       (2000, 2003, 300.0), (40, 41, 0.5)])
def test_cs_lower_is_where_the_martingale_reaches_one_over_delta(s, n, alpha):
    delta = 0.05
    lo = C.cs_lower(s, n, delta, alpha)
    assert 0 < lo < s / n
    assert _mixture_direct(s, n, lo, alpha) == pytest.approx(1 / delta, rel=1e-6)
    assert C.log_mixture(s, n, lo, alpha) == pytest.approx(log(1 / delta), abs=1e-8)
    # below l_n the martingale is above 1/delta, just above it the point is in the confidence set
    assert _mixture_direct(s, n, lo * (1 - 1e-4), alpha) > 1 / delta
    assert _mixture_direct(s, n, lo + 1e-4 * (s / n - lo), alpha) < 1 / delta


def test_cs_lower_edges():
    assert C.cs_lower(0, 0, 0.05) == 0.0
    assert C.cs_lower(0, 100, 0.05, 10.0) == 0.0
    for n, a in ((1, 1.0), (472, 100.0), (984, 1.0)):
        assert C.cs_lower(n, n, 0.05, a) == pytest.approx((0.05 * a / (n + a)) ** (1 / n), rel=1e-12)
        assert C.log_mixture(n, n, C.cs_lower(n, n, 0.05, a), a) == pytest.approx(log(20), abs=1e-9)


@pytest.mark.parametrize("alpha", [0.5, 1.0, 100.0, 1000.0])
def test_cs_lower_monotone_in_n_and_in_successes(alpha):
    delta = 0.05
    for f in (0, 1, 3, 10):          # fixed failures, n grows (Lemma T6.1)
        vals = [C.cs_lower(n - f, n, delta, alpha) for n in range(f, f + 400, 7)]
        assert all(b >= a for a, b in zip(vals, vals[1:]))
    for n in (20, 300):              # fixed n, successes grow
        vals = [C.cs_lower(s, n, delta, alpha) for s in range(n + 1)]
        assert all(b >= a for a, b in zip(vals, vals[1:]))
    for s in (5, 200):               # fixed successes, failures added: the bound falls
        vals = [C.cs_lower(s, n, delta, alpha) for n in range(s, s + 300, 5)]
        assert all(b <= a for a, b in zip(vals, vals[1:]))


def test_cs_lower_is_below_fixed_n_cp_on_zero_failures():
    for n in (50, 299, 984, 5000):
        assert C.cs_lower(n, n, 0.05) < C.cp_lower(n, n, 0.05)


@pytest.mark.parametrize("alpha,n", [(1, 984), (10, 726), (30, 602), (100, 472), (300, 380), (1000, 327)])
def test_zero_failure_trial_counts(alpha, n):
    assert C.cs_trials_needed(0.99, 0.05, alpha) == n
    assert C.cs_lower(n, n, 0.05, alpha) >= 0.99 > C.cs_lower(n - 1, n - 1, 0.05, alpha)
    assert C.trials_needed(0.99, 0.05) == 299


def test_trial_counts_with_failures():
    n = C.cs_trials_needed(0.99, 0.05, 100.0, failures=1)
    assert n == 717
    assert C.cs_lower(n - 1, n, 0.05, 100.0) >= 0.99 > C.cs_lower(n - 2, n - 1, 0.05, 100.0)
    assert C.cs_trials_needed(0.99, 0.05, 100.0, failures=3) > n


def _first_crossing_thresholds(lower, n_max, p):
    """s[n-1] = least S with lower(S, n) > p (n + 1 if none); lower is nondecreasing in S."""
    out, cur = np.empty(n_max, dtype=np.int64), 1
    for n in range(1, n_max + 1):
        cur = min(cur, n + 1)
        while cur <= n and lower(cur, n) <= p:
            cur += 1
        while cur > 0 and lower(cur - 1, n) > p:
            cur -= 1
        out[n - 1] = cur
    return out


def test_coverage_under_optional_stopping_and_cp_fails_it():
    p, delta, horizon, paths = 0.5, 0.05, 1000, 4000
    S = np.cumsum(np.random.default_rng(20261204).random((paths, horizon)) < p, axis=1, dtype=np.int32)
    cs = _first_crossing_thresholds(lambda s, n: C.cs_lower(s, n, delta), horizon, p)
    cp = _first_crossing_thresholds(lambda s, n: C.cp_lower(s, n, delta), horizon, p)
    cs_miss = (S >= cs).any(axis=1).mean()   # p < l_n at SOME n: the worst stopping rule
    cp_miss = (S >= cp).any(axis=1).mean()   # CP re-issued after every outcome
    assert cs_miss <= delta
    assert cp_miss >= 4 * delta
    # at the last n alone, CP is a valid fixed-n bound
    assert (S[:, -1] >= cp[-1]).mean() <= delta + 0.01


def test_budget_numbers():
    b1, b2, b3 = (C.budget(0.99, 0.05, k) for k in (1, 2, 3))
    assert (b1.n_per_factor, b1.n_total, b1.end_to_end) == (299, 299, 299)
    assert (b2.n_per_factor, b2.n_total) == (735, 1470)
    assert (b3.n_per_factor, b3.n_total) == (1223, 3669)
    assert b2.per_factor_target == pytest.approx(0.99 ** 0.5) and b3.per_factor_delta == pytest.approx(0.05 / 3)
    for b in (b2, b3):
        assert b.per_factor_target ** b.factors == pytest.approx(0.99)
        assert C.cp_lower(b.n_per_factor, b.n_per_factor, b.per_factor_delta) >= b.per_factor_target
        # continuous optimum k^2 ln(delta/k)/ln(target), rounding costs fewer than k trials per factor
        cont = b.factors ** 2 * log(0.05 / b.factors) / log(0.99)
        assert cont <= b.n_total < cont + b.factors
    with pytest.raises(ValueError):
        C.budget(0.99, 0.05, 0)
    with pytest.raises(ValueError):
        C.budget(1.0, 0.05)


def test_unequal_targets_cost_more_before_rounding():
    k, delta, tau = 2, 0.05, 0.99
    def total(t1):
        t2 = tau / t1
        return sum(log(delta / k) / log(t) for t in (t1, t2))
    assert total(tau ** 0.5) < total(0.993) and total(tau ** 0.5) < total(0.997)


def test_pool_two_sources():
    p = C.pool({"route": (50, 50), "standalone": (735, 735)})
    assert (p.successes, p.n, p.homogeneous, p.test) == (785, 785, True, "fisher_exact_two_sided")
    assert p.homogeneity_p == pytest.approx(1.0)
    assert p.sources == {"route": (50, 50), "standalone": (735, 735)}
    bad = C.pool({"a": (735, 735), "b": (40, 50)})
    assert not bad.homogeneous and bad.homogeneity_p < 1e-6


def test_pool_three_sources_monte_carlo_is_reproducible():
    same = {"a": (290, 300), "b": (195, 200), "c": (97, 100)}
    p1, p2 = C.pool(same), C.pool(same)
    assert p1 == p2 and p1.homogeneous and p1.test.startswith("freeman_halton_mc")
    diff = C.pool({"a": (299, 300), "b": (199, 200), "c": (80, 100)})
    assert not diff.homogeneous and diff.homogeneity_p < 0.001


def test_pool_latency_test():
    rng = np.random.default_rng(3)
    a, b = rng.lognormal(0, 0.3, 200), rng.lognormal(0, 0.3, 150)
    ok = C.pool({"a": (200, 200), "b": (150, 150)}, latencies={"a": a, "b": list(b) + [float("inf")]})
    assert ok.homogeneous and ok.test == "fisher_exact_two_sided+ks_2samp"
    shifted = C.pool({"a": (200, 200), "b": (150, 150)}, latencies={"a": a, "b": b + 1.0})
    assert not shifted.homogeneous and shifted.homogeneity_p < 1e-6
    three = C.pool({"a": (200, 200), "b": (150, 150), "c": (100, 100)},
                   latencies={"a": a, "b": b, "c": rng.lognormal(0, 0.3, 100)})
    assert three.homogeneous and three.test.endswith("ks_2samp_pairwise_bonferroni")
    assert C.pool({"only": (9, 10)}).test == "single_source"


@pytest.mark.parametrize("kwargs", [
    {"sources": {}},
    {"sources": {"a": (11, 10)}},
    {"sources": {"a": (0, 0)}},
    {"sources": {"a": (1.5, 3)}},
    {"sources": {"a": (5, 10), "b": (5, 10)}, "alpha": 0.0},
    {"sources": {"a": (5, 10), "b": (5, 10)}, "latencies": {"a": [1.0]}},
    {"sources": {"a": (5, 10), "b": (5, 10)}, "latencies": {"a": [1.0], "b": [float("nan")]}},
])
def test_pool_validation(kwargs):
    with pytest.raises(ValueError):
        C.pool(**kwargs)


def test_with_fallback():
    assert C.with_fallback(0.5, 0.5) == pytest.approx(0.75)
    assert C.with_fallback(0.9, 0.0) == pytest.approx(0.9)
    assert C.with_fallback(0.0, 0.8) == pytest.approx(0.8)
    assert C.with_fallback(0.95, 0.9) >= C.with_fallback(0.94, 0.9) and C.with_fallback(0.95, 0.9) >= \
        C.with_fallback(0.95, 0.89)
    for args in ((1.1, 0.5), (0.5, -0.1)):
        with pytest.raises(ValueError):
            C.with_fallback(*args)


def test_monitor_matches_cs_lower_and_issues_on_a_clean_stream():
    m = C.AnytimeMonitor(0.99, 0.05, alpha=100.0)
    assert not m.revoked() and m.lower() == 0.0
    for i in range(1, 800):
        m.update(1)
        assert m.revoked() == (i < 472)
        assert m.issuable(1) == (i >= 717)
    assert m.lower() == pytest.approx(C.cs_lower(799, 799, 0.05, 100.0))


def test_monitor_revokes_after_a_drop_and_not_on_a_stationary_stream():
    stationary = [0 if i % 1000 == 999 else 1 for i in range(6000)]          # p = 0.999
    drop = [1] * 2000 + [0 if i % 50 == 49 else 1 for i in range(3000)]      # then p = 0.98
    for window in (None, 2000):
        m = C.AnytimeMonitor(0.99, 0.05, alpha=100.0, window=window)
        for i, x in enumerate(stationary, start=1):
            m.update(x)
            if i >= 1000:
                assert not m.revoked()
    w = C.AnytimeMonitor(0.99, 0.05, alpha=100.0, window=2000)
    revoked_at = None
    for i, x in enumerate(drop, start=1):
        w.update(x)
        if i > 2000 and revoked_at is None and w.revoked():
            revoked_at = i - 2000
    # the window holds at most 8 failures at 0.99 (Beta(100, 1), delta 0.05): revoked at the 9th failure
    assert revoked_at == 450
    assert C.cs_lower(2000 - 8, 2000, 0.05, 100.0) >= 0.99 > C.cs_lower(2000 - 9, 2000, 0.05, 100.0)


def test_window_counts_only_recent_outcomes():
    m = C.AnytimeMonitor(0.9, 0.05, window=3)
    for x in (0, 0, 1, 1, 1):
        m.update(x)
    assert (m.n, m.successes) == (5, 3)
    assert m.lower() == pytest.approx(C.cs_lower(3, 3, 0.05))
    m.update(0)
    assert m.lower() == pytest.approx(C.cs_lower(2, 3, 0.05))


@pytest.mark.parametrize("call", [
    lambda: C.cs_lower(5, 4, 0.05),
    lambda: C.cs_lower(-1, 4, 0.05),
    lambda: C.cs_lower(2, 4, 0.0),
    lambda: C.cs_lower(2, 4, 1.0),
    lambda: C.cs_lower(2, 4, 0.05, alpha=0.0),
    lambda: C.cs_lower(2.5, 4, 0.05),
    lambda: C.log_mixture(2, 4, 1.0),
    lambda: C.cs_trials_needed(1.0, 0.05),
    lambda: C.cs_trials_needed(0.99, 0.5),
    lambda: C.cs_trials_needed(0.99, 0.05, failures=-1),
    lambda: C.AnytimeMonitor(1.5, 0.05),
    lambda: C.AnytimeMonitor(0.99, 0.05, window=0),
    lambda: C.AnytimeMonitor(0.99, 0.05).update(2),
    lambda: C.AnytimeMonitor(0.99, 0.05).issuable(-1),
])
def test_input_validation(call):
    with pytest.raises(ValueError):
        call()
