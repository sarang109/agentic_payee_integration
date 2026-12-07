"""Matched-control hold policies (Paper 2): frozen parameters, the four policies, and the metrics of the comparison."""

import math

import numpy as np
import pytest

from meridian.rws import policies as P
from meridian.rws.certify import cp_lower

TARGET = 0.99


def obs(n, seed=1, fast=(0.2, 0.05), slow=(1.5, 0.3), ok=True, amount=10_000):
    """Diversions with two observers: a fast one and a slower one, lognormal-ish around the given centres."""
    rng = np.random.default_rng(seed)
    return [P.Observation(amount, (("events", float(abs(rng.normal(*slow)) + 0.5)),
                                   ("list", float(abs(rng.normal(*fast)) + 0.1))), 0.01, 0.8, 0.0, ok)
            for _ in range(n)]


def test_completion_follows_the_scenario():
    o = P.Observation(100, (("a", 1.0), ("b", 3.0)), 0.5, 0.5, 2.0)
    assert o.completion(P.NOMINAL) == pytest.approx(1.0 + 0.5 + 0.5 + 2.0)
    assert o.completion(P.Scenario("s", suppress_fastest=1)) == pytest.approx(3.0 + 3.0)
    assert o.completion(P.Scenario("d", delay_s=10.0)) == pytest.approx(11.0 + 3.0)
    assert o.completion(P.Scenario("x", suppress_fastest=2)) == P.INF
    assert o.completion(P.Scenario("silent", silent=True)) == P.INF


def test_freeze_is_deterministic_and_changes_with_the_development_data():
    dev = obs(299)
    a, b = P.freeze(dev, TARGET, n_mc=5000), P.freeze(dev, TARGET, n_mc=5000)
    assert a.digest == b.digest and a.dev_digest == b.dev_digest
    assert P.freeze(obs(299, seed=2), TARGET, n_mc=5000).digest != a.digest
    assert [p.name for p in a.policies] == ["fixed", "empirical", "meridian-r"]


def test_fixed_hold_is_the_least_grid_value_meeting_the_target_on_the_development_data():
    dev = obs(299)
    comp = P.completion_times(dev)
    fz = P.freeze(dev, TARGET, n_mc=5000).by_name("fixed")
    assert np.mean(comp <= fz.seconds) >= TARGET
    smaller = [g for g in P.DEFAULT_GRID if g < fz.seconds]
    assert not smaller or np.mean(comp <= smaller[-1]) < TARGET


def test_empirical_hold_is_the_target_quantile_of_the_development_completions():
    dev = obs(299)
    comp = np.sort(P.completion_times(dev))
    emp = P.freeze(dev, TARGET, n_mc=5000).by_name("empirical")
    assert emp.seconds == pytest.approx(comp[math.ceil(TARGET * 299) - 1])
    assert np.mean(comp <= emp.seconds) >= TARGET


def test_meridian_refuses_when_the_development_evidence_cannot_reach_the_target():
    short = P.freeze(obs(49), TARGET, n_mc=5000).by_name("meridian-r")
    assert short.hold_s(10_000) is None and short.claim(10_000) is None
    assert short.refusal(10_000) == "evidence-limited"
    enough = P.freeze(obs(735), TARGET, n_mc=5000).by_name("meridian-r")
    assert enough.hold_s(10_000) is not None and enough.claim(10_000) >= TARGET


def test_meridian_hold_covers_the_second_fastest_observer_where_the_empirical_hold_does_not():
    dev = obs(735)
    fz = P.freeze(dev, TARGET, n_mc=20000)
    emp, mer = fz.by_name("empirical"), fz.by_name("meridian-r")
    assert mer.hold_s(10_000) > emp.seconds                  # f = 1: it is sized for the second report
    test = obs(400, seed=9)
    sup = P.Scenario("suppress-fastest", suppress_fastest=1)
    m_emp, m_mer = P.evaluate(emp, test, sup, target=TARGET), P.evaluate(mer, test, sup, target=TARGET)
    assert m_mer.recovered_value >= 0.99 and m_emp.recovered_value < m_mer.recovered_value
    assert m_emp.late > 0
    nominal = P.evaluate(emp, test, P.NOMINAL, target=TARGET)
    assert nominal.recovered_value >= 0.97                    # on nominal data the cheaper hold does as well


def test_the_oracle_is_never_late_and_holds_no_longer_than_needed():
    test = obs(200, seed=4)
    o = P.OracleReplay(slack_s=0.0)
    m = P.evaluate(o, test, P.NOMINAL, target=TARGET)
    assert m.recovered == 200 and m.late == 0 and m.claim is None
    fz = P.freeze(obs(735), TARGET, n_mc=5000)
    assert m.mean_hold_s <= P.evaluate(fz.by_name("empirical"), test, P.NOMINAL, target=TARGET).mean_hold_s
    with pytest.raises(ValueError):
        o.hold_s(100)


def test_silent_observers_leave_every_policy_unresolved_and_unrecovered():
    test = obs(50)
    fz = P.freeze(obs(735), TARGET, n_mc=5000)
    for pol in fz.policies:
        m = P.evaluate(pol, test, P.Scenario("silent", silent=True), target=TARGET)
        assert m.unresolved == 50 and m.recovered == 0 and m.residual_value == 1.0


def test_a_failed_undo_is_counted_apart_from_a_late_one():
    test = obs(30, ok=False)
    m = P.evaluate(P.FixedHold(60.0, TARGET), test, P.NOMINAL, target=TARGET)
    assert m.action_failed == 30 and m.late == 0 and m.recovered_value == 0.0


def test_claims_unsupported_and_refuted_follow_the_evaluation_bounds():
    good = obs(299, ok=True)
    ok = P.evaluate(P.FixedHold(60.0, TARGET), good, P.NOMINAL, target=TARGET)
    assert ok.claim == TARGET and ok.recovery_lo == pytest.approx(cp_lower(299, 299, 0.05))
    assert ok.claim_unsupported is False and ok.claim_refuted is False        # 299 of 299 supports 0.99
    few = P.evaluate(P.FixedHold(60.0, TARGET), obs(50), P.NOMINAL, target=TARGET)
    assert few.claim_unsupported is True and few.claim_refuted is False       # 50 of 50 cannot show 0.99
    bad = P.evaluate(P.FixedHold(0.1, TARGET), obs(200), P.NOMINAL, target=TARGET)
    assert bad.claim_refuted is True and bad.recovered == 0                    # held for 0.1 s: late every time
    none = P.evaluate(P.OracleReplay(), obs(20), P.NOMINAL, target=TARGET)
    assert none.claim_unsupported is False and none.claim_refuted is False


def test_amount_weighting_and_holding_cost():
    events = [P.Observation(1000, (("a", 0.5),), 0, 0.1), P.Observation(99_000, (("a", 50.0),), 0, 0.1)]
    m = P.evaluate(P.FixedHold(10.0, TARGET), events, P.NOMINAL, target=TARGET)
    assert m.recovered == 1 and m.late == 1
    assert m.recovered_value == pytest.approx(0.01) and m.residual_value == pytest.approx(0.99)
    assert m.holding_cost == pytest.approx(100_000 * P.MINOR_UNIT * P.PHI * 10.0)
    assert m.mean_hold_s == pytest.approx(10.0)


def test_benign_payments_pay_the_hold_and_a_refusal_holds_nothing():
    fz = P.freeze(obs(735), TARGET, n_mc=5000)
    b = P.benign_cost(fz.by_name("fixed"), [1000, 10_000, 100_000], false_actions=0)
    assert b["refused"] == 0 and b["holding_cost"] > 0 and b["false_actions"] == 0
    refusing = P.freeze(obs(20), TARGET, n_mc=5000).by_name("meridian-r")
    r = P.benign_cost(refusing, [1000], 0)
    assert r["refused"] == 1 and r["holding_cost"] == 0.0


def test_freeze_validates_its_inputs():
    with pytest.raises(ValueError):
        P.freeze([], TARGET)
    with pytest.raises(ValueError):
        P.freeze(obs(10), 1.0)


def test_a_sometimes_silent_observer_does_not_shorten_the_meridian_hold():
    always = obs(735)
    # "list" is missing from every other diversion
    silent = [P.Observation(e.amount, e.reports if i % 2 else e.reports[:1], e.decision_s, e.action_s, e.horizon_s,
                            e.ok) for i, e in enumerate(always)]
    full = P.freeze(always, TARGET, n_mc=20000).by_name("meridian-r")
    gap = P.freeze(silent, TARGET, n_mc=20000).by_name("meridian-r")
    h_full, h_gap = full.hold_s(10_000), gap.hold_s(10_000)
    assert h_full is not None and (h_gap is None or h_gap > h_full)


def test_a_reference_policy_has_no_benign_cost():
    with pytest.raises(ValueError, match="reference"):
        P.benign_cost(P.OracleReplay(), [1000])
