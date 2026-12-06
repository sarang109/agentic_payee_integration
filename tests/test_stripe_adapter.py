"""Stripe test adapter (Paper 2): live-key refusal, refund / transfer reversal / manual payouts / polling to finality,
the simulator's asynchronous refund state machines, and the undo adapter. Real-API code paths run on a fake transport
with a simulated clock; nothing touches the network or sleeps."""

import json

import numpy as np
import pytest

from meridian.core.keys import KeyPair
from meridian.rws.actions import Action
from meridian.rws.adapters import stripe_test as ST
from meridian.rws.observers import HttpResponse, Report
from meridian.rws.respond import HopPlan, UndoLoop

# dummy keys are built by concatenation so the release secret scan stays clean
SK, RK, PK = "sk" + "_", "rk" + "_", "pk" + "_"
KEY = SK + "test_unit"


class Clock:
    def __init__(self, t=0.0):
        self.t = t

    def __call__(self):
        return self.t

    def sleep(self, dt):
        self.t += dt


class FakeStripeHttp:
    """The slice of the Stripe API the adapter uses, with idempotency keys, rate limiting and the asynchronous
    refund cards on a simulated clock."""

    def __init__(self, clock):
        self.clock, self.calls, self.n = clock, [], 0
        self.pis, self.refunds, self.transfers, self.idem, self.accounts = {}, {}, {}, {}, {}
        self.throttle = 0

    def _id(self, p):
        self.n += 1
        return f"{p}_{self.n:04d}"

    def refund_status(self, rf):
        el = self.clock() - rf["issued"]
        if rf["pm"] == ST.PM_ASYNC_OK:
            return "succeeded" if el >= 124.5 else "pending"
        if rf["pm"] == ST.PM_ASYNC_FAIL:
            return "failed" if el >= 130.0 else "succeeded"
        return "succeeded"

    def request(self, method, url, *, headers=None, params=None, data=None, json=None, auth=None, timeout=30.0):
        self.calls.append({"method": method, "url": url, "headers": dict(headers or {}), "auth": auth,
                           "data": dict(data or params or {})})
        if self.throttle:
            self.throttle -= 1
            return self._err(429, "rate_limit")
        path = url.split("/v1", 1)[1]
        d = dict(data or params or {})
        key = (headers or {}).get("Idempotency-Key")
        if key and key in self.idem:
            code, body = self.idem[key]
            return HttpResponse(code, body, {"idempotent-replayed": "true"})
        out = self._route(method, path, d)
        if key and out.status < 400:
            self.idem[key] = (out.status, out.body)
        return out

    @staticmethod
    def _ok(obj):
        return HttpResponse(200, json_dumps(obj))

    @staticmethod
    def _err(code, name):
        return HttpResponse(code, json_dumps({"error": {"code": name}}))

    def _route(self, method, path, d):
        parts = path.strip("/").split("/")
        if path == "/payment_intents":
            pid = self._id("pi")
            manual = d.get("capture_method") == "manual"
            self.pis[pid] = {"amount": d["amount"], "pm": d["payment_method"], "refunded": 0,
                             "status": "requires_capture" if manual else "succeeded"}
            return self._ok({"id": pid, "status": self.pis[pid]["status"], "latest_charge": f"ch_{pid}"})
        if parts[0] == "payment_intents" and len(parts) == 3 and parts[2] == "cancel":
            self.pis[parts[1]]["status"] = "canceled"
            return self._ok({"id": parts[1], "status": "canceled"})
        if parts[0] == "payment_intents" and len(parts) == 2:
            pi = self.pis[parts[1]]
            now = self.clock()
            refunded = sum(r["amount"] for r in self.refunds.values()
                           if r["pi"] == parts[1] and self.refund_status(r) == "succeeded" and now >= 0)
            return self._ok({"id": parts[1], "status": pi["status"],
                             "latest_charge": {"amount": pi["amount"], "amount_refunded": refunded}})
        if path == "/refunds":
            pi = self.pis[d["payment_intent"]]
            rid = self._id("re")
            self.refunds[rid] = {"pi": d["payment_intent"], "pm": pi["pm"], "issued": self.clock(),
                                 "amount": int(d.get("amount", pi["amount"]))}
            return self._ok({"id": rid, "status": self.refund_status(self.refunds[rid])})
        if parts[0] == "refunds" and len(parts) == 2:
            return self._ok({"id": parts[1], "status": self.refund_status(self.refunds[parts[1]])})
        if path == "/transfers":
            tid = self._id("tr")
            self.transfers[tid] = {"amount": int(d["amount"]), "amount_reversed": 0}
            return self._ok({"id": tid, "amount": int(d["amount"])})
        if parts[0] == "transfers" and len(parts) == 2:
            return self._ok({"id": parts[1], **self.transfers[parts[1]]})
        if parts[0] == "transfers" and parts[2] == "reversals":
            tr = self.transfers[parts[1]]
            amt = int(d["amount"])
            if amt > tr["amount"] - tr["amount_reversed"]:
                return self._err(400, "amount_too_large")
            tr["amount_reversed"] += amt
            return self._ok({"id": self._id("trr"), "amount": amt})
        if parts[0] == "accounts":
            self.accounts[parts[1]] = d["settings[payouts][schedule][interval]"]
            return self._ok({"id": parts[1]})
        raise AssertionError(path)


def json_dumps(obj):
    return json.dumps(obj).encode()


def make_real():
    clock = Clock()
    http = FakeStripeHttp(clock)
    return ST.StripeTestMode(KEY, http, clock=clock, sleep=clock.sleep), clock, http


def make_sim():
    clock = Clock()
    return ST.StripeSimulator(np.random.default_rng(1), clock=clock, sleep=clock.sleep), clock, None


@pytest.fixture(params=["real", "sim"])
def backend(request):
    return {"real": make_real, "sim": make_sim}[request.param]()


# ------------------------------------------------------------------ key refusal and transport

@pytest.mark.parametrize("key", [SK + "live_abc", RK + "live_abc", RK + "test_abc", PK + "test_abc", PK + "live_abc",
                                 "", "garbage", " " + SK + "test_x"])
def test_only_sk_test_keys_are_accepted(key):
    http = FakeStripeHttp(Clock())
    with pytest.raises(RuntimeError, match="test"):
        ST.StripeTestMode(key, http)
    assert http.calls == []


def test_missing_key_is_refused(monkeypatch):
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    with pytest.raises(RuntimeError):
        ST.StripeTestMode()
    monkeypatch.setenv("STRIPE_SECRET_KEY", SK + "live_abc")
    with pytest.raises(RuntimeError):
        ST.StripeTestMode()
    assert ST.card_backend(np.random.default_rng(0)).backend == "simulator"
    monkeypatch.setenv("STRIPE_SECRET_KEY", KEY)
    assert ST.card_backend(np.random.default_rng(0)).backend == "stripe-test-mode"


def test_test_key_is_accepted_without_a_request_and_is_not_shown():
    http = FakeStripeHttp(Clock())
    st = ST.StripeTestMode(KEY, http)
    assert http.calls == [] and KEY not in repr(st)


def test_requests_carry_the_key_only_as_auth_and_an_idempotency_header_when_given():
    st, _, http = make_real()
    pi = st.charge(1000)
    st.refund(pi["id"], idempotency_key="k1")
    plain, keyed = http.calls[0], http.calls[1]
    assert plain["auth"] == (KEY, "") and "Idempotency-Key" not in plain["headers"]
    assert keyed["headers"]["Idempotency-Key"] == "k1" and keyed["headers"]["User-Agent"]
    assert KEY not in json.dumps([c["data"] for c in http.calls]) + json.dumps([c["headers"] for c in http.calls])


def test_api_errors_are_exceptions_without_the_key():
    st, _, _ = make_real()
    tr = st.transfer("acct_1", 1000)
    with pytest.raises(ST.StripeError, match="amount_too_large") as e:
        st.transfer_reversal(tr["id"], 1001)
    assert KEY not in str(e.value)


def test_rate_limit_is_retried_with_backoff_then_gives_up():
    st, clock, http = make_real()
    http.throttle = 2
    st.charge(1000)
    assert clock.t == pytest.approx(0.5 + 1.0) and len(http.calls) == 3
    http.throttle = 99
    with pytest.raises(ST.RateLimited):
        st.charge(1000)


def test_authorize_and_void_keep_their_behaviour():
    st, _, http = make_real()
    a = st.authorize(1234, metadata={"i": "0"})
    assert set(a) == {"id", "status", "latency_s"} and a["status"] == "requires_capture"
    assert http.calls[0]["data"]["capture_method"] == "manual" and http.calls[0]["data"]["metadata[i]"] == "0"
    v = st.void(a["id"])
    assert set(v) == {"status", "latency_s", "ok"} and v["ok"] and v["status"] == "canceled"
    sim = ST.StripeSimulator(np.random.default_rng(0))
    a = sim.authorize(10)
    assert sim.void(a["id"])["ok"] in (True, False) and ST.measure_void_latency(sim, n=3)[0]["backend"] == "simulator"


# ------------------------------------------------------------------ the common interface, both backends

def test_refund_on_a_synchronous_card_is_succeeded_and_final_at_its_horizon(backend):
    st, clock, _ = backend
    pi = st.charge(1000)
    rf = st.refund(pi["id"])
    assert rf["status"] == "succeeded" and not rf["replayed"]
    res = st.poll_until_final("refund", rf["id"], horizon_s=2.0, every_s=0.5)
    assert res["outcome"] == "succeeded" and res["reason"] == "horizon" and res["settle_s"] == pytest.approx(2.0)
    assert st.funds_returned("refund", pi["id"])


def test_async_failure_refund_reports_succeeded_then_fails_and_polling_to_the_horizon_sees_it(backend):
    st, clock, _ = backend
    pi = st.charge(1000, ST.PM_ASYNC_FAIL)
    rf = st.refund(pi["id"])
    assert rf["status"] == "succeeded"                       # the first report overstates recovery (Lemma F)
    res = st.poll_until_final("refund", rf["id"], horizon_s=140.0, every_s=1.0)
    assert res["outcome"] == "failed" and res["final_state"] == "failed" and res["reason"] == "final-state"
    assert [s for _, s in res["transitions"]] == ["succeeded", "failed"]
    assert 130.0 <= res["transitions"][1][0] <= 131.0
    assert not st.funds_returned("refund", pi["id"])


def test_a_horizon_shorter_than_the_failure_counts_a_provisional_success_as_final(backend):
    st, clock, _ = backend
    pi = st.charge(1000, ST.PM_ASYNC_FAIL)
    rf = st.refund(pi["id"])
    res = st.poll_until_final("refund", rf["id"], horizon_s=100.0, every_s=1.0)
    assert res["outcome"] == "succeeded" and res["reason"] == "horizon"      # Lemma F (iii): wrong, by construction


def test_async_success_refund_is_pending_then_succeeds_and_pending_at_timeout_is_unresolved(backend):
    st, clock, _ = backend
    pi = st.charge(1000, ST.PM_ASYNC_OK)
    rf = st.refund(pi["id"])
    assert rf["status"] == "pending" and not st.funds_returned("refund", pi["id"])
    short = st.poll_until_final("refund", rf["id"], horizon_s=60.0, every_s=5.0)
    assert short["outcome"] == "unresolved" and short["final_state"] is None and short["last_state"] == "pending"
    res = st.poll_until_final("refund", rf["id"], horizon_s=130.0, every_s=5.0)
    assert res["outcome"] == "succeeded"
    assert [s for _, s in res["transitions"]] == ["pending", "succeeded"]
    assert st.funds_returned("refund", pi["id"])


def test_void_is_final_at_once_and_returns_the_authorization(backend):
    st, _, _ = backend
    if st.backend == "simulator":
        st.void_success = 1.0
    pi = st.authorize(500)
    st.void(pi["id"])
    res = st.poll_until_final("void", pi["id"], horizon_s=5.0, every_s=1.0)
    assert res["outcome"] == "succeeded" and res["reason"] == "final-state" and res["settle_s"] == 0.0
    assert st.funds_returned("void", pi["id"])


def test_transfer_reversal_full_partial_and_refused(backend):
    st, _, _ = backend
    tr = st.transfer("acct_b", 1000)
    part = st.transfer_reversal(tr["id"], 400)
    assert part["ok"] and part["amount"] == 400 and part["status"] == "reversed"
    assert not st.funds_returned("transfer_reversal", tr["id"])
    with pytest.raises(ST.StripeError, match="amount_too_large"):
        st.transfer_reversal(tr["id"], 601)                  # more than what is left
    assert st.transfer_reversal(tr["id"], 600)["ok"]
    assert st.funds_returned("transfer_reversal", tr["id"])
    with pytest.raises(ST.StripeError):
        st.transfer_reversal(tr["id"], 1)                    # already fully reversed


def test_idempotency_key_returns_the_first_action_instead_of_acting_again(backend):
    st, _, _ = backend
    pi = st.charge(1000, ST.PM_ASYNC_OK)
    a = st.refund(pi["id"], idempotency_key="same")
    b = st.refund(pi["id"], idempotency_key="same")
    assert (a["id"], a["replayed"], b["id"], b["replayed"]) == (a["id"], False, a["id"], True)
    tr = st.transfer("acct_b", 100)
    r1 = st.transfer_reversal(tr["id"], 100, idempotency_key="k")
    r2 = st.transfer_reversal(tr["id"], 100, idempotency_key="k")
    assert r2["replayed"] and r2["id"] == r1["id"]


def test_a_second_refund_of_a_refunded_payment_is_refused_on_the_simulator():
    st, _, _ = make_sim()
    pi = st.charge(1000)
    st.refund(pi["id"])
    with pytest.raises(ST.StripeError, match="already_refunded"):
        st.refund(pi["id"])


def test_set_payout_schedule_is_manual_only(backend):
    st, _, http = backend
    assert st.set_payout_schedule("acct_a") == {"account": "acct_a", "interval": "manual"}
    if http is not None:
        assert http.accounts["acct_a"] == "manual"
        assert http.calls[-1]["data"] == {"settings[payouts][schedule][interval]": "manual"}
    else:
        assert st.payout_schedules["acct_a"] == "manual"
    for bad in ("daily", "weekly", ""):
        with pytest.raises(ValueError):
            st.set_payout_schedule("acct_a", bad)


def test_poll_until_final_validates_its_inputs(backend):
    st, _, _ = backend
    with pytest.raises(ValueError):
        st.poll_until_final("payout", "po_1", horizon_s=1.0)
    pi = st.charge(100)
    rf = st.refund(pi["id"])
    with pytest.raises(ValueError):
        st.poll_until_final("refund", rf["id"], horizon_s=-1.0)
    with pytest.raises(ValueError):
        st.poll_until_final("refund", rf["id"], horizon_s=1.0, every_s=0.0)


def test_simulator_delays_are_configurable():
    clock = Clock()
    st = ST.StripeSimulator(np.random.default_rng(0), clock=clock, sleep=clock.sleep, async_fail_delay_s=10.0,
                            async_ok_delay_s=3.0)
    ok = st.refund(st.charge(1, ST.PM_ASYNC_OK)["id"])["id"]
    bad = st.refund(st.charge(1, ST.PM_ASYNC_FAIL)["id"])["id"]
    assert (st.object_status("refund", ok), st.object_status("refund", bad)) == ("pending", "succeeded")
    clock.t = 3.0
    assert st.object_status("refund", ok) == "succeeded" and st.object_status("refund", bad) == "succeeded"
    clock.t = 10.0
    assert st.object_status("refund", bad) == "failed"
    assert st.poll_until_final("refund", bad, horizon_s=1.0)["outcome"] == "failed"


def test_simulator_defaults_follow_the_measured_refund_cards():
    sim = ST.StripeSimulator(np.random.default_rng(0))
    assert sim.async_ok_delay_s == 124.5 and 129.0 <= sim.async_fail_delay_s <= 132.0


# ------------------------------------------------------------------ undo adapter, with the undo loop

REFUND = Action("refund", "card", True, None, ("pending", "requires_action", "succeeded"), ("failed", "canceled"),
                ("succeeded",), 140.0, "transfer_reversal")
REVERSAL = Action("transfer_reversal", "card", True, None, (), ("reversed", "refused"), ("reversed",), 0.0)


def loop_for(st, clock, targets, key=None):
    plans = [HopPlan(1, REFUND, REVERSAL, decision_delay_s=0.0, track_every_s=1.0)]
    return UndoLoop("pay_1", plans, ST.StripeUndoAdapter(st, targets), key=key or KeyPair.from_seed(b"t"),
                    clock=clock, sleep=clock.sleep)


def run_loop(st, clock, targets):
    loop = loop_for(st, clock, targets)
    out = loop.on_report(Report(clock(), "webhook", "pay_1", "transfer.created", {"hop": 1}))
    return loop, out


def test_undo_adapter_refund_then_reversal_fallback_on_the_real_adapter_with_a_fake_transport():
    st, clock, http = make_real()
    pi = st.charge(1000, ST.PM_ASYNC_FAIL)
    tr = st.transfer("acct_b", 1000)
    targets = {("pay_1", 1): ST.StripeTarget(payment_intent=pi["id"], transfer=tr["id"], amount=1000)}
    loop, out = run_loop(st, clock, targets)
    assert out.status == "undone" and out.fallback_used and out.balance_ok
    first, second = out.actions
    assert first.provisional_success and first.final == "failed" and first.result == "failed"
    assert second.action == "transfer_reversal" and second.final == "reversed"
    assert http.transfers[tr["id"]]["amount_reversed"] == 1000
    assert len([r for r in http.refunds.values()]) == 1


def test_undo_adapter_on_the_simulator_and_refused_actions_are_final_failures():
    st, clock, _ = make_sim()
    pi = st.charge(1000)                                      # a synchronous card refund succeeds
    tr = st.transfer("acct_b", 1000)
    targets = {("pay_1", 1): ST.StripeTarget(payment_intent=pi["id"], transfer=tr["id"], amount=1000)}
    loop, out = run_loop(st, clock, targets)
    assert out.status == "undone" and not out.fallback_used and out.balance_ok
    # a refund Stripe refuses, and a reversal that is too large: both final failures, nothing undone
    st, clock, _ = make_sim()
    pi = st.charge(1000)
    st.refund(pi["id"])                                       # the payment is already refunded
    tr = st.transfer("acct_b", 100)
    targets = {("pay_1", 1): ST.StripeTarget(payment_intent=pi["id"], transfer=tr["id"], amount=101)}
    loop, out = run_loop(st, clock, targets)
    assert [a.final for a in out.actions] == ["failed", "refused"] and out.status == "not_undone"


def test_undo_adapter_rejects_unknown_targets_and_actions():
    st, clock, _ = make_sim()
    adapter = ST.StripeUndoAdapter(st, {("pay_1", 1): ST.StripeTarget(payment_intent="pi_x")})
    with pytest.raises(ValueError, match="no Stripe target"):
        adapter.act("refund", "pay_2", 1, "k")
    with pytest.raises(ValueError, match="cannot take action"):
        adapter.act("payout_cancel", "pay_1", 1, "k")
    with pytest.raises(ValueError, match="lacks"):
        adapter.act("transfer_reversal", "pay_1", 1, "k")
    assert adapter.balance_ok("pay_1", 1) is False


def test_undo_adapter_is_idempotent_across_a_restart():
    st, clock, http = make_real()
    pi = st.charge(1000, ST.PM_ASYNC_OK)
    targets = {("pay_1", 1): ST.StripeTarget(payment_intent=pi["id"])}
    plans = [HopPlan(1, REFUND, None, track_every_s=5.0)]
    key = KeyPair.from_seed(b"t")
    for _ in range(2):                                        # the second loop is a restarted process
        loop = UndoLoop("pay_1", plans, ST.StripeUndoAdapter(st, targets), key=key, clock=clock, sleep=clock.sleep)
        out = loop.on_report(Report(clock(), "webhook", "pay_1", "x", {"hop": 1}))
    assert len(http.refunds) == 1 and out.actions[0].replayed
