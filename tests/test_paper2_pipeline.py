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
from experiments.paper2 import run as P2RUN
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
    # the exploratory log-delay table is separate, labelled, and does not enter the verdict
    ld = pd.read_csv(p2dirs.tables / "er3_logdelay_pairs.csv")
    assert len(ld) == 6 and (ld["status"] == er3_correlation.EXPLORATORY).all()
    assert ((ld["ci95_low"] <= ld["pearson_log_delay"]) & (ld["pearson_log_delay"] <= ld["ci95_high"])).all()
    assert (ld["n_both"] > 300).all() and (ld["pearson_log_delay"] > 0.5).all()
    reg_cols = ["pair", "phi_lateness", "ci95_low", "ci95_high", "excludes_0"]
    assert list(pd.read_csv(p2dirs.tables / "er3_lateness_pairs.csv").columns) == reg_cols
    j = json.load(open(p2dirs.derived / "er3_correlation.json"))
    assert len(j["log_delay_pairs"]) == 6 and j["H10_rejected"] is False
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
    # main table: one row per rail, mode and f; measured observers keep every model, assumed ones only the
    # independent value; the registered columns are all still there and the full grid is in the supplement
    assert len(t) == 12 and not t.duplicated(["rail", "mode", "f"]).any()
    assert (st["observers_provenance"] == "measured").all() and st[list(engine.MODELS)].notna().all().all()
    card = t[t["rail"] == "card"]
    assert (card["observers_provenance"] == "assumed").all() and card[["domain", "copula", "robust"]].isna().all().all()
    grid = pd.read_csv(p2dirs.tables / "supplement" / "er4_models_grid.csv")
    assert {"observers", "observers_provenance", "independent", "domain", "copula", "robust", "N_min_robust",
            "scenario"} <= set(grid.columns)
    assert grid[["independent", "domain", "copula", "robust"]].notna().all().all()
    assert (p2dirs.tables / "supplement" / "er4_models_grid.md").exists()
    assert not (p2dirs.tables / "er4_models_grid.csv").exists()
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
    res = e6_rails_v2.run()
    assert res["rows"] > res["main_rows"] > 0  # two assumed scenarios: the grid is twice the main table
    models = ["independent", "domain", "copula", "robust"]
    grid = pd.read_csv(p2dirs.tables / "supplement" / "e6_rails_v2_grid.csv")
    assert (grid.loc[grid["mode"].isin(["PRE", "no hold"]), models] == 1.0).all().all()
    assert res["rows"] == len(grid) and set(grid["scenario"]) == {s["label"] for s in engine.ASSUMED_SCENARIOS}
    t = pd.read_csv(p2dirs.tables / "e6_rails_v2.csv")
    assert not t.duplicated(["rail", "class", "mode", "f", "detail"]).any() and len(t) == res["main_rows"]
    assert set(t["observers_provenance"]) == {"assumed", "structural"}
    assert (t.loc[t["mode"].isin(["PRE", "no hold"]), "independent"] == 1.0).all()
    assert t.loc[t["observers_provenance"] == "assumed", ["domain", "copula", "robust"]].isna().all().all()
    assert set(models + ["rail", "class", "mode", "f", "scenario", "detail"]) <= set(t.columns)
    hold = t[(t["mode"] == "payout hold") & (t["rail"] == "card")]
    assert (hold["independent"] < 0.02).all()
    er4_models.run()
    g4 = pd.read_csv(p2dirs.tables / "supplement" / "er4_models_grid.csv")
    main4 = pd.read_csv(p2dirs.tables / "er4_models.csv")
    assert (g4["observers_provenance"] == "assumed").all() and len(g4) == 2 * len(main4)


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
            assert cmd in ("stripe", "background", "statuspage", "estimate", "status", "run-base", "run-monitor",
                           "closed-loop", "observers")


def _async_rows(name, first, final, settles):
    return [{"action": name, "trial": i, "first_state": first, "final_state": fin, "settle_s": st,
             "ok": fin == "succeeded", "latency_s": 1.0 + i / 100, "settle_method": "poll-refund-list-5.0s"}
            for i, (fin, st) in enumerate(settles) if fin is not None]


def test_finality_horizon_and_provisional_success_from_async_files(p2dirs):
    ok_rows = _async_rows("refund_async_ok", "pending", "succeeded", [("succeeded", 100.0 + 10 * i) for i in range(10)])
    fail_rows = _async_rows("refund_async_fail", "succeeded", "failed", [("failed", 120.0 + i) for i in range(9)])
    fail_rows.append({"action": "refund_async_fail", "trial": 9, "first_state": "succeeded",
                      "final_state": "timeout:succeeded", "settle_s": 900.0, "ok": False, "latency_s": 1.1,
                      "settle_method": "poll-refund-list-5.0s"})
    M.append_rows(os.path.join(p2dirs.raw, "stripe_refund_async_ok.csv"), ok_rows)
    M.append_rows(os.path.join(p2dirs.raw, "stripe_refund_async_fail.csv"), fail_rows)
    _run_action("void", 5, FakeStripe(), p2dirs.raw)
    er1_actions.run()
    t = pd.read_csv(p2dirs.tables / "er1_actions.csv").set_index("action")
    # registered columns are still there
    assert {"n", "successes", "rate", "cp_lower_95", "latency_p50_s", "settle_p50_s", "settle_p90_s", "final_states",
            "reported_then_failed"} <= set(t.columns)
    ok = t.loc["refund_async_ok"]
    assert ok["finality_horizon_p50_s"] == pytest.approx(145.0) and ok["finality_horizon_max_s"] == pytest.approx(190.0)
    assert ok["finality_horizon_p90_s"] == pytest.approx(np.quantile(100.0 + 10 * np.arange(10), 0.9))
    assert ok["finality_horizon_s"].startswith("p50 145.0 / p90 181.0 / max 190.0")
    assert ok["provisional_success_then_failed"] == 0 and pd.isna(ok["provisional_success_then_failed_rate"])
    fail = t.loc["refund_async_fail"]
    # the timed-out refund never reached finality: counted apart, not in the quantiles
    assert fail["finality_horizon_max_s"] == pytest.approx(128.0) and fail["finality_timeouts"] == 1
    assert fail["provisional_success_then_failed"] == 9
    assert fail["provisional_success_then_failed_rate"] == pytest.approx(0.9)
    assert pd.isna(t.loc["void", "finality_horizon_s"])
    j = json.load(open(p2dirs.derived / "er1_actions.json"))
    assert j["refund_async_ok"]["finality_horizon_s"] == {"p50": pytest.approx(145.0), "p90": pytest.approx(181.0),
                                                          "max": 190.0}
    assert j["refund_async_fail"]["provisional_success_then_failed"] == {"count": 9, "rate": pytest.approx(0.9),
                                                                         "provisional_successes": 10}
    assert j["void"]["finality_horizon_s"] is None
    # keys read by other code are all kept
    assert {"n", "successes", "latency", "settle", "final_states"} <= set(j["refund_async_ok"])


def test_finality_from_the_harness_rows(p2dirs):
    st = FakeStripe()
    for name, pm in SA.BATCH.items():
        rows = SA.refund_batch(st, pm, _args(n=5))
        M.append_rows(os.path.join(p2dirs.raw, f"stripe_{name}.csv"), [{"action": name, **r} for r in rows])
    er1_actions.run()
    j = json.load(open(p2dirs.derived / "er1_actions.json"))
    for name in ("refund_async_ok", "refund_async_fail"):
        h = j[name]["finality_horizon_s"]
        assert set(h) == {"p50", "p90", "max"} and h["p50"] <= h["p90"] <= h["max"]
    assert j["refund_async_fail"]["provisional_success_then_failed"]["count"] == 5


def test_er5_exploratory_baselines_leave_h13_untouched(p2dirs):
    v = er5_escrow.run()
    assert v["H13_supported"] and set(v["H13_per_profile"]) == {"a2a_instant/f=0", "stablecoin/f=0", "stablecoin/f=1"}
    reg = pd.read_csv(p2dirs.tables / "er5_escrow.csv")
    assert len(reg) == 12 and set(reg["kappa"]) == {0.2, 2.0, 20.0, 200.0}  # amounts x 0.002, registered rows only
    fr = pd.read_csv(p2dirs.tables / "er5_escrow_friction.csv")
    assert set(fr["phi_per_hour"]) == {0.005, 0.02, 0.1} and (fr["status"] == er5_escrow.EXPLORATORY).all()
    base = fr[fr["phi_per_hour"] == 0.02].reset_index(drop=True)
    # at the registered friction the sweep reproduces the registered table
    assert np.allclose(base["w_star_s"], reg["w_star_s"]) and np.allclose(base["cost_600"], reg["cost_600"])
    doc = pd.read_csv(p2dirs.tables / "er5_escrow_documented.csv")
    assert (doc["status"] == er5_escrow.EXPLORATORY).all() and set(doc["phi_per_hour"]) == {0.02}
    assert set(doc["delay_s"]) == {1800.0, 172_800.0, 259_200.0, 604_800.0, 1_209_600.0, 2_678_400.0}
    assert (doc["cost_saving"] > 0).all() and (doc["cost_baseline"] > doc["cost_w_star"]).all()
    assert all(d["source"].startswith("https://docs.stripe.com/") for d in er5_escrow.DOCUMENTED)
    assert er5_escrow.READ_ON in open(p2dirs.tables / "er5_escrow_documented.md").read()
    full = pd.read_csv(p2dirs.tables / "supplement" / "er5_escrow_documented_phi.csv")
    assert set(full["phi_per_hour"]) == {0.005, 0.02, 0.1} and len(full) == 3 * len(doc)
    # higher friction shortens the T4 window
    one = fr[(fr["rail"] == "stablecoin") & (fr["f"] == 0) & (fr["amount"] == 100.0)]
    w = one.set_index("phi_per_hour")["w_star_s"]
    assert w[0.1] <= w[0.02] <= w[0.005] and w[0.1] < w[0.005]


def test_write_table_supplement_and_manifest_hash_subfolders(p2dirs, monkeypatch, tmp_path):
    out = tmp_path / "p2"
    monkeypatch.setattr(P2C, "P2", str(out))
    monkeypatch.setattr(P2C, "RAW", str(p2dirs.raw))
    (p2dirs.raw / "sub" / "deeper").mkdir(parents=True)
    (p2dirs.raw / "top.csv").write_text("a\n1\n")
    (p2dirs.raw / "sub" / "deeper" / "x.json").write_text("{}")
    out.mkdir()
    df = pd.DataFrame({"a": [1, 2]})
    main = P2C.write_table("t_main", df, "main")
    supp = P2C.write_table("t_supp", df, "supplement", supplement=True)
    assert os.path.dirname(main) == str(p2dirs.tables) and os.path.dirname(supp) == str(p2dirs.tables / "supplement")
    assert (p2dirs.tables / "supplement" / "t_supp.csv").exists() and not (p2dirs.tables / "t_supp.csv").exists()
    P2C.write_json("j", {"k": 1})
    path = P2C.manifest({"step": {"state": "ok"}})
    files = {os.path.basename(os.path.dirname(e["path"])) + "/" + os.path.basename(e["path"]): e["sha256"]
             for e in json.load(open(path))["files"]}
    assert files["supplement/t_supp.md"] == P2C.file_sha256(supp)
    assert files["supplement/t_supp.csv"] == P2C.file_sha256(str(p2dirs.tables / "supplement" / "t_supp.csv"))
    assert files["deeper/x.json"] == P2C.file_sha256(str(p2dirs.raw / "sub" / "deeper" / "x.json"))
    assert {"raw/top.csv", "tables/t_main.md", "derived/j.json"} <= set(files)


def test_report_lists_supplement_by_name_and_clean_removes_subfolders(p2dirs, monkeypatch, tmp_path):
    out = tmp_path / "p2"
    out.mkdir()
    for name, val in (("P2", str(out)), ("TABLES", str(p2dirs.tables)), ("FIGURES", str(p2dirs.figures)),
                      ("DERIVED", str(p2dirs.derived))):
        monkeypatch.setattr(P2RUN, name, val)
    P2C.write_table("e_main", pd.DataFrame({"a": [1]}), "main table title")
    P2C.write_table("e_grid", pd.DataFrame({"zzz_col": [7]}), "grid title", supplement=True)
    text = open(P2RUN.report({"er1_actions": {"state": "ok", "result": {}}})).read()
    assert "main table title" in text and "`e_grid`" in text and "zzz_col" not in text
    P2RUN.clean_outputs()
    assert not os.path.exists(p2dirs.tables / "e_main.md")
    assert not os.path.exists(p2dirs.tables / "supplement" / "e_grid.md")


def test_er2_certified_rows_are_exploratory_and_leave_the_registered_output_unchanged(p2dirs):
    st = FakeStripe()
    rows = [{"trial": i, **SR.trial(st, "acct_test", arm)} for i in range(10) for arm in ("no_hold", "manual_hold")]
    M.append_rows(os.path.join(p2dirs.raw, "stripe_route.csv"), rows)
    registered = ("er2_route_measured.csv", "er2_route_measured.md", "er2_route_hold.csv", "er2_route_hold.md")

    def snapshot():
        reg = {fn: (p2dirs.tables / fn).read_bytes() for fn in registered}
        return reg, json.load(open(p2dirs.derived / "er2_route.json"))

    verdict = er2_route.run()
    before, doc_before = snapshot()
    assert set(doc_before) == {"measured", "verdict", "exploratory_certified"}
    assert verdict == doc_before["verdict"]  # the registered verdict is returned and stored unchanged
    only_route = pd.read_csv(p2dirs.tables / "er2_route_certified.csv")
    assert set(only_route["evidence"]) == {"route-only", "hypothetical 299"}
    assert (only_route.loc[only_route["evidence"] == "route-only", ["plan", "reason"]]
            == ["REJECT", "evidence-limited"]).all().all()  # n = 10 cannot certify 0.99

    _run_action("transfer_reversal", 40, st, p2dirs.raw)  # a second source must not move the registered rows
    assert er2_route.run() == verdict
    after, doc_after = snapshot()
    assert after == before
    assert doc_after["measured"] == doc_before["measured"] and doc_after["verdict"] == doc_before["verdict"]
    t = pd.read_csv(p2dirs.tables / "er2_route_certified.csv")
    assert set(t["evidence"]) == {"route-only", "transfer-reversal-only", "pooled", "hypothetical 299"}
    assert (t["label"] == "exploratory (Amendment 2)").all()
    assert doc_after["exploratory_certified"]["label"] == "exploratory (Amendment 2)"
    assert "exploratory (Amendment 2)" in (p2dirs.tables / "er2_route_certified.md").read_text()
    used = json.load(open(p2dirs.derived / "profiles_used.json"))["provenance"]
    assert used["reversal"]["source"].endswith("stripe_route.csv") and used["reversal"]["n"] == 10
    assert used["reversal_evidence.transfer-reversal-only"]["n"] == 40


def test_closed_loop_command_runs_the_registered_arms(monkeypatch, tmp_path):
    from experiments.measure import collect

    monkeypatch.setattr(collect, "require_registration", lambda pilot: None)
    monkeypatch.setattr(collect, "P2_RAW", str(tmp_path))
    calls = []
    monkeypatch.setattr(collect, "_run", lambda args, log: calls.append(args) or 0)
    assert collect.closed_loop("acct_A", "acct_B") == 0
    arms = [c[c.index("--arm") + 1] for c in calls]
    assert arms == ["meridian", "no_hold", "benign"]
    n = {c[c.index("--arm") + 1]: int(c[c.index("--n") + 1]) for c in calls}
    w = {c[c.index("--arm") + 1]: int(c[c.index("--workers") + 1]) for c in calls}
    assert n == {"meridian": 299, "no_hold": 50, "benign": 299} and w == {"meridian": 4, "no_hold": 1, "benign": 4}
    assert all("--resume" not in c for c in calls)
    # a finished arm is skipped and a partly written one is resumed
    (tmp_path / "stripe_closed_loop_meridian.csv").write_text("trial\n" + "".join(f"{i}\n" for i in range(299)))
    (tmp_path / "stripe_closed_loop_no_hold.csv").write_text("trial\n0\n1\n")
    calls.clear()
    assert collect.closed_loop("acct_A", "acct_B") == 0
    assert [c[c.index("--arm") + 1] for c in calls] == ["no_hold", "benign"] and "--resume" in calls[0]


def test_closed_loop_stops_at_the_first_failing_arm(monkeypatch, tmp_path):
    from experiments.measure import collect

    monkeypatch.setattr(collect, "require_registration", lambda pilot: None)
    monkeypatch.setattr(collect, "P2_RAW", str(tmp_path))
    seen = []
    monkeypatch.setattr(collect, "_run", lambda args, log: seen.append(args) or 1)
    assert collect.closed_loop("a", "b") == 1 and len(seen) == 1


def test_observers_plan_prints_the_registered_commands(monkeypatch, capsys):
    from experiments.measure import collect

    monkeypatch.setattr(collect, "require_registration", lambda pilot: None)
    assert collect.observers_plan() == 0
    out = capsys.readouterr().out
    assert "--n 500" in out and "observe --role events" in out and "observe --role objects" in out
    assert out.index("stripe_observers observe --role events") < out.index("stripe_observers produce")
