"""Optimal escrow hold (Paper 2, T4)."""

import numpy as np
import pytest

from meridian.rws import escrow as E
from meridian.rws.window import lognormal

N, F, MU, PHI = 3, 1, 1 / 3, 0.02 / 3600


def test_window_is_nondecreasing_in_amount_at_risk():
    c = E.exp_catch(N, F, MU)
    ws = [E.optimal_window(c, k, PHI, w_max=3600)[0] for k in np.geomspace(0.01, 1e5, 25)]
    assert all(b >= a - 1e-9 for a, b in zip(ws, ws[1:]))


def test_monotone_for_a_nonsmooth_empirical_catch():
    c = E.mc_catch([lognormal(2, 0.5), lognormal(4, 0.6), lognormal(8, 0.4)], 1, lognormal(0.05, 0.5),
                   lognormal(4, 0.3), 0.999, n=20_000)
    ws = [E.optimal_window(c, k, PHI, w_max=600, refine=False)[0] for k in (0.1, 1, 10, 100, 1000)]
    assert all(b >= a for a, b in zip(ws, ws[1:]))


@pytest.mark.parametrize("kappa,want", [(1, 19.19), (10, 22.64), (100, 26.10), (1000, 29.55)])
def test_log_law_matches_numeric(kappa, want):
    c = E.exp_catch(N, F, MU)
    w, _ = E.optimal_window(c, kappa, PHI, w_max=3600)
    assert w == pytest.approx(want, abs=0.01)
    assert E.log_law_window(N, F, MU, kappa, PHI) == pytest.approx(want, abs=0.01)


def test_common_cause_cap():
    c = E.exp_catch(N, F, MU, s_e=0.999, gamma=0.02)
    assert c(1e7) == pytest.approx(E.common_cause_cap(0.02, 0.999))
    assert not E.target_feasible(0.99, 0.02, 0.999)
    assert E.hold_for_target(c, 0.99) is None
    w = E.hold_for_target(c, 0.97)
    assert w is not None and c(w) >= 0.97 and c(w - 0.01) < 0.97


def test_exp_quorum_tail_against_simulation():
    rng = np.random.default_rng(7)
    d = np.sort(rng.exponential(1 / MU, size=(200_000, N)), axis=1)
    assert np.mean(d[:, F] > 5.0) == pytest.approx(E.exp_quorum_tail(5.0, N, F, MU), abs=3e-3)


def test_delayed_catch_shifts_and_leaves_zero_delay_alone():
    c = E.exp_catch(N, F, MU, s_e=0.99)
    assert E.delayed_catch(c, 0.0) is c
    d = E.delayed_catch(c, 130.0)
    assert d(129.9) == 0.0 and d(130.0) == c(0.0) == 0.0
    assert d(150.0) == pytest.approx(c(20.0)) and d(1e6) == pytest.approx(0.99)
    ws = np.linspace(0, 400, 81)
    assert all(b >= a for a, b in zip([d(w) for w in ws], [d(w) for w in ws[1:]]))
    with pytest.raises(ValueError):
        E.delayed_catch(c, -1.0)


def test_hold_for_a_delayed_catch_is_the_undelayed_hold_plus_the_delay():
    c = E.exp_catch(N, F, MU, s_e=0.999)
    w = E.hold_for_target(c, 0.99, 3600)
    assert E.hold_for_target(E.delayed_catch(c, 130.62), 0.99, 3600) == pytest.approx(w + 130.62, abs=2e-3)
