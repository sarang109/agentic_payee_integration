"""Route-level value of response (Paper 2, T3) on Paper 1 committed routes."""

import dataclasses

import numpy as np
import pytest

from meridian.rws import routeplan as R
from tests.test_commitment_and_nonce import routed
from tests.test_core_s1 import build, payment


def spec(i, L, deviable=True, controlled=True, n_obs=2, f=0):
    return R.HopSpec(R.RouteHop(i, f"h{i}", f"h{i + 1}"), deviable, controlled, "void" if controlled else "none",
                     [f"o{k}" for k in range(n_obs)], f, L)


def test_min_over_deviable_hops():
    v = R.route_value([spec(0, 0.99), spec(1, 0.95), spec(2, 0.5, deviable=False)])
    assert v.lower == v.upper == 0.95 and v.weakest == 1


def test_uncontrolled_deviable_hop_gives_zero():
    v = R.route_value([spec(0, 0.99), spec(1, 0.99, controlled=False)])
    assert v.upper == 0.0 and v.uncontrolled == (1,)


def test_too_few_observers_gives_zero():
    assert R.route_value([spec(0, 0.99, n_obs=1, f=1)]).upper == 0.0


def test_hop_adaptive_union_bound():
    v = R.route_value([spec(0, 0.99), spec(1, 0.97), spec(2, 0.98)], R.ADAPTIVE_HOP)
    assert v.lower == pytest.approx(1 - (0.01 + 0.03 + 0.02)) and v.upper == 0.97
    v = R.route_value([spec(0, 0.4), spec(1, 0.3)], R.ADAPTIVE_HOP)
    assert v.lower == 0.0


def test_hop_adaptive_lower_end_attained_with_disjoint_failures():
    # failure events for hops 0 and 1 are disjoint; an adversary that sees which
    # hop's response would fail deviates there, so undo fails on their union
    rng = np.random.default_rng(8)
    u = rng.random(100_000)
    fail0, fail1 = u < 0.02, (u >= 0.02) & (u < 0.05)
    undo_adaptive = 1 - np.mean(fail0 | fail1)
    assert undo_adaptive == pytest.approx(max(0, 1 - 0.02 - 0.03), abs=3e-3)


def test_first_report_policy_is_pointwise_optimal():
    rng = np.random.default_rng(9)
    for _ in range(2000):
        reports = list(rng.exponential(3.0, size=4))
        f, dec, d_v, W, S = 1, 0.05, rng.exponential(1.0), rng.uniform(0, 15), bool(rng.random() < 0.99)
        sup = R.adaptive_suppression(reports, f)
        t_first = R.first_report_action(reports, sup, dec)
        later = t_first + rng.exponential(2.0)  # any evidence-triggered policy acts no earlier
        assert R.undo_event(later, d_v, W, S) <= R.undo_event(t_first, d_v, W, S)


def test_plan_on_a_committed_route_and_hash_binding():
    w = build()
    pay = payment(w)
    bundle = routed(w, pay)
    hops = R.hops_from_bundle(bundle, pay)
    assert hops[0].dst == pay.payee and hops[-1].dst == bundle.committed_terminal()
    h, specs, v = R.plan_route(bundle, pay, lambda hop: spec(hop.index, 0.99 if hop.index == 0 else 0.0,
                                                             controlled=hop.index == 0))
    assert v.upper == 0.0 and v.uncontrolled == (1,)
    assert h == R.route_commitment_hash(bundle, pay)
    other = routed(w, dataclasses.replace(pay, payment_id=pay.payment_id + "x"))
    assert R.route_commitment_hash(other, pay) != h


def test_manifest_specs_aggregate_with_the_same_t3_value_as_plan_route():
    from meridian.rws.manifest import RouteManifest
    w = build()
    pay = payment(w)
    bundle = routed(w, pay)
    ctrl = lambda hop: spec(hop.index, 0.97 if hop.index == 0 else 0.0, controlled=hop.index == 0)
    m = RouteManifest.from_paper1(bundle, pay, ctrl)
    _, _, v = R.plan_route(bundle, pay, ctrl)
    mv = R.route_value(m.to_hop_specs(lambda h: 0.97))
    assert (mv.upper, mv.uncontrolled) == (v.upper, v.uncontrolled) == (0.0, (1,))
    both = R.route_value(m.to_hop_specs(lambda h: 0.97), R.ADAPTIVE_HOP)
    assert both.lower == 0.0 and both.upper == 0.0 and both.weakest == 1
