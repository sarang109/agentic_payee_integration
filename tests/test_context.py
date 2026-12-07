"""Evidence context, execution compatibility, certificate v3 and enforcement (Paper 2, Priority 3).

The compatibility table is checked row by row, then against an independent statement of dominance with hypothesis, and
the monotonicity it rests on (the catch is nondecreasing in the hold and the observer set, nonincreasing in the
suppression budget; a fallback only adds) is tested on sampled latencies, pathwise."""

import copy
import dataclasses

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from meridian.core.keys import KeyPair
from meridian.core.status import StatusList
from meridian.rws import certificate as RC
from meridian.rws import context as X
from meridian.rws import enforce as EF
from meridian.rws import respond as RS
from meridian.rws.actions import load_catalogue
from meridian.rws.adapters.stripe_test import StripeTarget, StripeUndoAdapter
from meridian.rws.certify import with_fallback
from meridian.rws.manifest import Control, ManifestHop, Observer, RouteManifest
from meridian.rws.routeplan import ADAPTIVE_WITHIN_HOP
from meridian.rws import scheduler2 as S

KEY = KeyPair.from_seed(b"certifier-v3")
STATUS_KEY = KeyPair.from_seed(b"status-issuer-v3")
ISSUERS = {KEY.kid: KEY.public, STATUS_KEY.kid: STATUS_KEY.public}
MANIFEST = "ab" * 32
DS_A, DS_B = "11" * 32, "22" * 32
LIST_URL = "https://status.example/lists/3"
NOW = 1_500


def ctx(**kw):
    a = dict(environment="test-mode", rail="card", adapter="stripe-test/2026-12",
             route_config="card:platform->connected",
             action="transfer_reversal", fallback="refund", payout_mode="manual", hold_ms=120_000,
             finality_horizon_ms=150_000, observers=("platform_transfer_record", "psp_transfer_webhook"),
             suppression_budget=1, amount_min=100, amount_max=100_000, currencies=("USD",), sampling_plan="plan-1",
             datasets=(DS_A,))
    a.update(kw)
    return X.EvidenceContext(**a)


def pol(**kw):
    a = dict(environment="test-mode", rail="card", adapter="stripe-test/2026-12",
             route_config="card:platform->connected",
             action="transfer_reversal", fallback="refund", payout_mode="manual", hold_ms=120_000, horizon_ms=150_000,
             observers=("platform_transfer_record", "psp_transfer_webhook"), suppression_budget=1, amount=1_000,
             currency="USD", sampling_plan="plan-1")
    a.update(kw)
    return X.ExecutionPolicy(**a)


# ------------------------------------------------------------------ the context

def test_hash_ignores_the_order_of_lists_and_changes_with_every_field():
    base = ctx()
    assert ctx(observers=("psp_transfer_webhook", "platform_transfer_record")).hash() == base.hash()
    assert ctx(datasets=(DS_B, DS_A)).hash() != base.hash()
    assert ctx(datasets=(DS_A, DS_B)).hash() == ctx(datasets=(DS_B, DS_A)).hash()
    changes = dict(environment="testnet", rail="wallet", adapter="stripe-test/2027", route_config="x", action="refund",
                   fallback=None, payout_mode="automatic", hold_ms=1, finality_horizon_ms=1, suppression_budget=0,
                   amount_min=50, amount_max=200_000, currencies=("EUR",), sampling_plan="plan-2")
    for k, v in changes.items():
        other = ctx(**{k: v, **({"fallback": "void"} if k == "action" else {})})
        assert other.hash() != base.hash(), k
    assert len(base.hash()) == 64


def test_context_body_round_trips_and_is_strict():
    c = ctx()
    assert X.EvidenceContext.from_body(c.body()) == c
    with pytest.raises(ValueError):
        X.EvidenceContext.from_body({**c.body(), "extra": 1})
    with pytest.raises(ValueError):
        X.EvidenceContext.from_body({**c.body(), "observers": ["psp_transfer_webhook", "platform_transfer_record"]})
    with pytest.raises(ValueError):
        X.EvidenceContext.from_body({**c.body(), "v": "meridian-r/context/9"})
    with pytest.raises(ValueError):
        X.EvidenceContext.from_body({**c.body(), "hold_ms": -1})
    with pytest.raises(ValueError):
        X.EvidenceContext.from_body("nope")


@pytest.mark.parametrize("kw", [dict(environment="moon"), dict(payout_mode="sometimes"), dict(observers=()),
                                dict(suppression_budget=2), dict(amount_min=0), dict(amount_min=9, amount_max=3),
                                dict(currencies=("usd",)), dict(datasets=("zz",)), dict(fallback="transfer_reversal"),
                                dict(hold_ms=True), dict(observers=("a", "a"))])
def test_a_malformed_context_is_refused(kw):
    with pytest.raises(ValueError):
        ctx(**kw)


# ------------------------------------------------------------------ the compatibility table

def test_the_same_configuration_is_covered():
    assert X.check_execution(ctx(), pol()) == []


@pytest.mark.parametrize("kw,reason", [
    (dict(environment="production"), "environment-mismatch"),
    (dict(rail="wallet"), "rail-mismatch"),
    (dict(adapter="stripe-test/2027-01"), "adapter-mismatch"),
    (dict(route_config="other"), "route-config-mismatch"),
    (dict(action="refund", fallback=None), "action-mismatch"),
    (dict(fallback=None), "fallback-unavailable"),
    (dict(fallback="void"), "fallback-mismatch"),
    (dict(payout_mode="automatic"), "payout-mode-mismatch"),
    (dict(hold_ms=119_999), "hold-shorter-than-evidence"),
    (dict(hold_ms=None), "hold-shorter-than-evidence"),
    (dict(horizon_ms=149_999), "horizon-shorter-than-evidence"),
    (dict(observers=("platform_transfer_record",)), "observer-missing"),
    (dict(suppression_budget=2), "suppression-budget-exceeds"),
    (dict(amount=99), "amount-out-of-range"),
    (dict(amount=100_001), "amount-out-of-range"),
    (dict(currency="EUR"), "currency-mismatch"),
    (dict(sampling_plan="plan-2"), "sampling-plan-mismatch"),
])
def test_each_mismatch_row_is_refused_with_its_reason(kw, reason):
    got = X.check_execution(ctx(), pol(**kw))
    assert reason in got, got
    assert set(got) <= set(X.REASONS)


@pytest.mark.parametrize("kw", [dict(hold_ms=600_000), dict(horizon_ms=999_000), dict(suppression_budget=0),
                                dict(observers=("platform_transfer_record", "psp_transfer_webhook", "extra")),
                                dict(amount=100), dict(amount=100_000), dict(sampling_plan=None)])
def test_a_stronger_configuration_is_covered(kw):
    assert X.check_execution(ctx(), pol(**kw)) == []


def test_an_extra_fallback_is_covered_when_the_evidence_counted_none():
    assert X.check_execution(ctx(fallback=None), pol(fallback="refund")) == []
    assert X.check_execution(ctx(fallback=None, hold_ms=None), pol(hold_ms=None)) == []


# ------------------------------------------------------------------ dominance, independently stated (hypothesis)

names = st.sampled_from(["o1", "o2", "o3", "o4"])


@st.composite
def contexts(draw):
    obs = tuple(sorted(draw(st.sets(names, min_size=1, max_size=4))))
    return ctx(observers=obs, suppression_budget=draw(st.integers(0, len(obs) - 1)),
               hold_ms=draw(st.one_of(st.none(), st.integers(0, 10_000))),
               finality_horizon_ms=draw(st.integers(0, 10_000)), fallback=draw(st.sampled_from([None, "refund"])),
               amount_min=draw(st.integers(1, 50)), amount_max=draw(st.integers(50, 100)),
               currencies=draw(st.sampled_from([("USD",), ("EUR", "USD")])),
               payout_mode=draw(st.sampled_from(["manual", "none"])))


@st.composite
def policies(draw):
    obs = tuple(sorted(draw(st.sets(names, min_size=1, max_size=4))))
    return pol(observers=obs, suppression_budget=draw(st.integers(0, 3)),
               hold_ms=draw(st.one_of(st.none(), st.integers(0, 10_000))), horizon_ms=draw(st.integers(0, 10_000)),
               fallback=draw(st.sampled_from([None, "refund", "void"])), amount=draw(st.integers(1, 120)),
               currency=draw(st.sampled_from(["USD", "EUR", "GBP"])),
               payout_mode=draw(st.sampled_from(["manual", "automatic", "none"])),
               sampling_plan=draw(st.sampled_from([None, "plan-1", "plan-2"])))


def dominates(c, p):
    """The statement of the table as inequalities, written apart from ``check_execution``."""
    return (p.environment == c.environment and p.rail == c.rail and p.adapter == c.adapter
            and p.route_config == c.route_config and p.action == c.action
            and (c.fallback is None or p.fallback == c.fallback) and p.payout_mode == c.payout_mode
            and (c.hold_ms is None or (p.hold_ms is not None and p.hold_ms >= c.hold_ms))
            and p.horizon_ms >= c.finality_horizon_ms and set(c.observers) <= set(p.observers)
            and p.suppression_budget <= c.suppression_budget and c.amount_min <= p.amount <= c.amount_max
            and p.currency in c.currencies and (p.sampling_plan is None or p.sampling_plan == c.sampling_plan))


@settings(max_examples=400, deadline=None)
@given(contexts(), policies())
def test_acceptance_is_exactly_dominance(c, p):
    assert (X.check_execution(c, p) == []) == dominates(c, p)


@settings(max_examples=200, deadline=None)
@given(contexts())
def test_a_context_covers_its_own_policy_and_each_single_weakening_is_refused(c):
    own = pol(environment=c.environment, rail=c.rail, adapter=c.adapter, route_config=c.route_config, action=c.action,
              fallback=c.fallback, payout_mode=c.payout_mode, hold_ms=c.hold_ms, horizon_ms=c.finality_horizon_ms,
              observers=c.observers, suppression_budget=c.suppression_budget, amount=c.amount_min,
              currency=c.currencies[0], sampling_plan=c.sampling_plan)
    assert X.check_execution(c, own) == []
    if c.hold_ms:
        assert "hold-shorter-than-evidence" in X.check_execution(c, dataclasses.replace(own, hold_ms=c.hold_ms - 1))
    if c.finality_horizon_ms:
        assert "horizon-shorter-than-evidence" in X.check_execution(
            c, dataclasses.replace(own, horizon_ms=c.finality_horizon_ms - 1))
    assert "suppression-budget-exceeds" in X.check_execution(
        c, dataclasses.replace(own, suppression_budget=c.suppression_budget + 1))
    assert "amount-out-of-range" in X.check_execution(c, dataclasses.replace(own, amount=c.amount_max + 1))
    if len(c.observers) > 1:
        assert "observer-missing" in X.check_execution(c, dataclasses.replace(own, observers=c.observers[1:]))


# ------------------------------------------------------------------ the monotonicity the table relies on (A3)

def catch_paths(lat, observers, f):
    """Per sample path, the time the (f+1)-th observer of ``observers`` has reported: latencies are fixed per path
    (common random numbers), so an inequality that holds here holds for every distribution of them."""
    cols = np.sort(np.stack([lat[o] for o in observers], axis=1), axis=1)
    return cols[:, f]


@settings(max_examples=150, deadline=None)
@given(st.integers(0, 2 ** 31 - 1), st.sets(names, min_size=1, max_size=3), st.sets(names, max_size=3),
       st.integers(0, 2), st.integers(0, 2), st.floats(0.0, 5.0), st.floats(0.0, 5.0))
def test_catch_is_monotone_in_hold_observers_and_suppression_budget(seed, base, extra, f_ctx, f_pol, w_ctx, dw):
    rng = np.random.default_rng(seed)
    lat = {n: rng.lognormal(0.0, 1.0, 400) for n in ["o1", "o2", "o3", "o4"]}
    obs_ctx = sorted(base)
    obs_pol = sorted(set(base) | set(extra))
    f_ctx = min(f_ctx, len(obs_ctx) - 1)
    f_pol = min(f_pol, f_ctx)                    # the policy's budget is no larger: the table's rule
    need_ctx, need_pol = catch_paths(lat, obs_ctx, f_ctx), catch_paths(lat, obs_pol, f_pol)
    assert np.all(need_pol <= need_ctx)          # pathwise: more observers, fewer suppressed: reported no later
    w_pol = w_ctx + dw                           # and a hold no shorter
    assert np.mean(need_pol <= w_pol) >= np.mean(need_ctx <= w_ctx)


@settings(max_examples=100, deadline=None)
@given(st.floats(0.0, 1.0), st.floats(0.0, 1.0))
def test_a_fallback_never_lowers_the_undo_probability(sa, sb):
    assert with_fallback(sa, sb) >= sa - 1e-12


# ------------------------------------------------------------------ certificate v3

def status_ref():
    sl = StatusList(LIST_URL, STATUS_KEY)
    return sl.allocate()


def hop3(i=0, context="auto", **kw):
    ev = RC.evidence_block(RC.anytime_certified(735, 735, 0.05, 100.0), dataset=DS_A)
    c = ctx() if context == "auto" else context
    args = dict(index=i, src="payer", dst="proc:pspone/acct_1", action="transfer_reversal", window_s=7200.0,
                observers=[("platform_transfer_record", "platform"), ("psp_transfer_webhook", "psp")], f=1,
                controlled=True, evidence=ev, fallback="refund", finality_horizon_s=150.0, hold_s=120.0, context=c)
    args.update(kw)
    return RC.HopClaimV3(**args)


def make3(hops=None, **kw):
    args = dict(payment_id="pay_1", checkout_digest="cd" * 32, manifest_hash=MANIFEST, hops=hops or [hop3()],
                adversary=ADAPTIVE_WITHIN_HOP, correlation_model="robust", environment="test-mode",
                atlas_version="2026.12.0", datasets={"a": DS_A, "b": DS_B}, mode="PLAN", hold_s=120.0,
                issued_at=1_000, status=status_ref(), sampling_plan="plan-1")
    args.update(kw)
    return RC.issue_v3(KEY, **args)


def snapshot():
    sl = StatusList(LIST_URL, STATUS_KEY)
    sl.allocate()
    return sl.snapshot(1_400)


def check3(cert, execution=None, **kw):
    return RC.verify(cert, ISSUERS, MANIFEST, NOW, snapshot=snapshot(), execution=execution, **kw)


def resign(cert, mutate):
    body = copy.deepcopy(cert.body)
    mutate(body)
    return RC.ReversibilityCertificate(body, RC.b64u(KEY.sign(RC.canonical(body))))


def test_v3_round_trip_binds_the_evidence_to_its_context_and_verifies():
    cert = make3()
    h = cert.body["hops"][0]
    assert cert.body["v"] == "meridian-r/3" and cert.body["sampling_plan"] == "plan-1"
    assert h["context"] == ctx().body() and h["evidence"]["context_hash"] == ctx().hash()
    v = check3(cert)
    assert v.ok, v.reasons
    assert check3(cert, {0: pol()}).ok


def test_v3_refuses_a_covered_nothing_policy_with_the_table_reason():
    cert = make3()
    v = check3(cert, {0: pol(payout_mode="automatic", hold_ms=60_000)})
    assert not v.ok
    assert v.reasons == ["context-incompatible:0:payout-mode-mismatch",
                         "context-incompatible:0:hold-shorter-than-evidence"]
    assert check3(cert, {}).reasons == ["execution-unspecified:0"]


def test_v3_hash_and_field_conflicts_are_refused_by_issuer_and_verifier():
    cert = make3()
    forged = resign(cert, lambda b: b["hops"][0]["evidence"].update(context_hash="00" * 32))
    assert check3(forged).reasons == ["context-hash-mismatch:0"]
    other = ctx(hold_ms=200_000).body()
    swapped = resign(cert, lambda b: b["hops"][0].update(context=other))
    assert "context-hash-mismatch:0" in check3(swapped).reasons
    assert "context-field-conflict:0:hold" in check3(swapped).reasons          # claims 120 s on 200 s evidence
    for field, mutate, why in [
        ("action", lambda h: h.update(action="refund"), "action"),
        ("fallback", lambda h: h.update(fallback=None), "fallback"),
        ("f", lambda h: h.update(f=0), "f"),
        ("observers", lambda h: h["observers"][1].update(name="other_observer"), "observers"),
        ("finality_horizon", lambda h: h.update(finality_horizon_ms=999_999), "finality_horizon"),
    ]:
        bad = resign(cert, lambda b, m=mutate: m(b["hops"][0]))
        assert f"context-field-conflict:0:{why}" in check3(bad).reasons, field
    def reasons_of(mutate):
        return check3(resign(cert, mutate)).reasons

    assert "context-field-conflict:0:sampling_plan" in reasons_of(lambda b: b.update(sampling_plan="x"))
    assert "context-field-conflict:0:environment" in reasons_of(lambda b: b.update(environment="testnet"))
    assert "context-field-conflict:0:datasets" in reasons_of(lambda b: b["datasets"].pop("a"))
    with pytest.raises(ValueError, match="context-field-conflict:0:action"):
        make3([hop3(action="refund", fallback="transfer_reversal")])


def test_v3_structure_is_strict():
    cert = make3()
    assert check3(resign(cert, lambda b: b["hops"][0].update(context=None))).reasons[0].startswith("malformed")
    dropped = resign(cert, lambda b: b["hops"][0]["evidence"].pop("context_hash"))
    assert check3(dropped).reasons[0].startswith("malformed")
    assert not check3(resign(cert, lambda b: b.pop("sampling_plan"))).ok
    assert not check3(resign(cert, lambda b: b["hops"][0]["context"].update(extra=1))).ok
    unbound = resign(cert, lambda b: b["hops"][0]["evidence"].update(extra_field=1))
    assert not check3(unbound).ok


def test_an_uncontrolled_hop_has_no_context_and_the_certificate_still_verifies():
    unc = RC.HopClaimV3(index=0, src="a", dst="b", action="none", window_s=None, observers=[], f=0, controlled=False,
                        evidence={}, fallback=None, finality_horizon_s=None, hold_s=None, context=None)
    cert = make3([unc])
    assert check3(cert).ok and cert.body["hops"][0]["context"] is None and cert.body["route_value"] == "0.000000"
    assert check3(cert, {}).ok          # nothing to cover


def test_v1_v2_certificates_still_verify_and_fail_closed_when_a_policy_is_demanded():
    from tests.test_certificate_v2 import ISSUERS as I2, MANIFEST as M2, NOW as N2, make as make2, snapshot as snap2
    c2 = make2()
    assert RC.verify(c2, I2, M2, N2, snapshot=snap2()).ok
    v = RC.verify(c2, I2, M2, N2, snapshot=snap2(), execution={0: pol()})
    assert not v.ok and v.reasons == ["context-missing"]
    assert RC.verify(resign(make3(), lambda b: b.update(v="meridian-r/9")), ISSUERS, MANIFEST, NOW,
                     snapshot=snapshot()).reasons == ["version"]


def test_a_v3_value_is_still_recomputed_from_its_evidence():
    cert = make3()
    over = resign(cert, lambda b: (b["hops"][0].update(value="0.999999"), b.update(route_value="0.999999")))
    assert "value-overstated:0" in check3(over).reasons


# ------------------------------------------------------------------ the planner emits the context

def test_plan_manifest_emits_the_context_that_the_certificate_and_the_gate_use():
    spec = X.ContextSpec("test-mode", "stripe-test/2026-12", "card:platform->connected", "plan-1", (DS_A,), 100,
                         100_000, ("USD",))
    obs = (Observer("platform_transfer_record", "platform", None, "record"),
           Observer("psp_transfer_webhook", "stripe", "stripe-us", "webhook"))
    man = RouteManifest("pay-1", 10_000, "USD", (ManifestHop(0, "marketplace", "seller", "card", True,
                                                               Control("payout_hold", "refund", None), obs, 1),))
    from tests.test_planner_manifest import REVERSAL, SEED, N_MC

    cat = load_catalogue()
    evidence = {"payout_hold": S.ActionEvidence(785, 785), "refund": S.ActionEvidence(300, 300, latency_s=2.0)}
    plan = S.plan_manifest(man, evidence, 0.99, timing=lambda h: S.rail_timing(h, REVERSAL, n=N_MC, seed=SEED + h.f),
                           context=spec, catalogue=cat)
    hp = plan.hops[0]
    assert hp.mode == "PLAN" and hp.context is not None
    c = hp.context
    assert c.action == "payout_hold" and c.fallback == "refund" and c.payout_mode == "manual"
    assert c.hold_ms == int(round(hp.hold_s * 1000)) and c.suppression_budget == 1
    assert c.observers == ("platform_transfer_record", "psp_transfer_webhook")
    assert "context" in plan.to_dict()["hops"][0]
    no_ctx = S.plan_manifest(man, {"payout_hold": S.ActionEvidence(785, 785)}, 0.99,
                             timing=lambda h: S.rail_timing(h, REVERSAL, n=N_MC, seed=SEED + h.f), catalogue=cat)
    assert no_ctx.hops[0].context is None and "context" not in no_ctx.to_dict()["hops"][0]
    # the planned context drives an issued certificate and a policy it covers
    hop = hop3(context=c, action=c.action, fallback=c.fallback, f=c.suppression_budget,
               hold_s=hp.hold_s, finality_horizon_s=c.finality_horizon_ms / 1000)
    cert = make3([hop], datasets={"a": DS_A}, sampling_plan=c.sampling_plan)
    mine = X.ExecutionPolicy(c.environment, c.rail, c.adapter, c.route_config, c.action, c.fallback, c.payout_mode,
                             c.hold_ms, c.finality_horizon_ms, c.observers, c.suppression_budget, 10_000, "USD")
    assert check3(cert, {0: mine}).ok


# ------------------------------------------------------------------ enforcement

def test_release_gate_allows_a_covered_payment_and_blocks_a_drifted_one():
    cert = make3()
    gate = EF.ReleaseGate(ISSUERS, snapshot=snapshot())
    ok = gate.decide(cert, MANIFEST, NOW, {0: pol()})
    assert ok.allowed and ok.reasons == []
    bad = gate.decide(cert, MANIFEST, NOW, {0: pol(payout_mode="automatic")})
    assert not bad.allowed and bad.reasons == ["context-incompatible:0:payout-mode-mismatch"]
    off = EF.ReleaseGate(ISSUERS, enabled=False, snapshot=snapshot())
    d = off.decide(cert, MANIFEST, NOW, {0: pol(payout_mode="automatic")})
    assert d.allowed and d.would_block == ["context-incompatible:0:payout-mode-mismatch"]
    revoked = EF.ReleaseGate(ISSUERS, snapshot=_revoked())
    assert not revoked.decide(cert, MANIFEST, NOW, {0: pol()}).allowed


def _revoked():
    sl = StatusList(LIST_URL, STATUS_KEY)
    ref = sl.allocate()
    sl.revoke(ref.index, 1_300)
    return sl.snapshot(1_400)


class Fake:
    """Stands in for respond.Adapter: records what was sent and answers a payout mode."""

    def __init__(self, mode="manual"):
        self.mode, self.sent = mode, []

    def act(self, action, payment_id, hop, key):
        self.sent.append((action, payment_id, hop, key))
        return RS.ActResult("ref:1", "reversed")

    def state(self, ref):
        return "reversed"

    def balance_ok(self, payment_id, hop):
        return True

    def payout_mode(self, payment_id, hop):
        return self.mode


def enforcing(inner, strict=True, enabled=True, **polkw):
    return EF.EnforcingAdapter(inner, {("p", 0): ctx()}, lambda p, h: pol(**polkw), strict=strict, enabled=enabled)


def test_enforcing_adapter_sends_a_covered_action_and_refuses_one_the_evidence_does_not_cover():
    inner = Fake()
    adp = enforcing(inner)
    assert adp.act("transfer_reversal", "p", 0, "k1").status == "reversed"
    assert adp.act("refund", "p", 0, "k2").status == "reversed"           # the certified fallback
    assert len(inner.sent) == 2 and adp.violations == []
    with pytest.raises(EF.ContextViolation) as e:
        adp.act("void", "p", 0, "k3")
    assert e.value.reasons == ["action-mismatch"] and len(inner.sent) == 2    # nothing was sent
    inner.mode = "automatic"                                                 # the rail's payout schedule changed
    with pytest.raises(EF.ContextViolation) as e2:
        adp.act("transfer_reversal", "p", 0, "k4")
    assert e2.value.reasons == ["payout-mode-mismatch"] and len(inner.sent) == 2
    assert adp.violations[-1][3] == ["payout-mode-mismatch"] and adp.payout_mode("p", 0) == "automatic"
    with pytest.raises(EF.ContextViolation):
        enforcing(Fake()).act("transfer_reversal", "unknown", 0, "k5")


def test_non_strict_and_disabled_adapters_act_and_record_what_they_would_have_refused():
    for kw in (dict(strict=False), dict(enabled=False)):
        inner = Fake(mode="automatic")
        adp = enforcing(inner, **kw)
        assert adp.act("transfer_reversal", "p", 0, "k").status == "reversed"
        assert len(inner.sent) == 1 and adp.violations[0][3] == ["payout-mode-mismatch"]


def test_the_undo_loop_records_nothing_when_enforcement_refuses_and_acts_once_the_mode_is_restored():
    clock = [0.0]
    inner = Fake(mode="automatic")
    adp = enforcing(inner)
    cat = load_catalogue()
    plan = RS.HopPlan(0, cat[("card", "transfer_reversal")], None, 0.0, None, 1.0)
    from meridian.rws.observers import Report

    loop = RS.UndoLoop("p", [plan], adp, key=KeyPair.from_seed(b"loop"), clock=lambda: clock[0],
                       sleep=lambda dt: clock.__setitem__(0, clock[0] + dt))
    rep = Report(0.0, "o", "p", "x", {"hop": 0})
    with pytest.raises(EF.ContextViolation):
        loop.on_report(rep)
    assert loop.outcomes == {} and inner.sent == []
    inner.mode = "manual"
    out = loop.on_report(rep)
    assert out is not None and out.status == "undone" and len(inner.sent) == 1


def test_stripe_adapter_reads_the_payout_schedule_of_the_account_that_holds_the_funds():
    class Stripe:
        def __init__(self, interval):
            self.interval = interval

        def get(self, path, params=None, account=None):
            return {"settings": {"payouts": {"schedule": {"interval": self.interval}}}}

    t = {("p", 0): StripeTarget("pi_1", "tr_1", 100, account="acct_1")}
    assert StripeUndoAdapter(Stripe("manual"), t).payout_mode("p", 0) == "manual"
    assert StripeUndoAdapter(Stripe("daily"), t).payout_mode("p", 0) == "automatic"
    bare = {("p", 0): StripeTarget("pi_1", "tr_1", 100)}
    assert StripeUndoAdapter(Stripe("manual"), bare).payout_mode("p", 0) is None
    assert StripeUndoAdapter(Stripe("manual"), t).payout_mode("p", 9) is None


@pytest.mark.parametrize("bad", [[1, "a"], [{"x": 1}, "a"], ["a", None], ["a", True], [["a"]], [1.5, "a"]])
def test_a_context_list_of_the_wrong_types_is_a_value_error_not_a_crash(bad):
    for field in ("observers", "currencies", "datasets"):
        with pytest.raises(ValueError):
            X.EvidenceContext.from_body({**ctx().body(), field: bad})


def test_plan_manifest_rejects_a_hop_whose_context_cannot_be_formed_instead_of_raising():
    from tests.test_planner_manifest import REVERSAL, SEED, N_MC

    bad = X.ContextSpec("test-mode", "stripe-test/2026-12", "card:platform->connected", "plan-1", (DS_A,), 200, 100,
                        ("USD",))                       # amount_min above amount_max
    obs = (Observer("platform_transfer_record", "platform", None, "record"),
           Observer("psp_transfer_webhook", "stripe", "stripe-us", "webhook"))
    man = RouteManifest("pay-1", 10_000, "USD", (ManifestHop(0, "marketplace", "seller", "card", True,
                                                               Control("payout_hold", "refund", None), obs, 1),))
    evidence = {"payout_hold": S.ActionEvidence(785, 785), "refund": S.ActionEvidence(300, 300, latency_s=2.0)}
    plan = S.plan_manifest(man, evidence, 0.99, timing=lambda h: S.rail_timing(h, REVERSAL, n=N_MC, seed=SEED + h.f),
                           context=bad, catalogue=load_catalogue())
    assert plan.mode == "REJECT" and plan.hops[0].mode == "REJECT" and "context cannot be formed" in plan.hops[0].detail
