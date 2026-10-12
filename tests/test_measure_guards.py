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
