"""Route-aware scheduler (Paper 2)."""

import numpy as np
import pytest

from meridian.rws import escrow as E
from meridian.rws import scheduler2 as S


def test_uncontrolled_deviable_hop_rejects_route():
    hops = [S.HopInput(0, True, [S.HopOption(S.POST, 0.995)]), S.HopInput(1, True, [])]
    p = S.schedule_route(hops, amount=1000, prior=0.01)
    assert p.mode == S.REJECT and "hop 1" in p.reason
    assert S.schedule_route(hops, amount=1000, prior=0.01, accept_residual=True).mode == S.PRE


def test_payout_hold_brings_the_custodian_hop_into_control():
    reversal = E.exp_catch(3, 0, 1 / 20.0, s_e=0.999)
    hops = [S.HopInput(0, True, [S.HopOption(S.POST, 0.995)]),
            S.HopInput(1, True, [S.HopOption(S.HOLD, reversal, phi=0.02 / 3600)])]
    p = S.schedule_route(hops, amount=1000, prior=0.01, target=0.99)
    assert p.mode == "PLAN" and p.route_value >= 0.99
    hold = [h for h in p.hops if h.index == 1][0]
    assert hold.mode == S.HOLD and hold.hold_s is not None and reversal(hold.hold_s) >= 0.99


def test_target_above_common_cause_cap_is_rejected():
    capped = E.exp_catch(3, 0, 1.0, s_e=0.999, gamma=0.02)
    p = S.schedule_route([S.HopInput(0, True, [S.HopOption(S.ESCROW, capped, phi=1e-5)])], 1000, 0.01, target=0.99)
    assert p.mode == S.REJECT


def test_escrow_hold_grows_with_amount():
    c = E.exp_catch(3, 1, 1 / 3)
    holds = []
    for amount in (10, 1000, 100_000):
        p = S.schedule_route([S.HopInput(0, True, [S.HopOption(S.ESCROW, c, phi=0.02 / 3600, w_max=3600)])],
                             amount, 0.01)
        holds.append(p.hops[0].hold_s)
    assert holds == sorted(holds)
    assert holds[0] < 600


def test_cheapest_combination_is_chosen():
    hops = [S.HopInput(0, True, [S.HopOption(S.POST, 0.98), S.HopOption(S.ESCROW, 0.999, fixed_window=60,
                                                                           fixed_friction=0.5)])]
    assert S.schedule_route(hops, 10, 0.01).hops[0].mode == S.POST
    assert S.schedule_route(hops, 100_000, 0.01).hops[0].mode == S.ESCROW


# ---- Lemma F: hold sizing with the finality horizon and the fallback

TIMING = E.exp_catch(3, 0, 1 / 20.0)          # Pr[detection + decision + d_a <= w], success 1
PHI = 0.02 / 3600


def test_finality_with_no_horizon_and_no_fallback_is_the_old_sizing():
    for s in (0.995, 0.999):
        old = S.schedule_route([S.HopInput(0, True, [S.HopOption(S.HOLD, E.exp_catch(3, 0, 1 / 20.0, s_e=s),
                                                                phi=PHI)])], 100, 0.002, target=0.99)
        new = S.plan_hold_with_finality(TIMING, s, 0.0, 0.99, amount=100, prior=0.002, phi=PHI)
        assert new.mode == "PLAN" and new.hold_s == pytest.approx(old.hops[0].hold_s, abs=1e-9)
        assert new.value == pytest.approx(old.route_value, abs=1e-12) and new.watch_s == 0.0


def test_hold_includes_the_finality_horizon():
    base = S.plan_hold_with_finality(TIMING, 0.999, 0.0, 0.99)
    p = S.plan_hold_with_finality(TIMING, 0.999, 130.62, 0.99)
    assert p.hold_s == pytest.approx(base.hold_s + 130.62, abs=2e-3)
    assert p.min_hold_s == 130.62 and p.watch_s == 130.62 and p.hold_s > p.min_hold_s


def test_fallback_adds_exactly_with_fallback_probability():
    from meridian.rws.certify import with_fallback
    fb = S.Fallback(success=0.9, latency_s=3.0, horizon_s=20.0)
    p = S.plan_hold_with_finality(TIMING, 0.95, 130.0, 0.99, fallback=fb)
    cap = with_fallback(0.95, 0.9)
    assert p.success == pytest.approx(cap, abs=1e-15) and cap == pytest.approx(0.995)
    # the catch at the hold is the cap times the timing probability shifted by h_a + d_b
    assert p.mode == "PLAN" and p.value == pytest.approx(cap * TIMING(p.hold_s - 133.0), abs=1e-12)
    assert p.value >= 0.99 and p.min_hold_s == 133.0 and p.watch_s == 130.0 + 3.0 + 20.0
    # the hold covers h_a + d_b on top of the one without a fallback
    same_cap = S.plan_hold_with_finality(TIMING, cap, 130.0, 0.99)
    assert p.hold_s == pytest.approx(same_cap.hold_s + 3.0, abs=2e-3)
    # without the fallback the first action alone (0.95) cannot reach 0.99
    alone = S.plan_hold_with_finality(TIMING, 0.95, 130.0, 0.99)
    assert alone.mode == S.REJECT and alone.reason == S.EVIDENCE_LIMITED and alone.success == 0.95


def test_fallback_value_is_p_a_plus_one_minus_p_a_times_q_b_by_simulation():
    rng = np.random.default_rng(31)
    p_a, q_b, n = 0.9, 0.8, 400_000
    a_ok = rng.random(n) < p_a
    b_ok = rng.random(n) < q_b
    sim = np.mean(a_ok | b_ok)
    cap = S.plan_hold_with_finality(TIMING, p_a, 5.0, 0.5, fallback=S.Fallback(q_b, 1.0)).success
    assert sim == pytest.approx(cap, abs=3e-3)


def test_hold_shorter_than_the_first_action_is_final_is_unsafe():
    p = S.plan_hold_with_finality(TIMING, 0.999, 130.0, 0.99, hold_s=100.0)
    assert p.mode == S.REJECT and p.reason == S.UNSAFE_HOLD and p.hold_s is None and p.value == 0.0
    # the floor includes the lower bound on detection + decision + d_a (10 s + 130 s)
    p = S.plan_hold_with_finality(TIMING, 0.999, 130.0, 0.99, hold_s=135.0, lead_floor_s=10.0)
    assert p.reason == S.UNSAFE_HOLD and p.min_hold_s == 140.0
    # long enough to be safe but too short for the target: the hold needed is reported
    p = S.plan_hold_with_finality(TIMING, 0.999, 130.0, 0.99, hold_s=135.0)
    assert p.reason == S.HOLD_TOO_SHORT and p.hold_needed_s > 135.0
    ok = S.plan_hold_with_finality(TIMING, 0.999, 130.0, 0.99, hold_s=p.hold_needed_s + 1.0)
    assert ok.mode == "PLAN" and ok.hold_s == p.hold_needed_s + 1.0 and ok.value >= 0.99


def test_target_above_the_timing_cap_is_control_limited():
    capped = E.exp_catch(3, 0, 1.0, s_e=1.0, gamma=0.02)
    p = S.plan_hold_with_finality(capped, 0.999, 0.0, 0.99)
    assert p.mode == S.REJECT and p.reason == S.CONTROL_LIMITED and p.success == 0.999


def test_finality_inputs_are_validated():
    with pytest.raises(ValueError):
        S.plan_hold_with_finality(TIMING, 1.2, 0.0, 0.99)
    with pytest.raises(ValueError):
        S.plan_hold_with_finality(TIMING, 0.99, -1.0, 0.99)
    with pytest.raises(ValueError):
        S.plan_hold_with_finality(TIMING, 0.99, 0.0, 1.0)
    with pytest.raises(ValueError):
        S.Fallback(1.1, 1.0)
