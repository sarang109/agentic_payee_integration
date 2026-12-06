"""Observers (Paper 2): signature checks, webhook receiver, Stripe pollers and the RPC poller, on scripted transports.
No network beyond one loopback socket, no sleeping: waits advance a simulated clock."""

import json
import os
import types
import urllib.error
import urllib.request

import pytest

from experiments.measure import base_observers as BO
from experiments.measure import stripe_actions as SA
from meridian.rws import observers as O

FIX = os.path.join(os.path.dirname(__file__), "fixtures")
SECRET = "whsec_" + "unit-test-secret"


def fixture(name):
    with open(os.path.join(FIX, name)) as fh:
        return json.load(fh)


class Clock:
    def __init__(self, t=0.0):
        self.t = t

    def __call__(self):
        return self.t

    def sleep(self, dt):
        self.t += dt

    def time(self):
        return self.t

    perf_counter = time


class Http:
    """Scripted transport: ``handler(method, url, kw)`` returns an HttpResponse or a JSON-able value."""

    def __init__(self, handler):
        self.handler, self.calls = handler, []

    def request(self, method, url, **kw):
        self.calls.append((method, url, kw))
        out = self.handler(method, url, kw)
        return out if isinstance(out, O.HttpResponse) else O.HttpResponse(200, json.dumps(out).encode())


def rpc_http(chain="0x14a34", receipt=None, block=None):
    def handler(method, url, kw):
        m = kw["json"]["method"]
        if m == "eth_chainId":
            return {"result": chain}
        if m == "eth_getTransactionReceipt":
            r = receipt() if callable(receipt) else receipt
            if isinstance(r, Exception):
                raise r
            return {"result": r}
        if m == "eth_getBlockByNumber":
            b = block() if callable(block) else block
            return {"result": b}
        raise AssertionError(m)

    return Http(handler)


def event(i, typ="transfer.created", meta=None):
    return {"id": i, "type": typ, "created": 1000,
            "data": {"object": {"id": "tr_1", "metadata": meta if meta is not None else
                                {"meridian_payment": "pay_1", "meridian_hop": "1"}}}}


# ------------------------------------------------------------------ report

def test_report_validation():
    with pytest.raises(ValueError):
        O.Report(float("nan"), "s", "p", "k")
    with pytest.raises(ValueError):
        O.Report(1.0, "", "p", "k")
    assert O.Report(1.0, "s", "p", "k").detail == {}


# ------------------------------------------------------------------ signatures

def test_signature_round_trip_and_rejections():
    body = b'{"id":"evt_1"}'
    h = O.sign_payload(SECRET, body, 1000)
    assert h.startswith("t=1000,v1=")
    O.verify_signature(SECRET, body, h, now=1000)
    O.verify_signature(SECRET, body, h, now=1000 + O.DEFAULT_TOLERANCE_S)
    for bad_secret, bad_body, bad_header, now in [
        ("whsec_other", body, h, 1000),                                   # wrong secret
        (SECRET, body + b" ", h, 1000),                                   # altered payload
        (SECRET, body, h, 1000 + O.DEFAULT_TOLERANCE_S + 1),              # replay of an old delivery
        (SECRET, body, h, 1000 - O.DEFAULT_TOLERANCE_S - 1),              # timestamp from the future
        (SECRET, body, h.replace("t=1000", "t=1001"), 1000),              # timestamp not covered by the MAC
        (SECRET, body, "", 1000), (SECRET, body, "t=1000", 1000), (SECRET, body, "v1=abcd", 1000),
        (SECRET, body, "t=abc,v1=00", 1000), (SECRET, body, "t=1000,v1=é", 1000),
    ]:
        with pytest.raises(O.SignatureError):
            O.verify_signature(bad_secret, bad_body, bad_header, now)


def test_any_valid_v1_signature_passes_during_secret_rotation():
    body = b"{}"
    good = O.sign_payload(SECRET, body, 5).split("v1=")[1]
    O.verify_signature(SECRET, body, f"t=5,v1={'0' * 64},v1={good}", now=5)


# ------------------------------------------------------------------ webhook observer

def make_observer(clock=None, **kw):
    got = []
    obs = O.WebhookObserver(SECRET, got.append, clock=clock or Clock(1000.0), **kw)
    return obs, got


def deliver(obs, ev, ts=1000, secret=SECRET):
    body = json.dumps(ev).encode()
    return obs.receive(body, O.sign_payload(secret, body, ts))


def test_webhook_turns_a_verified_event_into_a_report_on_the_observers_clock():
    obs, got = make_observer(Clock(1003.5))
    r = deliver(obs, event("evt_1"))
    assert got == [r]
    assert (r.time, r.source, r.payment_id, r.kind) == (1003.5, "webhook", "pay_1", "transfer.created")
    assert r.detail == {"event_id": "evt_1", "object_id": "tr_1", "created": 1000, "hop": 1}


def test_webhook_rejects_bad_signature_and_does_not_call_back():
    obs, got = make_observer()
    with pytest.raises(O.SignatureError):
        deliver(obs, event("evt_1"), secret="whsec_wrong")
    with pytest.raises(O.SignatureError):
        deliver(obs, event("evt_1"), ts=1000 - 10_000)
    assert got == []


def test_webhook_drops_a_redelivered_event_and_rejects_non_events():
    obs, got = make_observer()
    assert deliver(obs, event("evt_1")) is not None
    assert deliver(obs, event("evt_1")) is None
    assert len(got) == 1
    for body in (b"not json", json.dumps({"hello": 1}).encode()):
        with pytest.raises(ValueError):
            obs.receive(body, O.sign_payload(SECRET, body, 1000))


def test_event_without_metadata_has_no_payment_or_hop():
    obs, _ = make_observer()
    r = deliver(obs, event("evt_9", "payout.created", meta={}))
    assert r.payment_id == "" and "hop" not in r.detail


def test_webhook_binds_to_loopback_by_default_and_hides_its_secret():
    obs, _ = make_observer()
    assert obs._bind[0] == "127.0.0.1"
    assert SECRET not in repr(obs) and SECRET not in str(obs.__dict__.get("source"))
    for host in ("0.0.0.0", "192.0.2.10", "example.com"):
        with pytest.raises(ValueError):
            make_observer(host=host)
    make_observer(host="::1")
    make_observer(host="localhost")
    make_observer(host="0.0.0.0", allow_remote=True)
    with pytest.raises(ValueError):
        O.WebhookObserver("", lambda r: None)


def test_webhook_http_server_on_loopback(capsys):
    got = []
    obs = O.WebhookObserver(SECRET, got.append, clock=lambda: 1000.0)
    try:
        obs.start()
    except OSError:
        pytest.skip("loopback sockets unavailable")
    try:
        host, port = obs.address
        assert host == "127.0.0.1"

        def post(path, body, header):
            req = urllib.request.Request(f"http://{host}:{port}{path}", data=body, method="POST",
                                         headers={"Stripe-Signature": header})
            try:
                with urllib.request.urlopen(req, timeout=5) as r:
                    return r.status
            except urllib.error.HTTPError as e:
                return e.code

        body = json.dumps(event("evt_1")).encode()
        good = O.sign_payload(SECRET, body, 1000)
        assert post("/webhook", body, good) == 200
        assert post("/webhook", body, good) == 200                       # redelivery acknowledged
        assert post("/webhook", body, O.sign_payload("whsec_x", body, 1000)) == 400
        assert post("/webhook", b"{}", O.sign_payload(SECRET, b"{}", 1000)) == 400
        assert post("/webhook", body, "") == 400
        assert post("/elsewhere", body, good) == 404
    finally:
        obs.stop()
    assert [r.detail["event_id"] for r in got] == ["evt_1"]
    seen = capsys.readouterr()
    assert SECRET not in seen.out + seen.err and "Stripe-Signature" not in seen.err


# ------------------------------------------------------------------ events poller

class EventsApi:
    """Answers GET /events from the fixture's pages in order and records the parameters."""

    def __init__(self, pages):
        self.pages, self.params = list(pages), []

    def get(self, path, params=None, account=None):
        assert path == "/events"
        self.params.append(dict(params or {}))
        return self.pages.pop(0)


def test_events_poller_pages_forward_by_cursor_and_reports_oldest_first():
    fx = fixture("observers_stripe_events.json")
    api = EventsApi(fx["poll1_pages"] + fx["poll2_pages"] + fx["poll3_pages"])
    clock = Clock(2000.0)
    p = O.EventsPoller(api, since=fx["since"], clock=clock, types=["transfer.created", "transfer.reversed"])
    first = p.poll_once()
    assert [r.detail["event_id"] for r in first] == ["evt_t01", "evt_t02", "evt_t03"]
    assert api.params[0] == {"limit": 100, "types[]": ["transfer.created", "transfer.reversed"],
                             "created[gte]": 1000}
    assert api.params[1]["starting_after"] == "evt_t02" and "ending_before" not in api.params[1]
    assert p.cursor == "evt_t03"
    second = p.poll_once()
    assert [r.detail["event_id"] for r in second] == ["evt_t04", "evt_t05"]
    assert api.params[2]["ending_before"] == "evt_t03" and "created[gte]" not in api.params[2]
    assert api.params[3]["ending_before"] == "evt_t04"
    assert p.cursor == "evt_t05"
    assert p.poll_once() == []
    assert api.params[4]["ending_before"] == "evt_t05"
    assert all(r.time == 2000.0 and r.source == "events-poll" for r in first + second)
    assert first[2].payment_id == "pay_1" and first[2].detail["hop"] == 1


def test_events_poller_never_reports_an_event_twice_even_if_pages_overlap():
    fx = fixture("observers_stripe_events.json")
    page = fx["poll1_pages"][1]                       # one event, has_more False
    api = EventsApi([page, page, page])
    p = O.EventsPoller(api, since=0, clock=Clock())
    assert len(p.poll_once()) == 1
    assert p.poll_once() == []                        # same event returned again after the cursor
    q = O.EventsPoller(api, since=0, clock=Clock(), cursor=None)
    api.pages.append(page)
    assert len(q.poll_once()) == 1                    # an independent poller has its own memory


def test_events_poller_without_since_starts_at_construction_time():
    api = EventsApi([{"data": [], "has_more": False}])
    O.EventsPoller(api, clock=Clock(1234.9)).poll_once()
    assert api.params[0]["created[gte]"] == 1234


def test_events_poller_run_polls_on_the_clock_until_timeout():
    clock = Clock()
    pages = [{"data": [], "has_more": False}] * 20
    api = EventsApi(pages)
    p = O.EventsPoller(api, since=0, clock=clock, sleep=clock.sleep)
    assert p.run(lambda r: None, every_s=2.0, timeout_s=10.0) == 0
    assert len(api.params) == 5 and clock.t == 10.0


def test_events_poller_limit_is_checked():
    with pytest.raises(ValueError):
        O.EventsPoller(EventsApi([]), limit=101)


# ------------------------------------------------------------------ object poller

class TimelineApi:
    """A Stripe object whose status follows a (seconds, status) timeline on the clock."""

    def __init__(self, clock, obj, timeline):
        self.clock, self.obj, self.timeline, self.t0, self.n = clock, obj, timeline, clock(), 0

    def get(self, path, params=None, account=None):
        self.n += 1
        el = self.clock() - self.t0
        status = [s for t, s in self.timeline if el >= t][-1]
        return {**self.obj, "status": status}


def test_object_poller_sees_succeeded_then_failed():
    fx = fixture("observers_refund_async_fail.json")
    clock = Clock()
    api = TimelineApi(clock, fx["object"], fx["timeline"])
    poller = O.ObjectPoller(api, clock=clock, sleep=clock.sleep)
    res = poller.poll_until("/refunds/re_fixture_1", lambda o: o["status"] == "failed", timeout_s=900, every_s=0.5,
                            payment_id="pay_1", hop=1)
    assert [s for _, s in res.seen] == ["succeeded", "failed"]
    assert not res.timed_out and 131.3 <= res.seconds < 131.9 and res.obj["status"] == "failed"
    assert [r.kind for r in res.reports] == ["state", "state"]
    assert [r.detail["status"] for r in res.reports] == ["succeeded", "failed"]
    assert all(r.payment_id == "pay_1" and r.detail["hop"] == 1 for r in res.reports)
    assert res.reports[1].time - res.reports[0].time >= 131.3


def test_object_poller_times_out():
    clock = Clock()
    api = TimelineApi(clock, {"id": "re_1"}, [[0.0, "pending"]])
    res = O.ObjectPoller(api, clock=clock, sleep=clock.sleep).poll_until("/refunds/re_1",
                                                                         lambda o: o["status"] == "failed", 3.0, 1.0)
    assert res.timed_out and res.seen == [(0.0, "pending")] and res.seconds > 3.0


def test_object_poller_matches_the_measurement_harness(monkeypatch):
    """The factored-out logic returns what experiments.measure.stripe_actions.poll returns on the same timeline."""
    timeline = [[0.0, "pending"], [2.2, "succeeded"], [5.1, "failed"]]
    done = lambda o: o["status"] == "failed"  # noqa: E731

    c1 = Clock()
    mine = O.ObjectPoller(TimelineApi(c1, {"id": "x"}, timeline), clock=c1, sleep=c1.sleep).poll_until(
        "/refunds/x", done, timeout_s=60, every_s=0.5)

    c2 = Clock()
    api = TimelineApi(c2, {"id": "x"}, timeline)
    monkeypatch.setattr(SA, "time", types.SimpleNamespace(perf_counter=c2, sleep=c2.sleep))
    st = types.SimpleNamespace(call=lambda method, path, data=None, account=None: api.get(path))
    obj, t, seen = SA.poll(st, "/refunds/x", done, 60, 0.5)
    assert (mine.obj, mine.seconds, mine.seen) == (obj, t, seen)
    assert api.n == 1 + len(range(0, int(5.1 / 0.5) + 1))


# ------------------------------------------------------------------ RPC poller

def test_rpc_poller_verifies_chain_id_at_construction():
    fx = fixture("observers_rpc.json")
    p = O.RpcPoller("https://rpc.example/v1/SECRETKEY", rpc_http(fx["chainId"]), clock=Clock())
    assert p.source == "rpc:rpc.example"
    for cid in ("0x2105", "0x1", "0xaa36a7"):                      # Base mainnet, Ethereum, Sepolia
        with pytest.raises(O.GuardError) as e:
            O.RpcPoller("https://rpc.example/v1/SECRETKEY", rpc_http(cid))
        assert "SECRETKEY" not in str(e.value)
    with pytest.raises(O.GuardError):
        O.require_chain_id(8453)
    assert O.require_chain_id(84532) == 84532


def test_rpc_error_messages_do_not_leak_the_url_key():
    http = Http(lambda m, u, kw: O.HttpResponse(500))
    with pytest.raises(RuntimeError) as e:
        O.rpc_call(http, "https://rpc.example/v1/SECRETKEY", "eth_chainId", [])
    assert "SECRETKEY" not in str(e.value)
    http = Http(lambda m, u, kw: {"error": {"code": -32000}})
    with pytest.raises(RuntimeError) as e:
        O.rpc_call(http, "https://rpc.example/v1/SECRETKEY?apikey=SECRETKEY", "eth_chainId", [])
    assert "SECRETKEY" not in str(e.value)


def test_rpc_poller_watch_reports_when_the_receipt_appears():
    fx = fixture("observers_rpc.json")
    clock = Clock(10.0)
    http = rpc_http(fx["chainId"], receipt=lambda: fx["receipt"] if clock() >= 11.0 else None)
    p = O.RpcPoller("https://rpc.example", http, clock=clock, sleep=clock.sleep)
    w = p.watch(fx["receipt"]["transactionHash"], timeout_s=5, every_s=0.25, payment_id="pay_1", hop=0)
    assert w.delay_s == pytest.approx(1.0) and w.errors == 0
    r = w.report
    assert (r.kind, r.source, r.payment_id, r.time) == ("receipt", "rpc:rpc.example", "pay_1", 11.0)
    assert r.detail == {"tx": fx["receipt"]["transactionHash"], "block": 16, "status": 1, "hop": 0}


def test_rpc_poller_counts_errors_and_times_out():
    clock = Clock()

    def receipt():
        raise ConnectionError("down")

    http = rpc_http(receipt=receipt)
    p = O.RpcPoller("https://rpc.example", http, clock=clock, sleep=clock.sleep)
    w = p.watch("0xabc", timeout_s=1.0, every_s=0.25)
    assert w.report is None and w.delay_s is None and w.errors == 4


def test_watch_all_gives_each_observer_its_own_delay():
    clock = Clock()
    rcpt = {"blockNumber": "0x1", "status": "0x1"}
    delays = {"a.example": 0.5, "b.example": 1.25, "c.example": None}

    def mk(host):
        d = delays[host]
        http = rpc_http(receipt=lambda: rcpt if d is not None and clock() >= d else None)
        return O.RpcPoller(f"https://{host}", http, clock=clock, sleep=clock.sleep)

    pollers = [mk(h) for h in delays]
    out = O.watch_all(pollers, "0xabc", timeout_s=3.0, every_s=0.25, payment_id="pay_1")
    assert out["rpc:a.example"].delay_s == pytest.approx(0.5)
    assert out["rpc:b.example"].delay_s == pytest.approx(1.25)
    assert out["rpc:c.example"].report is None
    with pytest.raises(ValueError):
        O.watch_all([], "0xabc", timeout_s=1)


def test_block_info_matches_the_measurement_harness(monkeypatch):
    """Same scripted node, same answer as base_observers.block_info (the sealed block appears on the third try)."""
    fx = fixture("observers_rpc.json")

    def script():
        n = {"blk": 0}

        def rpc(method, params):
            if method == "eth_getTransactionReceipt":
                return fx["receipt"]
            n["blk"] += 1
            return fx["block"] if n["blk"] >= 3 else None
        return rpc

    c1 = Clock()
    s1 = script()
    http = Http(lambda m, u, kw: {"result": s1(kw["json"]["method"], kw["json"]["params"])}
                if kw["json"]["method"] != "eth_chainId" else {"result": "0x14a34"})
    pollers = [O.RpcPoller("https://rpc.example", http, clock=c1, sleep=c1.sleep)]
    mine = O.block_info(pollers, "0xabc", tries=5, wait=0.5)

    c2 = Clock()
    s2 = script()
    monkeypatch.setattr(BO, "time", types.SimpleNamespace(time=c2, sleep=c2.sleep))
    monkeypatch.setattr(BO, "rpc", lambda url, method, params, timeout=10.0: s2(method, params))
    theirs = BO.block_info(["https://rpc.example"], "0xabc", tries=5, wait=0.5)
    assert mine == theirs and mine["block"] == 16 and mine["block_time"] == 100 and mine["status"] == 1


def test_block_info_reports_an_error_if_the_block_never_appears():
    clock = Clock()
    http = rpc_http(receipt={"blockNumber": "0x1", "status": "0x1"}, block=None)
    p = O.RpcPoller("https://rpc.example", http, clock=clock, sleep=clock.sleep)
    assert "error" in O.block_info([p], "0xabc", tries=2, wait=0.1)


def test_default_http_client_is_requests_and_lowercases_headers(monkeypatch):
    seen = {}

    class R:
        status_code, content, headers = 200, b'{"a":1}', {"Idempotent-Replayed": "true"}

    class S:
        def request(self, method, url, **kw):
            seen.update(kw, method=method)
            return R()

    h = O.RequestsHttp()
    monkeypatch.setattr(h, "_session", S())
    r = h.request("GET", "https://x.example", params={"a": 1}, auth=("k", ""), timeout=3.0)
    assert r.json() == {"a": 1} and r.headers == {"idempotent-replayed": "true"} and seen["auth"] == ("k", "")
