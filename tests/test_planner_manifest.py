"""Hold planner (Paper 2, Lemma F, T3, Proposition E): finality-aware holds from a route manifest, REJECT with a
machine-readable reason, and the planning numbers for the custodian hold.

Monte Carlo setup of E-R2: the card G3 observers (platform transfer record, PSP transfer webhook) and the decision
latency of config/rails.yaml, a transfer-reversal latency sample (synthetic here, median about 0.9 s), 50,000 draws and
seed SEED + f. The hold at a tail catch of 0.9996 rests on a few dozen samples, so it moves a few percent with the
seed; the tolerances below come from 8 seeds (f = 0: 106 to 116 s; f = 1: 490 to 542 s; hypothetical 299: 137 to 204 s
and 1,143 to 1,842 s) and are noted at each assertion."""

import dataclasses
import json

import numpy as np
import pytest

from meridian.core.decision import G3
from meridian.rws import escrow as E
from meridian.rws import routeplan as R
from meridian.rws import scheduler2 as S
from meridian.rws.actions import Action, load_catalogue
from meridian.rws.certify import budget, cp_lower, cs_lower, cs_trials_needed, with_fallback
from meridian.rws.rails import load_profiles
from meridian.rws.manifest import Control, ManifestHop, Observer, RouteManifest
from meridian.rws.window import empirical
from tests.test_commitment_and_nonce import routed
from tests.test_core_s1 import build, payment

SEED = 20261012                      # experiments/paper2/common.SEED
PHI, PRIOR, TARGET, N_MC = 0.02 / 3600, 0.002, 0.99, 50_000
_REV = np.random.default_rng(5).lognormal(np.log(0.93), 0.37, 735)   # fixture reversal latencies, not data
REVERSAL = empirical(_REV)
OBS = (Observer("platform_transfer_record", "platform", None, "record"),
       Observer("psp_transfer_webhook", "stripe", "stripe-us", "webhook"))


def custodian(f, control=Control("payout_hold", None, None), amount=10_000, observers=OBS):
    hop = ManifestHop(0, "marketplace", "seller", "card", True, control, observers, f)
    return RouteManifest("pay-1", amount, "USD", (hop,))


def timing(hop):
    return S.rail_timing(hop, REVERSAL, n=N_MC, seed=SEED + hop.f)


def plan(f, k, n, **kw):
    ev = {"payout_hold": S.ActionEvidence(k, n)}
    return S.plan_manifest(custodian(f), ev, TARGET, timing=timing, prior=PRIOR, **kw)


# ---- the planning numbers for the custodian hold

@pytest.mark.parametrize("k,n,f,cp,hold,rel,residual", [
    (735, 735, 0, 0.9959, 110.0, 0.10, 0.0045),      # seeds: 106-116 s -> within 10 percent; residual 0.0041-0.0046
    (735, 735, 1, 0.9959, 538.0, 0.12, 0.0069),      # seeds: 490-542 s -> within 12 percent
    (785, 785, 0, 0.9962, 110.0, 0.10, 0.0042),      # pooled evidence: the hold is set by timing, not by the bound
    (785, 785, 1, 0.9962, 538.0, 0.12, 0.0066),
    (299, 299, 0, 0.9900, 174.0, 0.30, 0.0100),      # cap barely above the target: hold set by the sample maximum
    (299, 299, 1, 0.9900, 1345.0, 0.40, 0.0100),     # seeds: 1,143-1,842 s -> within 40 percent
])
def test_certified_custodian_hold_matches_the_planning_numbers(k, n, f, cp, hold, rel, residual):
    p = plan(f, k, n)
    h = p.hops[0]
    assert p.mode == "PLAN" and h.mode == "PLAN" and h.reason == ""
    assert cp_lower(k, n, 0.05) == pytest.approx(cp, abs=5e-5)
    assert h.hold_s == pytest.approx(hold, rel=rel)
    assert 1 - h.value == pytest.approx(residual, abs=0.0015 if cp > 0.995 else 1e-4)
    assert h.value >= TARGET and p.route_value == h.value and h.confidence == pytest.approx(0.95)


def test_fifty_route_trials_are_evidence_limited_at_both_f():
    for f in (0, 1):
        p = plan(f, 50, 50)
        h = p.hops[0]
        assert p.mode == S.REJECT and p.reason == S.EVIDENCE_LIMITED and h.reason == S.EVIDENCE_LIMITED
        assert h.hold_s is None and h.value == pytest.approx(cp_lower(50, 50, 0.05), abs=1e-3)  # best at the cap
        assert cp_lower(50, 50, 0.05) == pytest.approx(0.9418, abs=5e-5)
        assert h.more_outcomes == budget(TARGET, 0.05).end_to_end - 50 == 249
        assert "zero further failures" in h.detail and p.assumption == "zero further failures assumed"


def test_the_planner_agrees_with_the_old_scheduler_on_the_same_catch():
    # Lemma F with h_a = 0 and no fallback is the E-R2 sizing: same samples, same hold
    card = load_profiles()["card"]
    c = E.mc_catch([o.latency for o in card.observers_at(G3)], 0, card.decision, REVERSAL,
                   cp_lower(735, 735, 0.05), n=N_MC, seed=SEED)
    old = S.schedule_route([S.HopInput(1, True, [S.HopOption(S.HOLD, c, phi=PHI, w_max=7 * 86_400.0)])],
                           custodian(0).amount * 0.01, PRIOR, target=TARGET)
    new = plan(0, 735, 735).hops[0]
    assert new.hold_s == pytest.approx(old.hops[0].hold_s, abs=1e-6) and new.value == pytest.approx(c(new.hold_s))


# ---- evidence method and the number of further outcomes

def test_anytime_valid_method_and_its_trial_count():
    ev = S.ActionEvidence(50, 50, S.ANYTIME)
    assert ev.lower() == pytest.approx(cs_lower(50, 50, 0.05))
    p = S.plan_manifest(custodian(0), {"payout_hold": ev}, TARGET, timing=timing, prior=PRIOR)
    h = p.hops[0]
    assert h.reason == S.EVIDENCE_LIMITED and h.more_outcomes == cs_trials_needed(TARGET, 0.05) - 50 == 934
    # with that many more clean outcomes the anytime bound certifies the target; one fewer does not
    assert cs_lower(50 + h.more_outcomes, 50 + h.more_outcomes, 0.05) >= TARGET
    assert cs_lower(49 + h.more_outcomes, 49 + h.more_outcomes, 0.05) < TARGET


@pytest.mark.parametrize("method", [S.CLOPPER_PEARSON, S.ANYTIME])
def test_more_outcomes_with_past_failures_is_the_least_number(method):
    ev = S.ActionEvidence(990, 1000, method)            # 10 failures already seen
    m = ev.more_outcomes(TARGET)
    lower = cp_lower if method == S.CLOPPER_PEARSON else cs_lower
    assert m > 0 and lower(990 + m, 1000 + m, 0.05) >= TARGET and lower(989 + m, 999 + m, 0.05) < TARGET
    assert S.ActionEvidence(1000, 1000, method).more_outcomes(0.5) == 0


def test_fallback_lowers_the_evidence_needed_on_the_first_action():
    fb = S.ActionEvidence(735, 735, latency_s=3.0)
    ctl = Control("refund", "transfer_reversal", None)
    ev = {"refund": S.ActionEvidence(50, 50), "transfer_reversal": fb}
    cat = {}                                           # no Atlas: horizons 0
    p = S.plan_manifest(custodian(0, ctl), ev, TARGET, timing=timing, catalogue=cat)
    h = p.hops[0]
    # 0.9418 + 0.0582 * 0.9959 = 0.99980: the pair certifies 0.99 with the evidence at hand
    assert h.mode == "PLAN" and h.fallback == "transfer_reversal"
    assert h.confidence == pytest.approx(0.90)         # two bounds at delta = 0.05 each (union bound)
    assert h.value <= with_fallback(cp_lower(50, 50, 0.05), cp_lower(735, 735, 0.05)) + 1e-12
    # a weak fallback leaves the pair below the target; the first action needs fewer outcomes than alone
    weak = {"refund": S.ActionEvidence(50, 50), "transfer_reversal": S.ActionEvidence(5, 5, latency_s=3.0)}
    q = cp_lower(5, 5, 0.05)
    h2 = S.plan_manifest(custodian(0, ctl), weak, TARGET, timing=timing, catalogue=cat).hops[0]
    assert h2.reason == S.EVIDENCE_LIMITED
    assert h2.more_outcomes == S.ActionEvidence(50, 50).more_outcomes((TARGET - q) / (1 - q)) < 249
    with pytest.raises(ValueError, match="latency_s"):
        S.plan_manifest(custodian(0, ctl), {"refund": ev["refund"], "transfer_reversal": S.ActionEvidence(735, 735)},
                        TARGET, timing=timing, catalogue=cat)


# ---- control-limited

def test_deviable_hop_without_control_is_control_limited():
    p = S.plan_manifest(custodian(0, control=None), {}, TARGET, timing=timing)
    h = p.hops[0]
    assert p.mode == S.REJECT and p.reason == S.CONTROL_LIMITED and h.reason == S.CONTROL_LIMITED
    assert p.route_value == 0.0 and p.route_value_adaptive_lower == 0.0 and h.more_outcomes is None


def test_control_limited_wins_over_evidence_limited_in_a_route():
    hops = (ManifestHop(0, "payer", "m", "card", True, Control("payout_hold", None, None), OBS, 0),
            ManifestHop(1, "m", "s", "card", True, None, OBS, 0))
    m = RouteManifest("pay-1", 10_000, "USD", hops)
    p = S.plan_manifest(m, {"payout_hold": S.ActionEvidence(50, 50)}, TARGET, timing=timing)
    assert [h.reason for h in p.hops] == [S.EVIDENCE_LIMITED, S.CONTROL_LIMITED]
    assert p.reason == S.CONTROL_LIMITED and p.route_value == 0.0 and p.weakest == 1


def test_too_few_observers_for_f_and_a_non_unilateral_action_are_control_limited():
    p = S.plan_manifest(custodian(1, observers=OBS[:1]), {"payout_hold": S.ActionEvidence(735, 735)}, TARGET,
                        timing=timing)
    assert p.hops[0].reason == S.CONTROL_LIMITED and "f = 1" in p.hops[0].detail
    no = {("card", "payout_hold"): Action("payout_hold", "card", False)}
    p = S.plan_manifest(custodian(0), {"payout_hold": S.ActionEvidence(735, 735)}, TARGET, timing=timing,
                        catalogue=no)
    assert p.hops[0].reason == S.CONTROL_LIMITED and "not unilateral" in p.hops[0].detail and p.route_value == 0.0


def test_a_timing_cap_below_the_target_is_control_limited_not_evidence_limited():
    capped = E.exp_catch(2, 0, 0.05, s_e=1.0, gamma=0.02)       # common-cause silence caps the catch at 0.98
    p = S.plan_manifest(custodian(0), {"payout_hold": S.ActionEvidence(735, 735)}, TARGET, timing=lambda h: capped)
    assert p.hops[0].reason == S.CONTROL_LIMITED and p.hops[0].more_outcomes is None


# ---- finality horizon through the Atlas, declared holds

def test_finality_horizon_comes_from_the_atlas_and_extends_the_hold():
    cat = load_catalogue()
    h_atlas = cat[("card", "refund")].finality_horizon_s
    assert h_atlas and h_atlas > 100
    ctl = Control("refund", "transfer_reversal", None)
    ev = {"refund": S.ActionEvidence(300, 300), "transfer_reversal": S.ActionEvidence(735, 735, latency_s=3.0)}
    with_h = S.plan_manifest(custodian(0, ctl), ev, TARGET, timing=timing, catalogue=cat).hops[0]
    no_h = S.plan_manifest(custodian(0, ctl), ev, TARGET, timing=timing, catalogue={}).hops[0]
    assert with_h.horizon_s == h_atlas and no_h.horizon_s == 0.0
    assert with_h.hold_s == pytest.approx(no_h.hold_s + h_atlas, abs=2e-3)
    # explicit evidence overrides the Atlas
    ev2 = {**ev, "refund": S.ActionEvidence(300, 300, horizon_s=10.0)}
    assert S.plan_manifest(custodian(0, ctl), ev2, TARGET, timing=timing, catalogue=cat).hops[0].horizon_s == 10.0


def test_a_declared_hold_shorter_than_the_finality_horizon_is_rejected_as_unsafe():
    ev = {"refund": S.ActionEvidence(300, 300, horizon_s=130.0)}
    p = S.plan_manifest(custodian(0, Control("refund", None, 100.0)), ev, TARGET, timing=timing, catalogue={})
    assert p.mode == S.REJECT and p.reason == S.UNSAFE_HOLD and p.hops[0].hold_s is None
    ok = S.plan_manifest(custodian(0, Control("refund", None, 400.0)), ev, TARGET, timing=timing, catalogue={})
    assert ok.mode == "PLAN" and ok.hops[0].hold_s == 400.0 and ok.route_value >= TARGET


def test_declared_hold_below_the_target_reports_the_hold_needed():
    ev = {"payout_hold": S.ActionEvidence(735, 735)}
    p = S.plan_manifest(custodian(0, Control("payout_hold", None, 30.0)), ev, TARGET, timing=timing)
    h = p.hops[0]
    assert h.reason == S.HOLD_TOO_SHORT and "reaches it" in h.detail
    sized = plan(0, 735, 735).hops[0].hold_s
    assert f"{sized}" in h.detail


# ---- route value (T3) over several hops, confidence, serialisation

def two_hop_manifest():
    hops = (ManifestHop(0, "payer", "m", "card", True, Control("void", None, None), OBS, 0),
            ManifestHop(1, "m", "s", "card", True, Control("payout_hold", None, None), OBS, 0),
            ManifestHop(2, "s", "t", "card", False, None, OBS, 0))
    return RouteManifest("pay-2", 10_000, "USD", hops)


def test_route_value_is_the_minimum_and_the_union_bound_lower_end():
    ev = {"void": S.ActionEvidence(2000, 2000), "payout_hold": S.ActionEvidence(735, 735)}
    p = S.plan_manifest(two_hop_manifest(), ev, TARGET, timing=timing, prior=PRIOR)
    assert p.mode == "PLAN" and [h.index for h in p.hops] == [0, 1]       # the non-deviable hop is not planned
    v0, v1 = (h.value for h in p.hops)
    assert p.route_value == min(v0, v1) and p.weakest == (0 if v0 <= v1 else 1)
    assert p.route_value_adaptive_lower == pytest.approx(max(0.0, 1 - (1 - v0) - (1 - v1)))
    assert p.route_value_adaptive_lower <= p.route_value
    assert p.confidence == pytest.approx(0.90)                             # one bound per hop at delta = 0.05
    # the aggregation is routeplan.route_value on the certified values
    specs = two_hop_manifest().to_hop_specs(lambda h: {0: v0, 1: v1}.get(h.index, 1.0))
    rv = R.route_value(specs, R.ADAPTIVE_HOP)
    assert (rv.lower, rv.upper, rv.weakest) == (p.route_value_adaptive_lower, p.route_value, p.weakest)


def test_evidence_keyed_by_rail_and_action_takes_precedence():
    ev = {"payout_hold": S.ActionEvidence(735, 735), ("card", "payout_hold"): S.ActionEvidence(50, 50)}
    assert plan_with(ev).hops[0].reason == S.EVIDENCE_LIMITED
    assert plan_with({"payout_hold": S.ActionEvidence(735, 735),
                      ("stablecoin", "payout_hold"): S.ActionEvidence(50, 50)}).mode == "PLAN"
    assert plan_with({}).hops[0].more_outcomes == 299 and "no evidence" in plan_with({}).hops[0].detail


def plan_with(ev):
    return S.plan_manifest(custodian(0), ev, TARGET, timing=timing, prior=PRIOR)


def test_plan_is_machine_readable():
    d = json.loads(json.dumps(plan(0, 50, 50).to_dict()))
    assert d["mode"] == "REJECT" and d["reason"] == "evidence-limited" and d["hops"][0]["more_outcomes"] == 249
    assert d["manifest_hash"] == custodian(0).manifest_hash() and d["target"] == TARGET


def test_input_validation():
    with pytest.raises(ValueError):
        S.plan_manifest(custodian(0), {}, 1.0, timing=timing)
    with pytest.raises(ValueError):
        S.ActionEvidence(5, 4)
    with pytest.raises(ValueError):
        S.ActionEvidence(5, 5, method="bayes")
    with pytest.raises(ValueError, match="not in the card profile"):
        S.rail_timing(custodian(0, observers=(Observer("nope", None, None, "other"),)).hops[0], REVERSAL)


# ---- a manifest derived from a Paper 1 committed route

def test_plan_on_a_paper1_derived_manifest():
    w = build()
    pay = payment(w)
    bundle = routed(w, pay)

    def spec(hop, controlled=True):
        return R.HopSpec(hop, True, controlled, "void" if controlled else "none", ["o1", "o2"], 1, 0.99, 3600.0)

    exp = lambda hop: E.exp_catch(2, 1, 1 / 5.0)          # two observers, one suppressed, mean 5 s
    ev = {"void": S.ActionEvidence(400, 400)}
    only_first = RouteManifest.from_paper1(bundle, pay, lambda h: spec(h, controlled=h.index == 0))
    p = S.plan_manifest(only_first, ev, TARGET, timing=exp, catalogue={})
    assert p.mode == S.REJECT and p.reason == S.CONTROL_LIMITED and p.manifest_hash == only_first.manifest_hash()
    assert [h.reason for h in p.hops] == ["", S.CONTROL_LIMITED] and p.route_value == 0.0
    full = RouteManifest.from_paper1(bundle, pay, spec)
    assert full.commitment_hash == R.route_commitment_hash(bundle, pay)
    p = S.plan_manifest(full, ev, TARGET, timing=exp, catalogue={})
    # the declared 3600 s hold is checked, not resized; 400 clean outcomes certify more than 0.99
    assert p.mode == "PLAN" and [h.hold_s for h in p.hops] == [3600.0, 3600.0]
    assert cp_lower(400, 400, 0.05) > TARGET and p.route_value == pytest.approx(cp_lower(400, 400, 0.05) * exp(0)(3600))
    # route hash of a different payment changes the manifest hash carried by the plan
    other = dataclasses.replace(pay, payment_id=pay.payment_id + "x")
    m2 = RouteManifest.from_paper1(routed(w, other), other, spec)
    assert S.plan_manifest(m2, ev, TARGET, timing=exp, catalogue={}).manifest_hash != p.manifest_hash


# ---- existing behaviour is unchanged

def test_old_api_unchanged_on_the_old_inputs():
    reversal = E.exp_catch(3, 0, 1 / 20.0, s_e=0.999)
    hops = [S.HopInput(0, True, [S.HopOption(S.POST, 0.995)]),
            S.HopInput(1, True, [S.HopOption(S.HOLD, reversal, phi=0.02 / 3600)])]
    p = S.schedule_route(hops, amount=1000, prior=0.01, target=0.99)
    assert (p.mode, p.reason) == ("PLAN", "") and p.route_value == 0.995 and p.hops[0].mode == S.POST
    w_opt = E.optimal_window(reversal, 1000 * 0.01, 0.02 / 3600, 7 * 86_400.0)[0]
    assert p.hops[1].hold_s == pytest.approx(max(E.hold_for_target(reversal, 0.99), w_opt), abs=1e-9)
    assert p.hops[1].hold_s == pytest.approx(83.3679, abs=1e-3)          # value of the unchanged code
    assert S.schedule_route([S.HopInput(0, True, []), hops[0]], 1000, 0.01).mode == S.REJECT
    c = E.exp_catch(3, 1, 1 / 3)
    assert E.optimal_window(c, 100, 0.02 / 3600, w_max=3600)[0] == pytest.approx(26.10, abs=0.01)
    assert E.delayed_catch(c, 0.0) is c
