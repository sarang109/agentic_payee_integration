"""Paper 2 pipeline offline: harness code against fake Stripe and RPC endpoints,
then the E-R runners on what the harnesses wrote. No network, no keys."""

import itertools
import json
import os
import types

import numpy as np
import pandas as pd
import pytest

from experiments import measure as M
from experiments.measure import base_observers as BO
from experiments.measure import stripe_actions as SA
from experiments.measure import stripe_route as SR
from experiments.paper2 import common as P2C
from experiments.paper2 import (e6_rails_v2, engine, er1_actions, er2_route, er3_correlation, er4_models,
                                er5_escrow, er6_adversary, er7_certificate, profiles)


class FakeStripe:
    """Enough of the Stripe test API for the harness: PaymentIntents, refunds
    (with the asynchronous cards), transfers and reversals, payouts, balance."""

    def __init__(self):
        self.n, self.refunds, self.polls, self.transfers, self.balance = 0, {}, {}, {}, 0
        self.pi_pm = {}
        self.lock = __import__("threading").RLock()

    def _id(self, p):
        self.n += 1
        return f"{p}_{self.n:06d}"

    def call(self, method, path, data=None, account=None):
        with self.lock:
            return self._call(method, path, data, account)

    def _call(self, method, path, data=None, account=None):
        data = data or {}
        if path == "/payment_intents":
            manual = data.get("capture_method") == "manual"
            pid = self._id("pi")
            self.pi_pm[pid] = data["payment_method"]
            return {"id": pid, "status": "requires_capture" if manual else "succeeded",
                    "latest_charge": self._id("ch"), "pm": data["payment_method"]}
        if path == "/refunds" and method == "GET":
            # the asynchronous cards move on with every list poll
            for r in self.refunds.values():
                r["age"] += 1
                if r["pm"] == SA.PM_ASYNC_OK and r["age"] >= 2:
                    r["status"] = "succeeded"
                if r["pm"] == SA.PM_ASYNC_FAIL and r["age"] >= 3:
                    r["status"], r["failure_reason"] = "failed", "unknown"
            return {"data": [dict(r) for r in self.refunds.values()]}
        if path.endswith("/cancel") and path.startswith("/payment_intents"):
            return {"status": "canceled"}
        if path == "/refunds":
            rid = self._id("re")
            pm = self.pi_pm.get(data.get("payment_intent"))
            first = "pending" if pm == SA.PM_ASYNC_OK else ("succeeded" if pm == SA.PM_ASYNC_FAIL else "pending")
            self.refunds[rid] = {"id": rid, "status": first, "pm": pm, "age": 0}
            self.polls[rid] = 0
            return dict(self.refunds[rid])
        if path.startswith("/refunds/"):
            rid = path.split("/")[-1]
            self.polls[rid] += 1
            r = self.refunds[rid]
            if self.polls[rid] >= 2:
                r["status"] = "succeeded" if self.polls[rid] < 4 else r.get("final", "succeeded")
            return dict(r)
        if path == "/transfers":
            tid = self._id("tr")
            self.transfers[tid] = data["amount"]
            self.balance += data["amount"]
            return {"id": tid}
        if path.endswith("/reversals"):
            tid = path.split("/")[2]
            amt = int(data["amount"])
            if amt > self.transfers[tid]:
                raise RuntimeError("amount_too_large")
            self.transfers[tid] -= amt
            self.balance -= amt
            return {"amount": amt}
        if path.startswith("/accounts/"):
            return {}
        if path == "/payouts":
            self.balance -= int(data["amount"])
            return {"id": self._id("po"), "status": "pending"}
        if path.startswith("/payouts/") and path.endswith("/cancel"):
            raise RuntimeError("payout_not_cancelable")
        if path.startswith("/payouts/"):
            return {"status": "paid"}
        if path == "/balance":
            return {"available": [{"currency": "usd", "amount": self.balance}], "pending": []}
        raise AssertionError(path)

    def timed(self, method, path, data=None, account=None):
        return self.call(method, path, data, account), 0.4 + 0.01 * (self.n % 7)


@pytest.fixture
def p2dirs(tmp_path, monkeypatch):
    raw, der, tab, fig = (tmp_path / d for d in ("raw", "derived", "tables", "figures"))
    raw.mkdir()
    for mod in (P2C, er1_actions, profiles, er3_correlation):
        monkeypatch.setattr(mod, "RAW", str(raw), raising=False)
    monkeypatch.setattr(P2C, "DERIVED", str(der))
    monkeypatch.setattr(P2C, "TABLES", str(tab))
    monkeypatch.setattr(P2C, "FIGURES", str(fig))
    monkeypatch.setattr(P2C, "QUICK", True)
    for mod in (er2_route, er3_correlation, er4_models, er5_escrow, er6_adversary, er7_certificate, e6_rails_v2):
        monkeypatch.setattr(mod, "QUICK", True, raising=False)
    monkeypatch.setattr(SA.time, "sleep", lambda s: None)
    return types.SimpleNamespace(raw=raw, derived=der, tables=tab, figures=fig)


def _args(**kw):
    a = dict(poll=0.0, timeout=5.0, edge=True, account="acct_test", pause=0.0, batch_poll=0.0, n=0)
    a.update(kw)
    return types.SimpleNamespace(**a)


def _run_action(name, n, st, raw):
    rows = []
    for i in range(n):
        row = {"trial": i, "action": name, "environment": "test-mode", "settle_method": "poll-object-0s"}
        try:
            row.update(SA.ACTIONS[name](st, _args()))
        except RuntimeError as e:
            row.update({"ok": False, "error": str(e)})
        rows.append(row)
    M.append_rows(os.path.join(raw, f"stripe_{name}.csv"), rows)


def test_harness_rows_feed_er1_and_profiles(p2dirs):
    st = FakeStripe()
    for name in ("void", "refund", "transfer_reversal", "payout_cancel"):
        _run_action(name, 30, st, p2dirs.raw)
    df = pd.read_csv(p2dirs.raw / "stripe_transfer_reversal.csv")
    assert df["edge_over_reversal"].str.startswith("refused").all()
    assert er1_actions.run()["actions"] == ["void", "refund", "transfer_reversal", "payout_cancel"]
    t = pd.read_csv(p2dirs.tables / "er1_actions.csv").set_index("action")
    assert t.loc["void", "successes"] == 30 and t.loc["void", "cp_lower_95"] == pytest.approx(0.05 ** (1 / 30))
    assert "documented-only" in t.loc["payout_cancel", "note"]
    prof = profiles.load(write=False)
    assert prof.measured("card.void") and prof.measured("reversal")
    assert prof.provenance["card.void_success"]["n"] == 30


def test_async_refund_batches_feed_er1(p2dirs):
    st = FakeStripe()
    for name, pm in SA.BATCH.items():
        rows = SA.refund_batch(st, pm, _args(n=5))
        M.append_rows(os.path.join(p2dirs.raw, f"stripe_{name}.csv"), [{"action": name, **r} for r in rows])
    fail = pd.read_csv(p2dirs.raw / "stripe_refund_async_fail.csv")
    assert (fail["first_state"] == "succeeded").all() and (fail["final_state"] == "failed").all()
    assert fail["transitions"].str.contains("succeeded").all()
    ok = pd.read_csv(p2dirs.raw / "stripe_refund_async_ok.csv")
    assert (ok["final_state"] == "succeeded").all() and ok["ok"].all()
    er1_actions.run()
    t = pd.read_csv(p2dirs.tables / "er1_actions.csv").set_index("action")
    assert t.loc["refund_async_fail", "reported_then_failed"] == 5


def test_async_refund_timeout_is_recorded(p2dirs):
    st = FakeStripe()
    rows = SA.refund_batch(st, SA.PM_ASYNC_FAIL, _args(n=2, timeout=0.0))
    assert all(r["final_state"] == "timeout:succeeded" and not r["ok"] for r in rows)


def test_route_harness_feeds_er2(p2dirs):
    st = FakeStripe()
    rows = []
    for i in range(10):
        for arm in ("no_hold", "manual_hold"):
            rows.append({"trial": i, **SR.trial(st, "acct_test", arm)})
    M.append_rows(os.path.join(p2dirs.raw, "stripe_route.csv"), rows)
    v = er2_route.run()
    arms = pd.read_csv(p2dirs.tables / "er2_route_measured.csv").set_index("arm")
    assert arms.loc["manual_hold", "controllable"] == 10
    assert arms.loc["no_hold", "controllable"] == 0  # paid out, then reversed: balance negative
    assert arms["excluded_invalid"].sum() == 0
    assert pd.read_csv(p2dirs.raw / "stripe_route.csv")["top_up"].max() == 1000  # negative balance restored
    assert v["reversal_provenance"]["provenance"] == "measured"
    assert "H12_supported" in v


def test_base_watch_and_er3(p2dirs, monkeypatch):
    # watch(): each fake RPC returns the receipt after its own delay
    delays = {"u0": 0.05, "u1": 0.1, "u2": None}
    t0 = BO.time.time()

    def fake_rpc(url, method, params, timeout=10.0):
        d = delays[url]
        return {"ok": 1} if d is not None and BO.time.time() - t0 >= d else None

    monkeypatch.setattr(BO, "rpc", fake_rpc)
    monkeypatch.setattr(BO, "POLL", 0.01)
    seen = BO.watch(list(delays), "0xabc", t0, timeout=0.3)
    assert seen["u0"] is not None and seen["u1"] >= seen["u0"] and seen["u2"] is None

    # block_info(): the sealed block appears after a few tries on one RPC
    calls = {"n": 0}

    def late_block(url, method, params, timeout=10.0):
        if method == "eth_getTransactionReceipt":
            return {"blockNumber": "0x10", "status": "0x1"}
        calls["n"] += 1
        return {"timestamp": "0x64"} if calls["n"] >= 3 and url == "u1" else None

    monkeypatch.setattr(BO, "rpc", late_block)
    info = BO.block_info(["u0", "u1"], "0xabc", tries=5, wait=0.0)
    assert info["block"] == 16 and info["block_time"] == 100 and info["status"] == 1

    # E-R3 on a synthetic common-cause dataset: lateness must come out correlated.
    # Delays are scaled to the registered lateness threshold.
    t_late, _ = P2C.reg_value(P2C.registration(), "hypotheses.H10.parameters.t_late_s",
                              er3_correlation.T_LATE_PROVISIONAL)
    t_late = float(t_late)
    rng = np.random.default_rng(0)
    n = 400
    common = rng.random(n) < 0.08
    rows = []
    for k in range(n):
        r = {"trial": k, "tx": f"0x{k:04x}"}
        for i in range(4):
            d = 0.5 * t_late * np.exp(rng.normal(0, 0.3)) + (1.5 * t_late if common[k] else 0.0)
            r[f"rpc{i}_delay_s"] = d if rng.random() > 0.01 else None
        rows.append(r)
    M.append_rows(os.path.join(p2dirs.raw, "base_observers.csv"), rows)
    res = er3_correlation.run()
    assert not res["H10_rejected"] and res["pairs_excluding_0"] == 6
    q = pd.read_csv(p2dirs.tables / "er3_quorum.csv")
    assert (q["robust_LP_pairwise"] <= q["observed_quorum"] + 1e-9).all()
    assert (q["robust_LP_pairwise"] <= q["independent"] + 1e-9).all()
    assert os.path.exists(p2dirs.figures / "er3_log_delay_corr.png")
    # E-R4 now uses the measured scenario and the stablecoin gets the RPC observers
    sc = engine.correlation_scenarios()
    assert sc[0]["provenance"] == "measured" and sc[0]["rho"] > 0
    prof = profiles.load(write=False)
    assert prof.measured("stablecoin.observers")
    er4_models.run()
    t = pd.read_csv(p2dirs.tables / "er4_models.csv")
    st = t[t["rail"] == "stablecoin"]
    assert (st["N"] == 5).all() and (st["robust"] <= st["copula"] + 1e-9).all()
    assert er6_adversary.run()["rows"] > 0


def test_model_runners_without_measurements(p2dirs):
    with pytest.raises(P2C.Skip):
        er1_actions.run()
    with pytest.raises(P2C.Skip):
        er2_route.run()
    with pytest.raises(P2C.Skip):
        er3_correlation.run()
    assert engine.correlation_scenarios()[0]["provenance"] == "assumed"
    v = er5_escrow.run()
    assert set(v["H13_per_profile"]) == {"a2a_instant/f=0", "stablecoin/f=0", "stablecoin/f=1"}
    assert er7_certificate.run()["rows"] == 12
    assert e6_rails_v2.run()["rows"] > 0
    t = pd.read_csv(p2dirs.tables / "e6_rails_v2.csv")
    assert (t.loc[t["mode"].isin(["PRE", "no hold"]), ["independent", "domain", "copula", "robust"]] == 1.0).all().all()
    hold = t[(t["mode"] == "payout hold") & (t["rail"] == "card")]
    assert (hold["independent"] < 0.02).all()


def test_engine_models_order_and_robust_is_lowest():
    from meridian.rws.window import constant, lognormal

    mi = engine.custom_input("x", "ESCROW", ["a", "b", "c"], [lognormal(3, 0.6)] * 3, 6.0, constant(0.0),
                             constant(0.5), 1.0, seed=1, n_marg=20_000, n_slack=21)
    C = np.full((3, 3), 0.6)
    np.fill_diagonal(C, 1.0)
    ind = engine.guarantee(mi, 0, "independent")
    cop = engine.guarantee(mi, 0, "copula", corr=C, n_joint=50_000)
    rob = engine.guarantee(mi, 0, "robust", corr=C, n_joint=50_000)
    dom = engine.guarantee(mi, 0, "domain", gamma=0.05)
    assert rob <= cop + 1e-9 and cop < ind and dom == pytest.approx(0.95 * ind)
    g = engine.adversary_gap(mi, 1, seed=2, n_joint=50_000)
    assert g["L_f"] <= g["P_obl"] + 1e-9 <= g["upper"] + 2e-9


def test_parallel_trials_write_every_row_once(p2dirs):
    st = FakeStripe()
    out = os.path.join(p2dirs.raw, "stripe_void.csv")
    n = SA.run_trials("void", _args(n=40, workers=4, start=0), out, lambda: st)
    df = pd.read_csv(out)
    assert n == 40 and sorted(df["trial"]) == list(range(40)) and df["ok"].all() and (df["workers"] == 4).all()
    SA.run_trials("void", _args(n=5, workers=2, start=40), out, lambda: st)
    assert sorted(pd.read_csv(out)["trial"]) == list(range(45))


def test_rate_limited_attempts_are_retried_and_not_timed(monkeypatch):
    st = SA.StripeTest("sk" + "_test_dummy")
    calls = {"n": 0}

    def once(method, path, data, account):
        calls["n"] += 1
        if calls["n"] < 3:
            raise SA.RateLimited("rate_limit")
        return {"ok": True}

    monkeypatch.setattr(st, "_once", once)
    monkeypatch.setattr(SA.time, "sleep", lambda s: None)
    out, lat = st.timed("GET", "/x")
    assert out == {"ok": True} and calls["n"] == 3 and lat < 0.5


def test_collect_reads_every_setting_from_the_registration(monkeypatch):
    from experiments.measure import collect

    monkeypatch.setattr(collect, "require_registration", lambda pilot: None)
    r = collect.reg()["protocol"]
    assert len(r["base_sepolia"]["rpc_observers"]["urls"]) == 4
    assert r["base_sepolia"]["schedule"]["every_s"] == 1200
    st = r["stripe_test_mode"]
    assert st["void"]["n"] == 735 and st["transfer_reversal"]["edge_cases"] == 30 and st["workers"] == collect.WORKERS
    assert r["statuspage"]["observer_components"]


def test_base_resume_continues_from_existing_rows(p2dirs, monkeypatch, tmp_path):
    out = os.path.join(p2dirs.raw, "base_observers.csv")
    M.append_rows(out, [{"trial": i, "tx": f"0x{i}"} for i in range(3)])
    key = tmp_path / "k"
    key.write_text("0x" + "11" * 32)
    monkeypatch.setenv("MERIDIAN_X402_KEY_FILE", str(key))
    monkeypatch.setattr(BO, "require_registration", lambda pilot: str(p2dirs.raw))
    monkeypatch.setattr(BO, "rpcs_from_env", lambda: ["u0", "u1", "u2", "u3"])
    monkeypatch.setattr(BO, "wait_for_gas", lambda a, u: None)
    monkeypatch.setattr(BO, "build_transfer", lambda a, u: b"\x01")
    sent = []
    monkeypatch.setattr(BO, "rpc", lambda u, m, p, timeout=10.0: sent.append(m) or "0xhash")
    monkeypatch.setattr(BO, "watch", lambda urls, h, t0, timeout: {**{u: 0.4 for u in urls},
                                                                   **{f"errors:{u}": 0 for u in urls}})
    monkeypatch.setattr(BO, "block_info", lambda urls, h: {"block": 1})
    monkeypatch.setattr(BO.time, "sleep", lambda s: None)
    hb = tmp_path / "hb.json"
    assert BO.main(["--n", "5", "--pause", "0", "--resume", "--heartbeat", str(hb)]) == 0
    df = pd.read_csv(out)
    assert list(df["trial"]) == [0, 1, 2, 3, 4] and sent.count("eth_sendRawTransaction") == 2
    assert json.loads(hb.read_text())["finished"]
    assert BO.main(["--n", "5", "--pause", "0", "--resume"]) == 0 and len(pd.read_csv(out)) == 5


def test_monitor_resume_keeps_end_time_and_coverage(p2dirs, monkeypatch):
    from experiments.measure import monitor as MON

    monkeypatch.setattr(MON, "require_registration", lambda pilot: str(p2dirs.raw))
    monkeypatch.setattr(MON, "endpoints", lambda: [("base_rpc0", "rpc", "u")])
    monkeypatch.setattr(MON, "run_round", lambda eps, timeout: [{"round_utc": M.utc(), "endpoint": "base_rpc0",
                                                                 "up": True, "latency_s": 0.1}])
    clock = {"t": 1_000_000.0}
    monkeypatch.setattr(MON.time, "time", lambda: clock["t"])
    monkeypatch.setattr(MON.time, "sleep", lambda s: clock.__setitem__("t", clock["t"] + 61))
    assert MON.main(["--hours", "0.05", "--interval", "60"]) == 0          # 180 s: 3 rounds
    sched = json.load(open(p2dirs.raw / "monitor_schedule.json"))
    clock["t"] = 1_000_000.0 + 120                                          # restart before the end
    assert MON.main(["--hours", "99", "--interval", "60", "--resume"]) == 0
    again = json.load(open(p2dirs.raw / "monitor_schedule.json"))
    assert again["until_epoch"] == sched["until_epoch"] and len(again["restarts_utc"]) == 1
    m = pd.DataFrame({"round_utc": pd.date_range("2026-10-12", periods=100, freq="62s").astype(str).tolist() +
                      pd.date_range("2026-10-12 03:00", periods=50, freq="62s").astype(str).tolist(),
                      "endpoint": "base_rpc0", "up": True})
    cov = er3_correlation.monitor_coverage(m)
    assert 0.4 < cov["coverage"] < 0.8 and cov["longest_gap_s"] > 3600


def test_collect_dispatches_every_documented_command(monkeypatch):
    from experiments.measure import collect

    called = []
    monkeypatch.setattr(collect, "run_foreground", lambda job: called.append(job) or 0)
    monkeypatch.setattr(collect, "status", lambda: called.append("status") or 0)
    assert collect.main(["run-base"]) == 0 and collect.main(["run-monitor"]) == 0 and collect.main(["status"]) == 0
    assert called == ["base", "monitor", "status"]
    assert collect.main(["nonsense"]) == 2
    for line in collect.__doc__.splitlines():
        if "collect " in line:
            cmd = line.split("collect ")[1].split()[0]
            assert cmd in ("stripe", "background", "statuspage", "estimate", "status", "run-base", "run-monitor")
