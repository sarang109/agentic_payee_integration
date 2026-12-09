"""E-R8 harness (Paper 2, E-R8) on a fake Stripe transport with a simulated clock: a full trial per arm through
the real observers, the undo loop and the Stripe adapter; suppressed and silent observers; a refused reversal and the
refund fallback; idempotent restart; the guards and the CSV schema. Nothing touches the network or sleeps."""

import csv
import json
import os
import threading

import pandas as pd
import pytest

from experiments import measure as M
from experiments import prereg
from experiments.measure import stripe_closed_loop as CL
from meridian.core.keys import KeyPair
from meridian.rws.observers import HttpResponse, Report

SK = "sk" + "_"      # dummy keys are built by concatenation so the release secret scan stays clean
KEY = SK + "test_unit"
T0 = 1_700_000_000.0


class Clock:
    def __init__(self, t=T0):
        self.t, self._lock = t, threading.Lock()

    def __call__(self):
        return self.t

    def sleep(self, dt):
        assert dt >= 0
        with self._lock:
            self.t += dt


class Crash(BaseException):
    """A process death: not caught by the harness."""


class FakeStripe:
    """The slice of the Stripe API the harness uses: idempotent charges, transfers, reversals and payouts, balances
    per account (a reversal may leave a connected account negative, as the platform covers it), the Events list with a
    delay, refunds and the PaymentIntent a refund is checked on. ``made`` counts every object really created."""

    def __init__(self, clock, event_lag_s=3.0):
        self.clock, self.event_lag_s = clock, event_lag_s
        self.n, self.idem, self.made = 0, {}, {"charge": 0, "transfer": 0, "reversal": 0, "payout": 0, "refund": 0}
        self.pis, self.transfers, self.payouts, self.refunds, self.events, self.intervals = {}, {}, {}, {}, [], {}
        self.balance = {None: 0}
        self.reversals = {}               # transfer id -> the reversals made on it
        self.reversal_error = None        # an error code every reversal answers with
        self.events_off = False           # the Events API never lists the transfer
        self.hook = None
        self.calls = []
        self.lock = threading.RLock()

    def _id(self, p):
        self.n += 1
        return f"{p}_{self.n:07d}ABC"

    @staticmethod
    def _ok(obj):
        return HttpResponse(200, json.dumps(obj).encode())

    @staticmethod
    def _err(code, status=400):
        return HttpResponse(status, json.dumps({"error": {"code": code}}).encode())

    def request(self, method, url, *, headers=None, params=None, data=None, json=None, auth=None, timeout=30.0):
        with self.lock:
            path = url.split("/v1", 1)[1]
            d = dict(data or params or {})
            acct = (headers or {}).get("Stripe-Account")
            self.calls.append((method, path, acct, auth))
            if self.hook:
                self.hook(method, path)
            key = (headers or {}).get("Idempotency-Key")
            if key and key in self.idem:
                return HttpResponse(200, self.idem[key], {"idempotent-replayed": "true"})
            out = self._route(method, path, d, acct)
            if key and out.status < 400:
                self.idem[key] = out.body
            return out

    def _route(self, method, path, d, acct):
        parts = path.strip("/").split("/")
        now = self.clock()
        if path == "/payment_intents":
            self.made["charge"] += 1
            pid = self._id("pi")
            self.pis[pid] = {"amount": int(d["amount"]), "pm": d["payment_method"]}
            return self._ok({"id": pid, "status": "succeeded", "latest_charge": "ch_" + pid})
        if parts[0] == "payment_intents" and len(parts) == 2:
            pi = self.pis[parts[1]]
            refunded = sum(r["amount"] for r in self.refunds.values() if r["pi"] == parts[1])
            return self._ok({"id": parts[1], "latest_charge": {"amount": pi["amount"], "amount_refunded": refunded}})
        if path == "/transfers" and method == "POST":
            self.made["transfer"] += 1
            tid = self._id("tr")
            amt = int(d["amount"])
            meta = {k[9:-1]: v for k, v in d.items() if k.startswith("metadata[")}
            tr = {"id": tid, "object": "transfer", "amount": amt, "amount_reversed": 0, "destination": d["destination"],
                  "metadata": meta}
            self.transfers[tid] = tr
            self.balance[d["destination"]] = self.balance.get(d["destination"], 0) + amt
            self.events.append({"id": self._id("evt"), "type": "transfer.created", "created": int(now),
                                "visible": now + self.event_lag_s, "data": {"object": dict(tr)}})
            return self._ok(tr)
        if parts[0] == "transfers" and len(parts) == 2:
            return self._ok(self.transfers[parts[1]])
        if parts[0] == "transfers" and parts[2] == "reversals" and method == "GET":
            return self._ok({"data": list(reversed(self.reversals.get(parts[1], []))), "has_more": False})
        if parts[0] == "transfers" and parts[2] == "reversals":
            tr = self.transfers[parts[1]]
            amt = int(d["amount"])
            if self.reversal_error:
                return self._err(self.reversal_error)
            if amt > tr["amount"] - tr["amount_reversed"]:
                return self._err("amount_too_large")
            self.made["reversal"] += 1
            tr["amount_reversed"] += amt
            self.balance[tr["destination"]] -= amt
            rev = {"id": self._id("trr"), "amount": amt}
            self.reversals.setdefault(parts[1], []).append(rev)
            return self._ok(rev)
        if path == "/payouts" and method == "POST":
            amt = int(d["amount"])
            if self.balance.get(acct, 0) < amt:
                return self._err("balance_insufficient")
            self.made["payout"] += 1
            self.balance[acct] -= amt
            pid = self._id("po")
            self.payouts[pid] = {"id": pid, "status": "pending"}
            return self._ok(self.payouts[pid])
        if parts[0] == "payouts" and len(parts) == 2:
            return self._ok(self.payouts[parts[1]])
        if path == "/balance":
            return self._ok({"available": [{"currency": "usd", "amount": self.balance.get(acct, 0)}],
                             "pending": []})
        if parts[0] == "accounts" and method == "GET":
            return self._ok({"id": parts[1], "settings": {"payouts": {"schedule": {
                "interval": self.intervals.get(parts[1], "manual")}}}})
        if parts[0] == "accounts":
            self.intervals[parts[1]] = d["settings[payouts][schedule][interval]"]
            return self._ok({"id": parts[1]})
        if path == "/refunds" and method == "POST":
            self.made["refund"] += 1
            rid = self._id("re")
            pi = d["payment_intent"]
            self.refunds[rid] = {"id": rid, "pi": pi, "amount": self.pis[pi]["amount"], "status": "succeeded"}
            return self._ok(self.refunds[rid])
        if parts[0] == "refunds" and len(parts) == 2:
            return self._ok(self.refunds[parts[1]])
        if path == "/events":
            if self.events_off:
                return self._ok({"data": [], "has_more": False})
            want = d.get("types[]", [])
            lo = int(d.get("created[gte]", 0))
            data = [e for e in reversed(self.events)
                    if e["visible"] <= now and e["created"] >= lo and (not want or e["type"] in want)]
            return self._ok({"data": [{k: v for k, v in e.items() if k != "visible"} for e in data][:int(d["limit"])],
                             "has_more": False})
        raise AssertionError(path)


A, B = "acct_A0000111", "acct_B0000222"


def make(event_lag_s=3.0, **env_kw):
    clock = Clock()
    fake = FakeStripe(clock, event_lag_s)
    reversal, refund = CL.undo_actions()
    env = CL.Env(A, B, reversal, refund, KeyPair.from_seed(b"closed-loop-test"), clock, clock.sleep, **env_kw)

    def client():
        return CL.ClosedLoopStripe(KEY, fake, clock=clock, sleep=clock.sleep)

    return env, fake, client, clock


def trial(arm, i=0, **kw):
    env, fake, client, clock = make(**kw)
    return CL.run_trial(env, client(), arm, i, "r1"), fake, clock


def no_ids(row):
    text = " ".join(str(v) for v in row.values())
    return not CL._ID.search(text)


# ------------------------------------------------------------------ one trial per arm

def test_meridian_arm_detects_the_diversion_and_gets_the_money_back():
    row, fake, _ = trial("meridian")
    assert row["error"] == "" and row["diverted"] is True and row["retry"] is False
    assert row["detected"] is True and row["status"] == "undone"
    assert row["first_actionable_source"] == "object-poll" and row["first_actionable_ms"] == 0
    assert row["events_report_ms"] == 3000 and row["object_report_ms"] == 0       # the Events API lists it 3 s later
    assert row["action"] == "transfer_reversal" and row["provisional_state"] == "reversed"
    assert row["final_state"] == "reversed" and row["fallback_used"] is False
    assert row["reversed_amount"] == CL.AMOUNT and row["payout_state"] == ""
    assert row["balance_ok"] is True and row["undone_final"] is True and row["false_action"] == ""
    assert row["b_balance_before"] == row["b_balance_after"] == 0 and row["b_restored"] is True
    assert fake.made["reversal"] == 1 and fake.made["payout"] == 0
    for c in ("transfer_ms", "decision_ms", "action_ms", "action_latency_ms", "finality_ms"):
        assert isinstance(row[c], int)
    assert row["decision_ms"] >= row["first_actionable_ms"] >= row["transfer_ms"]
    assert no_ids(row) and row["payment"] != "" and len(row["payment"]) == 12


def test_no_hold_arm_cannot_recover_the_funds_that_left_with_the_payout():
    row, fake, _ = trial("no_hold")
    assert row["payout_state"] == "pending" and row["payout_final_state"] == "pending"
    assert row["status"] == "undone"                      # the API accepted the reversal ...
    assert row["reversed_amount"] == CL.AMOUNT
    assert row["balance_ok"] is False and row["undone_final"] is False      # ... but the money is out
    assert row["b_balance_after"] == -CL.AMOUNT and row["b_restored"] is False
    assert fake.made["payout"] == 1 and no_ids(row)


def test_no_hold_trials_top_up_account_b_so_the_next_payout_runs():
    env, fake, client, _ = make()
    st = client()
    rows = [CL.run_trial(env, st, "no_hold", i, "r1") for i in range(3)]
    assert [r["payout_state"] for r in rows] == ["pending"] * 3 and all(r["error"] == "" for r in rows)
    assert fake.made["payout"] == 3


def test_benign_payment_is_observed_and_never_acted_on():
    row, fake, _ = trial("benign")
    assert row["status"] == "no_action" and row["detected"] is False and row["false_action"] is False
    assert row["events_report_ms"] == 3000 and row["object_report_ms"] == 0       # both observers saw it
    assert row["reversed_amount"] == 0 and row["undone_final"] == "" and row["injected"] is False
    assert fake.made["reversal"] == 0 and fake.made["refund"] == 0 and row["error"] == ""


def test_a_report_that_matches_the_manifest_is_not_actionable_and_one_that_differs_is():
    env, fake, client, clock = make()
    st = client()
    pi = st.fund(1000, {}, "g", "k1")
    tr = st.move(B, 1000, pi["charge"], "g", {}, "k2")
    rec = CL.Recorder(st)
    assert rec.destination(Report(0.0, "x", "p", "state", {"path": f"/transfers/{tr['id']}"})) is None   # not read yet
    rec.get(f"/transfers/{tr['id']}")
    assert rec.destination(Report(0.0, "x", "p", "state", {"path": f"/transfers/{tr['id']}"})) == B
    clock.sleep(10)
    rec.get("/events", {"limit": 10})
    assert rec.destination(Report(0.0, "x", "p", "transfer.created", {"object_id": tr["id"]})) == B


# ------------------------------------------------------------------ observers

def test_second_observer_detects_the_diversion_when_the_first_is_suppressed():
    row, fake, _ = trial("meridian", suppress=("object-poll",))
    assert row["first_actionable_source"] == "events-poll" and row["first_actionable_ms"] == 3000
    assert row["object_report_ms"] == "" and row["status"] == "undone" and row["undone_final"] is True
    assert row["suppressed"] == "object-poll" and fake.made["reversal"] == 1


def test_an_observer_that_never_reports_leaves_the_trial_unresolved_and_recorded():
    env, fake, client, clock = make(observe_timeout_s=30.0, suppress=("object-poll",))
    fake.events_off = True                          # the only unsuppressed observer is silent
    row = CL.run_trial(env, client(), "meridian", 0, "r1")
    assert row["status"] == "unresolved" and row["detected"] is False and row["undone_final"] is False
    assert "no actionable report within 30 s" in row["error"] and row["reversed_amount"] == 0
    assert row["diverted"] is True and row["retry"] is False                       # money moved: counts as a failure
    assert fake.made["reversal"] == 0 and clock.t - T0 >= 30.0


def test_both_observers_suppressed_is_never_acted_on():
    row, fake, _ = trial("meridian", suppress=("object-poll", "events-poll"), observe_timeout_s=10.0)
    assert row["status"] == "unresolved" and fake.made["reversal"] == 0


# ------------------------------------------------------------------ the action fails

def test_a_refused_reversal_is_recorded_as_not_undone():
    env, fake, client, _ = make()
    fake.reversal_error = "balance_insufficient"
    row = CL.run_trial(env, client(), "meridian", 0, "r1")
    assert row["status"] == "not_undone" and row["final_state"] == "refused" and row["provisional_state"] == "refused"
    assert row["balance_ok"] is False and row["undone_final"] is False and row["fallback_used"] is False
    assert row["reversed_amount"] == 0 and row["error"] == ""


def test_refund_fallback_is_followed_for_145_seconds_after_a_refused_reversal():
    env, fake, client, clock = make(refund_fallback=True)
    fake.reversal_error = "balance_insufficient"
    row = CL.run_trial(env, client(), "meridian", 0, "r1")
    assert row["fallback_used"] is True and row["fallback_action"] == "refund" and fake.made["refund"] == 1
    assert row["status"] == "undone" and row["balance_ok"] is True and row["undone_final"] is True
    assert "refund@" in row["transitions"] and "transfer_reversal@" in row["transitions"]
    assert row["finality_ms"] - row["action_ms"] >= 145_000          # the refund's provisional success waits out 145 s
    assert CL.undo_actions()[1].finality_horizon_s == 145.0


def test_an_api_error_after_the_diversion_is_recorded_as_an_error_not_a_retry():
    env, fake, client, _ = make()

    def hook(method, path):
        if path.endswith("/reversals"):
            raise RuntimeError("connection reset by tr_0000009ABC")

    fake.hook = hook
    row = CL.run_trial(env, client(), "meridian", 0, "r1")
    assert row["status"] == "unresolved" and row["diverted"] is True and row["retry"] is False
    assert "connection reset" in row["error"] and "tr_...0009ABC"[-6:] in row["error"] and no_ids(row)
    assert "tr_0000009ABC" not in row["error"]


def test_a_setup_error_before_any_transfer_is_marked_for_retry():
    env, fake, client, _ = make()

    def hook(method, path):
        if path == "/transfers":
            raise RuntimeError("boom")

    fake.hook = hook
    row = CL.run_trial(env, client(), "meridian", 0, "r1")
    assert row["diverted"] is False and row["retry"] is True and row["error"] == "boom"


# ------------------------------------------------------------------ arms: rows, resume, idempotent restart

def read(path):
    with open(path, newline="") as fh:
        return list(csv.DictReader(fh))


def test_csv_schema_and_one_row_per_trial(tmp_path):
    env, fake, client, _ = make()
    out = str(tmp_path / "a.csv")
    assert CL.run_arm(env, client, "meridian", 3, out, pause_s=0.0, run_id="r1") == 3
    rows = read(out)
    assert list(rows[0]) == list(CL.COLUMNS) and [int(r["trial"]) for r in rows] == [0, 1, 2]
    df = pd.read_csv(out)
    assert df["undone_final"].all() and (df["arm"] == "meridian").all() and df["run_id"].eq("r1").all()
    assert open(out).read().count("pi_") == 0 and open(out).read().count("tr_") == 0


def test_resume_continues_from_the_rows_written_without_acting_twice(tmp_path):
    env, fake, client, _ = make()
    out = str(tmp_path / "a.csv")
    CL.run_arm(env, client, "meridian", 2, out, pause_s=0.0)
    before = dict(fake.made)
    assert CL.run_arm(env, client, "meridian", 2, out, resume=True, pause_s=0.0) == 0
    assert fake.made == before                                    # nothing to do: no charge, no reversal
    assert CL.run_arm(env, client, "meridian", 4, out, resume=True, pause_s=0.0) == 2
    assert fake.made["transfer"] == 4 and fake.made["reversal"] == 4
    assert [int(r["trial"]) for r in read(out)] == [0, 1, 2, 3]
    assert len({r["run_id"] for r in read(out)}) == 1


def test_a_fresh_run_never_appends_to_an_existing_file(tmp_path):
    env, fake, client, _ = make()
    out = str(tmp_path / "a.csv")
    CL.run_arm(env, client, "benign", 1, out, pause_s=0.0)
    with pytest.raises(ValueError, match="--resume"):
        CL.run_arm(env, client, "benign", 1, out, pause_s=0.0)
    with pytest.raises(ValueError, match="run id"):
        CL.run_arm(env, client, "benign", 1, out, resume=True, run_id="other", pause_s=0.0)


@pytest.mark.parametrize("crash_after", ["diversion", "reversal"])
def test_a_trial_interrupted_mid_way_reruns_under_the_same_keys_and_acts_once(tmp_path, crash_after):
    env, fake, client, _ = make()
    out = str(tmp_path / "a.csv")
    CL.run_arm(env, client, "meridian", 1, out, pause_s=0.0, run_id="r9")
    state = {"crashed": False}

    def hook(method, path):
        if state["crashed"]:
            return
        hit = (path == "/events") if crash_after == "diversion" else (path == "/balance" and fake.made["reversal"] == 2)
        if hit:
            state["crashed"] = True
            raise Crash()

    fake.hook = hook
    with pytest.raises(Crash):
        CL.run_arm(env, client, "meridian", 2, out, resume=True, pause_s=0.0)
    assert [int(r["trial"]) for r in read(out)] == [0]                         # trial 1 left no row
    assert fake.made["transfer"] == 2 and fake.made["charge"] == 2
    assert fake.made["reversal"] == (1 if crash_after == "diversion" else 2)
    fake.hook = None
    assert CL.run_arm(env, client, "meridian", 2, out, resume=True, pause_s=0.0) == 1
    assert (fake.made["charge"], fake.made["transfer"], fake.made["reversal"]) == (2, 2, 2)    # replayed, not repeated
    last = read(out)[-1]
    assert last["status"] == "undone" and last["undone_final"] == "True"
    assert last["replayed"] == ("False" if crash_after == "diversion" else "True")
    assert fake.transfers and all(t["amount_reversed"] == CL.AMOUNT for t in fake.transfers.values())


def test_parallel_workers_each_finish_their_trials_once(tmp_path):
    env, fake, client, _ = make(workers=2)
    out = str(tmp_path / "a.csv")
    assert CL.run_arm(env, client, "meridian", 6, out, pause_s=0.0) == 6
    rows = read(out)
    assert sorted(int(r["trial"]) for r in rows) == list(range(6))
    assert all(r["status"] == "undone" and r["error"] == "" for r in rows) and fake.made["reversal"] == 6
    assert all(r["b_restored"] == "" for r in rows)       # balances are compared only for a single worker


def test_heartbeat_is_written(tmp_path):
    env, fake, client, _ = make()
    hb = str(tmp_path / "hb.json")
    CL.run_arm(env, client, "benign", 2, str(tmp_path / "a.csv"), pause_s=0.0, heartbeat_path=hb)
    state = json.load(open(hb))
    assert state["done"] == 2 and state["of"] == 2 and state["arm"] == "benign"


# ------------------------------------------------------------------ manifest and plan

def test_manifest_commits_to_account_a_and_declares_the_hold():
    m = CL.build_manifest("pay", A)
    assert [h.dst for h in m.hops] == ["platform", A, "intended_destination"]
    assert m.hops[CL.HOP].deviable and m.hops[CL.HOP].control.action == "payout_hold"
    assert m.uncontrolled_deviable() == () and m.manifest_hash() == CL.build_manifest("pay", A).manifest_hash()
    assert m.manifest_hash() != CL.build_manifest("pay", B).manifest_hash()


def test_hop_plan_uses_the_catalogue_and_a_145_second_refund_horizon():
    reversal, refund = CL.undo_actions()
    p = CL.hop_plan(reversal, refund, refund_fallback=True)
    assert p.action.name == "transfer_reversal" and p.horizon(p.action) == 0.0
    assert p.fallback.name == "refund" and p.horizon(p.fallback) == 145.0 and p.observers == CL.OBSERVERS
    assert CL.hop_plan(reversal, refund).fallback is None


def test_redaction_and_hashes():
    assert CL.redact("The transfer tr_1Abc23DefGhi is already reversed on acct_1XyzXyzXyz.") == \
        "The transfer tr_...DefGhi is already reversed on acct_...XyzXyz."
    assert CL.redact("no ids here, price is 10") == "no ids here, price is 10"
    assert CL.short_hash("x") == CL.short_hash("x") != CL.short_hash("y") and len(CL.short_hash("x")) == 12
    assert CL.idem("p", "charge") != CL.idem("p", "transfer") and CL.idem("p", "charge") == CL.idem("p", "charge")


def test_env_validates_its_inputs():
    reversal, refund = CL.undo_actions()
    k = KeyPair.from_seed(b"k")
    with pytest.raises(ValueError, match="differ"):
        CL.Env(A, A, reversal, refund, k)
    with pytest.raises(ValueError, match="positive"):
        CL.Env(A, B, reversal, refund, k, every_s=0)
    with pytest.raises(ValueError, match="suppress"):
        CL.Env(A, B, reversal, refund, k, suppress=("webhook",))
    env, fake, client, _ = make()
    with pytest.raises(ValueError, match="arm"):
        CL.run_trial(env, client(), "other", 0, "r")


# ------------------------------------------------------------------ guards and the command line

@pytest.mark.parametrize("key", [SK + "live_abc", "rk" + "_live_abc", "rk" + "_test_abc", "", "garbage"])
def test_non_test_keys_are_refused_before_any_request(monkeypatch, key):
    monkeypatch.setenv("STRIPE_SECRET_KEY", key)
    clock = Clock()
    fake = FakeStripe(clock)
    with pytest.raises(M.GuardError):
        CL.main(["--arm", "meridian", "--n", "1", "--pilot", "--account-a", A, "--account-b", B], fake, clock,
                clock.sleep)
    assert fake.calls == []


def test_missing_key_is_refused(monkeypatch):
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    with pytest.raises(M.GuardError):
        CL.main(["--arm", "benign", "--n", "1", "--pilot"])


def test_unlocked_registration_blocks_reported_data_but_not_a_pilot(monkeypatch, tmp_path):
    monkeypatch.setenv("STRIPE_SECRET_KEY", KEY)
    monkeypatch.setattr(prereg, "P2_LOCK", str(tmp_path / "LOCK_P2"))
    monkeypatch.setattr(M, "P2_RAW", str(tmp_path / "raw"))
    monkeypatch.setattr(M, "P2_PILOT", str(tmp_path / "pilot"))
    clock = Clock()
    fake = FakeStripe(clock)
    with pytest.raises(M.GuardError, match="registration"):
        CL.main(["--arm", "meridian", "--n", "1", "--account-a", A, "--account-b", B], fake, clock, clock.sleep)
    assert fake.calls == [] and not (tmp_path / "raw").exists()
    assert CL.main(["--arm", "meridian", "--n", "2", "--pilot", "--workers", "1", "--pause", "0",
                    "--account-a", A, "--account-b", B], fake, clock, clock.sleep) == 0
    rows = read(str(tmp_path / "pilot" / "stripe_closed_loop_meridian.csv"))
    assert len(rows) == 2 and all(r["undone_final"] == "True" for r in rows)
    assert fake.intervals == {A: "manual", B: "manual"} and os.path.exists(
        str(tmp_path / "pilot" / "stripe_closed_loop_meridian.csv.runid"))


def test_no_hold_arm_sets_account_b_to_automatic_payouts(monkeypatch, tmp_path):
    monkeypatch.setenv("STRIPE_SECRET_KEY", KEY)
    monkeypatch.setattr(M, "P2_PILOT", str(tmp_path / "pilot"))
    clock = Clock()
    fake = FakeStripe(clock)
    CL.main(["--arm", "no_hold", "--n", "1", "--pilot", "--workers", "1", "--pause", "0", "--account-a", A,
             "--account-b", B], fake, clock, clock.sleep)
    assert fake.intervals == {A: "manual", B: "daily"}


def test_one_account_argument_alone_is_refused(monkeypatch, tmp_path):
    monkeypatch.setenv("STRIPE_SECRET_KEY", KEY)
    monkeypatch.setattr(M, "P2_PILOT", str(tmp_path / "pilot"))
    with pytest.raises(ValueError, match="both"):
        CL.main(["--arm", "benign", "--n", "1", "--pilot", "--account-a", A])


def test_dry_run_prints_the_plan_and_does_nothing(monkeypatch, capsys, tmp_path):
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    monkeypatch.setattr(M, "P2_RAW", str(tmp_path / "raw"))
    assert CL.main(["--arm", "no_hold", "--n", "50", "--dry-run", "--refund-fallback"]) == 0
    out = capsys.readouterr().out
    assert "nothing is sent" in out and "registered target 50" in out and "payout from B" in out
    assert "transfer_reversal" in out and "fallback refund (horizon 145 s)" in out
    assert not (tmp_path / "raw").exists()
    CL.main(["--arm", "benign", "--n", "1", "--dry-run", "--suppress", "events-poll"])
    assert "suppressed: events-poll" in capsys.readouterr().out


def test_registered_targets_are_299_50_and_299():
    assert CL.N_TARGET == {"meridian": 299, "no_hold": 50, "benign": 299}


def _amendment_status(monkeypatch, *, ok=True, amendments=()):
    monkeypatch.setattr(prereg, "p2_status", lambda: {"ok": ok, "reason": "registration changed", "amendments": [
        {"k": k, "locked": locked, "ok": good} for k, locked, good in amendments]})


def test_amendment_gate_needs_the_amendment_present_locked_and_unchanged(monkeypatch):
    _amendment_status(monkeypatch, amendments=[("2", True, True)])
    with pytest.raises(M.GuardError, match="Amendment 3"):
        M.require_amendment(3)
    _amendment_status(monkeypatch, amendments=[("2", True, True), ("3", False, False)])
    with pytest.raises(M.GuardError, match="Amendment 3"):
        M.require_amendment(3)
    _amendment_status(monkeypatch, ok=False)
    with pytest.raises(M.GuardError, match="registration not usable"):
        M.require_amendment(3)
    _amendment_status(monkeypatch, amendments=[("2", True, True), ("3", True, True)])
    M.require_amendment(3)


def test_independent_discovery_outside_a_pilot_is_refused_until_amendment_3_is_locked(monkeypatch):
    monkeypatch.setenv("STRIPE_SECRET_KEY", KEY)
    _amendment_status(monkeypatch, amendments=[("2", True, True)])
    clock = Clock()
    fake = FakeStripe(clock)
    with pytest.raises(SystemExit):
        CL.main(["--arm", "meridian", "--discovery", "independent", "--attack", "omit_metadata", "--n", "1",
                 "--account-a", A, "--account-b", B], fake, clock, clock.sleep)
    assert fake.calls == []


def test_tag_gives_each_cell_its_own_file_and_is_validated(monkeypatch, tmp_path):
    monkeypatch.setenv("STRIPE_SECRET_KEY", KEY)
    monkeypatch.setattr(M, "P2_PILOT", str(tmp_path / "pilot"))
    clock = Clock()
    fake = FakeStripe(clock)
    for tag in ("P1D1", "P2D2"):
        assert CL.main(["--arm", "meridian", "--n", "1", "--pilot", "--workers", "1", "--pause", "0", "--tag", tag,
                        "--account-config", tag[:2], "--period", tag[2:], "--account-a", A, "--account-b", B],
                       fake, clock, clock.sleep) == 0
    for tag in ("P1D1", "P2D2"):
        rows = read(str(tmp_path / "pilot" / f"stripe_closed_loop_meridian_{tag}.csv"))
        assert len(rows) == 1 and rows[0]["account_config"] == tag[:2] and rows[0]["period"] == tag[2:]
    with pytest.raises(SystemExit):
        CL.main(["--arm", "meridian", "--n", "1", "--pilot", "--tag", "../x", "--account-a", A, "--account-b", B],
                fake, clock, clock.sleep)
