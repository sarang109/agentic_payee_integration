"""Reversibility extension in AP2, x402 and ACP: builders, credential-provider and agent-side gates."""

import copy
import json
from dataclasses import replace

import pytest

from meridian.core.decision import ALLOW, DENY, STEP_UP, Payment
from meridian.core.keys import KeyPair
from meridian.core.status import StatusList
from meridian.protocols import acp, ap2, x402
from meridian.rws import certificate as RC
from meridian.rws import certify as C
from meridian.rws.routeplan import ADAPTIVE_WITHIN_HOP

KEY = KeyPair.from_seed(b"proto-certifier")
STATUS_KEY = KeyPair.from_seed(b"proto-status")
ISSUERS = {KEY.kid: KEY.public, STATUS_KEY.kid: STATUS_KEY.public}
MANIFEST = "ab" * 32
LIST_URL = "https://status.example/lists/proto"
URL = "https://cert.example/c/pay1"
JWT = "header.payload.signature"
CHECKOUT = ap2.checkout_hash(JWT)
NOW = 1_500
POLICY = RC.ReversibilityPolicy(min_route_value=0.99)
PAY = Payment("pay1", "proc:pspone/acct_1", "card", "USD", 12_000, "5661", "US", 1_000, "cart-digest", "n1")


def cert(successes=735, n=735, checkout=CHECKOUT, route=MANIFEST):
    ev = RC.evidence_block(RC.anytime_certified(successes, n, 0.05, 100.0))
    hop = RC.HopClaimV2(0, "payer", "proc:pspone/acct_1", "transfer_reversal", 7200.0,
                        [("platform_record", "platform"), ("psp_webhook", "psp")], 0, True, ev, fallback="refund",
                        finality_horizon_s=150.0, hold_s=120.0)
    sl = StatusList(LIST_URL, STATUS_KEY)
    return RC.issue_v2(KEY, payment_id="pay1", checkout_digest=checkout, manifest_hash=route, hops=[hop],
                       adversary=ADAPTIVE_WITHIN_HOP, correlation_model="robust", environment="test-mode",
                       atlas_version="2026.12.0", datasets={}, mode="PLAN", hold_s=120.0, issued_at=1_000,
                       status=sl.allocate())


def snapshot(revoked=False):
    sl = StatusList(LIST_URL, STATUS_KEY)
    ref = sl.allocate()
    if revoked:
        sl.revoke(ref.index, 1_300)
    return sl.snapshot(1_400)


def mandate(binding):
    return ap2.build_mandate(JWT, PAY, "Merchant", None, "brand:merchant.example", reversibility=binding)


def session(binding):
    return acp.checkout_session("cs_1", PAY, "Merchant", "pspone", None, reversibility=binding)


def requirements(binding, amount=500):
    return x402.payment_requirements("0x" + "11" * 20, amount, "https://m.example/x", reversibility=binding)


def ap2_gate(m, policy=POLICY, snap="ok", route=MANIFEST, **kw):
    return ap2.reversibility_check(m, ISSUERS, route, NOW, policy, snapshot=snapshot() if snap == "ok" else snap, **kw)


def acp_gate(s, policy=POLICY, snap="ok", route=MANIFEST, **kw):
    return acp.reversibility_check(s, ISSUERS, route, NOW, policy, snapshot=snapshot() if snap == "ok" else snap, **kw)


def x402_gate(r, limit=1_000, policy=POLICY, snap="ok", route=MANIFEST, **kw):
    return x402.reversibility_decision(r, ISSUERS, route, NOW, policy, limit,
                                       snapshot=snapshot() if snap == "ok" else snap, **kw)


# ------------------------------------------------------------------ the shared binding object

def test_binding_embeds_hashes_and_survives_json():
    c = cert()
    b = RC.binding(c, url=URL)
    assert set(b) == {"version", "certificate_hash", "url", "certificate"} and b["version"] == "meridian-r/2"
    assert b["certificate_hash"] == RC.certificate_hash(c)
    ref = RC.binding(c, url=URL, embed=False)
    assert set(ref) == {"version", "certificate_hash", "url"}
    assert json.loads(json.dumps(b)) == b


def test_binding_builder_validates():
    c = cert()
    with pytest.raises(ValueError):
        RC.binding(c, embed=False)
    with pytest.raises(ValueError):
        RC.binding(c, url="http://cert.example/c")
    v1 = RC.ReversibilityCertificate({"v": "meridian-r/1"}, "x")
    with pytest.raises(ValueError):
        RC.binding(v1)
    with pytest.raises(ValueError):
        RC.ReversibilityPolicy(min_route_value=1.5)


def test_check_binding_reasons():
    c = cert()
    ok = RC.binding(c)

    def chk(obj, **kw):
        return RC.check_binding(obj, ISSUERS, MANIFEST, NOW, POLICY, snapshot=snapshot(), **kw)

    assert chk(ok).ok
    for bad in (None, [], {}, {"version": "meridian-r/1", "certificate": c.to_json()},
                {**ok, "extra": 1}, {**ok, "certificate_hash": "xyz"}, {"version": "meridian-r/2", "url": URL}):
        assert chk(bad).reasons in (["binding-malformed"], ["certificate-unavailable"]), bad
    assert chk({"version": "meridian-r/2", "url": URL, "certificate_hash": ok["certificate_hash"]}).reasons == [
        "certificate-unavailable"]
    assert chk({**ok, "certificate_hash": "0" * 64}).reasons == ["certificate-hash-mismatch"]
    assert chk(ok, checkout_digest="other").reasons == ["checkout-mismatch"]
    assert chk({**ok, "certificate": {"body": "x"}}).reasons == ["binding-malformed"]


def test_hash_only_binding_is_resolved_by_the_caller_and_still_hash_checked():
    c = cert()
    ref = RC.binding(c, url=URL, embed=False)
    fetched = []

    def resolve(url):
        fetched.append(url)
        return c.to_json()

    assert ap2_gate(mandate(ref), resolve=resolve).verdict == ALLOW and fetched == [URL]
    other = cert(successes=300, n=300)
    d = ap2_gate(mandate(ref), resolve=lambda url: other.to_json())
    assert d.verdict == DENY and d.reasons == ["ap2-reversibility:certificate-hash-mismatch"]
    assert ap2_gate(mandate(ref)).reasons == ["ap2-reversibility:certificate-unavailable"]


# ------------------------------------------------------------------ AP2

def test_ap2_field_sits_beside_receiving_authority_and_is_serialised():
    b = RC.binding(cert(), url=URL)
    m = mandate(b)
    assert m.reversibility == b and m.receiving_authority is None
    assert ap2.to_json(m)["reversibility"] == b
    assert mandate(None).reversibility is None and ap2.to_json(mandate(None))["reversibility"] is None


def test_ap2_provider_signs_only_when_the_certificate_meets_policy():
    m = mandate(RC.binding(cert()))
    d = ap2_gate(m)
    assert d.verdict == ALLOW and d.reasons == ["warning:environment:test-mode"]
    low = ap2_gate(m, policy=RC.ReversibilityPolicy(min_route_value=0.999))
    assert low.verdict == DENY and low.reasons == ["ap2-reversibility:route-value-below-policy"]
    assert ap2_gate(mandate(None)).verdict == STEP_UP


def test_ap2_refuses_revoked_unchecked_wrong_route_and_unbound_certificates():
    m = mandate(RC.binding(cert()))
    assert ap2_gate(m, snap=snapshot(revoked=True)).reasons == ["ap2-reversibility:revoked"]
    assert ap2_gate(m, snap=None).reasons == ["ap2-reversibility:status-unchecked"]
    allowed = ap2_gate(m, policy=RC.ReversibilityPolicy(allow_status_unchecked=True), snap=None)
    assert allowed.verdict == ALLOW and "warning:status-unchecked" in allowed.reasons
    assert ap2_gate(m, route="cd" * 32).reasons == ["ap2-reversibility:route-mismatch"]
    elsewhere = mandate(RC.binding(cert(checkout="not-this-checkout")))
    assert ap2_gate(elsewhere).reasons == ["ap2-reversibility:checkout-mismatch"]


def test_ap2_mutations_of_the_reversibility_field_are_not_allowed():
    m = mandate(RC.binding(cert()))
    names = {n for n, _ in ap2.mutations(m)}
    assert {"reversibility.certificate_hash", "reversibility.removed"} <= names
    for name, mut in ap2.mutations(m):
        if name.startswith("reversibility."):
            assert ap2_gate(mut).verdict != ALLOW, name
    assert not any(n.startswith("reversibility") for n, _ in ap2.mutations(mandate(None)))


def test_ap2_tampered_embedded_certificate_is_denied():
    b = RC.binding(cert())
    forged = copy.deepcopy(b)
    forged["certificate"]["body"]["route_value"] = "0.999999"
    forged["certificate_hash"] = RC.certificate_hash(RC.ReversibilityCertificate.from_json(forged["certificate"]))
    assert ap2_gate(mandate(forged)).reasons == ["ap2-reversibility:bad-signature"]


# ------------------------------------------------------------------ ACP

def test_acp_session_carries_the_field_and_declares_the_extension():
    b = RC.binding(cert(), url=URL)
    s = session(b)
    assert s["reversibility"] == b
    names = [e["name"] for e in s["capabilities"]["extensions"]]
    assert acp.REVERSIBILITY_EXTENSION_NAME in names and acp.EXTENSION_NAME in names
    plain = session(None)
    assert "reversibility" not in plain
    assert [e["name"] for e in plain["capabilities"]["extensions"]] == [acp.EXTENSION_NAME]


def test_acp_provider_gate():
    s = session(RC.binding(cert()))
    assert acp_gate(s).verdict == ALLOW
    low = acp_gate(s, policy=RC.ReversibilityPolicy(min_route_value=0.999))
    assert low.verdict == DENY and low.reasons == ["acp-reversibility:route-value-below-policy"]
    assert acp_gate(session(None)).verdict == STEP_UP
    assert acp_gate(s, snap=snapshot(revoked=True)).reasons == ["acp-reversibility:revoked"]
    assert acp_gate(s, route="cd" * 32).reasons == ["acp-reversibility:route-mismatch"]


def test_acp_mutations_of_the_reversibility_field_are_not_allowed():
    s = session(RC.binding(cert()))
    muts = dict(acp.mutations(s))
    assert {"reversibility.certificate_hash", "reversibility.removed"} <= set(muts)
    for name in ("reversibility.certificate_hash", "reversibility.removed"):
        assert acp_gate(muts[name]).verdict != ALLOW, name
    assert not any(n.startswith("reversibility") for n, _ in acp.mutations(session(None)))


# ------------------------------------------------------------------ x402

def test_x402_extra_carries_reversibility_beside_meridian():
    b = RC.binding(cert(), url=URL, embed=False)
    r = x402.payment_requirements("0x" + "11" * 20, 500, "https://m.example/x", meridian={"k": "v"}, reversibility=b)
    assert r["extra"]["reversibility"] == b and r["extra"]["meridian"] == {"k": "v"}
    assert "reversibility" not in x402.payment_requirements("0x" + "11" * 20, 500, "https://m.example/x")["extra"]


def test_x402_client_refuses_irreversible_requirements_above_the_limit():
    assert x402_gate(requirements(None, amount=1_000)).verdict == ALLOW
    d = x402_gate(requirements(None, amount=1_001))
    assert d.verdict == DENY and d.reasons == ["x402-no-reversibility", "x402-irreversible-above-limit"]


def test_x402_verified_certificate_lets_a_large_payment_through():
    r = requirements(RC.binding(cert()), amount=1_000_000)
    d = x402_gate(r)
    assert d.verdict == ALLOW and d.reasons == []
    assert x402_gate(json.loads(json.dumps(r))).verdict == ALLOW


def test_x402_low_value_certificate_is_irreversible_for_large_amounts_only():
    policy = RC.ReversibilityPolicy(min_route_value=0.999)
    big = x402_gate(requirements(RC.binding(cert()), amount=5_000), policy=policy)
    assert big.verdict == DENY and big.reasons == ["x402-reversibility:route-value-below-policy",
                                                   "x402-irreversible-above-limit"]
    small = x402_gate(requirements(RC.binding(cert()), amount=500), policy=policy)
    assert small.verdict == ALLOW and small.reasons == ["x402-reversibility:route-value-below-policy"]


def test_x402_false_certificate_is_refused_whatever_the_amount():
    for snap, reason in ((snapshot(revoked=True), "revoked"), (None, "status-unchecked")):
        d = x402_gate(requirements(RC.binding(cert()), amount=1), snap=snap)
        assert d.verdict == DENY and d.reasons == ["x402-reversibility:" + reason]
    d = x402_gate(requirements(RC.binding(cert()), amount=1), route="cd" * 32)
    assert d.reasons == ["x402-reversibility:route-mismatch"]
    d = x402.reversibility_decision(requirements(RC.binding(cert()), amount=1), {}, MANIFEST, NOW, POLICY, 1_000,
                                    snapshot=snapshot())
    assert d.reasons == ["x402-reversibility:unknown-signer"]


def test_policy_environment_restriction_reaches_the_gates():
    only_prod = RC.ReversibilityPolicy(environments=("production",))
    assert ap2_gate(mandate(RC.binding(cert())), policy=only_prod).reasons == [
        "ap2-reversibility:environment-not-accepted"]
    assert replace(only_prod, environments=None).environments is None
