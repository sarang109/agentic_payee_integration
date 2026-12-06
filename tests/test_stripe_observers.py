"""E-R9 harness (card-rail observers from separate hosts): producer, observers, SNTP client and command line, against
a fake Stripe and a fake NTP socket on simulated clocks. No network, no keys, no sleeping."""

import json
import os
import socket
import threading

import pandas as pd
import pytest

from experiments import measure as M
from experiments.measure import stripe_observers as SO
from meridian.rws import observers as O

KEY = "sk_test_" + "unit"
T0_NS = 1_700_000_000_000_000_000


class World:
    """True time in nanoseconds, advanced by sleeps and by every clock read (so no two reads are equal)."""

    def __init__(self):
        self.t = T0_NS
        self.lock = threading.RLock()


class Host:
    """One machine: a clock that reads true time plus a skew, and a sleep that advances true time."""

    def __init__(self, world, skew_s=0.0):
        self.world, self.skew = world, round(skew_s * 1e9)

    def __call__(self):
        with self.world.lock:
            self.world.t += 1000
            return self.world.t + self.skew

    def sleep(self, s):
        with self.world.lock:
            self.world.t += round(s * 1e9)


class FakeStripe:
    """Payment intents with metadata, their events and the list endpoints, with a visibility lag per endpoint."""

    def __init__(self, world, event_lag_s=0.0, list_lag_s=0.0, fail_seqs=(), livemode=False, charge_metadata=True):
        self.world, self.event_lag, self.list_lag = world, event_lag_s, list_lag_s
        self.fail_seqs, self.livemode, self.charge_metadata = set(fail_seqs), livemode, charge_metadata
        self.pis, self.idem, self.calls = [], {}, []

    def add(self, meta):
        pi = {"id": f"pi_{len(self.pis):04d}", "object": "payment_intent", "metadata": meta, "livemode": self.livemode,
              "created": self.world.t // 10 ** 9, "_t": self.world.t}
        self.pis.append(pi)
        return pi

    def _status(self, pi):
        return "succeeded" if self.world.t >= pi["_t"] + round(self.list_lag * 1e9) else "processing"

    def _view(self, pi):
        return {k: v for k, v in pi.items() if k != "_t"} | {"status": self._status(pi)}

    def _events(self):
        out = []
        for pi in self.pis:
            if self.world.t < pi["_t"] + round(self.event_lag * 1e9):
                continue
            out.append({"id": f"evt_pi_{pi['id']}", "type": "payment_intent.succeeded", "created": pi["created"],
                        "data": {"object": {"id": pi["id"], "metadata": pi["metadata"]}}})
            out.append({"id": f"evt_ch_{pi['id']}", "type": "charge.succeeded", "created": pi["created"],
                        "data": {"object": {"id": "ch_" + pi["id"], "payment_intent": pi["id"],
                                            "metadata": pi["metadata"] if self.charge_metadata else {}}}})
        return out[::-1]    # newest first

    @staticmethod
    def _page(items, p):
        limit = int(p.get("limit", 10))
        ids = [x["id"] for x in items]
        if "starting_after" in p:
            items = items[ids.index(p["starting_after"]) + 1:]
            return {"data": items[:limit], "has_more": len(items) > limit}
        if "ending_before" in p:
            newer = items[:ids.index(p["ending_before"])]
            return {"data": newer[-limit:], "has_more": len(newer) > limit}
        return {"data": items[:limit], "has_more": len(items) > limit}

    def request(self, method, url, *, headers=None, params=None, data=None, json=None, auth=None, timeout=30.0):
        assert auth == (KEY, "")
        path = url[len(SO.API):]
        self.calls.append((method, path))
        with self.world.lock:
            return self._handle(method, path, headers or {}, dict(params or {}), dict(data or {}))

    def _ok(self, obj, headers=None):
        return O.HttpResponse(200, json_dumps(obj), headers or {})

    def _handle(self, method, path, headers, params, data):
        if method == "POST" and path == "/payment_intents":
            key = headers.get("Idempotency-Key")
            if key in self.idem:
                return self._ok(self._view(self.idem[key]) | {"status": "succeeded"}, {"idempotent-replayed": "true"})
            meta = {k[len("metadata["):-1]: v for k, v in data.items() if k.startswith("metadata[")}
            if int(meta.get(SO.SEQ_KEY, -1)) in self.fail_seqs:
                return O.HttpResponse(402, json_dumps({"error": {"code": "card_declined"}}))
            pi = self.add(meta)
            self.idem[key] = pi
            return self._ok(self._view(pi) | {"status": "succeeded"})     # a confirmed card payment answers succeeded
        if method == "GET" and path == "/payment_intents":
            items = [self._view(pi) for pi in reversed(self.pis) if pi["created"] >= int(params["created[gte]"])]
            return self._ok(self._page(items, params))
        if method == "GET" and path.startswith("/payment_intents/"):
            return self._ok(self._view(self.pis[int(path.rsplit("_", 1)[1])]))
        if method == "GET" and path == "/events":
            types = params.get("types[]", [])
            items = [e for e in self._events() if e["type"] in types and e["created"] >= int(params["created[gte]"])]
            return self._ok(self._page(items, params))
        raise AssertionError((method, path))


def json_dumps(obj):
    return json.dumps(obj).encode()


class Scripted:
    """A transport that answers from a list, then repeats the last answer."""

    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def request(self, method, url, **kw):
        self.calls.append((method, url))
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        return a


def api_for(http, host):
    return lambda: SO.StripeApi(KEY, http, sleep=host.sleep)


def make_run(tmp_path, world, stripe, run, n, host, workers=1, pause=0.0, name=SO.PRODUCER_FILE):
    out = str(tmp_path / name)
    SO.produce(api_for(stripe, host), run, n, out, "vm", workers=workers, pause_s=pause, clock_ns=host,
               sleep=host.sleep)
    return out


# ------------------------------------------------------------------ producer

def test_producer_writes_rows_and_metadata(tmp_path):
    w = World()
    st, vm = FakeStripe(w), Host(w)
    out = make_run(tmp_path, w, st, "run-a", 5, vm)
    rows = SO.read_rows(out)
    assert sorted(int(r["seq"]) for r in rows) == [0, 1, 2, 3, 4]
    for r in rows:
        pi = st.pis[int(r["seq"])]
        assert pi["metadata"] == {SO.RUN_KEY: "run-a", SO.SEQ_KEY: r["seq"]}
        assert r["pid_hash"] == SO.pid_hash("run-a", pi["id"]) and len(r["pid_hash"]) == 12
        assert pi["id"] not in json.dumps(rows)
        assert int(r["created_ns"]) < int(r["confirmed_ns"])
        assert (r["status"], r["replayed"], r["host"], r["environment"]) == ("succeeded", "0", "vm", "test-mode")


def test_producer_with_workers_creates_every_position_once(tmp_path):
    w = World()
    st, vm = FakeStripe(w), Host(w)
    out = make_run(tmp_path, w, st, "run-a", 20, vm, workers=4)
    assert sorted(int(r["seq"]) for r in SO.read_rows(out)) == list(range(20))
    assert len(st.pis) == 20


def test_producer_resume_continues_without_duplicates(tmp_path):
    w = World()
    st, vm = FakeStripe(w), Host(w)
    out = make_run(tmp_path, w, st, "run-a", 3, vm)
    SO.produce(api_for(st, vm), "run-a", 6, out, "vm", workers=2, pause_s=0.0, clock_ns=vm, sleep=vm.sleep)
    assert sorted(int(r["seq"]) for r in SO.read_rows(out)) == [0, 1, 2, 3, 4, 5]
    assert len(st.pis) == 6
    assert SO.produce(api_for(st, vm), "run-a", 6, out, "vm", clock_ns=vm, sleep=vm.sleep) == 0


def test_a_failed_payment_is_a_row_not_a_crash(tmp_path):
    w = World()
    st, vm = FakeStripe(w, fail_seqs=[2]), Host(w)
    rows = SO.read_rows(make_run(tmp_path, w, st, "run-a", 4, vm))
    bad = [r for r in rows if r["status"] != "succeeded"]
    assert [(r["seq"], r["status"], r["pid_hash"]) for r in bad] == [("2", "error:card_declined", "")]


def test_a_replayed_payment_is_flagged(tmp_path):
    w = World()
    st, vm = FakeStripe(w), Host(w)
    api = SO.StripeApi(KEY, st, sleep=vm.sleep)
    first = SO.create_payment(api, "run-a", 0, "vm", vm)
    again = SO.create_payment(api, "run-a", 0, "vm", vm)
    assert (first["replayed"], again["replayed"]) == (0, 1) and len(st.pis) == 1
    assert again["pid_hash"] == first["pid_hash"]


def test_rate_limited_attempts_are_retried_with_backoff_and_then_given_up():
    slept = []
    ok = O.HttpResponse(200, json_dumps({"id": "pi_1", "status": "succeeded"}))
    limited = O.HttpResponse(429, json_dumps({"error": {"code": "rate_limit"}}), {"retry-after": "3"})
    api = SO.StripeApi(KEY, Scripted(limited, limited, ok), sleep=slept.append)
    assert api.get("/payment_intents/pi_1")["status"] == "succeeded"
    assert slept == [3.0, 3.0]
    always = SO.StripeApi(KEY, Scripted(O.HttpResponse(429, b"")), sleep=slept.append)
    with pytest.raises(SO.RateLimited):
        always.get("/events")
    server = SO.StripeApi(KEY, Scripted(O.HttpResponse(503, b"<html>"), ok), sleep=slept.append)
    assert server.get("/x")["id"] == "pi_1"


def test_api_errors_do_not_carry_the_key():
    api = SO.StripeApi(KEY, Scripted(O.HttpResponse(401, json_dumps({"error": {"code": "invalid_api_key"}}))))
    with pytest.raises(SO.StripeError) as e:
        api.get("/events")
    assert KEY not in str(e.value) and KEY not in repr(api)


# ------------------------------------------------------------------ guards

def test_live_and_restricted_keys_are_refused():
    for key in ("sk_live_x", "rk_test_x", "rk_live_x", "", None):
        with pytest.raises(M.GuardError):
            SO.StripeApi(key, Scripted(O.HttpResponse(200, b"{}")))


def test_a_livemode_response_is_refused():
    live = O.HttpResponse(200, json_dumps({"data": [{"id": "pi_1", "livemode": True}], "has_more": False}))
    with pytest.raises(M.GuardError):
        SO.StripeApi(KEY, Scripted(live)).get("/payment_intents")


@pytest.fixture
def dirs(tmp_path, monkeypatch):
    pilot, raw = tmp_path / "pilot", tmp_path / "raw"
    monkeypatch.setattr(M, "P2_PILOT", str(pilot))
    monkeypatch.setattr(M, "P2_RAW", str(raw))
    return pilot, raw


def cli_env(world, host, stripe=None, environ=None, sock_factory=None):
    return SO.Env(http=stripe, sleep=host.sleep, clock_ns=host, environ=environ or {"STRIPE_SECRET_KEY": KEY},
                  sock_factory=sock_factory or (lambda: pytest.fail("no socket expected")))


def test_cli_refuses_a_live_key_before_any_request(dirs, capsys):
    pilot, _ = dirs
    w = World()
    st, vm = FakeStripe(w), Host(w)
    rc = SO.main(["produce", "--host-label", "vm", "--pilot", "--n", "3"],
                 cli_env(w, vm, st, {"STRIPE_SECRET_KEY": "sk_live_" + "x"}))
    assert rc == 2 and st.calls == [] and not pilot.exists()
    assert "sk_test_" in capsys.readouterr().out


def test_cli_refuses_reported_data_while_the_registration_is_not_usable(dirs, monkeypatch, capsys):
    pilot, raw = dirs
    monkeypatch.setattr("experiments.prereg.p2_status", lambda: {"ok": False, "reason": "amendment 2 is not locked"})
    w = World()
    st, vm = FakeStripe(w), Host(w)
    for argv in (["produce", "--host-label", "vm", "--n", "3"],
                 ["observe", "--role", "events", "--run-id", "r", "--host-label", "vm"],
                 ["clock", "--host-label", "vm"]):
        assert SO.main(argv, cli_env(w, vm, st)) == 2
        assert "amendment 2 is not locked" in capsys.readouterr().out
    assert st.calls == [] and not raw.exists() and not pilot.exists()


def test_cli_writes_reported_data_once_the_registration_is_locked(dirs, monkeypatch):
    _, raw = dirs
    monkeypatch.setattr("experiments.prereg.p2_status", lambda: {"ok": True, "reason": ""})
    w = World()
    st, vm = FakeStripe(w), Host(w)
    assert SO.main(["produce", "--host-label", "vm", "--n", "2", "--pause", "0", "--run-id", "r"],
                   cli_env(w, vm, st)) == 0
    assert (raw / SO.PRODUCER_FILE).exists()


def test_dry_run_sends_and_writes_nothing(dirs, capsys):
    pilot, raw = dirs
    w = World()
    st, vm = FakeStripe(w), Host(w)
    for argv in (["produce", "--host-label", "vm", "--n", "500", "--dry-run"],
                 ["observe", "--role", "objects", "--run-id", "r", "--host-label", "laptop", "--dry-run"],
                 ["clock", "--host-label", "laptop", "--dry-run", "--pilot"]):
        assert SO.main(argv, cli_env(w, vm, st)) == 0
    out = capsys.readouterr().out
    assert out.count("dry run") == 3 and "meridian_run" in out
    assert st.calls == [] and not pilot.exists() and not raw.exists()


def test_cli_refuses_to_append_to_an_existing_file_without_resume(dirs):
    pilot, _ = dirs
    w = World()
    st, vm = FakeStripe(w), Host(w)
    base = ["produce", "--host-label", "vm", "--pilot", "--n", "2", "--pause", "0", "--run-id", "r"]
    assert SO.main(base, cli_env(w, vm, st)) == 0
    assert SO.main(base, cli_env(w, vm, st)) == 2
    assert SO.main(base + ["--resume"], cli_env(w, vm, st)) == 0
    assert len(SO.read_rows(str(pilot / SO.PRODUCER_FILE))) == 2


def test_names_are_validated():
    for bad in ("", "a b", "x/y", "a" * 65):
        with pytest.raises(ValueError):
            SO._name(bad, "host label")


# ------------------------------------------------------------------ observers

def observe_role(tmp_path, world, stripe, host, role, run, expect, interval=0.5, **kw):
    path = str(tmp_path / SO.obs_file(role))
    rec = SO.Recorder(path, run, role, "vm" if host.skew == 0 else "laptop", interval, int(world.t / 1e9) - 60)
    step = (SO.EventsScan if role == "events" else SO.ObjectScan)(SO.StripeApi(KEY, stripe, sleep=host.sleep), run,
                                                                  rec.since_unix, host)
    summary = SO.observe(step, rec, expect=expect, interval_s=interval, idle_s=kw.get("idle_s", 60.0),
                         timeout_s=kw.get("timeout_s", 600.0), clock_ns=host, sleep=host.sleep,
                         runs_path=str(tmp_path / SO.RUNS_FILE))
    return path, summary


def test_observers_find_their_run_by_metadata_without_coordination(tmp_path):
    w = World()
    st, vm, laptop = FakeStripe(w, event_lag_s=0.9, list_lag_s=0.2), Host(w), Host(w, skew_s=7.0)
    prod = make_run(tmp_path, w, st, "run-a", 5, vm)
    make_run(tmp_path, w, st, "run-b", 3, vm, name="other.csv")
    st.add({})                                   # a payment of some other client: no metadata at all
    st.add({SO.RUN_KEY: "run-a", SO.SEQ_KEY: "oops"})
    t_after = w.t
    ev_path, ev = observe_role(tmp_path, w, st, vm, "events", "run-a", 5)
    w.t = t_after
    ob_path, ob = observe_role(tmp_path, w, st, laptop, "objects", "run-a", 5)

    created = {r["seq"]: int(r["created_ns"]) for r in SO.read_rows(prod)}
    for path, lag, skew, interval in ((ev_path, 0.9, 0.0, 0.5), (ob_path, 0.2, 7.0, 0.5)):
        rows = SO.read_rows(path)
        assert sorted(int(r["seq"]) for r in rows) == [0, 1, 2, 3, 4]
        for r in rows:
            delay = (int(r["first_seen_ns"]) - created[r["seq"]]) / 1e9 - skew    # observer clock minus skew
            assert lag - 0.01 <= delay <= lag + interval + 0.05
            assert r["pid_hash"] == SO.pid_hash("run-a", st.pis[int(r["seq"])]["id"])
            assert float(r["poll_interval_s"]) == interval
    assert ev["stopped"] == ob["stopped"] == "all" and ev["errors"] == 0
    assert {r["role"] for r in SO.read_rows(ev_path)} == {"events"}
    assert {r["host"] for r in SO.read_rows(ob_path)} == {"laptop"}


def test_events_observer_reads_paged_results_and_the_charge_event_has_no_hash(tmp_path):
    w = World()
    st, vm = FakeStripe(w, event_lag_s=0.0), Host(w)
    make_run(tmp_path, w, st, "run-a", 120, vm)
    path, s = observe_role(tmp_path, w, st, vm, "events", "run-a", 120)
    assert s["seen"] == 120 and len({r["seq"] for r in SO.read_rows(path)}) == 120
    assert {r["kind"] for r in SO.read_rows(path)} <= set(SO.EVENT_TYPES)
    assert sum(1 for c in st.calls if c == ("GET", "/events")) >= 2         # more than one page of 100

    w2 = World()
    st2, vm2 = FakeStripe(w2, charge_metadata=True), Host(w2)
    st2.add({SO.RUN_KEY: "r", SO.SEQ_KEY: "0"})
    scan = SO.EventsScan(SO.StripeApi(KEY, st2, sleep=vm2.sleep), "r", int(w2.t / 1e9) - 5, vm2)
    seen = scan()
    kinds = {s.kind: s.pid_hash for s in seen}
    assert kinds["payment_intent.succeeded"] == SO.pid_hash("r", "pi_0000") and kinds["charge.succeeded"] == ""


def test_object_observer_gets_payments_that_are_not_yet_succeeded(tmp_path):
    w = World()
    st, vm = FakeStripe(w, list_lag_s=1.2), Host(w)
    make_run(tmp_path, w, st, "run-a", 3, vm)
    path, s = observe_role(tmp_path, w, st, vm, "objects", "run-a", 3)
    assert {r["kind"] for r in SO.read_rows(path)} == {"get"} and s["seen"] == 3
    assert ("GET", "/payment_intents/pi_0000") in st.calls


def test_observer_resume_adds_only_the_missing_payments(tmp_path):
    w = World()
    st, vm = FakeStripe(w), Host(w)
    make_run(tmp_path, w, st, "run-a", 5, vm)
    path = str(tmp_path / SO.obs_file("events"))
    first = SO.Recorder(path, "run-a", "events", "vm", 0.5, 1)
    assert first.add(SO.Sighting(0, "h", "x", 1)) and first.add(SO.Sighting(1, "h", "x", 2))
    assert not first.add(SO.Sighting(1, "h", "x", 3))
    _, s = observe_role(tmp_path, w, st, vm, "events", "run-a", 5)
    rows = SO.read_rows(path)
    assert sorted(int(r["seq"]) for r in rows) == [0, 1, 2, 3, 4] and s["seen"] == 5
    assert [r["first_seen_ns"] for r in rows if r["seq"] == "1"] == ["2"]      # the earlier sighting stands


def test_observer_stops_on_idle_timeout_and_all():
    w = World()
    host = Host(w)

    def rec(tmp, name):
        return SO.Recorder(os.path.join(tmp, name), "r", "events", "vm", 1.0, 0)

    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        idle = SO.observe(lambda: [], rec(tmp, "a.csv"), expect=3, interval_s=1.0, idle_s=5.0, timeout_s=100.0,
                          clock_ns=host, sleep=host.sleep)
        assert idle["stopped"] == "idle" and 5 <= (idle["ended_ns"] - idle["started_ns"]) / 1e9 < 7
        n = [0]

        def drip():
            n[0] += 1
            return [SO.Sighting(n[0], "", "x", host())]

        slow = SO.observe(drip, rec(tmp, "b.csv"), expect=1000, interval_s=1.0, idle_s=5.0, timeout_s=10.0,
                          clock_ns=host, sleep=host.sleep)
        assert slow["stopped"] == "timeout" and 9 <= slow["seen"] <= 12
        done = SO.observe(lambda: [SO.Sighting(0, "", "x", 1)], rec(tmp, "c.csv"), expect=1, interval_s=1.0,
                          idle_s=5.0, timeout_s=10.0, clock_ns=host, sleep=host.sleep)
        assert done["stopped"] == "all" and done["polls"] == 1


def test_polling_errors_are_counted_and_a_guard_error_is_not(tmp_path):
    w = World()
    host = Host(w)
    rec = SO.Recorder(str(tmp_path / "o.csv"), "r", "objects", "vm", 1.0, 0)
    calls = [0]

    def flaky():
        calls[0] += 1
        if calls[0] <= 2:
            raise OSError("connection reset")
        return [SO.Sighting(0, "", "list", 5)]

    s = SO.observe(flaky, rec, expect=1, interval_s=1.0, idle_s=60.0, timeout_s=600.0, clock_ns=host,
                   sleep=host.sleep)
    assert (s["errors"], s["polls"], s["seen"]) == (2, 3, 1)

    def broken():
        raise OSError("down")

    with pytest.raises(RuntimeError, match="in a row"):
        SO.observe(broken, SO.Recorder(str(tmp_path / "p.csv"), "r", "objects", "vm", 1.0, 0), expect=1,
                   interval_s=1.0, idle_s=1e9, timeout_s=1e9, clock_ns=host, sleep=host.sleep)

    def live():
        raise M.GuardError("livemode")

    with pytest.raises(M.GuardError):
        SO.observe(live, SO.Recorder(str(tmp_path / "q.csv"), "r", "objects", "vm", 1.0, 0), expect=1,
                   interval_s=1.0, idle_s=60.0, timeout_s=60.0, clock_ns=host, sleep=host.sleep)


def event_payload(run, seq, typ="payment_intent.succeeded", obj="pi_9", eid="evt_1"):
    return json_dumps({"id": eid, "type": typ, "created": 1,
                       "data": {"object": {"id": obj, "metadata": {SO.RUN_KEY: run, SO.SEQ_KEY: str(seq)}}}})


def test_webhook_observer_records_verified_events_of_the_run_once(tmp_path):
    w = World()
    host = Host(w)
    rec = SO.Recorder(str(tmp_path / "w.csv"), "run-a", "webhook", "vm", 0.0, 0)
    wh, step = SO.webhook_step("whsec_unit", rec, clock_ns=host)
    assert step() == []

    def send(payload):
        sig = O.sign_payload("whsec_unit", payload, int(w.t / 1e9))
        return wh.receive(payload, sig)

    send(event_payload("run-a", 0))
    send(event_payload("run-a", 0, "charge.succeeded", "ch_9", "evt_2"))      # the same payment, second event
    send(event_payload("run-b", 1, eid="evt_3"))                              # another run
    send(event_payload("run-a", 2, "transfer.created", eid="evt_4"))          # not a payment event
    with pytest.raises(O.SignatureError):
        wh.receive(event_payload("run-a", 3, eid="evt_5"), "t=1,v1=00")
    rows = SO.read_rows(rec.path)
    assert [(r["seq"], r["kind"], r["pid_hash"]) for r in rows] == [
        ("0", "payment_intent.succeeded", SO.pid_hash("run-a", "pi_9"))]
    assert int(rows[0]["first_seen_ns"]) > T0_NS


def test_webhook_role_runs_its_receiver_and_stops_when_idle(dirs):
    pilot, _ = dirs
    w = World()
    host = Host(w)
    env = cli_env(w, host, FakeStripe(w), {"STRIPE_SECRET_KEY": KEY, "STRIPE_WEBHOOK_SECRET": "whsec_unit"})
    assert SO.main(["observe", "--role", "webhook", "--run-id", "r", "--host-label", "vm", "--pilot", "--port", "0",
                    "--idle", "5"], env) == 0
    runs = SO.read_rows(str(pilot / SO.RUNS_FILE))
    assert [(r["role"], r["stopped"], r["seen"]) for r in runs] == [("webhook", "idle", "0")]


def test_webhook_role_refuses_a_public_bind_without_the_flag(dirs):
    w = World()
    host = Host(w)
    env = cli_env(w, host, FakeStripe(w), {"STRIPE_SECRET_KEY": KEY, "STRIPE_WEBHOOK_SECRET": "whsec_unit"})
    assert SO.main(["observe", "--role", "webhook", "--run-id", "r", "--host-label", "vm", "--pilot", "--bind",
                    "0.0.0.0"], env) == 2


def test_webhook_role_needs_its_secret(dirs):
    w = World()
    host = Host(w)
    rc = SO.main(["observe", "--role", "webhook", "--run-id", "r", "--host-label", "vm", "--pilot"],
                 cli_env(w, host, FakeStripe(w)))
    assert rc == 2


# ------------------------------------------------------------------ SNTP

class FakeNtpSocket:
    """A server on true time: each exchange takes (up, proc, down) seconds from the script; ``None`` times out."""

    def __init__(self, world, host, script, **reply):
        self.world, self.host, self.script, self.reply = world, host, script, reply
        self.sent = []

    def factory(self):
        sock = self

        class One:
            def settimeout(self, s):
                sock.timeout = s

            def sendto(self, pkt, addr):
                sock.step = sock.script.pop(0)
                sock.addr, sock.pkt = addr, pkt
                if sock.step is not None:
                    sock.world.t += round(sock.step[0] * 1e9)

            def recvfrom(self, n):
                if sock.step is None:
                    raise socket.timeout("timed out")
                up, proc, down = sock.step
                t1 = sock.world.t
                sock.world.t += round(proc * 1e9)
                t2 = sock.world.t
                sock.world.t += round(down * 1e9)
                first = sock.reply.get("first", (0 << 6) | (4 << 3) | 4)
                echo = sock.reply.get("origin", sock.pkt[40:48])
                reply = bytearray(48)
                reply[0], reply[1] = first, sock.reply.get("stratum", 2)
                reply[24:32], reply[32:40], reply[40:48] = echo, SO._to_ntp(t1), SO._to_ntp(t2)
                return bytes(sock.reply.get("raw", reply)), ("203.0.113.1", 123)

            def close(self):
                pass

        return One()


def ntp(skew_s, script, **reply):
    w = World()
    host = Host(w, skew_s)
    fake = FakeNtpSocket(w, host, list(script), **reply)
    return w, host, fake


def test_sntp_recovers_the_clock_offset_and_the_round_trip():
    w, host, fake = ntp(+3.2, [(0.02, 0.001, 0.02)])
    s = SO.sntp_query("ntp.example", sock_factory=fake.factory, clock_ns=host, timeout_s=1.5)
    assert s.offset_s == pytest.approx(-3.2, abs=1e-6)       # true time minus the host clock
    assert s.rtt_s == pytest.approx(0.04, abs=1e-5)
    assert fake.addr == ("ntp.example", 123) and fake.timeout == 1.5 and fake.pkt[0] == 0x23


def test_sntp_offset_is_within_half_the_round_trip_when_the_path_is_asymmetric():
    w, host, fake = ntp(-1.0, [(0.050, 0.001, 0.010)])
    s = SO.sntp_query("ntp.example", sock_factory=fake.factory, clock_ns=host)
    assert abs(s.offset_s - 1.0) <= s.rtt_s / 2 + 1e-9 and s.rtt_s == pytest.approx(0.06, abs=1e-5)


def test_median_of_samples_and_uncertainty():
    script = [(0.01, 0.0, 0.01)] * 4 + [(0.30, 0.0, 0.01)]           # one sample with a slow outbound path
    w, host, fake = ntp(2.0, script)
    slept = []
    co = SO.measure_offset("ntp.example", 5, sock_factory=fake.factory, clock_ns=host, sleep=slept.append,
                           spacing_s=2.0)
    assert co.offset_s == pytest.approx(-2.0, abs=1e-6)               # the outlier does not move the median
    assert co.samples == 5 and slept == [2.0] * 4
    assert co.rtt_median_s == pytest.approx(0.02, abs=1e-5)
    assert co.spread_s == pytest.approx(0.145, abs=1e-4)              # half of the 0.29 s excess round trip
    assert co.uncertainty_s == pytest.approx(0.0725, abs=1e-4)        # the spread dominates half the median rtt
    quiet = ntp(2.0, [(0.01, 0.0, 0.01)] * 3)
    c2 = SO.measure_offset("ntp.example", 3, sock_factory=quiet[2].factory, clock_ns=quiet[1], sleep=lambda s: None)
    assert c2.uncertainty_s == pytest.approx(0.01, abs=1e-5)           # half the round trip


def test_sntp_timeouts_are_dropped_until_too_few_remain():
    script = [None, (0.01, 0, 0.01), None, (0.01, 0, 0.01), (0.01, 0, 0.01)]
    w, host, fake = ntp(0.5, script)
    co = SO.measure_offset("n", 5, sock_factory=fake.factory, clock_ns=host, sleep=lambda s: None)
    assert co.samples == 3
    w, host, fake = ntp(0.5, [None, (0.01, 0, 0.01), None, None])
    with pytest.raises(SO.ClockError, match="1 of 4"):
        SO.measure_offset("n", 4, sock_factory=fake.factory, clock_ns=host, sleep=lambda s: None)
    w, host, fake = ntp(0.5, [None])
    with pytest.raises(SO.ClockError, match="no SNTP answer"):
        SO.sntp_query("n", sock_factory=fake.factory, clock_ns=host)


@pytest.mark.parametrize("reply", [
    {"origin": bytes(8)},                        # does not echo the request: stale or spoofed
    {"stratum": 0},                              # kiss-of-death
    {"first": (3 << 6) | (4 << 3) | 4},          # leap indicator 3: server not synchronised
    {"first": (0 << 6) | (4 << 3) | 3},          # a client-mode packet, not a server reply
    {"raw": b"\x24" * 20},                       # short
])
def test_sntp_refuses_bad_replies(reply):
    w, host, fake = ntp(0.0, [(0.01, 0, 0.01)], **reply)
    with pytest.raises(SO.ClockError):
        SO.sntp_query("n", sock_factory=fake.factory, clock_ns=host)


def test_ntp_timestamps_round_trip():
    for ns in (T0_NS, T0_NS + 123_456_789, T0_NS + 999_999_999):
        assert abs(SO._from_ntp(SO._to_ntp(ns)) - ns) <= 1


def test_clock_command_records_the_offset_next_to_the_data(dirs):
    pilot, _ = dirs
    w, host, fake = ntp(+1.5, [(0.015, 0.0, 0.015)] * 4)
    env = cli_env(w, host, sock_factory=fake.factory)
    env.sleep = lambda s: None
    assert SO.main(["clock", "--host-label", "laptop", "--pilot", "--samples", "4"], env) == 0
    rows = SO.read_rows(str(pilot / SO.clock_file("laptop")))
    assert len(rows) == 1 and rows[0]["host"] == "laptop"
    assert float(rows[0]["offset_s"]) == pytest.approx(-1.5, abs=1e-5)
    assert set(rows[0]) >= {"offset_s", "uncertainty_s", "rtt_median_s", "samples_ok", "server", "time_utc"}


def test_clock_command_fails_cleanly_when_the_server_is_silent(dirs):
    w, host, fake = ntp(0.0, [None] * 4)
    env = cli_env(w, host, sock_factory=fake.factory)
    env.sleep = lambda s: None
    assert SO.main(["clock", "--host-label", "laptop", "--pilot", "--samples", "4"], env) == 2


# ------------------------------------------------------------------ schema and the analysis it feeds

PRODUCER_COLUMNS = ["run", "seq", "pid_hash", "created_ns", "confirmed_ns", "status", "replayed", "host", "time_utc",
                    "environment", "workers", "pause_s"]
OBSERVER_COLUMNS = ["run", "seq", "role", "pid_hash", "kind", "first_seen_ns", "poll_interval_s", "host", "since_unix",
                    "time_utc", "environment"]
CLOCK_COLUMNS = ["host", "time_utc", "server", "samples_asked", "samples_ok", "offset_s", "uncertainty_s",
                 "rtt_median_s", "rtt_min_s", "spread_s"]


def test_csv_schema(tmp_path):
    w = World()
    st, vm = FakeStripe(w), Host(w)
    prod = make_run(tmp_path, w, st, "run-a", 3, vm)
    path, _ = observe_role(tmp_path, w, st, vm, "events", "run-a", 3)
    assert list(pd.read_csv(prod).columns) == PRODUCER_COLUMNS
    assert list(pd.read_csv(path).columns) == OBSERVER_COLUMNS
    _, host, fake = ntp(1.0, [(0.01, 0, 0.01)] * 3)
    row = SO.clock_row("vm", 3, SO.measure_offset("n", 3, sock_factory=fake.factory, clock_ns=host,
                                                  sleep=lambda s: None))
    assert list(row) == CLOCK_COLUMNS
    runs = pd.read_csv(tmp_path / SO.RUNS_FILE)
    assert {"run", "role", "polls", "errors", "seen", "expected", "stopped", "poll_interval_s"} <= set(runs.columns)


def test_harness_output_feeds_the_analysis_with_each_hosts_clock_corrected(tmp_path):
    """Producer and events poller on the VM, object poller on a laptop whose clock runs 7 s ahead: after the SNTP
    correction the analysis recovers each poller's delay, the same one the fake Stripe applies."""
    from experiments.paper2 import er9_card_observers as E9

    w = World()
    st = FakeStripe(w, event_lag_s=0.9, list_lag_s=0.2)
    vm, laptop = Host(w), Host(w, skew_s=7.0)
    make_run(tmp_path, w, st, "run-a", 30, vm, pause=0.0)
    t_after = w.t
    observe_role(tmp_path, w, st, vm, "events", "run-a", 30)
    w.t = t_after
    observe_role(tmp_path, w, st, laptop, "objects", "run-a", 30)
    for label, skew in (("vm", 0.0), ("laptop", 7.0)):
        _, h, fake = ntp(skew, [(0.01, 0, 0.01)] * 3)
        co = SO.measure_offset("n", 3, sock_factory=fake.factory, clock_ns=h, sleep=lambda s: None)
        SO.append_rows(str(tmp_path / SO.clock_file(label)), [SO.clock_row(label, 3, co)])
    dl = E9.load_delays(str(tmp_path))
    assert dl.observers == ["events", "objects"] and dl.d.shape == (30, 2)
    assert (dl.d[:, 0] >= 0.89).all() and (dl.d[:, 0] <= 1.45).all()
    assert (dl.d[:, 1] >= 0.19).all() and (dl.d[:, 1] <= 0.75).all()       # without the correction: about 7.2 s
