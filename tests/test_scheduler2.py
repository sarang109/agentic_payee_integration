"""Route-aware scheduler (Paper 2)."""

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
