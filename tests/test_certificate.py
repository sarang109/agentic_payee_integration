"""Signed reversibility certificate: round trip, tampering, route binding."""

import copy

import numpy as np

from meridian.core.keys import KeyPair
from meridian.rws import certificate as RC
from meridian.rws import certify as C
from meridian.rws.routeplan import ADAPTIVE_HOP, ADAPTIVE_WITHIN_HOP

KEY = KeyPair.from_seed(b"certifier")
ISSUERS = {KEY.kid: KEY.public}
ROUTE = "ab" * 32
DATA = b"trial,outcome\n" + b"".join(b"%d,1\n" % i for i in range(299))


def hops():
    void = RC.HopClaim(0, "payer", "proc:pspone/acct_1", "void", 7200.0,
                       [("issuer_authorization_record", "card-network"), ("psp_charge_webhook", "psp")], 0, True,
                       RC.evidence_block(C.certify_end_to_end(299, 0, 0.025), dataset=RC.dataset_hash(DATA)))
    rng = np.random.default_rng(1)
    ind = rng.random((600, 3)) < 0.98
    n, single, pairs = C.counts_from_indicators(ind)
    hold = RC.HopClaim(1, "proc:pspone/acct_1", "bank:acct_9", "payout_hold", 86400.0,
                       [("platform_transfer_record", "platform"), ("psp_transfer_webhook", "psp"),
                        ("bank_credit_confirmation", "bank")], 0, True,
                       RC.evidence_block(C.certify_quorum_from_pairs(n, single, pairs, 0, 0.02)))
    return [void, hold]


def make(adversary=ADAPTIVE_WITHIN_HOP, **kw):
    args = dict(payment_id="pay_1", checkout_digest="cd" * 32, route_hash=ROUTE, hops=hops(), adversary=adversary,
                correlation_model="robust", environment="test-mode", datasets={"voids": RC.dataset_hash(DATA)},
                mode="PLAN", hold_s=86400.0, issued_at=1_000)
    args.update(kw)
    return RC.issue(KEY, **args)


def test_round_trip_verifies_and_values_are_recomputed():
    cert = make()
    back = RC.ReversibilityCertificate.from_json(copy.deepcopy(cert.to_json()))
    v = RC.verify(back, ISSUERS, ROUTE, now=1_500, data={"voids": DATA})
    assert v.ok, v.reasons
    b = cert.body
    assert b["route_value"] == min(h["value"] for h in b["hops"])
    assert b["confidence"] == RC.prob_str(1 - 0.025 - 0.02)
    assert all(isinstance(h["value"], str) for h in b["hops"])


def test_hop_adaptive_class_uses_union_bound():
    cert = make(ADAPTIVE_HOP)
    vals = [float(h["value"]) for h in cert.body["hops"]]
    assert float(cert.body["route_value"]) <= max(0.0, 1 - sum(1 - x for x in vals)) + 2e-6
    assert RC.verify(cert, ISSUERS, ROUTE, now=1_500).ok


def test_tampered_value_fails_signature():
    cert = make()
    cert.body["hops"][0]["value"] = "0.999999"
    assert RC.verify(cert, ISSUERS, ROUTE, now=1_500).reasons == ["bad-signature"]


def test_overstated_value_from_a_signing_certifier_is_caught_by_recomputation():
    cert = make()
    body = copy.deepcopy(cert.body)
    body["hops"][0]["value"] = "0.999999"
    body["route_value"] = "0.999999"
    forged = RC.ReversibilityCertificate(body, RC.b64u(KEY.sign(RC.canonical(body))))
    reasons = RC.verify(forged, ISSUERS, ROUTE, now=1_500).reasons
    assert "value-overstated:0" in reasons and "route-value-overstated" in reasons


def test_route_hash_mismatch_expiry_and_dataset_rejected():
    cert = make()
    assert "route-mismatch" in RC.verify(cert, ISSUERS, "cd" * 32, now=1_500).reasons
    assert "expired" in RC.verify(cert, ISSUERS, ROUTE, now=10_000).reasons
    assert "dataset-hash:voids" in RC.verify(cert, ISSUERS, ROUTE, now=1_500, data={"voids": DATA + b"x"}).reasons


def test_unknown_signer_and_uncontrolled_hop():
    cert = make()
    assert RC.verify(cert, {}, ROUTE, now=1_500).reasons == ["unknown-signer"]
    hs = hops()
    hs[1] = RC.HopClaim(1, "a", "b", "none", None, [("x", "d")], 0, False)
    c2 = make(hops=hs)
    assert c2.body["route_value"] == "0.000000" and RC.verify(c2, ISSUERS, ROUTE, now=1_500).ok


def test_prob_str_rounds_down():
    assert RC.prob_str(0.9900319) == "0.990031"
    assert RC.prob_str(1.2) == "1.000000"
