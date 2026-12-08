"""Matched-control hold policies (Paper 2): one development threat model for every policy, estimates apart from
guarantees, refusals where the development data cannot reach the target, equal-hold and equal-cost baselines, the
freeze-then-confirm rule, and the metrics of the comparison with their denominators."""

import math

import numpy as np
import pytest

from meridian.rws import policies as P
from meridian.rws.certify import cp_lower, cp_upper, trials_needed

TARGET = 0.99
SUP1 = P.Scenario("suppress-fastest", suppress_fastest=1)


def obs(n, seed=1, fast=(0.2, 0.05), slow=(1.5, 0.3), ok=True, amount=10_000, tag=None):
    """Diversions with two observers: a fast one and a slower one, lognormal-ish around the given centres."""
    rng = np.random.default_rng(seed)
    return [P.Observation(amount, (("events", float(abs(rng.normal(*slow)) + 0.5)),
                                   ("list", float(abs(rng.normal(*fast)) + 0.1))), 0.01, 0.8, 0.0, ok,
                          None if tag is None else f"{tag}-{i}")
            for i in range(n)]


# ------------------------------------------------------------------ scenarios and the common threat model

def test_completion_follows_the_scenario():
    o = P.Observation(100, (("a", 1.0), ("b", 3.0)), 0.5, 0.5, 2.0)
    assert o.completion(P.NOMINAL) == pytest.approx(1.0 + 0.5 + 0.5 + 2.0)
    assert o.completion(SUP1) == pytest.approx(3.0 + 3.0)
    assert o.completion(P.Scenario("d", delay_s=10.0)) == pytest.approx(11.0 + 3.0)
    assert o.completion(P.Scenario("x", suppress_fastest=2)) == P.INF
    assert o.completion(P.Scenario("silent", silent=True)) == P.INF


def test_freeze_is_deterministic_and_changes_with_the_data_and_the_threat_model():
    dev = obs(299)
    a, b = P.freeze(dev, TARGET, n_mc=5000), P.freeze(dev, TARGET, n_mc=5000)
    assert a.digest == b.digest and a.dev_digest == b.dev_digest
    assert P.freeze(obs(299, seed=2), TARGET, n_mc=5000).digest != a.digest
    assert P.freeze(dev, TARGET, n_mc=5000, f=0).digest != a.digest             # the threat model is part of the freeze
    assert [p.name for p in a.policies] == ["fixed", "empirical", "meridian-r"]
    nom = P.freeze(dev, TARGET, n_mc=5000, nominal_baselines=True)
    assert [p.name for p in nom.policies] == ["fixed", "empirical", "meridian-r", "fixed-nominal", "empirical-nominal"]


@pytest.mark.parametrize("f", [0, 1])
def test_every_policy_is_developed_for_the_same_adversary(f):
    dev = obs(735)
    fz = P.freeze(dev, TARGET, f=f, n_mc=20000)
    assert fz.scenario == P.Scenario("development", suppress_fastest=f)
    assert {p.params()["development"] for p in fz.policies} == {f"suppress-{f}"}
    comp = P.completion_times(dev, fz.scenario)
    fixed, emp = fz.by_name("fixed"), fz.by_name("empirical")
    assert np.mean(comp <= fixed.seconds) >= TARGET and np.mean(comp <= emp.seconds) >= TARGET
    assert emp.seconds == pytest.approx(np.sort(comp)[math.ceil(TARGET * 735) - 1])
    assert fz.by_name("meridian-r").f == f


def test_baselines_developed_for_suppression_hold_longer_than_nominal_baselines():
    fz = P.freeze(obs(735), TARGET, f=1, n_mc=5000, nominal_baselines=True)
    assert fz.by_name("empirical").seconds > fz.by_name("empirical-nominal").seconds
    assert fz.by_name("fixed").seconds >= fz.by_name("fixed-nominal").seconds
    assert fz.by_name("empirical-nominal").params()["development"] == "suppress-0"


def test_a_nominal_baseline_loses_under_suppression_and_the_matched_baseline_does_not():
    fz = P.freeze(obs(735), TARGET, f=1, n_mc=20000, nominal_baselines=True)
    test = obs(400, seed=9)
    nominal = P.evaluate(fz.by_name("empirical-nominal"), test, SUP1, target=TARGET)
    matched = P.evaluate(fz.by_name("empirical"), test, SUP1, target=TARGET)
    mer = P.evaluate(fz.by_name("meridian-r"), test, SUP1, target=TARGET)
    assert nominal.late > 0 and nominal.recovered_value < matched.recovered_value
    assert matched.recovered_value >= 0.97 and mer.recovered_value >= 0.99
    assert P.evaluate(fz.by_name("empirical-nominal"), test, P.NOMINAL, target=TARGET).recovered_value >= 0.97


def test_the_meridian_hold_is_not_shorter_than_the_matched_empirical_hold():
    fz = P.freeze(obs(735), TARGET, f=1, n_mc=20000)
    assert fz.by_name("meridian-r").hold_s(10_000) >= fz.by_name("empirical").seconds - 1e-9


# ------------------------------------------------------------------ infeasible baselines refuse

def test_a_fixed_hold_refuses_when_no_grid_value_reaches_the_target():
    fz = P.freeze(obs(299), TARGET, grid=(0.1, 0.2), n_mc=5000)
    fixed = fz.by_name("fixed")
    assert fixed.seconds is None and fixed.hold_s(10_000) is None
    assert fixed.achieved < TARGET and "development-infeasible" in fixed.refusal(10_000)
    rec = fixed.claim_record(10_000)
    assert rec.claimed_recovery is None and rec.certified_lower_bound is None
    assert rec.estimated_recovery == fixed.achieved and rec.claim_basis.startswith("refused")


def test_an_empirical_hold_refuses_when_too_few_diversions_were_undone():
    dev = obs(200)
    dev = [P.Observation(e.amount, e.reports, e.decision_s, e.action_s, e.horizon_s, i % 10 != 0)     # 10% failures
           for i, e in enumerate(dev)]
    emp = P.freeze(dev, TARGET, n_mc=5000).by_name("empirical")
    assert emp.seconds is None and emp.hold_s(10_000) is None
    assert emp.achieved == pytest.approx(0.9) and emp.claim(10_000) is None
    m = P.evaluate(emp, obs(30, seed=3), P.NOMINAL, target=TARGET)
    assert m.refused == 30 and m.n_run == 0 and not m.target_established


def test_suppressing_more_than_the_observers_leaves_no_feasible_baseline():
    fz = P.freeze(obs(100), TARGET, f=2, n_mc=2000)
    assert fz.by_name("fixed").hold_s(1000) is None and fz.by_name("empirical").hold_s(1000) is None


def test_the_fixed_hold_is_still_the_least_feasible_grid_value():
    dev = obs(299)
    fz = P.freeze(dev, TARGET, n_mc=5000)
    fixed = fz.by_name("fixed")
    comp = P.completion_times(dev, fz.scenario)
    smaller = [g for g in P.DEFAULT_GRID if g < fixed.seconds]
    assert not smaller or np.mean(comp <= smaller[-1]) < TARGET
    assert fixed.estimate == pytest.approx(np.mean(comp <= fixed.seconds)) and fixed.estimate >= TARGET


# ------------------------------------------------------------------ estimates are not guarantees

def test_baselines_supply_a_point_estimate_and_assert_nothing():
    fz = P.freeze(obs(735), TARGET, n_mc=5000)
    for name in ("fixed", "empirical"):
        pol = fz.by_name(name)
        rec = pol.claim_record(10_000)
        assert pol.claim(10_000) is None and rec.claimed_recovery is None
        assert rec.certified_lower_bound is None and rec.confidence_level is None
        assert rec.estimated_recovery >= TARGET and "point estimate" in rec.claim_basis
        m = P.evaluate(pol, obs(400, seed=9), P.NOMINAL, target=TARGET)
        assert m.claim_made is False and m.claim_not_established is False and m.claimed_recovery is None
        assert m.certified_lower_bound is None and m.policy_estimate >= TARGET


def test_meridian_asserts_the_planner_value_but_reports_no_certified_bound():
    mer = P.freeze(obs(735), TARGET, n_mc=20000).by_name("meridian-r")
    rec = mer.claim_record(10_000)
    assert rec.claimed_recovery >= TARGET and mer.claim(10_000) == rec.claimed_recovery
    assert rec.certified_lower_bound is None and rec.confidence_level is None
    assert "plug-in timing" in rec.claim_basis
    assert rec.estimated_recovery >= rec.claimed_recovery - 1e-9       # the plug-in estimate is not below the bound


def test_meridian_refuses_when_the_development_evidence_cannot_reach_the_target():
    short = P.freeze(obs(49), TARGET, n_mc=5000).by_name("meridian-r")
    assert short.hold_s(10_000) is None and short.claim(10_000) is None
    assert short.refusal(10_000) == "evidence-limited"
    assert short.claim_record(10_000).claim_basis == "refused: evidence-limited"
    enough = P.freeze(obs(735), TARGET, n_mc=5000).by_name("meridian-r")
    assert enough.hold_s(10_000) is not None and enough.claim(10_000) >= TARGET


def test_reading_the_bounds_against_the_target():
    ok = P.evaluate(P.FixedHold(60.0, TARGET), obs(299), P.NOMINAL, target=TARGET)
    assert ok.recovery_lo == pytest.approx(cp_lower(299, 299, 0.05)) and ok.target_established
    assert ok.certified_lower_bound is None and ok.inference_scope == P.SCOPE_REPLAY     # a replay certifies nothing
    few = P.evaluate(P.FixedHold(60.0, TARGET), obs(50), P.NOMINAL, target=TARGET)
    assert few.target_established is False and few.target_contradicted is False        # does not establish, no more
    bad = P.evaluate(P.FixedHold(0.1, TARGET), obs(200), P.NOMINAL, target=TARGET)
    assert bad.target_contradicted is True and bad.recovered == 0
    assert bad.recovery_hi == pytest.approx(cp_upper(0, 200, 0.05))


def test_a_claim_is_not_established_or_contradicted_by_the_same_bounds_that_describe_a_baseline():
    class Claims(P.FixedHold):
        def claim_record(self, amount):
            return P.Claim(0.99, None, None, 0.995, "test")

    few = P.evaluate(Claims(60.0, TARGET), obs(50), P.NOMINAL, target=TARGET)
    assert few.claim_made and few.claim_not_established and not few.claim_contradicted
    bad = P.evaluate(Claims(0.1, TARGET), obs(200), P.NOMINAL, target=TARGET)
    assert bad.claim_made and bad.claim_contradicted
    good = P.evaluate(Claims(60.0, TARGET), obs(299), P.NOMINAL, target=TARGET)
    assert good.claim_made and not good.claim_not_established and not good.claim_contradicted


# ------------------------------------------------------------------ the reference and the other outcomes

def test_the_oracle_is_never_late_and_holds_no_longer_than_needed():
    test = obs(200, seed=4)
    o = P.OracleReplay(slack_s=0.0)
    m = P.evaluate(o, test, P.NOMINAL, target=TARGET)
    assert m.recovered == 200 and m.late == 0 and m.claimed_recovery is None and not m.claim_made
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
        assert m.residual_amount == 50 * 10_000


def test_a_failed_undo_is_counted_apart_from_a_late_one():
    m = P.evaluate(P.FixedHold(60.0, TARGET), obs(30, ok=False), P.NOMINAL, target=TARGET)
    assert m.action_failed == 30 and m.late == 0 and m.recovered_value == 0.0


# ------------------------------------------------------------------ denominators and weights

def test_amount_weighting_and_holding_cost():
    events = [P.Observation(1000, (("a", 0.5),), 0, 0.1), P.Observation(99_000, (("a", 50.0),), 0, 0.1)]
    m = P.evaluate(P.FixedHold(10.0, TARGET), events, P.NOMINAL, target=TARGET)
    assert m.recovered == 1 and m.late == 1
    assert m.recovered_value == pytest.approx(0.01) and m.residual_value == pytest.approx(0.99)
    assert m.residual_amount == 99_000 and m.holding_cost == pytest.approx(100_000 * P.MINOR_UNIT * P.PHI * 10.0)
    assert m.mean_hold_s == pytest.approx(10.0) and m.p95_hold_s == pytest.approx(10.0) and m.max_hold_s == 10.0


class RefuseLarge(P.Policy):
    name = "refuse-large"

    def hold_s(self, amount, obs=None):
        return None if amount > 5000 else 10.0


def test_denominators_are_stated_and_add_up():
    events = [P.Observation(1000 if i % 2 else 9000, (("a", 0.5 if i % 4 else 99.0),), 0, 0.1, 0, i % 5 != 0,
                            f"s{i}") for i in range(40)]
    m = P.evaluate(RefuseLarge(), events, P.NOMINAL, target=TARGET)
    assert m.n == 40 and m.refused == 20 and m.n_run == 20 and m.n_run + m.refused == m.n
    assert m.recovered + m.late + m.unresolved + m.action_failed == m.n_run
    assert m.recovered_fraction == m.recovered / m.n_run and m.refused_fraction == 0.5
    assert m.n_independent == 40
    # the bound's denominator is the payments run, one per independent observation
    assert m.recovery_lo == pytest.approx(cp_lower(m.recovered, m.n_run, 0.05))
    assert m.recovered_value + m.residual_value == pytest.approx(1.0)
    assert all(e.amount == 1000 for e in events if RefuseLarge().hold_s(e.amount) is not None)
    assert m.recovered_value == pytest.approx(m.recovered / m.n_run)      # equal amounts: value and count agree


def test_a_resampled_trace_does_not_add_independent_observations():
    base = obs(50, tag="d")
    rng = np.random.default_rng(0)
    resampled = [base[i] for i in rng.integers(0, 50, size=2000)]
    pol = P.FixedHold(60.0, TARGET)
    once, boot = P.evaluate(pol, base, P.NOMINAL, target=TARGET), P.evaluate(pol, resampled, P.NOMINAL, target=TARGET)
    assert boot.n == 2000 and boot.n_independent <= 50
    assert boot.recovery_lo <= cp_lower(50, 50, 0.05) + 1e-12 and boot.target_established is False
    assert once.recovery_lo == pytest.approx(cp_lower(50, 50, 0.05))
    # 2000 draws of 50 successes would "establish" 0.99; counted once per source they do not
    assert cp_lower(2000, 2000, 0.05) >= TARGET and boot.target_established is False


def test_the_amount_basis_is_reported():
    ev = [e.with_amount(1000, "assigned") for e in obs(10)]
    assert P.evaluate(P.FixedHold(60.0, TARGET), ev, P.NOMINAL, target=TARGET).amount_basis == "assigned"
    mixed = ev[:5] + [e.with_amount(1000, "measured") for e in obs(5)]
    assert P.evaluate(P.FixedHold(60.0, TARGET), mixed, P.NOMINAL, target=TARGET).amount_basis == "mixed"
    assert P.evaluate(P.FixedHold(60.0, TARGET), obs(5), P.NOMINAL, target=TARGET).amount_basis == "unspecified"


# ------------------------------------------------------------------ equal hold and equal cost

def test_a_baseline_at_equal_hold_has_the_references_mean_hold():
    test = [e.with_amount(a, "assigned") for e, a in zip(obs(200, seed=4), [1000, 10_000, 100_000, 1000] * 50)]
    fz = P.freeze(obs(735), TARGET, n_mc=20000)
    mer = fz.by_name("meridian-r")
    same = P.match_hold(mer, test)
    assert same.seconds == pytest.approx(P.mean_hold(mer, test))
    m_mer, m_same = (P.evaluate(p, test, SUP1, target=TARGET) for p in (mer, same))
    assert m_same.mean_hold_s == pytest.approx(m_mer.mean_hold_s)
    assert m_same.holding_cost == pytest.approx(m_mer.holding_cost)
    assert same.claim(1000) is None and "matched" in same.params()["development"]


def test_equal_cost_charges_the_baseline_for_payments_the_reference_refused():
    events = [P.Observation(1000 if i % 2 else 9000, (("a", 0.5),), 0, 0.1) for i in range(20)]
    ref = RefuseLarge()
    by_time, by_cost = P.match_hold(ref, events), P.match_cost(ref, events)
    assert by_time.seconds == pytest.approx(10.0)
    assert by_cost.seconds < by_time.seconds                     # the same cost over every payment is a shorter hold
    total_ref = P.holding_cost(ref, events)
    assert P.holding_cost(by_cost, events) == pytest.approx(total_ref)


def test_the_grid_policies_cover_the_same_grid_in_order():
    grid = P.hold_grid_policies((5.0, 1.0, 60.0))
    assert [p.seconds for p in grid] == [1.0, 5.0, 60.0] and [p.name for p in grid][0] == "grid-1s"
    ms = [P.evaluate(p, obs(100), P.NOMINAL, target=TARGET) for p in grid]
    assert ms[0].holding_cost < ms[1].holding_cost < ms[2].holding_cost
    assert ms[0].recovered_value <= ms[1].recovered_value <= ms[2].recovered_value


# ------------------------------------------------------------------ freeze, then confirm

def test_the_sample_size_for_a_confirmation_claim():
    assert P.required_confirmation_n(0.99, 0.05) == 299 == trials_needed(0.99, 0.05)
    assert cp_lower(299, 299, 0.05) >= 0.99 > cp_lower(298, 298, 0.05)
    three = P.required_confirmation_n(0.99, 0.05, claims=3)
    assert three == trials_needed(0.99, 0.05 / 3) and three > 299       # several configurations need more
    one_miss = P.required_confirmation_n(0.99, 0.05, failures=1)
    assert cp_lower(one_miss - 1, one_miss, 0.05) >= 0.99 > cp_lower(one_miss - 2, one_miss - 1, 0.05)
    assert one_miss > 299
    with pytest.raises(ValueError):
        P.required_confirmation_n(1.0, 0.05)
    with pytest.raises(ValueError):
        P.required_confirmation_n(0.99, 0.05, claims=0)


def frozen_and_confirmation(n_conf=400):
    dev = obs(735, tag="dev")
    fz = P.freeze(dev, TARGET, n_mc=20000)
    return fz, obs(n_conf, seed=77, tag="conf")


def test_confirmation_evaluates_the_frozen_policies_without_retuning():
    fz, conf = frozen_and_confirmation(400)
    before = fz.digest
    rows = P.confirm(fz, conf, [P.NOMINAL, SUP1], target=TARGET, expected_digest=fz.digest, sampling_plan="plan-1",
                     claims=[("meridian-r", "suppress-fastest"), ("empirical", "suppress-fastest")])
    assert fz.digest == before
    by = {(m.policy, m.scenario): m for m in rows}
    reg = by[("meridian-r", "suppress-fastest")]
    assert reg.inference_scope == P.SCOPE_CONFIRMATION and reg.confidence_level == pytest.approx(1 - 0.05 / 2)
    assert reg.certified_lower_bound == pytest.approx(cp_lower(reg.recovered, reg.n_run, 0.05 / 2))
    assert reg.n_independent == 400
    exploratory = by[("fixed", "nominal")]
    assert exploratory.certified_lower_bound is None and exploratory.inference_scope == P.SCOPE_REPLAY
    assert ("oracle", "nominal") in by and by[("oracle", "nominal")].certified_lower_bound is None


@pytest.mark.parametrize("what", ["digest", "empty plan", "no claims", "unknown claim", "same data", "overlap",
                                  "no source", "empty"])
def test_confirmation_refuses_inputs_that_break_the_freeze_rule(what):
    fz, conf = frozen_and_confirmation(50)
    kw = dict(target=TARGET, expected_digest=fz.digest, sampling_plan="plan-1", claims=[("fixed", "nominal")])
    scs = [P.NOMINAL]
    if what == "digest":
        kw["expected_digest"] = "0" * 64
    elif what == "empty plan":
        kw["sampling_plan"] = " "
    elif what == "no claims":
        kw["claims"] = []
    elif what == "unknown claim":
        kw["claims"] = [("fixed", "no-such-scenario")]
    elif what == "same data":
        conf = obs(735, tag="other")
    elif what == "overlap":
        conf = conf[:49] + [P.Observation(10_000, conf[0].reports, 0, 0, 0, True, "dev-17")]
    elif what == "no source":
        conf = obs(50, seed=77)
    elif what == "empty":
        conf = []
    with pytest.raises(P.ConfirmationError):
        P.confirm(fz, conf, scs, **kw)


def test_a_confirmation_that_equals_the_development_data_is_refused_even_under_new_source_ids():
    dev = obs(735, tag="dev")
    fz = P.freeze(dev, TARGET, n_mc=5000)
    relabelled = [P.Observation(e.amount, e.reports, e.decision_s, e.action_s, e.horizon_s, e.ok, "x" + e.source)
                  for e in dev]
    with pytest.raises(P.ConfirmationError, match="development dataset"):
        P.confirm(fz, relabelled, [P.NOMINAL], target=TARGET, expected_digest=fz.digest, sampling_plan="p",
                  claims=[("fixed", "nominal")])


# ------------------------------------------------------------------ Lemma F in the replay

def test_an_undo_counts_only_at_finality_so_a_hold_that_ends_before_it_has_lost_the_funds():
    # detection 1.0 + decision 0.5 + action 0.5 = 2.0 s; the finality horizon adds 2.0 s (Lemma F: S^fin, not S^rep)
    e = P.Observation(1000, (("a", 1.0),), 0.5, 0.5, 2.0)
    assert e.completion(P.NOMINAL) == pytest.approx(4.0)
    before, at = (P.evaluate(P.FixedHold(h, TARGET), [e], P.NOMINAL, target=TARGET) for h in (3.99, 4.0))
    assert before.late == 1 and before.recovered == 0          # released between the report and finality: lost
    assert at.recovered == 1 and at.late == 0


def test_the_meridian_hold_covers_the_finality_horizon_and_its_value_bounds_the_replay_recovery():
    dev = [P.Observation(e.amount, e.reports, e.decision_s, e.action_s, 3.0, e.ok) for e in obs(735)]
    h0 = P.freeze(obs(735), TARGET, n_mc=20000).by_name("meridian-r")
    h3 = P.freeze(dev, TARGET, n_mc=20000, horizon_s=3.0).by_name("meridian-r")
    assert h3.hold_s(10_000) >= h0.hold_s(10_000) + 3.0 - 0.05        # detection + decision + action + horizon
    m = P.evaluate(h3, dev, SUP1, target=TARGET)
    assert m.recovered / m.n_run >= h3.claim(10_000) - 0.01           # the plan's value is a lower bound (Lemma F ii)


# ------------------------------------------------------------------ the rest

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
    with pytest.raises(ValueError):
        P.freeze(obs(10), TARGET, f=-1)
    with pytest.raises(ValueError):
        P.development_scenario(True)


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
