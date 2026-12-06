"""tools.py: the operations behind the meridian-r command line and MCP tools (plan, certify, verify, logs, budget,
undo status), on temporary files and synthetic counts. Timing is Monte Carlo with the fixed E-R2 seed."""

import copy
import json

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519

from meridian.core.decision_log import DecisionLog
from meridian.core.keys import KeyPair
from meridian.core.status import StatusList
from meridian.rws import certificate as RC
from meridian.rws import tools as T
from meridian.rws.certify import budget, cp_lower, cs_lower
from meridian.rws.manifest import RouteManifest
from meridian.rws.respond import ActionRecord, UndoOutcome, sign_outcome

EXAMPLE = open("docs/spec/route-manifest.md", encoding="utf-8").read().split("```yaml\n", 1)[1].split("```", 1)[0]
GOOD = {"void": {"successes": 735, "n": 735}, "payout_hold": {"successes": 785, "n": 785, "latency_s": 1.1}}
LIST_URL = "https://status.example/lists/1"


def example():
    return RouteManifest.loads(EXAMPLE)


def write_csv(path, header, rows):
    path.write_text(",".join(header) + "\n" + "".join(",".join(map(str, r)) + "\n" for r in rows), encoding="utf-8")


def evidence_dir(tmp_path, hold_ok=800):
    d = tmp_path / "evidence"
    d.mkdir()
    write_csv(d / "stripe_void.csv", ["trial", "latency_s", "final_state", "ok"],
              [(i, 0.4 + (i % 7) / 50, "canceled", True) for i in range(735)])
    rows = [(i, "manual_hold", "ok", 0.9 + (i % 5) / 50) for i in range(hold_ok)]
    rows += [(i, "no_hold", "failed", 0.9) for i in range(50)]       # other arm: must not be counted
    write_csv(d / "stripe_route.csv", ["trial", "arm", "reversal", "reversal_latency_s"], rows)
    return d


def key_file(tmp_path, name="key.pem"):
    sk = ed25519.Ed25519PrivateKey.generate()
    p = tmp_path / name
    p.write_bytes(sk.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                   serialization.NoEncryption()))
    return str(p)


def eph():
    return T.signing_key(ephemeral_test_key=True)


def issued(**kw):
    key = kw.pop("key", None) or eph()
    r = T.certify(example(), GOOD, key, **kw)
    assert r["issued"], r["plan"]["reason"]
    return r, key


def trust(r):
    pk = T.load_issuer(r["issuer"])
    return {pk.kid: pk}


# ------------------------------------------------------------------------------------------------- atlas, budget

def test_atlas_show_for_a_rail_and_for_all_rails():
    d = T.atlas_show("card")
    json.dumps(d)
    void = d["rails"]["card"]["void"]
    assert void["unilateral"] == "yes" and void["provenance"] == "measured" and void["success"]["n"] == 735
    assert any(s.startswith("https://") for s in void["sources"]) and d["markdown"] is None
    allr = T.atlas_show()
    assert "card" in allr["rails"] and len(allr["rails"]) > 3 and allr["markdown"].startswith("# Reversibility Atlas")
    with pytest.raises(ValueError, match="unknown rail 'telegraph'.*card"):
        T.atlas_show("telegraph")


def test_budget_numbers_are_the_registered_ones():
    assert [T.budget(0.99, 0.05, k)["n_per_factor"] for k in (1, 2, 3)] == [299, 735, 1223]
    b = T.budget(0.99, 0.05, 2)
    assert b["n_total"] == 1470 and b["end_to_end"] == 299 and b["per_factor_delta"] == 0.025
    assert b["per_factor_target"] == pytest.approx(0.99 ** 0.5)
    json.dumps(b)
    for bad in (dict(target=1.0, delta=0.05), dict(target=0.99, delta=0.0), dict(target=0.99, delta=0.05, factors=0)):
        with pytest.raises(ValueError):
            T.budget(**bad)


# ------------------------------------------------------------------------------------------------- plan

def test_plan_with_counts_is_a_plan_with_a_hold_per_hop():
    p = T.plan(example(), None, 0.99, GOOD)
    json.dumps(p)
    assert p["mode"] == "PLAN" and p["ok"] and p["reason"] == ""
    h0, h1 = p["hops"]
    assert (h0["action"], h1["action"]) == ("void", "payout_hold")
    assert (h0["src"], h1["dst"]) == ("payer", "seller-account")
    assert h0["value"] >= 0.99 and h1["value"] >= 0.99 and h0["hold_s"] > 0 and h1["hold_s"] == 142.3
    assert p["route_value"] == min(h["value"] for h in p["hops"]) and p["confidence"] == pytest.approx(0.95)
    assert p["manifest_hash"] == example().manifest_hash() and set(p["evidence"]) == {"void", "payout_hold"}
    assert p["hops"][0]["fallback"] is None        # a declared fallback is not counted


def test_plan_without_evidence_is_evidence_limited_and_says_how_much_is_missing():
    p = T.plan(example(), None, 0.99, None)
    assert p["mode"] == "REJECT" and p["reason"] == "evidence-limited" and not p["ok"]
    assert all(h["reason"] == "evidence-limited" and h["more_outcomes"] > 299 for h in p["hops"])
    assert "no evidence for void" in p["hops"][0]["detail"] and "clean outcomes" in p["reason_text"]
    assert p["hops"][0]["more_outcomes"] == budget(0.99, 0.025).end_to_end == 368    # delta 0.05 split over two hops


def test_fifty_hold_trials_are_evidence_limited_with_318_more_needed():
    counts = {"void": GOOD["void"], "payout_hold": {"successes": 50, "n": 50}}
    p = T.plan(example(), 250, 0.99, counts)
    assert p["reason"] == "evidence-limited" and [h["mode"] for h in p["hops"]] == ["PLAN", "REJECT"]
    h = p["hops"][1]
    assert h["more_outcomes"] == 318 and h["value"] == pytest.approx(cp_lower(50, 50, 0.025), abs=2e-3)
    assert p["weakest"] == 1 and p["manifest_hash"] == example().manifest_hash()   # --amount does not change identity


def test_plan_is_control_limited_without_a_control_or_enough_observers():
    d = example().to_dict()
    d["hops"][1]["control"] = None
    p = T.plan(d, None, 0.99, GOOD)
    assert p["reason"] == "control-limited" and p["route_value"] == 0.0 and "T3(d)" in p["hops"][1]["detail"]
    d = example().to_dict()
    d["hops"][0]["f"] = 2                                    # two observers cannot report with two suppressed
    p = T.plan(d, None, 0.99, GOOD)
    assert p["reason"] == "control-limited" and "observers" in p["hops"][0]["detail"]


def test_declared_hold_shorter_than_finality_is_unsafe_and_a_short_safe_one_is_too_short():
    d = example().to_dict()
    d["hops"][1]["control"]["hold_s"] = 0.0
    with_horizon = dict(GOOD, payout_hold={**GOOD["payout_hold"], "horizon_s": 30.0})
    assert T.plan(d, None, 0.99, with_horizon)["hops"][1]["reason"] == "unsafe-hold"
    d["hops"][1]["control"]["hold_s"] = 31.0
    h = T.plan(d, None, 0.99, with_horizon)["hops"][1]
    assert h["reason"] == "hold-too-short" and "reaches it" in h["detail"]


def test_directory_evidence_reads_final_states_and_the_manual_hold_arm(tmp_path):
    p = T.plan(example(), None, 0.99, str(evidence_dir(tmp_path)))
    assert p["mode"] == "PLAN"
    assert p["evidence"]["payout_hold"] == {"successes": 800, "n": 800, "source": "stripe_route.csv",
                                            "sha256": p["evidence"]["payout_hold"]["sha256"]}
    assert p["evidence"]["void"]["n"] == 735 and p["evidence"]["void"]["source"] == "stripe_void.csv"
    assert any("735 measured successes" in n for n in p["notes"])


def test_json_file_evidence_equals_the_mapping(tmp_path):
    f = tmp_path / "counts.json"
    f.write_text(json.dumps(GOOD))
    assert T.plan(example(), None, 0.99, str(f)) == T.plan(example(), None, 0.99, GOOD)


def test_anytime_plan_uses_the_anytime_bound():
    p = T.plan(example(), None, 0.99, GOOD, anytime=True)
    assert p["method"] == "cs"
    assert p["hops"][0]["confidence"] == pytest.approx(0.975)


def test_unmodelled_observers_need_a_latency_and_then_work():
    d = example().to_dict()
    d["hops"][1]["observers"][0]["name"] = "my_poller"
    with pytest.raises(ValueError, match="my_poller.*--observer-latency NAME=SECONDS"):
        T.plan(d, None, 0.99, GOOD)
    p = T.plan(d, None, 0.99, GOOD, observer_latency_s={"my_poller": 4.5})
    assert p["mode"] == "PLAN"
    with pytest.raises(ValueError, match="non-negative"):
        T.plan(d, None, 0.99, GOOD, observer_latency_s={"my_poller": -1})


@pytest.mark.parametrize("kwargs, message", [
    (dict(target=1.0), "target"), (dict(target=0.0), "target"), (dict(delta=1.5), "delta"),
    (dict(evidence={"voide": {"successes": 1, "n": 1}}), "not an action"),
    (dict(evidence={"void": {"successes": 5, "n": 3}}), "exceed n"),
    (dict(evidence={"void": {"successes": 1}}), "fields are successes, n"),
    (dict(evidence={"void": {"successes": 1, "n": 2, "extra": 1}}), "fields are successes, n"),
    (dict(evidence={"void": {"successes": 1.5, "n": 2}}), "integer"),
    (dict(evidence=7), "directory"),
    (dict(evidence="/nonexistent/place"), "neither a directory nor a file"),
    (dict(amount="a lot"), "amount"), (dict(amount=-5), "amount"),
])
def test_plan_rejects_bad_input_with_a_value_error(kwargs, message):
    args = dict(manifest=example(), amount=None, target=0.99, evidence=GOOD)
    args.update(kwargs)
    with pytest.raises(ValueError, match=message):
        T.plan(**args)


def test_manifest_inputs_are_object_or_text_never_a_path():
    assert T.plan(example().to_dict(), None, 0.99, GOOD)["manifest_hash"] == example().manifest_hash()
    assert T.plan(EXAMPLE, None, 0.99, GOOD)["manifest_hash"] == example().manifest_hash()
    with pytest.raises(ValueError, match="route manifest"):
        T.plan("/etc/passwd", None, 0.99, GOOD)
    with pytest.raises(ValueError, match="route manifest object"):
        T.plan(12, None, 0.99, GOOD)


# ------------------------------------------------------------------------------------------------- keys

def test_a_key_is_never_created_silently(tmp_path):
    with pytest.raises(ValueError, match="signing key is required.*--ephemeral-test-key"):
        T.signing_key()
    with pytest.raises(ValueError, match="not both"):
        T.signing_key(key_file(tmp_path), True)
    k = eph()
    assert k.ephemeral and "ephemeral test key" in k.source and "not saved" in k.source


def test_key_file_signs_and_errors_do_not_echo_its_content(tmp_path):
    path = key_file(tmp_path)
    k = T.signing_key(path)
    assert not k.ephemeral and path in k.source
    assert T.signing_key(path).key.kid == k.key.kid
    bad = tmp_path / "bad.pem"
    bad.write_text("-----BEGIN " + "PRIVATE KEY-----\nSECRETSECRET\n-----END " + "PRIVATE KEY-----\n")
    with pytest.raises(ValueError, match="not an unencrypted PEM private key") as e:
        T.signing_key(str(bad))
    assert "SECRETSECRET" not in str(e.value)
    p256 = tmp_path / "p256.pem"
    p256.write_bytes(ec.generate_private_key(ec.SECP256R1()).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    with pytest.raises(ValueError, match="not an Ed25519 key"):
        T.signing_key(str(p256))
    with pytest.raises(ValueError, match="cannot read key file"):
        T.signing_key(str(tmp_path / "missing.pem"))


def test_issuer_record_round_trip_and_validation(tmp_path):
    k = eph().key
    rec = T.issuer_record(k.public)
    assert T.load_issuer(rec) == k.public
    f = tmp_path / "i.json"
    f.write_text(json.dumps(rec))
    assert T.load_issuer(str(f)) == k.public
    for bad in ({**rec, "kid": "k_wrong"}, {**rec, "alg": "ES256"}, {"alg": "Ed25519", "x": "!!"}, {"alg": "Ed25519"},
                {**rec, "x": "AAAA"}):
        with pytest.raises(ValueError):
            T.load_issuer(bad)
    with pytest.raises(ValueError, match="cannot read issuer file"):
        T.load_issuer(str(tmp_path / "nope.json"))


# ------------------------------------------------------------------------------------------------- certify, verify

def test_certify_then_verify_round_trip_with_a_status_snapshot():
    key = eph()
    r, _ = issued(key=key, status_list=LIST_URL, status_index=0, now=1_000)
    assert r["issued"] and r["environment"] == "test-mode" and r["expires"] == 1_000 + 3600
    assert "ephemeral test key" in r["key_source"] and any("ephemeral" in w for w in r["warnings"])
    assert any("counts" in w for w in r["warnings"])
    body = r["certificate"]["body"]
    assert body["v"] == "meridian-r/2" and body["route"] == {"manifest_hash": example().manifest_hash()}
    assert [h["action"] for h in body["hops"]] == ["void", "payout_hold"] and body["mode"] == "PLAN"
    assert float(body["route_value"]) >= 0.99 and body["confidence"] == "0.950000"
    issuers = trust(r)
    sl = StatusList(LIST_URL, key.key)
    sl.allocate()
    snap = RC.snapshot_to_json(sl.snapshot(1_200))
    v = T.verify(r["certificate"], example(), snap, issuers=issuers, now=1_300)
    assert v["ok"] and v["reasons"] == [] and v["warnings"] == ["environment:test-mode"]
    assert v["route_value"] == body["route_value"] and [h["method"] for h in v["hops"]] == ["cp_end_to_end"] * 2
    sl.revoke(0, 1_250)
    revoked = T.verify(r["certificate"], example(), RC.snapshot_to_json(sl.snapshot(1_300)), issuers=issuers, now=1_310)
    assert not revoked["ok"] and "revoked" in revoked["reasons"]


def test_certify_with_directory_evidence_records_dataset_hashes(tmp_path):
    d = evidence_dir(tmp_path)
    r = T.certify(example(), str(d), eph(), now=1_000)
    assert r["issued"]
    ds = r["certificate"]["body"]["datasets"]
    assert set(ds) == {"stripe_void.csv", "stripe_route.csv"}
    issuers = trust(r)
    data = T.datasets_from_dir(r["certificate"], str(d))
    ok = T.verify(r["certificate"], example(), issuers=issuers, now=1_100, allow_status_unchecked=True, data=data)
    assert ok["ok"]
    (d / "stripe_void.csv").write_text((d / "stripe_void.csv").read_text() + "9999,0.4,canceled,True\n")
    edited = T.verify(r["certificate"], example(), issuers=issuers, now=1_100, allow_status_unchecked=True,
                      data=T.datasets_from_dir(r["certificate"], str(d)))
    assert edited["reasons"] == ["dataset-hash:stripe_void.csv"]
    (d / "stripe_route.csv").unlink()
    gone = T.verify(r["certificate"], example(), issuers=issuers, now=1_100, allow_status_unchecked=True,
                    data=T.datasets_from_dir(r["certificate"], str(d)))
    assert "dataset-missing:stripe_route.csv" in gone["reasons"]


def test_anytime_certificate_carries_cs_evidence():
    r, _ = issued(anytime=True, now=1_000)
    ev = r["certificate"]["body"]["hops"][0]["evidence"]
    assert ev["method"] == "cs_anytime" and ev["alpha"] == "100.0"
    assert T.verify(r["certificate"], example(), issuers=trust(r), now=1_100, allow_status_unchecked=True)["ok"]


def test_certify_refuses_a_route_that_misses_the_target_and_issues_nothing():
    r = T.certify(example(), {"void": GOOD["void"], "payout_hold": {"successes": 50, "n": 50}}, eph())
    assert r["issued"] is False and r["reason"] == "evidence-limited" and "certificate" not in r
    assert r["plan"]["hops"][1]["more_outcomes"] == 318
    lowered = T.certify(example(), {"void": GOOD["void"], "payout_hold": {"successes": 50, "n": 50}}, eph(), target=0.9)
    assert lowered["issued"]       # a lower target the evidence does support


def test_certify_input_checks():
    with pytest.raises(ValueError, match="ephemeral test key cannot sign a production"):
        T.certify(example(), GOOD, eph(), environment="production")
    with pytest.raises(ValueError, match="environment must be one of"):
        T.certify(example(), GOOD, eph(), environment="staging")
    for ttl in (0, -5, 1.5, True):
        with pytest.raises(ValueError, match="ttl_s"):
            T.certify(example(), GOOD, eph(), ttl_s=ttl)
    with pytest.raises(ValueError, match="status_index"):
        T.certify(example(), GOOD, eph(), status_index=-1)


def test_key_file_certificate_verifies_only_with_that_issuer(tmp_path):
    key = T.signing_key(key_file(tmp_path))
    r = T.certify(example(), GOOD, key, environment="production", now=1_000)
    assert r["issued"] and r["environment"] == "production" and "key file" in r["key_source"]
    ok = T.verify(r["certificate"], example(), issuers=trust(r), now=1_100, allow_status_unchecked=True)
    assert ok["ok"] and ok["warnings"] == ["status-unchecked"]
    other = {k.public.kid: k.public for k in [eph().key]}
    v = T.verify(r["certificate"], example(), issuers=other, now=1_100, allow_status_unchecked=True)
    assert v["reasons"] == ["unknown-signer"]
    assert T.verify(r["certificate"], example(), issuers=trust(r), now=1_100, allow_status_unchecked=True,
                    environments=["test-mode"])["reasons"] == ["environment-not-accepted"]


def test_verify_rejects_tampering_wrong_route_expiry_and_missing_status():
    r, _ = issued(now=1_000, ttl_s=600)
    cert, issuers = r["certificate"], trust(r)

    def check(c=cert, m=None, now=1_100, **kw):
        kw.setdefault("allow_status_unchecked", True)
        return T.verify(c, m or example(), issuers=issuers, now=now, **kw)

    assert check()["ok"]
    assert check(allow_status_unchecked=False)["reasons"] == ["status-unchecked"]
    edited = copy.deepcopy(cert)
    edited["body"]["route_value"] = "0.999999"
    assert check(edited)["reasons"] == ["bad-signature"]
    flipped = copy.deepcopy(cert)
    flipped["sig"] = flipped["sig"][:-2] + ("AA" if flipped["sig"][-2:] != "AA" else "BB")
    assert check(flipped)["reasons"] == ["bad-signature"]
    other = example().to_dict()
    other["amount"] += 1
    assert check(m=other)["reasons"] == ["route-mismatch"]
    assert check(now=1_000 + 601)["reasons"] == ["expired"] and check(now=999)["reasons"] == ["expired"]


def test_verify_input_errors_are_value_errors():
    r, _ = issued(now=1_000)
    issuers = trust(r)
    for bad in ("not json", {"body": {}}, {"sig": "x"}, [1], 5):
        with pytest.raises(ValueError, match="certificate"):
            T.verify(bad, example(), issuers=issuers)
    with pytest.raises(ValueError, match="trusted issuer"):
        T.verify(r["certificate"], example(), issuers={})
    with pytest.raises(ValueError, match="malformed status snapshot"):
        T.verify(r["certificate"], example(), {"list": "x"}, issuers=issuers)
    text = json.dumps(r["certificate"])
    assert T.verify(text, EXAMPLE, issuers=issuers, now=1_100, allow_status_unchecked=True)["ok"]


def test_a_malformed_body_is_a_reject_not_a_crash():
    r, key = issued(now=1_000)
    body = copy.deepcopy(r["certificate"]["body"])
    body["surprise"] = 1
    resigned = RC.ReversibilityCertificate(body, RC.b64u(key.key.sign(RC.canonical(body)))).to_json()
    v = T.verify(resigned, example(), issuers=trust(r), now=1_100, allow_status_unchecked=True)
    assert not v["ok"] and v["reasons"] == ["unknown-field:surprise"]


# ------------------------------------------------------------------------------------------------- logs

def log(tmp_path, rows, header=("outcome", "final_state"), name="log.csv"):
    p = tmp_path / name
    write_csv(p, header, rows)
    return str(p)


def test_logs_count_final_states_not_first_reports(tmp_path):
    rows = [("succeeded", "succeeded")] * 300 + [("succeeded", "failed")] * 5
    r = T.certify_from_logs("refund", log(tmp_path, rows))
    json.dumps(r)
    assert (r["n"], r["successes"], r["failures"], r["unresolved"]) == (305, 300, 5, 0)
    assert r["reported_success_not_final"] == 5
    assert r["lower_bound"] == pytest.approx(cp_lower(300, 305, 0.05))
    assert r["lower_bound"] < cp_lower(305, 305, 0.05) - 0.02          # counting first reports would say 305/305
    assert r["method"] == "cp_end_to_end" and r["log_sha256"] and "nothing was sent" in r["note"]


def test_refund_that_reports_succeeded_then_fails_is_never_a_success(tmp_path):
    r = T.certify_from_logs("refund", log(tmp_path, [("succeeded", "failed")] * 50))
    assert r["successes"] == 0 and r["lower_bound"] == 0.0 and r["certified_value"] == "0.000000"
    assert r["reported_success_not_final"] == 50


def test_logs_anytime_bound_and_target(tmp_path):
    p = log(tmp_path, [("succeeded", "succeeded")] * 472)
    r = T.certify_from_logs("refund", p, anytime=True, target=0.99)
    assert r["method"] == "cs_anytime" and r["lower_bound"] == pytest.approx(cs_lower(472, 472, 0.05, 100.0))
    assert r["meets_target"] and r["more_outcomes"] == 0 and r["alpha"] == 100.0       # 472 = cs_trials_needed
    short_cs = T.certify_from_logs("refund", log(tmp_path, [("succeeded", "succeeded")] * 400, name="a.csv"),
                                   anytime=True, target=0.99)
    assert not short_cs["meets_target"] and short_cs["more_outcomes"] == 72
    short = T.certify_from_logs("refund", log(tmp_path, [("succeeded", "succeeded")] * 100, name="s.csv"), target=0.99)
    assert not short["meets_target"] and short["more_outcomes"] == budget(0.99, 0.05).end_to_end - 100
    assert "zero further failures" in short["assumption"]


def test_rows_without_a_recognised_final_state_count_against_the_bound(tmp_path):
    rows = [("succeeded", "succeeded")] * 200 + [("succeeded", "pending")] * 3 + [("succeeded", "")] * 2 \
        + [("succeeded", "SUCCEEDED")] * 5
    r = T.certify_from_logs("refund", log(tmp_path, rows))
    assert (r["n"], r["successes"], r["unresolved"], r["failures"]) == (210, 200, 10, 0)
    assert r["unrecognised_states"] == {"(empty)": 2, "SUCCEEDED": 5}      # pending is a known state, just not final
    assert r["lower_bound"] == pytest.approx(cp_lower(200, 210, 0.05))


def test_logs_other_actions_columns_and_input_errors(tmp_path):
    rows = [("requires_capture", "canceled")] * 20 + [("requires_capture", "cancel-refused")]
    v = T.certify_from_logs("void", log(tmp_path, rows))
    assert (v["successes"], v["failures"]) == (20, 1)
    c = T.certify_from_logs("refund", log(tmp_path, [("x", "succeeded")] * 3, header=("first", "last"), name="c.csv"),
                            outcome_column="first", final_column="last")
    assert c["successes"] == 3
    with pytest.raises(ValueError, match="no column 'final_state'"):
        T.certify_from_logs("refund", log(tmp_path, [("a",)], header=("outcome",), name="n.csv"))
    with pytest.raises(ValueError, match="no rows"):
        T.certify_from_logs("refund", log(tmp_path, [], name="e.csv"))
    with pytest.raises(ValueError, match="unknown action"):
        T.certify_from_logs("teleport", log(tmp_path, [("a", "b")], name="u.csv"))
    with pytest.raises(ValueError, match="no state machine for refund on a2a_instant"):
        T.certify_from_logs("refund", log(tmp_path, [("a", "b")], name="r.csv"), rail="a2a_instant")
    with pytest.raises(ValueError, match="cannot read"):
        T.certify_from_logs("refund", str(tmp_path / "missing.csv"))
    with pytest.raises(ValueError, match="delta"):
        T.certify_from_logs("refund", log(tmp_path, [("a", "b")], name="d.csv"), delta=2.0)


# ------------------------------------------------------------------------------------------------- undo status

UNDO_KEY = KeyPair.from_seed(b"undo-signer")
OTHER_KEY = KeyPair.from_seed(b"someone-else")
UNDO_ISSUERS = {UNDO_KEY.kid: UNDO_KEY.public}


def outcome(pid="pay-1", hop=0, status="undone", result="succeeded"):
    rec = ActionRecord("transfer_reversal", "mr-k", 1000, False, ((1000, "reversed"),), False,
                       "reversed" if result == "succeeded" else "refused", result)
    return UndoOutcome(pid, hop, 500, "psp_transfer_webhook", "webhook", 0, (rec,), False, status,
                       status == "undone")


def store(tmp_path, items, key=UNDO_KEY, name="undo.jsonl"):
    path = str(tmp_path / name)
    log_ = DecisionLog(path)
    for o in items:
        log_.append(sign_outcome(o, key) if isinstance(o, UndoOutcome) else o)
    return path


def test_undo_status_reports_verified_outcomes_per_hop(tmp_path):
    s = T.undo_status("pay-1", store(tmp_path, [outcome(), outcome("pay-2", status="not_undone", result="failed")]),
                      UNDO_ISSUERS)
    json.dumps(s)
    assert s["status"] == "undone" and s["store_chain_ok"] is True and s["unverified_records"] == 0
    assert s["hops"]["0"]["actions"] == [{"action": "transfer_reversal", "result": "succeeded", "final": "reversed"}]
    other = T.undo_status("pay-2", str(tmp_path / "undo.jsonl"), UNDO_ISSUERS)
    assert other["status"] == "not_undone"


def test_undo_status_latest_verified_outcome_per_hop_wins_and_not_undone_dominates(tmp_path):
    p = store(tmp_path, [outcome(status="unresolved", result="unresolved"), outcome(),
                         outcome(hop=1, status="not_undone", result="failed")])
    s = T.undo_status("pay-1", p, UNDO_ISSUERS)
    assert s["hops"]["0"]["status"] == "undone" and s["status"] == "not_undone" and len(s["records"]) == 3
    assert T.undo_status("pay-unknown", p, UNDO_ISSUERS)["status"] == "no-verified-record"


def test_undo_status_ignores_outcomes_whose_signature_does_not_verify(tmp_path):
    forged = sign_outcome(outcome(), UNDO_KEY)
    forged["body"]["status"] = "not_undone"                        # edited after signing
    p = store(tmp_path, [forged, outcome(hop=1, status="not_undone", result="failed")], name="a.jsonl")
    s = T.undo_status("pay-1", p, UNDO_ISSUERS)
    assert [r["signature"] for r in s["records"]] == ["invalid", "valid"] and s["unverified_records"] == 1
    assert list(s["hops"]) == ["1"]
    stranger = store(tmp_path, [outcome()], key=OTHER_KEY, name="b.jsonl")
    s = T.undo_status("pay-1", stranger, UNDO_ISSUERS)
    assert s["records"][0]["signature"] == "unknown-signer" and s["status"] == "no-verified-record"


def test_undo_status_detects_a_broken_chain_and_reads_bare_records(tmp_path):
    p = store(tmp_path, [outcome(), outcome(hop=1)], name="c.jsonl")
    lines = open(p).read().splitlines()
    open(p, "w").write(lines[1] + "\n")                           # first entry removed
    assert T.undo_status("pay-1", p, UNDO_ISSUERS)["store_chain_ok"] is False
    bare = tmp_path / "bare.jsonl"
    bare.write_text(json.dumps(sign_outcome(outcome(), UNDO_KEY)) + "\n")
    s = T.undo_status("pay-1", str(bare), UNDO_ISSUERS)
    assert s["status"] == "undone" and s["store_chain_ok"] is None


def test_undo_status_input_errors(tmp_path):
    with pytest.raises(ValueError, match="cannot read the undo store"):
        T.undo_status("pay-1", str(tmp_path / "none.jsonl"), UNDO_ISSUERS)
    with pytest.raises(ValueError, match="payment_id"):
        T.undo_status(" ", store(tmp_path, [outcome()]), UNDO_ISSUERS)
    broken = tmp_path / "broken.jsonl"
    broken.write_text("{not json}\n")
    with pytest.raises(ValueError, match="line 1 is not valid JSON"):
        T.undo_status("pay-1", str(broken), UNDO_ISSUERS)
    listy = tmp_path / "list.jsonl"
    listy.write_text("[1]\n")
    with pytest.raises(ValueError, match="not a JSON object"):
        T.undo_status("pay-1", str(listy), UNDO_ISSUERS)


# ---- certify-from-logs: maturity, strata and the personal-data guard ---------------------------------------------

def _log(tmp_path, rows, header=("time", "merchant", "outcome", "final_state", "ref")):
    path = tmp_path / "log.csv"
    path.write_text(",".join(header) + "\n" + "".join(",".join(map(str, r)) + "\n" for r in rows))
    return str(path)


def test_recent_outcomes_are_left_out_by_age_and_reported(tmp_path):
    old = [(1_000 + i, "m", "succeeded", "succeeded", f"r{i}") for i in range(300)]
    recent = [(100_000 + i, "m", "succeeded", "", f"n{i}") for i in range(60)]          # no final state yet
    path = _log(tmp_path, old + recent)
    naive = T.certify_from_logs("refund", path)
    assert naive["n"] == 360 and naive["unresolved"] == 60                               # counted against the bound
    r = T.certify_from_logs("refund", path, time_column="time", as_of=100_100, horizon_s=150)
    m = r["maturity"]
    assert (m["mature"], m["immature_excluded"], m["rows"]) == (300, 60, 360) and r["n"] == 300 and r["unresolved"] == 0
    assert r["lower_bound"] > naive["lower_bound"] and "warning" in m                    # 17% immature
    assert m["as_of"] == 100_100.0 and m["horizon_s"] == 150.0


def test_maturity_needs_all_its_parts_and_a_mature_row(tmp_path):
    path = _log(tmp_path, [(1_000, "m", "succeeded", "succeeded", "r")])
    with pytest.raises(ValueError, match="used together"):
        T.certify_from_logs("refund", path, time_column="time")
    with pytest.raises(ValueError, match="no column"):
        T.certify_from_logs("refund", path, time_column="nope", as_of=5_000, horizon_s=10)
    with pytest.raises(ValueError, match="nothing has reached"):
        T.certify_from_logs("refund", path, time_column="time", as_of=1_005, horizon_s=10)
    iso = _log(tmp_path, [("2026-12-01T00:00:00Z", "m", "succeeded", "succeeded", "r")])
    assert T.certify_from_logs("refund", iso, time_column="time", as_of="2026-12-01T01:00:00+00:00",
                               horizon_s=60)["maturity"]["mature"] == 1
    bad = _log(tmp_path, [("yesterday", "m", "succeeded", "succeeded", "r")])
    with pytest.raises(ValueError, match="line 2"):
        T.certify_from_logs("refund", bad, time_column="time", as_of=5_000, horizon_s=10)


def test_strata_show_a_weak_segment_the_pooled_bound_hides(tmp_path):
    rows = [(i, "good", "succeeded", "succeeded", f"g{i}") for i in range(300)]
    rows += [(i, "weak", "succeeded", "succeeded" if i % 4 else "failed", f"w{i}") for i in range(300)]
    r = T.certify_from_logs("refund", _log(tmp_path, rows), by="merchant")
    st = r["strata"]
    assert st["count"] == 2 and st["weakest"] == "weak" and st["delta_per_stratum"] == pytest.approx(0.025)
    assert [i["n"] for i in st["items"]] == [300, 300] and st["items"][0]["lower_bound"] < 0.8
    assert st["items"][1]["lower_bound"] > 0.98 and not st["homogeneous"] and "warning" in st
    assert r["lower_bound"] < st["items"][1]["lower_bound"]                             # pooled sits between the two
    one = T.certify_from_logs("refund", _log(tmp_path, rows[:300]), by="merchant")["strata"]
    assert one["count"] == 1 and "heterogeneity_p" not in one
    with pytest.raises(ValueError, match="no column"):
        T.certify_from_logs("refund", _log(tmp_path, rows), by="country")


def test_too_many_strata_are_refused_and_small_ones_flagged(tmp_path):
    many = [(i, f"m{i}", "succeeded", "succeeded", f"r{i}") for i in range(40)]
    with pytest.raises(ValueError, match="more than 30 strata"):
        T.certify_from_logs("refund", _log(tmp_path, many), by="merchant")
    few = [(i, "a" if i < 5 else "b", "succeeded", "succeeded", f"r{i}") for i in range(50)]
    s = T.certify_from_logs("refund", _log(tmp_path, few), by="merchant")["strata"]
    assert "small_strata" in s and {i["stratum"]: i["small"] for i in s["items"]} == {"a": True, "b": False}


def test_a_log_with_card_numbers_or_emails_is_refused_without_echoing_them(tmp_path):
    pan, mail = "4111111111111111", "someone@example.com"
    for value, kind in ((pan, "card_number_like"), ("4111 1111 1111 1111", "card_number_like"),
                        ("4111-1111-1111-1111", "card_number_like"), (mail, "email_like")):
        path = _log(tmp_path, [(1, "m", "succeeded", "succeeded", value)])
        with pytest.raises(ValueError) as e:
            T.certify_from_logs("refund", path)
        msg = str(e.value)
        assert "ref" in msg and kind in msg and "nothing was computed" in msg
        assert pan not in msg and mail not in msg and "4111" not in msg


def test_the_card_number_check_does_not_flag_ordinary_identifiers(tmp_path):
    not_luhn = "4111111111111112"                                                          # 16 digits, fails Luhn
    short = "12345678"
    path = _log(tmp_path, [(1, "m", "succeeded", "succeeded", not_luhn), (2, "m", "succeeded", "succeeded", short)])
    assert T.certify_from_logs("refund", path)["n"] == 2
    luhn_id = _log(tmp_path, [(1, "m", "succeeded", "succeeded", "4111111111111111")])
    r = T.certify_from_logs("refund", luhn_id, allow_columns=["ref"])                      # explicitly vouched for
    assert r["n"] == 1 and r["allowed_columns_not_checked_for_personal_data"] == ["ref"]
