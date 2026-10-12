"""Correlated observer models (Paper 2, Section 5)."""

import numpy as np
import pytest

from meridian.rws import bounds as B
from meridian.rws import joint as J
from meridian.rws.window import constant, lognormal


def test_domain_mixture_exact_matches_simulation():
    obs = [lognormal(2, 0.5), lognormal(3, 0.5), lognormal(2, 0.4), lognormal(5, 0.6)]
    m = J.DomainMixture(obs, [0, 0, 1, 2], [0.05, 0.1, 0.02])
    rng = np.random.default_rng(0)
    t = 4.0
    up = [float(np.mean(o(rng, 200_000) <= t)) for o in obs]
    for f in (0, 1, 2):
        assert m.quorum_prob(t, f, n=200_000, seed=1) == pytest.approx(m.quorum_exact(t, f, up), abs=4e-3)


def test_one_domain_is_the_common_cause_case():
    m = J.DomainMixture([constant(0.0)] * 3, [0, 0, 0], [0.07])
    assert m.quorum_exact(1.0, 0, [1.0] * 3) == pytest.approx(0.93)


def test_transient_outage_shifts_delays():
    m = J.DomainMixture([constant(1.0)], [0], [1.0], outage=constant(10.0))
    assert np.all(m.sample(np.random.default_rng(0), 5) == 11.0)


def test_copula_fit_recovers_correlation():
    true = J.LogNormalCopula([2.0, 3.0, 4.0], [0.5, 0.4, 0.6], J.equicorrelation(3, 0.6))
    d = true.sample(np.random.default_rng(2), 20_000)
    fit = J.fit_lognormal_copula(d)
    assert np.allclose(fit.corr, true.corr, atol=0.03)
    assert np.allclose(fit.medians, [2, 3, 4], rtol=0.03)
    assert np.allclose(J.log_delay_correlation(d), true.corr, atol=0.03)


def test_robust_lp_is_below_every_model_with_the_same_pairwise_data():
    model = J.LogNormalCopula([2.0] * 4, [0.6] * 4, J.equicorrelation(4, 0.5))
    d = model.sample(np.random.default_rng(3), 100_000)
    st = J.on_time_stats(d, 3.0)
    for f in (0, 1):
        lp = B.robust_quorum(4, f, B.pairwise_data(st.p, st.P)).value
        assert lp <= st.quorum[f] + 1e-9
    assert st.phi(0, 1) > 0.2
    assert st.joint_silence == pytest.approx(1 - st.quorum[0])


def test_copula_rejects_non_positive_definite():
    with pytest.raises(np.linalg.LinAlgError):
        J.LogNormalCopula([1, 1], [1, 1], np.array([[1, 2], [2, 1]]))
