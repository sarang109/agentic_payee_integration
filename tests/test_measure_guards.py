"""Paper 2 measurement guards: live keys, mainnet RPCs and unlocked registrations are refused."""

import pytest

from experiments import measure as M
from experiments import prereg
from experiments.measure import statuspage as SP
from experiments.measure.stripe_actions import StripeTest


# dummy keys are built by concatenation so the release secret scan stays clean
SK, RK, PK = "sk" + "_", "rk" + "_", "pk" + "_"


@pytest.mark.parametrize("key", [SK + "live_abc", RK + "live_abc", RK + "test_abc", "", None, PK + "test_abc"])
def test_non_test_stripe_keys_are_refused(key):
    with pytest.raises(M.GuardError):
        M.require_stripe_test_key(key)
    with pytest.raises(M.GuardError):
        StripeTest(key)


def test_test_key_is_accepted_without_a_request():
    assert StripeTest(SK + "test_dummy").s.auth[0] == SK + "test_dummy"


@pytest.mark.parametrize("cid", [8453, 1, 10, 11155111])
def test_non_base_sepolia_rpc_is_refused(cid):
    with pytest.raises(M.GuardError):
        M.require_testnet_rpc("https://rpc.example", chain_id_fn=lambda url: cid)


def test_base_sepolia_rpc_is_accepted():
    assert M.require_testnet_rpc("https://rpc.example", chain_id_fn=lambda url: 84532) == "https://rpc.example"


def test_unlocked_registration_blocks_reported_data(monkeypatch, tmp_path):
    monkeypatch.setattr(prereg, "P2_LOCK", str(tmp_path / "LOCK_P2"))
    assert not prereg.p2_status()["ok"]
    with pytest.raises(M.GuardError):
        M.require_registration(pilot=False)


def test_changed_registration_is_detected(monkeypatch, tmp_path):
    lock = tmp_path / "LOCK_P2"
    lock.write_text("0" * 64 + "\n")
    monkeypatch.setattr(prereg, "P2_LOCK", str(lock))
    s = prereg.p2_status()
    assert s["locked"] and not s["ok"] and "changed" in s["reason"]


def test_draft_registration_cannot_be_locked(monkeypatch, tmp_path):
    draft = tmp_path / "paper2.yaml"
    draft.write_text("version: p2\nregistered: null\nprotocol:\n  urls: confirm\n")
    monkeypatch.setattr(prereg, "P2", str(draft))
    monkeypatch.setattr(prereg, "P2_LOCK", str(tmp_path / "LOCK_P2"))
    assert prereg.lock_p2() == 1
    assert not (tmp_path / "LOCK_P2").exists()


def test_settled_registration_locks_once(monkeypatch, tmp_path):
    reg = tmp_path / "paper2.yaml"
    reg.write_text("version: p2\nregistered: 2026-10-12\nprotocol: {n: 1}\n")
    monkeypatch.setattr(prereg, "PREREG", str(tmp_path))
    monkeypatch.setattr(prereg, "P2", str(reg))
    monkeypatch.setattr(prereg, "P2_LOCK", str(tmp_path / "LOCK_P2"))
    assert prereg.lock_p2() == 0 and prereg.p2_status()["ok"]
    assert prereg.lock_p2() == 1  # an existing lock is never overwritten


def test_monitor_refuses_fast_probing(monkeypatch):
    from experiments.measure import monitor

    assert monitor.main(["--interval", "5", "--pilot"]) == 2


def test_statuspage_intervals_and_joint_silence():
    rec = {"page": "p", "retrieved_utc": "2026-01-01T10:00:00Z", "incidents": [
        {"impact": "major", "created_at": "2026-01-01T00:00:00Z", "resolved_at": "2026-01-01T02:00:00Z",
         "components": [{"name": "a"}, {"name": "b"}]},
        {"impact": "critical", "created_at": "2026-01-01T03:00:00Z", "resolved_at": None,
         "components": [{"name": "a"}]},
        {"impact": "minor", "created_at": "2026-01-01T04:00:00Z", "resolved_at": "2026-01-01T05:00:00Z",
         "components": [{"name": "b"}]}]}
    iv = SP.intervals(rec)
    lo = SP._ts("2026-01-01T00:00:00Z")
    est = SP.estimate(iv, lo, lo + 10 * 3600)
    assert est["marginal"]["p:a"] == pytest.approx(0.9)
    assert est["marginal"]["p:b"] == pytest.approx(0.2)
    assert est["joint_silence"] == pytest.approx(0.2)


def test_truncated_page_limits_the_window():
    inc = [{"impact": "major", "created_at": f"2026-01-{d:02d}T00:00:00Z", "resolved_at": f"2026-01-{d:02d}T01:00:00Z",
            "components": [{"name": "a"}]} for d in range(1, 29)]
    full = {"page": "p", "retrieved_utc": "2026-02-01T00:00:00Z", "incidents": inc, "truncated": False}
    trunc = dict(full, incidents=inc[-5:], truncated=True)
    assert SP.coverage_start(full) == float("-inf")
    assert SP.coverage_start(trunc) == SP._ts("2026-01-24T00:00:00Z")


def test_amendment_must_be_locked_and_name_the_registration(monkeypatch, tmp_path):
    reg = tmp_path / "paper2.yaml"
    reg.write_text("version: p2\nregistered: 2026-10-12\n")
    monkeypatch.setattr(prereg, "PREREG", str(tmp_path))
    monkeypatch.setattr(prereg, "P2", str(reg))
    monkeypatch.setattr(prereg, "P2_LOCK", str(tmp_path / "LOCK_P2"))
    assert prereg.lock_p2() == 0 and prereg.p2_status()["ok"]
    am = tmp_path / "paper2_amendment1.yaml"
    am.write_text("amendment: 1\namends_sha256: wrong\n")
    assert not prereg.p2_status()["ok"]                      # unlocked amendment blocks data
    assert prereg.lock_p2_amendment("1") == 1                # wrong base hash: refused
    am.write_text(f"amendment: 1\ndate: 2026-10-12\namends_sha256: {prereg.sha256_file(str(reg))}\n")
    assert prereg.lock_p2_amendment("1") == 0 and prereg.p2_status()["ok"]
    am.write_text(am.read_text() + "# edited\n")
    s = prereg.p2_status()
    assert not s["ok"] and "changed" in s["reason"]


def test_count_rows_and_heartbeat(tmp_path):
    f = tmp_path / "x.csv"
    assert M.count_rows(str(f)) == 0
    M.append_rows(str(f), [{"a": 1}, {"a": 2}])
    assert M.count_rows(str(f)) == 2
    hb = tmp_path / "logs" / "hb.json"
    M.heartbeat(str(hb), job="t", done=2)
    import json as _json

    assert _json.loads(hb.read_text())["done"] == 2


# ------------------------------------------------------------------ the library copies of the guards (Paper 2 adapters)

def _chain_http(cid):
    import json as _json

    from meridian.rws.observers import HttpResponse

    class Http:
        def request(self, method, url, **kw):
            return HttpResponse(200, _json.dumps({"result": hex(cid)}).encode())

    return Http()


@pytest.mark.parametrize("cid", [8453, 1, 10, 11155111, 84531])
def test_escrow_adapter_refuses_mainnet_and_other_chains(cid):
    from meridian.rws import observers as O
    from meridian.rws.adapters import evm_escrow as EE

    addr = "0x" + "e5" * 20
    with pytest.raises(O.GuardError):                      # the RPC reports another chain
        EE.EscrowAdapter("https://rpc.example", addr, _chain_http(cid))
    with pytest.raises(O.GuardError):                      # the adapter is told another chain
        EE.EscrowAdapter("https://rpc.example", addr, _chain_http(84532), chain_id=cid)
    with pytest.raises(M.GuardError):                      # same verdict as the measurement harness
        M.require_testnet_rpc("https://rpc.example", chain_id_fn=lambda url: cid)
    with pytest.raises(O.GuardError):
        O.RpcPoller("https://rpc.example", _chain_http(cid))


def test_escrow_adapter_accepts_base_sepolia():
    from meridian.rws.adapters import evm_escrow as EE

    a = EE.EscrowAdapter("https://rpc.example", "0x" + "e5" * 20, _chain_http(84532))
    assert a.chain_id == 84532 == M.BASE_SEPOLIA_CHAIN_ID


@pytest.mark.parametrize("key", [SK + "live_abc", RK + "live_abc", RK + "test_abc", "", None, PK + "test_abc"])
def test_library_stripe_adapter_refuses_what_the_harness_refuses(key, monkeypatch):
    from meridian.rws.adapters.stripe_test import StripeTestMode

    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    with pytest.raises(RuntimeError):
        StripeTestMode(key)
    with pytest.raises(M.GuardError):
        M.require_stripe_test_key(key)


def test_amendment_with_unsettled_values_cannot_be_locked(monkeypatch, tmp_path):
    reg = tmp_path / "paper2.yaml"
    reg.write_text("version: p2\nregistered: 2026-10-12\n")
    monkeypatch.setattr(prereg, "PREREG", str(tmp_path))
    monkeypatch.setattr(prereg, "P2", str(reg))
    monkeypatch.setattr(prereg, "P2_LOCK", str(tmp_path / "LOCK_P2"))
    assert prereg.lock_p2() == 0
    base = prereg.sha256_file(str(reg))
    am = tmp_path / "paper2_amendment1.yaml"
    am.write_text(f"amendment: 1\ndate: 2026-12-05\namends_sha256: {base}\nparameters: {{t_s: confirm}}\n")
    assert prereg.lock_p2_amendment("1") == 1 and not (tmp_path / "LOCK_P2_A1").exists()
    am.write_text(f"amendment: 1\ndate: null\namends_sha256: {base}\n")
    assert prereg.lock_p2_amendment("1") == 1
    am.write_text(f"amendment: 1\ndate: 2026-12-05\namends_sha256: {base}\nparameters: {{t_s: 1.0}}\n")
    assert prereg.lock_p2_amendment("1") == 0 and prereg.p2_status()["ok"]


def test_malformed_amendment_is_reported_not_raised(monkeypatch, tmp_path):
    reg = tmp_path / "paper2.yaml"
    reg.write_text("version: p2\nregistered: 2026-10-12\n")
    monkeypatch.setattr(prereg, "PREREG", str(tmp_path))
    monkeypatch.setattr(prereg, "P2", str(reg))
    monkeypatch.setattr(prereg, "P2_LOCK", str(tmp_path / "LOCK_P2"))
    assert prereg.lock_p2() == 0
    (tmp_path / "paper2_amendment1.yaml").write_text("amendment: 1\nnote: a: b: c\n")
    s = prereg.p2_status()
    assert not s["ok"] and "not valid YAML" in s["reason"]
