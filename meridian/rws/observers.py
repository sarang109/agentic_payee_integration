"""Observers: sources of the reports that start an undo (Paper 2, MERIDIAN-R).

Under T3(a) a verifier acts on hop j no earlier than the first unsuppressed relevant report for j plus the decision
delay, so everything the undo loop knows about a diversion arrives as a ``Report(time, source, payment_id, kind,
detail)``: ``time`` is when the observer saw it on the verifier's clock (not the event's own timestamp, which goes in
``detail``), ``source`` names the observer, ``kind`` is the event type or state.

    WebhookObserver  small HTTP receiver on the standard library; Stripe-style signature check (HMAC-SHA256 over
                     ``timestamp.payload`` with a tolerance window); binds to localhost unless told otherwise
    EventsPoller     Stripe Events API, cursor-based, de-duplicating
    ObjectPoller     polls one Stripe object until a state predicate holds or a timeout (the logic of
                     ``experiments.measure.stripe_actions.poll``)
    RpcPoller        ``eth_getTransactionReceipt`` at one Base Sepolia RPC (the logic of
                     ``experiments.measure.base_observers.watch`` and ``block_info``); refuses any other chain

Every network call goes through an injectable ``HttpClient`` and every wait through an injectable clock and sleep, so
tests run on recorded or scripted transports without sleeping. Secrets (webhook signing secret, API keys, RPC URLs
that embed a key) are never logged and never put in an error message.
"""

from __future__ import annotations

import hmac
import ipaddress
import json
import math
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, List, Mapping, Optional, Protocol, Sequence, Tuple
from urllib.parse import urlsplit

import requests

USER_AGENT = "meridian-r/2 (low-rate sandbox client)"
BASE_SEPOLIA_CHAIN_ID = 84532
SIGNATURE_HEADER = "Stripe-Signature"
DEFAULT_TOLERANCE_S = 300
PAYMENT_KEY = "meridian_payment"   # metadata keys that tie a Stripe object to a payment and a route hop
HOP_KEY = "meridian_hop"
RPC_POLL_S = 0.25

Clock = Callable[[], float]
Sleep = Callable[[float], None]


class GuardError(RuntimeError):
    """A refused target: wrong chain."""


class SignatureError(ValueError):
    """A webhook whose signature is missing, malformed, stale or wrong."""


@dataclass(frozen=True)
class Report:
    time: float
    source: str
    payment_id: str
    kind: str
    detail: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not math.isfinite(self.time):
            raise ValueError("report time must be finite")
        if not self.source or not self.kind:
            raise ValueError("a report needs a source and a kind")
        if not isinstance(self.payment_id, str):
            raise ValueError("payment_id must be a string")


# ------------------------------------------------------------------ transport

@dataclass(frozen=True)
class HttpResponse:
    status: int
    body: bytes = b""
    headers: Mapping[str, str] = field(default_factory=dict)   # lower-case names

    def json(self) -> Any:
        return json.loads(self.body or b"null")


class HttpClient(Protocol):
    def request(self, method: str, url: str, *, headers: Optional[Mapping[str, str]] = None,
                params: Optional[Mapping[str, Any]] = None, data: Optional[Mapping[str, Any]] = None,
                json: Optional[Any] = None, auth: Optional[Tuple[str, str]] = None,
                timeout: float = 30.0) -> HttpResponse: ...


class RequestsHttp:
    """The default client, on ``requests``."""

    def __init__(self) -> None:
        self._session = requests.Session()

    def request(self, method: str, url: str, *, headers: Optional[Mapping[str, str]] = None,
                params: Optional[Mapping[str, Any]] = None, data: Optional[Mapping[str, Any]] = None,
                json: Optional[Any] = None, auth: Optional[Tuple[str, str]] = None,
                timeout: float = 30.0) -> HttpResponse:
        r = self._session.request(method, url, headers=dict(headers or {}), params=params, data=data, json=json,
                                  auth=auth, timeout=timeout)
        return HttpResponse(r.status_code, r.content, {k.lower(): v for k, v in r.headers.items()})


class StripeReader(Protocol):
    def get(self, path: str, params: Optional[Mapping[str, Any]] = None, account: Optional[str] = None) -> dict: ...


# ------------------------------------------------------------------ chain guard (copy of experiments.measure)

def _redact(url: str) -> str:
    """Scheme and host only: RPC URLs often carry an API key in the path or query."""
    p = urlsplit(url)
    return f"{p.scheme}://{p.hostname}" if p.hostname else "<rpc>"


def rpc_call(http: HttpClient, url: str, method: str, params: list, timeout: float = 10.0) -> Any:
    r = http.request("POST", url, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
                     headers={"User-Agent": USER_AGENT}, timeout=timeout)
    if r.status >= 400:
        raise RuntimeError(f"rpc http {r.status} from {_redact(url)}")
    out = r.json()
    if "error" in out:
        raise RuntimeError(f"rpc error from {_redact(url)}: {out['error']}")
    return out["result"]


def rpc_chain_id(http: HttpClient, url: str, timeout: float = 15.0) -> int:
    return int(rpc_call(http, url, "eth_chainId", [], timeout), 16)


def require_chain_id(chain_id: int) -> int:
    if chain_id != BASE_SEPOLIA_CHAIN_ID:
        raise GuardError(f"chain id {chain_id} refused; only Base Sepolia ({BASE_SEPOLIA_CHAIN_ID}) is allowed")
    return chain_id


def require_base_sepolia(http: HttpClient, url: str) -> str:
    """Refuse any RPC endpoint that is not Base Sepolia."""
    cid = rpc_chain_id(http, url)
    if cid != BASE_SEPOLIA_CHAIN_ID:
        raise GuardError(f"{_redact(url)} reports chain id {cid}; only Base Sepolia ({BASE_SEPOLIA_CHAIN_ID}) "
                         "is allowed")
    return url


# ------------------------------------------------------------------ Stripe events as reports

def event_report(event: Mapping[str, Any], source: str, time_: float, payment_key: str = PAYMENT_KEY,
                 hop_key: str = HOP_KEY) -> Report:
    """A Stripe event as a report. The payment and hop come from the object's metadata (``payment_key`` and
    ``hop_key``); an event without them has an empty payment id and no hop, so no undo loop acts on it."""
    if not isinstance(event, Mapping) or not event.get("id") or not event.get("type"):
        raise ValueError("a Stripe event needs an id and a type")
    obj = (event.get("data") or {}).get("object") or {}
    meta = obj.get("metadata") or {}
    detail: Dict[str, Any] = {"event_id": event["id"], "object_id": obj.get("id"), "created": event.get("created")}
    hop = meta.get(hop_key)
    if isinstance(hop, str) and hop.isdigit():
        detail["hop"] = int(hop)
    return Report(time_, source, str(meta.get(payment_key) or ""), str(event["type"]), detail)


class _Seen:
    """Bounded set of ids, oldest evicted first."""

    def __init__(self, limit: int = 100_000) -> None:
        self._ids: "OrderedDict[str, None]" = OrderedDict()
        self._limit = limit

    def add(self, x: str) -> bool:
        """True if x is new."""
        if x in self._ids:
            return False
        self._ids[x] = None
        if len(self._ids) > self._limit:
            self._ids.popitem(last=False)
        return True


# ------------------------------------------------------------------ webhook receiver

def sign_payload(secret: str, payload: bytes, timestamp: int) -> str:
    """The ``Stripe-Signature`` header value for ``payload``: ``t=<timestamp>,v1=<hex HMAC-SHA256 of
    "<timestamp>.<payload>">``."""
    mac = hmac.new(secret.encode(), str(int(timestamp)).encode() + b"." + payload, sha256).hexdigest()
    return f"t={int(timestamp)},v1={mac}"


def verify_signature(secret: str, payload: bytes, header: str, now: float,
                     tolerance_s: float = DEFAULT_TOLERANCE_S) -> None:
    """Raise ``SignatureError`` unless some ``v1`` signature in the header matches and its timestamp is within
    ``tolerance_s`` of ``now`` (in either direction: a replayed old webhook and a forged future one both fail)."""
    ts, sigs = None, []
    for part in (header or "").split(","):
        k, _, v = part.strip().partition("=")
        if k == "t":
            ts = v
        elif k == "v1":
            sigs.append(v)
    if ts is None or not ts.isdigit() or not sigs:
        raise SignatureError("malformed signature header")
    if abs(now - int(ts)) > tolerance_s:
        raise SignatureError("timestamp outside the tolerance window")
    want = hmac.new(secret.encode(), ts.encode() + b"." + payload, sha256).hexdigest()
    if not any(hmac.compare_digest(want.encode(), s.encode("ascii", "replace")) for s in sigs):
        raise SignatureError("signature mismatch")


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class WebhookObserver:
    """Receive Stripe-style webhooks and turn each verified, new event into a ``Report`` passed to ``on_report``.

    ``receive`` is the whole logic (verification, de-duplication by event id, report); ``start`` serves it over HTTP
    on ``host:port`` (port 0 picks a free one, see ``address``). A bad signature is answered 400 without a body that
    says why, a repeated event id is acknowledged and dropped (Stripe retries deliveries). Binding to anything but
    a loopback address needs ``allow_remote=True``; put TLS and a proxy in front of it in that case.
    """

    def __init__(self, secret: str, on_report: Callable[[Report], None], *, host: str = "127.0.0.1", port: int = 0,
                 path: str = "/webhook", tolerance_s: float = DEFAULT_TOLERANCE_S, clock: Clock = time.time,
                 source: str = "webhook", allow_remote: bool = False, max_body: int = 1 << 20,
                 payment_key: str = PAYMENT_KEY, hop_key: str = HOP_KEY) -> None:
        if not secret:
            raise ValueError("a webhook signing secret is required")
        if tolerance_s <= 0:
            raise ValueError("tolerance_s must be positive")
        if not _is_loopback(host) and not allow_remote:
            raise ValueError(f"{host!r} is not a loopback address; pass allow_remote=True to bind to it")
        self._secret = secret
        self._on_report, self._clock, self._seen = on_report, clock, _Seen()
        self._lock = threading.Lock()
        self.source, self.path, self.tolerance_s, self.max_body = source, path, tolerance_s, max_body
        self._keys = (payment_key, hop_key)
        self._bind = (host, port)
        self._server: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    def __repr__(self) -> str:
        return f"WebhookObserver(source={self.source!r}, path={self.path!r})"

    def receive(self, payload: bytes, signature: str) -> Optional[Report]:
        """The report for a verified new event, None for a duplicate; ``SignatureError`` for a bad signature and
        ``ValueError`` for a payload that is not a Stripe event."""
        now = self._clock()
        verify_signature(self._secret, payload, signature, now, self.tolerance_s)
        try:
            event = json.loads(payload)
        except ValueError as e:
            raise ValueError("webhook payload is not JSON") from e
        report = event_report(event, self.source, now, *self._keys)
        with self._lock:
            if not self._seen.add(report.detail["event_id"]):
                return None
        self._on_report(report)
        return report

    @property
    def address(self) -> Tuple[str, int]:
        if self._server is None:
            raise RuntimeError("not started")
        host, port = self._server.server_address[:2]
        return str(host), int(port)

    def start(self) -> "WebhookObserver":
        if self._server is not None:
            raise RuntimeError("already started")
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 - http.server API
                if self.path != owner.path:
                    return self._reply(404)
                try:
                    n = int(self.headers.get("Content-Length", ""))
                except ValueError:
                    return self._reply(411)
                if not 0 <= n <= owner.max_body:
                    return self._reply(413)
                body = self.rfile.read(n)
                try:
                    owner.receive(body, self.headers.get(SIGNATURE_HEADER, ""))
                except (SignatureError, ValueError):
                    return self._reply(400)
                except Exception:  # noqa: BLE001 - the observer's callback failed; the sender retries
                    return self._reply(500)
                self._reply(200)

            def _reply(self, code: int) -> None:
                self.send_response(code)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *args: Any) -> None:  # request lines and headers can carry secrets
                pass

        self._server = ThreadingHTTPServer(self._bind, Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._thread.join()
            self._server = self._thread = None

    def __enter__(self) -> "WebhookObserver":
        return self.start()

    def __exit__(self, *exc: Any) -> None:
        self.stop()


# ------------------------------------------------------------------ Stripe pollers

class EventsPoller:
    """Poll the Stripe Events API. The cursor is the newest event id seen: later polls ask for events newer than it
    (``ending_before``) and page on while ``has_more``. Event ids already seen are dropped, so a repeated page or a
    restart with an overlapping window reports each event once. With no cursor the first poll asks for events created
    at or after ``since`` (default: construction time, so never the account's history) and pages back
    (``starting_after``) while ``has_more``.

    The paging semantics are exercised here only against scripted transports; confirm them in a pilot before a
    reported run."""

    def __init__(self, api: StripeReader, *, source: str = "events-poll", since: Optional[int] = None,
                 types: Optional[Sequence[str]] = None, limit: int = 100, clock: Clock = time.time,
                 sleep: Sleep = time.sleep, cursor: Optional[str] = None, payment_key: str = PAYMENT_KEY,
                 hop_key: str = HOP_KEY) -> None:
        if not 1 <= limit <= 100:
            raise ValueError("limit must be in [1, 100]")
        self._api, self.source, self._clock, self._sleep = api, source, clock, sleep
        self._since = int(clock()) if since is None else int(since)
        self._types, self._limit, self._keys = list(types or ()), limit, (payment_key, hop_key)
        self.cursor = cursor
        self._seen = _Seen()

    def poll_once(self) -> List[Report]:
        """New events as reports, oldest first."""
        params: Dict[str, Any] = {"limit": self._limit}
        if self._types:
            params["types[]"] = self._types
        newest_first: List[dict] = []
        if self.cursor is None:
            params["created[gte]"] = self._since
            while True:                                  # pages run from newer to older events
                page = self._api.get("/events", params)
                data = page.get("data") or []
                newest_first += data
                if not page.get("has_more") or not data:
                    break
                params["starting_after"] = data[-1]["id"]
        else:
            params["ending_before"] = self.cursor
            blocks: List[List[dict]] = []
            while True:                                  # each page is newer than the one before it
                page = self._api.get("/events", params)
                data = page.get("data") or []
                blocks.append(data)
                if not page.get("has_more") or not data:
                    break
                params["ending_before"] = data[0]["id"]
            newest_first = [e for block in reversed(blocks) for e in block]
        now = self._clock()
        if newest_first:
            self.cursor = newest_first[0]["id"]
        return [event_report(e, self.source, now, *self._keys) for e in reversed(newest_first)
                if self._seen.add(e["id"])]

    def run(self, on_report: Callable[[Report], None], *, every_s: float = 1.0, timeout_s: float) -> int:
        """Poll every ``every_s`` seconds for ``timeout_s``; returns the number of reports delivered."""
        t0, n = self._clock(), 0
        while self._clock() - t0 < timeout_s:
            for r in self.poll_once():
                on_report(r)
                n += 1
            self._sleep(every_s)
        return n


@dataclass
class PollResult:
    obj: dict
    seconds: float
    seen: List[Tuple[float, Optional[str]]]      # (seconds since the first poll, status) at each change
    timed_out: bool
    reports: List[Report]


class ObjectPoller:
    """Poll one Stripe object until ``done(obj)`` or ``timeout_s`` passes (as the measurement harness does)."""

    def __init__(self, api: StripeReader, *, source: str = "object-poll", clock: Clock = time.time,
                 sleep: Sleep = time.sleep) -> None:
        self._api, self.source, self._clock, self._sleep = api, source, clock, sleep

    def poll_until(self, path: str, done: Callable[[dict], bool], timeout_s: float, every_s: float = 0.5, *,
                   payment_id: str = "", hop: Optional[int] = None, account: Optional[str] = None) -> PollResult:
        t0, seen, reports = self._clock(), [], []
        while True:
            obj = self._api.get(path, None, account)
            t = self._clock() - t0
            status = obj.get("status")
            if not seen or seen[-1][1] != status:
                seen.append((round(t, 3), status))
                detail: Dict[str, Any] = {"path": path, "status": status}
                if hop is not None:
                    detail["hop"] = hop
                reports.append(Report(self._clock(), self.source, payment_id, "state", detail))
            if done(obj) or t > timeout_s:
                return PollResult(obj, t, seen, not done(obj), reports)
            self._sleep(every_s)


# ------------------------------------------------------------------ listing pollers (no tags, no events)

TRANSFER_LISTED, BALANCE_OUTFLOW = "transfer.listed", "balance.outflow"


def transfer_detail(obj: Mapping[str, Any]) -> Dict[str, Any]:
    """What the processor records about a transfer object, as a report's detail. ``metadata`` is written by whoever
    made the transfer: a hint, never evidence."""
    dest, src = obj.get("destination"), obj.get("source_transaction")
    return {"object_id": obj.get("id"), "destination": dest if isinstance(dest, str) else None,
            "amount": obj.get("amount"), "currency": obj.get("currency"),
            "source_transaction": src if isinstance(src, str) else None, "created": obj.get("created"),
            "amount_reversed": obj.get("amount_reversed", 0), "metadata": dict(obj.get("metadata") or {})}


class _ListPoller:
    """Shared by the two listing observers: ask a Stripe list endpoint for everything created at or after ``since``
    on every poll (no cursor, so a listing lag cannot hide an entry behind it), page back while ``has_more`` and
    report each id once. The reports carry no payment id: which payment a movement belongs to is the verifier's
    attribution (``discovery.Reconciler``), never the mover's tag."""

    path = ""
    kind = ""

    def __init__(self, api: StripeReader, *, source: str, since: Optional[int] = None, limit: int = 100,
                 clock: Clock = time.time, sleep: Sleep = time.sleep) -> None:
        if not 1 <= limit <= 100:
            raise ValueError("limit must be in [1, 100]")
        self._api, self.source, self._clock, self._sleep = api, source, clock, sleep
        self._since = int(clock()) if since is None else int(since)
        self._limit = limit
        self._seen = _Seen()

    def _params(self) -> Dict[str, Any]:
        return {"limit": self._limit, "created[gte]": self._since}

    def _key(self, obj: Mapping[str, Any]) -> Optional[str]:
        return obj.get("id")

    def _detail(self, obj: Mapping[str, Any]) -> Dict[str, Any]:
        raise NotImplementedError

    def poll_once(self) -> List[Report]:
        """Entries not reported before, oldest first."""
        params = self._params()
        newest_first: List[dict] = []
        while True:
            page = self._api.get(self.path, params)
            data = page.get("data") or []
            newest_first += data
            if not page.get("has_more") or not data:
                break
            params["starting_after"] = data[-1]["id"]
        now = self._clock()
        out = []
        for obj in reversed(newest_first):
            key = self._key(obj)
            if key and self._seen.add(key):
                out.append(Report(now, self.source, "", self.kind, self._detail(obj)))
        return out

    def run(self, on_report: Callable[[Report], None], *, every_s: float = 1.0, timeout_s: float) -> int:
        t0, n = self._clock(), 0
        while self._clock() - t0 < timeout_s:
            for r in self.poll_once():
                on_report(r)
                n += 1
            self._sleep(every_s)
        return n


class TransferListPoller(_ListPoller):
    """The platform's outbound transfers from ``GET /transfers``, independent of the Events API and of metadata. Each
    report's detail holds what the processor itself records about the transfer: ``object_id``, ``destination``,
    ``amount``, ``currency``, ``source_transaction`` (the charge that funded it, or None), ``created``,
    ``amount_reversed``, and ``metadata`` (written by whoever made the transfer: a hint, never evidence)."""

    path, kind = "/transfers", TRANSFER_LISTED

    def __init__(self, api: StripeReader, *, source: str = "list-poll", **kw: Any) -> None:
        super().__init__(api, source=source, **kw)

    def _detail(self, obj: Mapping[str, Any]) -> Dict[str, Any]:
        return transfer_detail(obj)


class TransferEventPoller(_ListPoller):
    """The Events API's ``transfer.created`` events as transfer reports (the same detail as ``TransferListPoller``),
    for a verifier that reads transfers from the event stream and takes nothing from the event's metadata. Events
    are asked for from ``since`` on every poll; the report time is the poll time, so a listing lag shows as lateness."""

    path, kind = "/events", TRANSFER_LISTED

    def __init__(self, api: StripeReader, *, source: str = "events-poll", **kw: Any) -> None:
        super().__init__(api, source=source, **kw)

    def _params(self) -> Dict[str, Any]:
        return {**super()._params(), "types[]": ["transfer.created"]}

    def _detail(self, obj: Mapping[str, Any]) -> Dict[str, Any]:
        return {**transfer_detail((obj.get("data") or {}).get("object") or {}), "event_id": obj.get("id")}


class BalancePoller(_ListPoller):
    """The platform balance's transfer debits from ``GET /balance_transactions?type=transfer``: a second record of the
    same outflows, kept by the processor's ledger rather than the transfer list or the event stream. Each report is
    one debit: ``object_id`` is the transfer it belongs to, ``amount`` the positive amount that left the balance."""

    path, kind = "/balance_transactions", BALANCE_OUTFLOW

    def __init__(self, api: StripeReader, *, source: str = "balance-poll", **kw: Any) -> None:
        super().__init__(api, source=source, **kw)

    def _params(self) -> Dict[str, Any]:
        return {**super()._params(), "type": "transfer"}

    def _detail(self, obj: Mapping[str, Any]) -> Dict[str, Any]:
        src = obj.get("source")
        return {"object_id": src if isinstance(src, str) else None, "txn": obj.get("id"),
                "amount": abs(obj.get("amount") or 0), "created": obj.get("created")}


# ------------------------------------------------------------------ RPC poller

@dataclass(frozen=True)
class RpcWatch:
    report: Optional[Report]
    delay_s: Optional[float]     # seconds from t0 until the receipt was first returned (None: not before timeout)
    errors: int


class RpcPoller:
    """One Base Sepolia RPC as an observer of transaction receipts. The chain id is read at construction and any
    endpoint that does not report 84532 is refused."""

    def __init__(self, url: str, http: HttpClient, *, source: Optional[str] = None, clock: Clock = time.time,
                 sleep: Sleep = time.sleep) -> None:
        self._url = require_base_sepolia(http, url)
        self._http, self._clock, self._sleep = http, clock, sleep
        self.source = source or f"rpc:{urlsplit(url).hostname}"

    def __repr__(self) -> str:
        return f"RpcPoller(source={self.source!r})"

    def receipt(self, tx_hash: str) -> Optional[dict]:
        return rpc_call(self._http, self._url, "eth_getTransactionReceipt", [tx_hash])

    def _report(self, tx_hash: str, rc: dict, payment_id: str, hop: Optional[int]) -> Report:
        detail: Dict[str, Any] = {"tx": tx_hash, "block": int(rc["blockNumber"], 16), "status": int(rc["status"], 16)}
        if hop is not None:
            detail["hop"] = hop
        return Report(self._clock(), self.source, payment_id, "receipt", detail)

    def poll_receipt(self, tx_hash: str, payment_id: str = "", hop: Optional[int] = None) -> Optional[Report]:
        rc = self.receipt(tx_hash)
        return None if rc is None else self._report(tx_hash, rc, payment_id, hop)

    def watch(self, tx_hash: str, *, timeout_s: float, every_s: float = RPC_POLL_S, payment_id: str = "",
              hop: Optional[int] = None, t0: Optional[float] = None) -> RpcWatch:
        """Poll until the receipt appears or ``timeout_s`` has passed since ``t0`` (default: now); an RPC error is
        counted and retried."""
        t0 = self._clock() if t0 is None else t0
        errors = 0
        while self._clock() - t0 < timeout_s:
            try:
                rc = self.receipt(tx_hash)
                if rc is not None:
                    return RpcWatch(self._report(tx_hash, rc, payment_id, hop), self._clock() - t0, errors)
            except Exception:  # noqa: BLE001 - counted, as in the measurement harness
                errors += 1
            self._sleep(every_s)
        return RpcWatch(None, None, errors)


def watch_all(pollers: Sequence[RpcPoller], tx_hash: str, *, timeout_s: float, every_s: float = RPC_POLL_S,
              payment_id: str = "", hop: Optional[int] = None, t0: Optional[float] = None) -> Dict[str, RpcWatch]:
    """Poll every RPC each round until each has returned the receipt or the timeout passes: the per-observer delays
    of ``base_observers.watch``, on one thread so a simulated clock drives it. Keyed by observer source."""
    if not pollers:
        raise ValueError("no pollers")
    clock, sleep = pollers[0]._clock, pollers[0]._sleep
    t0 = clock() if t0 is None else t0
    out: Dict[str, RpcWatch] = {}
    errors = {p.source: 0 for p in pollers}
    while clock() - t0 < timeout_s and len(out) < len(pollers):
        for p in pollers:
            if p.source in out:
                continue
            try:
                rc = p.receipt(tx_hash)
                if rc is not None:
                    out[p.source] = RpcWatch(p._report(tx_hash, rc, payment_id, hop), clock() - t0, errors[p.source])
            except Exception:  # noqa: BLE001
                errors[p.source] += 1
        if len(out) < len(pollers):
            sleep(every_s)
    return {p.source: out.get(p.source, RpcWatch(None, None, errors[p.source])) for p in pollers}


def block_info(pollers: Sequence[RpcPoller], tx_hash: str, tries: int = 20, wait: float = 0.5) -> Dict[str, Any]:
    """Block number, timestamp and status of a transaction. A receipt can come from a preconfirmation before its
    block is sealed on every node, so each RPC is retried; ``block_seen_s`` is the delay until the sealed block was
    visible (after the receipt)."""
    if not pollers:
        raise ValueError("no pollers")
    clock, sleep = pollers[0]._clock, pollers[0]._sleep
    t0 = clock()
    last = "receipt or block not available"
    for _ in range(tries):
        for p in pollers:
            try:
                rc = p.receipt(tx_hash)
                blk = rpc_call(p._http, p._url, "eth_getBlockByNumber", [rc["blockNumber"], False]) if rc else None
                if rc and blk:
                    return {"block": int(rc["blockNumber"], 16), "block_time": int(blk["timestamp"], 16),
                            "status": int(rc["status"], 16), "block_seen_s": round(clock() - t0, 3)}
            except Exception as e:  # noqa: BLE001 - recorded if every try fails
                last = str(e)
        sleep(wait)
    return {"error": last}
