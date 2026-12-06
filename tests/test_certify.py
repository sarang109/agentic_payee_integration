"""Clopper-Pearson certification and sample-size planning (Paper 2, T5)."""

import numpy as np
import pytest
from scipy.stats import beta

from meridian.rws import bounds as B
from meridian.rws import certify as C


@pytest.mark.parametrize("k,n,delta", [(30, 30, 0.05), (290, 300, 0.05), (1, 10, 0.025), (734, 735, 0.01)])
def test_cp_lower_matches_beta_quantile(k, n, delta):
    assert C.cp_lower(k, n, delta) == pytest.approx(beta.ppf(delta, k, n - k + 1))


def test_cp_zero_failures_closed_form():
    for n in (10, 30, 299):
        assert C.cp_lower(n, n, 0.05) == pytest.approx(0.05 ** (1 / n))
    assert C.cp_lower(0, 10, 0.05) == 0.0


def test_sample_sizes():
    assert C.trials_needed(0.99, 0.05) == 299
    assert C.cp_lower(299, 299, 0.05) == pytest.approx(0.99003, abs=1e-5)
    assert C.cp_lower(298, 298, 0.05) < 0.99
    assert C.trials_needed_product(0.99, 0.05, 2) == 735


def test_thirty_voids():
    assert C.certify_end_to_end(30, 0, 0.05).value == pytest.approx(0.905, abs=5e-4)
    assert C.cp_lower(30, 30, 0.025) == pytest.approx(0.884, abs=5e-4)


def test_two_factor_confidence_and_value():
    r = C.certify_two_factor(735, 0, 735, 0, 0.025, 0.025)
    assert r.confidence == pytest.approx(0.95)
    assert r.value >= 0.99


def test_cp_lower_coverage_by_simulation():
    rng = np.random.default_rng(5)
    p, n, delta = 0.97, 200, 0.05
    k = rng.binomial(n, p, size=4000)
    cover = np.mean([C.cp_lower(int(x), n, delta) <= p for x in k])
    assert cover >= 1 - delta - 0.01


def test_lp_box_certificate_is_below_true_quorum():
    rng = np.random.default_rng(6)
    n, N = 2000, 3
    common = rng.random(n) < 0.03
    ind = (rng.random((n, N)) < 0.97) & ~common[:, None]
    n_, single, pairs = C.counts_from_indicators(ind)
    r = C.certify_quorum_from_pairs(n_, single, pairs, 0, 0.05)
    assert 0 < r.value <= 1 - 0.03 * 1.0 + 1e-9
    assert r.method == "lp_box" and r.detail["pairs"]["0,1"] == pairs[(0, 1)]
    # joint trials observe the quorum event directly, and that bound is tighter
    direct = C.certify_end_to_end(n, int(np.sum(ind.sum(axis=1) == 0)), 0.05)
    assert direct.value >= r.value


@pytest.mark.parametrize("k", [1, 2, 3, 4])
def test_budget_agrees_with_trials_needed_product(k):
    b = C.budget(0.99, 0.05, k)
    assert b.n_per_factor == C.trials_needed_product(0.99, 0.05, k)
    assert b.n_total == k * b.n_per_factor and b.end_to_end == C.trials_needed(0.99, 0.05)


def test_anytime_bound_costs_more_than_fixed_n():
    # T6 vs T5 at equal delta: the anytime-valid bound is never above fixed-n CP on clean runs
    for n in (30, 299, 735):
        assert C.cs_lower(n, n, 0.05, 100.0) <= C.cp_lower(n, n, 0.05)
    assert C.cs_trials_needed(0.99, 0.05, 1000.0) > C.trials_needed(0.99, 0.05)
