"""T1 sandwich, T2 robust quorum LP and T2' failure domains (Paper 2)."""

import itertools
from math import comb, inf

import numpy as np
import pytest

from meridian.rws import bounds as B


def test_t1_inequalities_on_random_discrete_laws():
    rng = np.random.default_rng(1)
    for _ in range(500):
        N = int(rng.integers(2, 6))
        f = int(rng.integers(0, N))
        law = B.random_discrete_law(rng, N)
        L = B.p_adaptive(law, f)
        P, _ = B.p_oblivious(law, N, f)
        assert L <= P + 1e-12 <= B.sandwich_upper(L, N, f) + 2e-12


@pytest.mark.parametrize("N,f", [(2, 1), (4, 1), (5, 2), (8, 2), (3, 0)])
@pytest.mark.parametrize("L", [0.0, 0.4, 0.95])
def test_t1_upper_end_is_attained(N, f, L):
    law = B.tight_oblivious_law(N, f, L)
    assert B.p_adaptive(law, f) == pytest.approx(L)
    assert B.p_oblivious(law, N, f)[0] == pytest.approx(B.sandwich_upper(L, N, f))


def test_t1_needs_f_plus_one_observers():
    with pytest.raises(ValueError):
        B.sandwich_upper(0.5, 2, 2)


def test_t1_ordering_under_independence_matches_discrete_law():
    # three independent observers on time with prob 0.9, 0.6, 0.3 at a fixed t, S = 1
    q = [0.9, 0.6, 0.3]
    law = []
    for bits in itertools.product([0, 1], repeat=3):
        p = np.prod([q[i] if b else 1 - q[i] for i, b in enumerate(bits)])
        law.append((float(p), [0.0 if b else inf for b in bits], 0.0, 1))
    for f in (0, 1, 2):
        P, F = B.p_oblivious(law, 3, f)
        assert F == frozenset(range(f))  # the f stochastically fastest
        assert B.p_oblivious_independent(np.array(q), 1.0, f) == pytest.approx(P)


def test_poisson_binomial_tail():
    assert B.poisson_binomial_tail([0.95] * 3, 1) == pytest.approx(1 - 0.05 ** 3)
    assert B.poisson_binomial_tail([0.9] * 5, 2) == pytest.approx(0.99954)


def _random_law(rng, N):
    w = rng.dirichlet(np.ones(2 ** N) * 0.5)
    atoms = B._atom_matrix(N)
    p = [float(w @ atoms[:, i]) for i in range(N)]
    P = np.array([[float(w @ (atoms[:, i] & atoms[:, j])) for j in range(N)] for i in range(N)])
    return w, atoms, p, P


def test_t2_lp_is_a_lower_bound_and_its_extremal_law_is_feasible():
    rng = np.random.default_rng(2)
    for _ in range(60):
        N = int(rng.integers(2, 5))
        f = int(rng.integers(0, N))
        w, atoms, p, P = _random_law(rng, N)
        res = B.robust_quorum(N, f, B.pairwise_data(p, P))
        truth = float(w @ (atoms.sum(axis=1) >= f + 1))
        assert res.value <= truth + 1e-7
        # brute-force check of the extremal law the solver returns
        mass = sum(res.law.values())
        assert mass == pytest.approx(1.0, abs=1e-8)
        for i in range(N):
            assert sum(m for a, m in res.law.items() if a[i]) == pytest.approx(p[i], abs=1e-7)
            for j in range(i + 1, N):
                assert sum(m for a, m in res.law.items() if a[i] and a[j]) == pytest.approx(P[i][j], abs=1e-7)
        assert sum(m for a, m in res.law.items() if sum(a) >= f + 1) == pytest.approx(res.value, abs=1e-7)


def test_t2_exchangeable_relaxation_is_exact_and_dawson_sankoff_matches():
    for N, q, rho in [(3, 0.95, 0.0), (3, 0.95, 0.3), (5, 0.9, 0.0), (5, 0.9, 0.6), (4, 0.8, 0.2)]:
        p, P = B.exchangeable_data(N, q, rho)
        S1, S2 = B.binomial_moments(p, P)
        for f in range(N):
            assert B.robust_quorum(N, f, B.pairwise_data(p, P)).value == pytest.approx(B.moment_lp(N, f, S1, S2),
                                                                                       abs=1e-7)
        assert B.dawson_sankoff(S1, S2) == pytest.approx(B.moment_lp(N, 0, S1, S2), abs=1e-7)


def test_t2_pairwise_independence_is_not_enough():
    p, P = B.exchangeable_data(5, 0.9, 0.0)
    assert B.robust_quorum(5, 0, B.pairwise_data(p, P)).value == pytest.approx(0.99, abs=1e-7)
    assert B.robust_quorum(5, 1, B.pairwise_data(p, P)).value == pytest.approx(0.98333, abs=1e-5)


def test_t2_more_data_never_loosens_and_full_data_is_exact():
    rng = np.random.default_rng(3)
    N, f = 4, 1
    w, atoms, p, P = _random_law(rng, N)
    data2 = B.pairwise_data(p, P)
    data3 = dict(data2)
    for S in itertools.combinations(range(N), 3):
        data3[frozenset(S)] = float(w @ atoms[:, list(S)].all(axis=1))
    full = dict(data3)
    full[frozenset(range(N))] = float(w @ atoms.all(axis=1))
    v2 = B.robust_quorum(N, f, data2).value
    v3 = B.robust_quorum(N, f, data3).value
    v4 = B.robust_quorum(N, f, full).value
    truth = float(w @ (atoms.sum(axis=1) >= f + 1))
    assert v2 <= v3 + 1e-8 <= v4 + 2e-8
    assert v4 == pytest.approx(truth, abs=1e-7)


def test_t2_f0_with_joint_silence_is_exact():
    p, P = B.exchangeable_data(5, 0.9, 0.3)
    res = B.robust_quorum(5, 0, B.pairwise_data(p, P), joint_silence=0.004)
    assert res.value == pytest.approx(0.996, abs=1e-8)


def test_t2_box_contains_point_value():
    p, P = B.exchangeable_data(3, 0.95, 0.3)
    point = B.robust_quorum(3, 1, B.pairwise_data(p, P)).value
    box = {S: (v - 0.01, v + 0.01) for S, v in B.pairwise_data(p, P).items()}
    assert B.robust_quorum_box(3, 1, box).value <= point + 1e-9


def test_t2_dependent_s_lp_is_below_independent_product():
    p, P = B.exchangeable_data(3, 0.95, 0.0)
    data = B.pairwise_data(p, P)
    indep = B.robust_undo_lp(3, 0, data, 0.99)
    joint = B.robust_undo_lp(3, 0, data, 0.99, {frozenset([i, 3]): 0.95 * 0.99 for i in range(3)})
    assert joint <= indep + 1e-9


def test_t2_domain_examples():
    g = [0.1] * 4
    assert B.domain_quorum([1, 1, 1, 1], g, 1.0, 2) == pytest.approx(0.9963)
    assert B.domain_quorum([1, 1, 1, 1], g, 1.0, 3) == pytest.approx(0.9477)
    assert B.domain_quorum([1, 1, 1, 1], g, 1.0, 4) == pytest.approx(0.6561)
    assert B.domain_quorum([4, 0, 0, 0], g, 1.0, 4) == pytest.approx(0.9)


def test_t2_domain_balanced_for_f0_and_concentrated_for_full_quorum():
    for N, K, q in [(6, 3, 0.9), (7, 3, 0.8), (5, 2, 0.95)]:
        alloc, _ = B.best_allocation(N, [0.1] * K, q, 1)
        assert max(alloc) - min(alloc) <= 1
        alloc, _ = B.best_allocation(N, [0.1] * K, q, N)
        assert sorted(alloc)[-1] == N


def test_compositions_count():
    assert len(list(B.compositions(4, 3))) == comb(6, 2)
