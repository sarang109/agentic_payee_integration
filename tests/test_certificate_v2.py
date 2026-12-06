"""Certificate v2 (meridian-r/2): issue, verify, route binding, T6 evidence, pooling, revocation, fail closed."""

import copy
import zlib
from decimal import Decimal

import numpy as np
import pytest

from meridian.core.keys import KeyPair
from meridian.core.status import StatusList
from meridian.rws import certificate as RC
from meridian.rws import certify as C
from meridian.rws.routeplan import ADAPTIVE_HOP, ADAPTIVE_WITHIN_HOP

KEY = KeyPair.from_seed(b"certifier-v2")
STATUS_KEY = KeyPair.from_seed(b"status-issuer-v2")
ISSUERS = {KEY.kid: KEY.public, STATUS_KEY.kid: STATUS_KEY.public}
MANIFEST = "ab" * 32
COMMITMENT = "cd" * 32
LIST_URL = "https://status.example/lists/1"
DS_A, DS_B = "11" * 32, "22" * 32
NOW = 1_500


def status_list():
    sl = StatusList(LIST_URL, STATUS_KEY)
    return sl, sl.allocate()


def hop(i=0, evidence=None, **kw):
    ev = evidence if evidence is not None else RC.evidence_block(
        RC.anytime_certified(735, 735, 0.05, 100.0), dataset=DS_A)
    args = dict(index=i, src="payer", dst="proc:pspone/acct_1", action="transfer_reversal", window_s=7200.0,
                observers=[("platform_transfer_record", "platform"), ("psp_transfer_webhook", "psp")], f=0,
                controlled=True, evidence=ev, fallback="refund", finality_horizon_s=150.0, hold_s=120.0)
    args.update(kw)
    return RC.HopClaimV2(**args)


def make(hops=None, status=None, **kw):
    _, ref = status_list()
    args = dict(payment_id="pay_1", checkout_digest="cd" * 32, manifest_hash=MANIFEST, hops=hops or [hop()],
                adversary=ADAPTIVE_WITHIN_HOP, correlation_model="robust", environment="test-mode",
                atlas_version="2026.12.0", datasets={"a": DS_A, "b": DS_B}, mode="PLAN", hold_s=120.0,
                issued_at=1_000, status=status or ref)
    args.update(kw)
    return RC.issue_v2(KEY, **args)


def snapshot(revoked=False, t=1_400, key=STATUS_KEY, list_id=LIST_URL):
    sl = StatusList(list_id, key)
    ref = sl.allocate()
    if revoked:
        sl.revoke(ref.index, 1_300)
    return sl.snapshot(t)


def check(cert, route=MANIFEST, now=NOW, snap="ok", **kw):
    snap = snapshot() if snap == "ok" else snap
    return RC.verify(cert, ISSUERS, route, now, snapshot=snap, **kw)


def resign(cert, mutate):
    body = copy.deepcopy(cert.body)
    mutate(body)
    return RC.ReversibilityCertificate(body, RC.b64u(KEY.sign(RC.canonical(body))))


def no_floats(x):
    if isinstance(x, dict):
        return all(no_floats(v) for v in x.values())
    if isinstance(x, list):
        return all(no_floats(v) for v in x)
    return not isinstance(x, float)


# ------------------------------------------------------------------ round trip and values

def test_round_trip_all_methods_verify_and_signed_body_has_no_floats():
    rng = np.random.default_rng(1)
    n, single, pairs = C.counts_from_indicators(rng.random((600, 3)) < 0.98)
    hops = [
        hop(0, RC.evidence_block(C.certify_end_to_end(735, 0, 0.025), dataset=DS_A)),
        hop(1, RC.evidence_block(C.certify_two_factor(300, 0, 300, 1, 0.01, 0.01))),
        hop(2, RC.evidence_block(C.certify_quorum_from_pairs(n, single, pairs, 0, 0.02)),
            observers=[("a", "d1"), ("b", "d2"), ("c", "d3")]),
        hop(3, RC.evidence_block(RC.anytime_certified(735, 735, 0.05, 100.0))),
    ]
    cert = make(hops)
    back = RC.ReversibilityCertificate.from_json(copy.deepcopy(cert.to_json()))
    v = check(back)
    assert v.ok, v.reasons
    assert no_floats(cert.body)
    assert [h["evidence"]["method"] for h in cert.body["hops"]] == [
        "cp_end_to_end", "cp_two_factor", "lp_box", "cs_anytime"]
    assert cert.body["route_value"] == min(h["value"] for h in cert.body["hops"])


def test_cs_anytime_value_is_the_anytime_bound_and_matches_the_proofs_number():
    cert = make()
    h = cert.body["hops"][0]
    assert h["value"] == RC.prob_str(C.cs_lower(735, 735, 0.05, 100.0)) == "0.993060"
    assert h["evidence"] == {"method": "cs_anytime", "successes": 735, "n": 735, "delta": "0.05",
                             "alpha": "100.0", "dataset": DS_A}
    assert cert.body["confidence"] == "0.950000"


def test_hop_adaptive_class_uses_the_union_bound():
    cert = make([hop(0), hop(1, RC.evidence_block(C.certify_end_to_end(299, 0, 0.025)))], adversary=ADAPTIVE_HOP)
    vals = [float(h["value"]) for h in cert.body["hops"]]
    assert float(cert.body["route_value"]) <= max(0.0, 1 - sum(1 - x for x in vals)) + 2e-6
    assert check(cert).ok


def test_v2_fields_are_carried_and_commitment_is_optional():
    cert = make(commitment_hash=COMMITMENT)
    b = cert.body
    assert b["route"] == {"manifest_hash": MANIFEST, "commitment_hash": COMMITMENT}
    h = b["hops"][0]
    assert (h["action"], h["fallback"], h["finality_horizon_ms"], h["hold_ms"]) == ("transfer_reversal", "refund",
                                                                                   150_000, 120_000)
    assert b["atlas_version"] == "2026.12.0" and b["status"] == {"list": LIST_URL, "idx": 0}
    assert "commitment_hash" not in make().body["route"]


def test_uncontrolled_hop_makes_route_value_zero_and_verifies():
    cert = make([hop(0, {}, controlled=False, action="none", fallback=None, finality_horizon_s=None, hold_s=None)])
    assert cert.body["route_value"] == "0.000000" and check(cert).ok


def test_ext_is_signed_but_ignored_by_verification():
    cert = make(ext={"note": "free text", "n": 3})
    assert check(cert).ok and cert.body["ext"]["n"] == 3
    with pytest.raises(ValueError):
        make(ext={"x": 0.5})


# ------------------------------------------------------------------ v1 still verifies

def test_v1_certificates_still_verify_and_ignore_v2_options():
    v1_hop = RC.HopClaim(0, "payer", "proc:pspone/acct_1", "void", 7200.0, [("issuer_record", "card-network")], 0,
                         True, RC.evidence_block(C.certify_end_to_end(299, 0, 0.025)))
    cert = RC.issue(KEY, payment_id="pay_1", checkout_digest="cd" * 32, route_hash=COMMITMENT, hops=[v1_hop],
                    adversary=ADAPTIVE_WITHIN_HOP, correlation_model="robust", environment="test-mode",
                    datasets={}, mode="PLAN", hold_s=7200.0, issued_at=1_000)
    v = RC.verify(cert, ISSUERS, COMMITMENT, now=1_500, snapshot=None, allow_status_unchecked=False)
    assert v.ok and v.warnings == []
    assert RC.verify(cert, ISSUERS, MANIFEST, now=1_500).reasons == ["route-mismatch"]


# ------------------------------------------------------------------ signature, route, expiry

def test_tampered_body_and_signer_and_signature_failures():
    cert = make()
    cert.body["hops"][0]["value"] = "0.999999"
    assert check(cert).reasons == ["bad-signature"]
    assert RC.verify(make(), {}, MANIFEST, NOW).reasons == ["unknown-signer"]
    bad = RC.ReversibilityCertificate(make().body, "!!not base64!!")
    assert check(bad).reasons == ["bad-signature"]
    assert check(RC.ReversibilityCertificate([], "x")).reasons == ["malformed"]


def test_route_binding_manifest_and_commitment():
    cert = make(commitment_hash=COMMITMENT)
    assert check(cert, route="ef" * 32).reasons == ["route-mismatch"]
    ok = check(cert, commitment_hash=COMMITMENT)
    assert ok.ok and "commitment-unchecked" not in ok.warnings
    assert check(cert, commitment_hash="ee" * 32).reasons == ["commitment-mismatch"]
    assert "commitment-unchecked" in check(cert).warnings
    assert check(make(), commitment_hash=COMMITMENT).reasons == ["commitment-mismatch"]


def test_expiry_window_is_inclusive_at_both_ends():
    cert = make(ttl_s=100)
    snap = snapshot(t=900)
    assert check(cert, now=1_000, snap=snap).ok and check(cert, now=1_100, snap=snap).ok
    assert check(cert, now=1_101, snap=snap).reasons == ["expired"]
    assert check(cert, now=999, snap=snap).reasons == ["expired"]


def test_dataset_hashes_checked_when_data_supplied():
    cert = make()
    assert "dataset-missing:b" in check(cert, data={"a": b"x"}).reasons
    assert "dataset-hash:a" in check(cert, data={"a": b"x", "b": b"y"}).reasons
    data = {"a": b"x", "b": b"y"}
    cert = make(datasets={"a": RC.dataset_hash(b"x"), "b": RC.dataset_hash(b"y")},
                hops=[hop(evidence=RC.evidence_block(RC.anytime_certified(735, 735, 0.05, 100.0),
                                                     dataset=RC.dataset_hash(b"x")))])
    assert check(cert, data=data).ok


def test_environment_policy_and_warning():
    cert = make()
    assert check(cert).warnings == ["environment:test-mode"]
    assert check(cert, environments=("production",)).reasons == ["environment-not-accepted"]
    assert check(cert, environments=("test-mode", "testnet")).ok
    prod = make(environment="production")
    assert check(prod, environments=("production",)).warnings == []


# ------------------------------------------------------------------ recomputation

def test_overstated_values_are_rejected_for_every_method():
    cases = [RC.evidence_block(RC.anytime_certified(300, 300, 0.05, 100.0)),
             RC.evidence_block(C.certify_end_to_end(299, 0, 0.025)),
             RC.evidence_block(C.certify_two_factor(300, 0, 300, 0, 0.01, 0.01))]
    for ev in cases:
        forged = resign(make([hop(0, ev)]), lambda b: b["hops"][0].update(value="0.999999")
                        or b.update(route_value="0.999999"))
        reasons = check(forged).reasons
        assert "value-overstated:0" in reasons and "route-value-overstated" in reasons, ev["method"]


def test_overstated_confidence_and_cs_counts_changed_after_the_fact():
    forged = resign(make(), lambda b: b.update(confidence="0.999999"))
    assert check(forged).reasons == ["confidence-overstated"]
    forged = resign(make(), lambda b: b["hops"][0]["evidence"].update(delta="0.0000001"))
    assert "value-overstated:0" in check(forged).reasons          # a smaller delta lowers the recomputed bound
    forged = resign(make(), lambda b: b["hops"][0]["evidence"].update(delta="0.5"))
    assert check(forged).reasons == ["confidence-overstated"]     # a larger delta raises the bound, lowers confidence


def test_under_observed_hop_is_worth_zero_even_with_good_evidence():
    cert = make([hop(f=1, observers=[("a", "d")])])
    assert cert.body["hops"][0]["value"] == "0.000000" and check(cert).ok
    forged = resign(cert, lambda b: b["hops"][0].update(value="0.990000"))
    assert "value-overstated:0" in check(forged).reasons


# ------------------------------------------------------------------ pooling

def pooled_cert(p="0.5", alpha="0.05", **flags):
    ev = RC.evidence_block(C.certify_end_to_end(735, 0, 0.025), pooled_from=[DS_A, DS_B],
                           homogeneity={"test": "fisher_exact_two_sided", "p": p, "alpha": alpha}, **flags)
    return make([hop(0, ev)])


def test_pooled_evidence_with_a_passing_homogeneity_check_verifies():
    assert check(pooled_cert()).ok
    assert check(pooled_cert(p="0.05")).ok          # p equal to alpha does not reject


def test_heterogeneous_pooled_evidence_is_refused_at_issue_and_at_verify():
    with pytest.raises(ValueError, match="pooled-heterogeneous:0"):
        pooled_cert(p="0.01")
    forged = resign(pooled_cert(), lambda b: b["hops"][0]["evidence"]["homogeneity"].update(p="0.049999"))
    assert check(forged).reasons == ["pooled-heterogeneous:0"]


def test_pooled_false_removes_the_homogeneity_requirement_for_one_source():
    ev = RC.evidence_block(C.certify_end_to_end(735, 0, 0.025), pooled_from=[DS_A], pooled=False,
                           homogeneity={"test": "fisher_exact_two_sided", "p": "0.000100", "alpha": "0.05"})
    assert check(make([hop(0, ev)])).ok
    two = RC.evidence_block(C.certify_end_to_end(735, 0, 0.025), pooled_from=[DS_A, DS_B], pooled=False)
    with pytest.raises(ValueError, match="pooled-flag-inconsistent:0"):
        make([hop(0, two)])


def test_pooled_needs_homogeneity_and_listed_datasets():
    ev = RC.evidence_block(C.certify_end_to_end(735, 0, 0.025), pooled_from=[DS_A, DS_B])
    with pytest.raises(ValueError, match="homogeneity-missing:0"):
        make([hop(0, ev)])
    ev = RC.evidence_block(C.certify_end_to_end(735, 0, 0.025), pooled_from=[DS_A, "33" * 32],
                           homogeneity={"test": "t", "p": "0.9", "alpha": "0.05"})
    with pytest.raises(ValueError, match="pooled-from-unlisted:0"):
        make([hop(0, ev)])


def test_homogeneity_block_from_certify_pool_round_trips_and_rounds_p_down():
    pooled = C.pool({"a": (368, 368), "b": (367, 367)})
    blk = RC.homogeneity_block(pooled, 0.05)
    assert blk["alpha"] == "0.05" and blk["p"] == "1.000000" and blk["test"] == pooled.test
    ev = RC.evidence_block(C.certify_end_to_end(pooled.n, pooled.n - pooled.successes, 0.025),
                           pooled_from=[DS_A, DS_B], homogeneity=blk)
    assert check(make([hop(0, ev)])).ok
    het = C.pool({"a": (400, 400), "b": (350, 400)})
    blk = RC.homogeneity_block(het, 0.05)
    assert not het.homogeneous and Decimal(blk["p"]) < Decimal(blk["alpha"])


# ------------------------------------------------------------------ revocation and status

def test_revocation_is_checked_offline_from_a_signed_snapshot():
    cert = make()
    assert check(cert, snap=snapshot()).ok
    assert check(cert, snap=snapshot(revoked=True)).reasons == ["revoked"]


def test_missing_snapshot_is_status_unchecked_that_the_caller_can_allow_or_deny():
    cert = make()
    denied = check(cert, snap=None)
    assert not denied.ok and denied.reasons == ["status-unchecked"]
    allowed = check(cert, snap=None, allow_status_unchecked=True)
    assert allowed.ok and "status-unchecked" in allowed.warnings and allowed.reasons == []


def test_snapshot_failures():
    cert = make()
    assert check(cert, snap=snapshot(list_id="https://status.example/lists/2")).reasons == ["status-snapshot-mismatch"]
    assert check(cert, snap=snapshot(key=KeyPair.from_seed(b"stranger"))).reasons == ["status-snapshot-untrusted"]
    snap = snapshot(revoked=True)
    tampered = type(snap)(snap.list_id, snap.issued_at, bytes(len(snap.bits)), snap.issuer_kid, snap.sig)
    assert check(cert, snap=tampered).reasons == ["status-snapshot-bad-signature"]
    assert check(cert, snap=snapshot(t=1_600)).reasons == ["status-snapshot-future"]
    assert check(cert, snap=snapshot(t=1_000), now=5_000 - 1, max_snapshot_age_s=100).reasons == [
        "expired", "status-snapshot-stale"]
    assert check(cert, snap=snapshot(t=1_000), max_snapshot_age_s=None).ok


def test_revoked_stays_revoked_in_a_stale_snapshot():
    reasons = check(make(), snap=snapshot(revoked=True, t=1_350), now=1_500, max_snapshot_age_s=100).reasons
    assert reasons == ["revoked", "status-snapshot-stale"]


def test_status_index_distinguishes_certificates():
    sl = StatusList(LIST_URL, STATUS_KEY)
    first, second = sl.allocate(), sl.allocate()
    sl.revoke(first.index, 1_300)
    snap = sl.snapshot(1_400)
    assert check(make(status=first), snap=snap).reasons == ["revoked"]
    assert check(make(status=second), snap=snap).ok


def test_snapshot_wire_form_round_trips_and_rejects_garbage():
    snap = snapshot(revoked=True)
    back = RC.snapshot_from_json(RC.snapshot_to_json(snap))
    assert back == snap and back.verify(STATUS_KEY.public)
    for bad in ({}, {**RC.snapshot_to_json(snap), "bits": "!!"}, {**RC.snapshot_to_json(snap), "iat": "1"},
                {**RC.snapshot_to_json(snap), "bits": RC.b64u(zlib.compress(bytes(2 << 20)))}):
        with pytest.raises(ValueError):
            RC.snapshot_from_json(bad)


# ------------------------------------------------------------------ fail closed

def test_unknown_version_is_rejected_after_the_signature_check():
    assert check(resign(make(), lambda b: b.update(v="meridian-r/3"))).reasons == ["version"]
    assert check(resign(make(), lambda b: b.update(v=2))).reasons == ["version"]
    cert = make()
    cert.body["v"] = "meridian-r/3"
    assert check(cert).reasons == ["bad-signature"]


def test_unknown_method_and_unknown_fields_are_rejected():
    assert check(resign(make(), lambda b: b["hops"][0]["evidence"].update(method="bayes_magic"))).reasons == [
        "unknown-method:0"]
    assert check(resign(make(), lambda b: b.update(bonus="1"))).reasons == ["unknown-field:bonus"]
    assert check(resign(make(), lambda b: b["hops"][0].update(rebate="1"))).reasons == ["unknown-field:hops.0.rebate"]
    assert check(resign(make(), lambda b: b["hops"][0]["evidence"].update(extra="1"))).reasons == [
        "unknown-field:hops.0.evidence.extra"]
    assert check(resign(make(), lambda b: b["route"].update(other="1" * 64))).reasons == ["unknown-field:route.other"]
    assert check(resign(make(), lambda b: b["status"].update(url="x"))).reasons == ["unknown-field:status.url"]
    assert check(resign(make(), lambda b: b["hops"][0]["observers"][0].update(x="1"))).reasons == [
        "unknown-field:hops.0.observers.0.x"]


@pytest.mark.parametrize("path,value", [
    ("hops.0.value", "1e-2"), ("hops.0.value", "0.99"), ("hops.0.value", 0.99), ("hops.0.value", "NaN"),
    ("hops.0.value", " 0.990000"), ("hops.0.value", "-0.100000"), ("hops.0.value", "1.000001"),
    ("route_value", "0,990000"), ("confidence", None),
    ("hops.0.evidence.delta", "0"), ("hops.0.evidence.delta", "1"), ("hops.0.evidence.delta", 0.05),
    ("hops.0.evidence.delta", "5e-2"), ("hops.0.evidence.delta", "Infinity"),
    ("hops.0.evidence.alpha", "-1.0"), ("hops.0.evidence.alpha", "0"), ("hops.0.evidence.alpha", "inf"),
    ("hops.0.evidence.n", 735.0), ("hops.0.evidence.n", True), ("hops.0.evidence.n", "735"),
    ("hops.0.evidence.n", 10 ** 13), ("hops.0.evidence.successes", 736), ("hops.0.evidence.successes", -1),
    ("hops.0.hold_ms", -1), ("hops.0.hold_ms", 1.5), ("hops.0.finality_horizon_ms", "150000"),
    ("hops.0.f", -1), ("hops.0.controlled", 1), ("hops.0.i", 1), ("hold_ms", 0.5), ("iat", "1000"),
    ("status.idx", -1), ("status.idx", True), ("status.list", ""), ("route.manifest_hash", "AB" * 32),
    ("route.manifest_hash", "ab" * 31), ("environment", "staging"), ("correlation", "magic"),
    ("datasets", []), ("hops", {}), ("ext", [1]), ("atlas_version", ""),
])
def test_malformed_values_fail_closed(path, value):
    def mutate(b):
        node = b
        keys = path.split(".")
        for k in keys[:-1]:
            node = node[int(k)] if isinstance(node, list) else node[k]
        node[keys[-1]] = value
    reasons = check(resign(make(), mutate)).reasons
    assert len(reasons) == 1 and reasons[0].startswith("malformed:"), reasons


def test_missing_fields_fail_closed():
    for key in ("status", "route", "atlas_version", "route_value", "hops"):
        assert check(resign(make(), lambda b: b.pop(key))).reasons == [f"malformed:{key}"]
    assert check(resign(make(), lambda b: b["hops"][0].pop("fallback"))).reasons == ["malformed:hops.0.fallback"]
    assert check(resign(make(), lambda b: b["hops"][0]["evidence"].pop("alpha"))).reasons == [
        "malformed:hops.0.evidence.alpha"]
    assert check(resign(make(), lambda b: b["hops"][0].update(evidence={}))).reasons == [
        "malformed:hops.0.evidence.method"]


def test_lp_box_evidence_must_match_the_hop_and_be_complete():
    rng = np.random.default_rng(2)
    n, single, pairs = C.counts_from_indicators(rng.random((600, 3)) < 0.98)
    ev = RC.evidence_block(C.certify_quorum_from_pairs(n, single, pairs, 0, 0.02))
    obs = [("a", "d1"), ("b", "d2"), ("c", "d3")]
    cert = make([hop(0, ev, observers=obs)])
    assert check(resign(cert, lambda b: b["hops"][0].update(f=1))).reasons == ["evidence-f-mismatch:0"]
    assert check(resign(cert, lambda b: b["hops"][0]["evidence"]["pairs"].pop("0,1"))).reasons == [
        "malformed:hops.0.evidence.pairs"]
    assert check(resign(cert, lambda b: b["hops"][0]["evidence"]["pairs"].update({"0,1": n + 1}))).reasons == [
        "malformed:hops.0.evidence.pairs.0,1"]
    assert check(resign(cert, lambda b: b["hops"][0]["evidence"].update(m=10))).reasons == [
        "malformed:hops.0.evidence.m"]


def test_verify_never_raises_on_hostile_bodies():
    base = make().body
    hostile = [{}, {"signer": KEY.kid}, {"signer": KEY.kid, "v": "meridian-r/2"},
               {**base, "hops": [None]}, {**base, "hops": [[]]}, {**base, "status": None},
               {**base, "hops": [{**base["hops"][0], "observers": None}]},
               {**base, "hops": [{**base["hops"][0], "evidence": []}]},
               {**base, "hops": [{**base["hops"][0], "evidence": {"method": ["x"]}}]}]
    for body in hostile:
        body = dict(body, signer=KEY.kid)
        forged = RC.ReversibilityCertificate(body, RC.b64u(KEY.sign(RC.canonical(body))))
        v = check(forged)
        assert not v.ok and v.reasons


def test_unknown_adversary_is_a_reason():
    forged = resign(make(), lambda b: b.update(adversary="oracle"))
    assert check(forged).reasons == ["adversary"]


# ------------------------------------------------------------------ issue refusals

def test_issue_refuses_what_verify_would_reject():
    with pytest.raises(ValueError):
        make(environment="staging")
    with pytest.raises(ValueError):
        make(manifest_hash="short")
    with pytest.raises(ValueError):
        make(commitment_hash="XY" * 32)
    with pytest.raises(ValueError):
        make(hops=[RC.HopClaim(0, "a", "b", "void", 1.0, [("o", "d")], 0, True, {})])
    with pytest.raises(ValueError, match="cannot be recomputed"):
        make(hops=[hop(0, {"method": "cs_anytime"})])
    with pytest.raises(ValueError):
        make(adversary="oracle")


def test_prob_str_rejects_non_finite():
    for x in (float("nan"), float("inf")):
        with pytest.raises(ValueError):
            RC.prob_str(x)


def test_size_of_a_v2_certificate_is_small():
    assert make().size() < 1_500


# ---- envelope parsing and signature encoding (found by fuzzing the verifier) --------------------------------------

def _alt_last_char(sig: str) -> str:
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    last = alphabet.index(sig[-1])
    return sig[:-1] + next(c for i, c in enumerate(alphabet) if i != last and i >> 4 == last >> 4)


@pytest.mark.parametrize("bad", [None, [], "x", 3, {}, {"body": {}}, {"sig": "x"}, {"body": [], "sig": "x"},
                                 {"body": {}, "sig": 5}, {"body": {}, "sig": ["x"] * 3},
                                 {"body": {"v": "meridian-r/2"}, "sig": "x", "extra": 1}])
def test_from_json_rejects_a_malformed_envelope_with_value_error(bad):
    with pytest.raises(ValueError):
        RC.ReversibilityCertificate.from_json(bad)


def test_from_json_survives_a_deeply_nested_signature():
    deep = []
    for _ in range(3000):
        deep = [deep]
    with pytest.raises(ValueError):
        RC.ReversibilityCertificate.from_json({"body": {}, "sig": deep})


def test_a_signature_with_other_unused_bits_or_stray_characters_is_rejected():
    cert = make()
    assert check(cert).ok
    alt = _alt_last_char(cert.sig)                                    # the same bytes written as a different text
    assert alt != cert.sig and RC.unb64u(alt) == RC.unb64u(cert.sig)
    for text in (alt, cert.sig + "=", cert.sig[:10] + "\n" + cert.sig[10:], cert.sig[:10] + "!" + cert.sig[10:]):
        v = check(RC.ReversibilityCertificate(cert.body, text))
        assert not v.ok and v.reasons == ["bad-signature"], text
