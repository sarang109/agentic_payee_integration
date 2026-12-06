"""Stripe test mode: card-rail observers measured jointly from separate hosts (E-R9, Paper 2 Amendment 2).

    python -m experiments.measure.stripe_observers produce --host-label vm --n 500 [--pilot]
    python -m experiments.measure.stripe_observers observe --role events  --run-id R --host-label vm  --n 500
    python -m experiments.measure.stripe_observers observe --role objects --run-id R --host-label laptop --n 500
    python -m experiments.measure.stripe_observers observe --role webhook --run-id R --host-label vm --n 500
    python -m experiments.measure.stripe_observers clock   --host-label vm|laptop   [--pilot]

Design. A producer creates ``--n`` test card payments (automatic capture, ``pm_card_visa``). Each carries the
metadata ``meridian_run=<run id>`` and ``meridian_seq=<n>``, so every observer finds the run's payments on its own,
through the API, with no shared file and no coordination. Each observer runs on its own host and writes the time it
first saw each payment on that host's clock:

  events    Events API poller: ``payment_intent.succeeded`` and ``charge.succeeded`` events (the list endpoint
            ``/events``, cursor-based)
  objects   object poller: lists the PaymentIntents of the run (``/payment_intents``) and GETs each one that is not
            yet ``succeeded`` until it is; a payment counts as seen when its status is first read as ``succeeded``
  webhook   optional: a signed webhook receiver (``meridian.rws.observers.WebhookObserver``); only when the operator
            can expose an endpoint. Delivery to a public endpoint is not assumed: with the two pollers alone the
            analysis has k = 2 observers and says so.

Clocks. The hosts differ (a cloud VM and a laptop), so the timestamps are not comparable until each host's offset
from an NTP server is known. ``clock`` runs a minimal SNTP client (standard library, UDP), takes several samples and
records the median offset and its uncertainty in ``er9_clock_<label>.csv`` next to the data; run it before and after
a run (the analysis takes the median and widens the uncertainty by the drift it sees). ``experiments.paper2
.er9_card_observers`` corrects every host's timestamps and refuses a host whose offset is missing or too uncertain.

Files, in the registration's raw directory (``--pilot``: the pilot directory), one set per host:
  er9_producer.csv              one row per payment: run, seq, pid_hash, created_ns (just before the request is sent),
                                confirmed_ns (when the response arrived), status, replayed, host
  er9_obs_<role>.csv            one row per payment first seen: run, seq, role, pid_hash, kind, first_seen_ns,
                                poll_interval_s, host
  er9_runs.csv                  one row per observer run: polls, errors, payments seen, why it stopped
  er9_clock_<label>.csv         SNTP records of each host

``pid_hash`` is a 12-hex-digit hash of the run id and the PaymentIntent id: the analysis can check that an observer
saw the producer's payment without the data files carrying payment ids. A charge event carries the run and sequence
in its metadata but not the PaymentIntent id, so its row has an empty ``pid_hash``; the join key is (run, seq).

Poll rates. Both pollers default to 0.5 s (2 requests per second each, one page per poll), the producer to 2 workers
pausing 1 s (about 1 write per second). The delay an observer reports is quantised by its poll interval (uniform on
[0, interval]), so the analysis needs a threshold of at least about one interval; 0.5 s resolves delays of 1 s and
above and halving it doubles the load on the same account. Stripe documents rate limits per account and mode; the test-
mode figure used here (about 25 requests per second) is from memory and has not been checked, so rate-limited (429) and
server-error attempts are retried with backoff and a polling error is counted, never fatal until 60 in a row.

Needs STRIPE_SECRET_KEY=sk_test_... (and STRIPE_WEBHOOK_SECRET for the webhook role); a live or restricted key is
refused before any request, and so is any response that reports ``livemode: true``. Reported data (no ``--pilot``)
need the Paper 2 registration and every amendment locked (``require_registration``).
"""

from __future__ import annotations

import argparse
import os
import re
import secrets
import socket
import statistics
import struct
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from meridian.rws import observers as O

from . import (USER_AGENT, GuardError, append_rows, heartbeat, require_registration, require_stripe_test_key, utc)

API = "https://api.stripe.com/v1"
PM_VISA = "pm_card_visa"
AMOUNT = 1000                      # 10.00 in test mode
RUN_KEY = "meridian_run"           # PaymentIntent metadata that ties a payment to a run and a position in it
SEQ_KEY = "meridian_seq"
EVENT_TYPES = ("payment_intent.succeeded", "charge.succeeded")
ROLES = ("events", "objects", "webhook")
PRODUCER_FILE = "er9_producer.csv"
RUNS_FILE = "er9_runs.csv"
RETRIES = 6
MAX_CONSECUTIVE_ERRORS = 60
DEFAULT_INTERVAL_S = 0.5
DEFAULT_LOOKBACK_S = 60            # events created this long before the observer started are still read
NTP_UNIX_EPOCH_S = 2_208_988_800   # seconds from 1900-01-01 to 1970-01-01
NTP_PORT = 123
DEFAULT_NTP_SERVER = "time.cloudflare.com"
_NAME = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

ClockNs = Callable[[], int]
Sleep = Callable[[float], None]


class ClockError(RuntimeError):
    """An SNTP measurement that could not be made."""


class StripeError(RuntimeError):
    """An error answered by the API (its code, or the HTTP status)."""


class RateLimited(StripeError):
    pass


def obs_file(role: str) -> str:
    return f"er9_obs_{role}.csv"


def clock_file(label: str) -> str:
    return f"er9_clock_{_name(label, 'host label')}.csv"


def _name(x: str, what: str) -> str:
    if not _NAME.match(x or ""):
        raise ValueError(f"{what} must be 1-64 characters from A-Z a-z 0-9 _ -")
    return x


def new_run_id(clock_ns: ClockNs = time.time_ns) -> str:
    return "er9-" + time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(clock_ns() / 1e9)) + "-" + secrets.token_hex(2)


def pid_hash(run_id: str, payment_intent_id: str) -> str:
    from hashlib import sha256

    return sha256(f"{run_id}:{payment_intent_id}".encode()).hexdigest()[:12]


# ------------------------------------------------------------------ Stripe client

class StripeApi:
    """The Stripe API through an injectable ``HttpClient``. ``get`` is what the pollers need (``StripeReader``).
    A rate-limited (429) or server-error attempt is retried with backoff, honouring ``Retry-After``; the key is
    never put in an error message."""

    def __init__(self, key: Optional[str], http: Optional[O.HttpClient] = None, *, sleep: Sleep = time.sleep) -> None:
        self._key = require_stripe_test_key(key)
        self.http = http or O.RequestsHttp()
        self._sleep = sleep

    def __repr__(self) -> str:
        return "StripeApi()"

    def request(self, method: str, path: str, params: Optional[Mapping[str, Any]] = None, *,
                idempotency_key: Optional[str] = None) -> Tuple[dict, bool]:
        """(object, replayed): ``replayed`` is true when Stripe answered from an earlier request with the same
        idempotency key."""
        headers = {"User-Agent": USER_AGENT}
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        for attempt in range(RETRIES):
            r = self.http.request(method, f"{API}{path}", headers=headers, auth=(self._key, ""), timeout=30.0,
                                  data=params if method == "POST" else None,
                                  params=params if method == "GET" else None)
            if r.status == 429 or r.status >= 500:
                try:
                    wait = float(r.headers.get("retry-after", 0))
                except ValueError:
                    wait = 0.0
                self._sleep(min(30.0, max(wait, 0.5 * 2 ** attempt)))
                continue
            try:
                out = r.json() if r.body else {}
            except ValueError:
                out = {}
            if isinstance(out, dict) and "error" in out:
                err = out["error"] or {}
                raise StripeError(err.get("code") or err.get("message", "stripe error"))
            if r.status >= 400:
                raise StripeError(f"http {r.status}")
            _require_test_mode(out)
            return out, r.headers.get("idempotent-replayed") == "true"
        raise RateLimited("rate_limit")

    def get(self, path: str, params: Optional[Mapping[str, Any]] = None, account: Optional[str] = None) -> dict:
        if account:
            raise ValueError("this harness reads one account only")
        return self.request("GET", path, params)[0]

    def post(self, path: str, data: Mapping[str, Any], idempotency_key: Optional[str] = None) -> Tuple[dict, bool]:
        return self.request("POST", path, data, idempotency_key=idempotency_key)


def _require_test_mode(out: Any) -> None:
    if not isinstance(out, dict):
        return
    items = [out] + [x for x in (out.get("data") or []) if isinstance(x, dict)]
    if any(x.get("livemode") is True for x in items):
        raise GuardError("a response reports livemode true; only test mode is allowed")


# ------------------------------------------------------------------ producer

def create_payment(api: StripeApi, run_id: str, seq: int, host: str, clock_ns: ClockNs) -> Dict[str, Any]:
    """One confirmed test card payment and its row. The idempotency key makes a retry after a lost response return
    the same payment, flagged ``replayed`` (its ``created_ns`` is then not the creation time and the analysis drops
    it). ``created_ns`` is read just before the request leaves, ``confirmed_ns`` when the response arrived: the
    payment succeeded somewhere in between."""
    data = {"amount": AMOUNT, "currency": "usd", "payment_method": PM_VISA, "confirm": "true",
            "payment_method_types[]": "card", f"metadata[{RUN_KEY}]": run_id, f"metadata[{SEQ_KEY}]": str(seq)}
    row: Dict[str, Any] = {"run": run_id, "seq": seq, "pid_hash": "", "created_ns": clock_ns()}
    try:
        pi, replayed = api.post("/payment_intents", data, idempotency_key=f"er9-{run_id}-{seq}")
        row.update(confirmed_ns=clock_ns(), status=pi["status"], replayed=int(replayed),
                   pid_hash=pid_hash(run_id, pi["id"]))
    except GuardError:
        raise
    except Exception as e:  # noqa: BLE001 - recorded: a payment that failed is a row, not a crash
        row.update(confirmed_ns=clock_ns(), status=f"error:{e if isinstance(e, StripeError) else type(e).__name__}",
                   replayed=0)
    row.update(host=host, time_utc=utc(), environment="test-mode")
    return row


def read_rows(path: str) -> List[Dict[str, str]]:
    import csv

    if not os.path.exists(path):
        return []
    with open(path, newline="") as fh:
        return list(csv.DictReader(fh))


def run_ids(rows: Sequence[Mapping[str, str]]) -> List[str]:
    return sorted({r["run"] for r in rows})


def produce(api_factory: Callable[[], StripeApi], run_id: str, n: int, out: str, host: str, *, workers: int = 2,
            pause_s: float = 1.0, clock_ns: ClockNs = time.time_ns, sleep: Sleep = time.sleep,
            beat: Optional[Callable[..., None]] = None) -> int:
    """Create payments ``seq`` 0..n-1 of ``run_id`` on ``workers`` threads, each with its own client, appending a row
    per payment as it finishes. Sequence numbers already in ``out`` for this run are skipped (resume), so a rerun
    never creates a position twice. Returns the number of payments created in this call."""
    _name(run_id, "run id")
    _name(host, "host label")
    if n < 1 or workers < 1 or pause_s < 0:
        raise ValueError("n and workers must be positive and pause_s non-negative")
    done = {int(r["seq"]) for r in read_rows(out) if r["run"] == run_id}
    todo = iter([s for s in range(n) if s not in done])
    lock = threading.Lock()
    made = [0]
    stop = threading.Event()
    failure: List[BaseException] = []

    def worker() -> None:
        api = api_factory()
        while not stop.is_set():
            with lock:
                seq = next(todo, None)
            if seq is None:
                return
            try:
                row = create_payment(api, run_id, seq, host, clock_ns)
            except BaseException as e:  # noqa: BLE001 - a guard refusal ends every worker
                failure.append(e)
                stop.set()
                return
            row.update(workers=workers, pause_s=pause_s)
            with lock:
                append_rows(out, [row])
                made[0] += 1
                if beat:
                    beat(job="er9-produce", run=run_id, done=len(done) + made[0], of=n)
            sleep(pause_s)

    threads = [threading.Thread(target=worker) for _ in range(workers)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    if failure:
        raise failure[0]
    return made[0]


# ------------------------------------------------------------------ observers

@dataclass(frozen=True)
class Sighting:
    seq: int
    pid_hash: str
    kind: str
    ns: int            # host clock, nanoseconds since the epoch, when the observer first saw the payment


class Recorder:
    """The rows one observer writes: one per payment, the first sighting only. Sequence numbers already in the file
    for this run are loaded, so a resumed observer never writes a payment twice. Thread-safe (a webhook receiver
    calls it from its server threads)."""

    def __init__(self, path: str, run_id: str, role: str, host: str, interval_s: float, since_unix: int) -> None:
        if role not in ROLES:
            raise ValueError(f"role must be one of {ROLES}")
        self.path, self.run_id, self.role, self.host = path, _name(run_id, "run id"), role, _name(host, "host label")
        self.interval_s, self.since_unix = interval_s, since_unix
        self.seen: Set[int] = {int(r["seq"]) for r in read_rows(path) if r["run"] == run_id}
        self._lock = threading.Lock()

    def add(self, s: Sighting) -> bool:
        with self._lock:
            if s.seq in self.seen:
                return False
            self.seen.add(s.seq)
            append_rows(self.path, [{"run": self.run_id, "seq": s.seq, "role": self.role, "pid_hash": s.pid_hash,
                                     "kind": s.kind, "first_seen_ns": s.ns, "poll_interval_s": self.interval_s,
                                     "host": self.host, "since_unix": self.since_unix, "time_utc": utc(),
                                     "environment": "test-mode"}])
            return True


def sighting_from_report(report: O.Report, run_id: str) -> Optional[Sighting]:
    """A webhook or Events API report as a sighting of a payment of this run, or None. ``event_report`` is told to
    read the run from ``meridian_run`` and the position from ``meridian_seq``; the report time is on the host clock
    in seconds."""
    if report.payment_id != run_id or "hop" not in report.detail or report.kind not in EVENT_TYPES:
        return None
    h = pid_hash(run_id, report.detail["object_id"]) if report.kind.startswith("payment_intent.") else ""
    return Sighting(int(report.detail["hop"]), h, report.kind, round(report.time * 1e9))


class EventsScan:
    """One poll of the Events API per call: the new ``payment_intent.succeeded`` / ``charge.succeeded`` events of the
    run, each stamped with the host clock when its page came back. Uses ``observers.EventsPoller``."""

    def __init__(self, api: O.StripeReader, run_id: str, since: int, clock_ns: ClockNs) -> None:
        self.run_id = run_id
        self._poller = O.EventsPoller(api, source="events", since=since, types=EVENT_TYPES, limit=100,
                                      clock=lambda: clock_ns() / 1e9, payment_key=RUN_KEY, hop_key=SEQ_KEY)

    def __call__(self) -> List[Sighting]:
        found = (sighting_from_report(r, self.run_id) for r in self._poller.poll_once())
        return [s for s in found if s is not None]


class ObjectScan:
    """One poll of the PaymentIntents per call. New ones are discovered with the list endpoint (newest first, paging
    only while a page still holds ids not seen before); a payment of the run whose status is already ``succeeded`` is
    seen at that moment, any other is read with GET until it is."""

    def __init__(self, api: O.StripeReader, run_id: str, since: int, clock_ns: ClockNs) -> None:
        self._api, self.run_id, self._since, self._clock = api, run_id, since, clock_ns
        self._known: Set[str] = set()
        self._pending: Dict[str, int] = {}

    def _seq(self, pi: Mapping[str, Any]) -> Optional[int]:
        meta = pi.get("metadata") or {}
        seq = meta.get(SEQ_KEY)
        return int(seq) if meta.get(RUN_KEY) == self.run_id and isinstance(seq, str) and seq.isdigit() else None

    def __call__(self) -> List[Sighting]:
        out: List[Sighting] = []
        params: Dict[str, Any] = {"limit": 100, "created[gte]": self._since}
        while True:
            page = self._api.get("/payment_intents", params)
            now = self._clock()
            data = page.get("data") or []
            new = [pi for pi in data if pi["id"] not in self._known]
            for pi in new:
                self._known.add(pi["id"])
                seq = self._seq(pi)
                if seq is None:
                    continue
                if pi.get("status") == "succeeded":
                    out.append(Sighting(seq, pid_hash(self.run_id, pi["id"]), "list", now))
                else:
                    self._pending[pi["id"]] = seq
            if not page.get("has_more") or not new:
                break
            params["starting_after"] = data[-1]["id"]
        for pi_id, seq in list(self._pending.items()):
            pi = self._api.get(f"/payment_intents/{pi_id}")
            now = self._clock()
            if pi.get("status") == "succeeded":
                out.append(Sighting(seq, pid_hash(self.run_id, pi_id), "get", now))
                del self._pending[pi_id]
            elif pi.get("status") == "canceled":
                del self._pending[pi_id]
        return out


def observe(step: Callable[[], Sequence[Sighting]], rec: Recorder, *, expect: int, interval_s: float, idle_s: float,
            timeout_s: float, clock_ns: ClockNs = time.time_ns, sleep: Sleep = time.sleep,
            runs_path: Optional[str] = None, beat: Optional[Callable[..., None]] = None) -> Dict[str, Any]:
    """Call ``step`` at a fixed rate (``interval_s``; a slow poll is followed at once by the next, never by a burst)
    and record what it returns, until ``expect`` payments are recorded, nothing new has arrived for ``idle_s``, or
    ``timeout_s`` has passed. A polling error is counted and the poll repeated; ``GuardError`` is not caught and 60
    errors in a row end the run. Payments never recorded are this observer's silences, so ``idle_s`` should be long
    against the delays that matter (the default is 180 s)."""
    if interval_s <= 0 or idle_s <= 0 or timeout_s <= 0 or expect < 1:
        raise ValueError("interval_s, idle_s, timeout_s and expect must be positive")
    t0 = last = nxt = clock_ns()
    polls = errors = streak = 0
    while True:
        polls += 1
        try:
            new = sum(rec.add(s) for s in step())
            streak = 0
        except GuardError:
            raise
        except Exception:  # noqa: BLE001 - counted; the poll is repeated at the next tick
            errors, streak, new = errors + 1, streak + 1, 0
            if streak >= MAX_CONSECUTIVE_ERRORS:
                raise RuntimeError(f"{streak} polling errors in a row; stopped") from None
        now = clock_ns()
        if new:
            last = now
        if beat:
            beat(job=f"er9-observe-{rec.role}", run=rec.run_id, seen=len(rec.seen), of=expect, errors=errors)
        if len(rec.seen) >= expect:
            stopped = "all"
        elif (now - last) / 1e9 >= idle_s:
            stopped = "idle"
        elif (now - t0) / 1e9 >= timeout_s:
            stopped = "timeout"
        else:
            nxt = max(nxt + round(interval_s * 1e9), now)
            sleep(max(0.0, (nxt - clock_ns()) / 1e9))
            continue
        break
    summary = {"run": rec.run_id, "role": rec.role, "host": rec.host, "polls": polls, "errors": errors,
               "seen": len(rec.seen), "expected": expect, "stopped": stopped, "poll_interval_s": rec.interval_s,
               "idle_s": idle_s, "timeout_s": timeout_s, "started_ns": t0, "ended_ns": clock_ns(),
               "time_utc": utc(), "environment": "test-mode"}
    if runs_path:
        append_rows(runs_path, [summary])
    return summary


def webhook_step(secret: str, rec: Recorder, *, host: str = "127.0.0.1", port: int = 0, allow_remote: bool = False,
                 clock_ns: ClockNs = time.time_ns) -> Tuple[O.WebhookObserver, Callable[[], List[Sighting]]]:
    """A webhook receiver whose verified events are recorded as they arrive, and the (empty) step that lets
    ``observe`` keep it running. The caller starts and stops the receiver."""
    def on_report(report: O.Report) -> None:
        s = sighting_from_report(report, rec.run_id)
        if s is not None:
            rec.add(s)

    wh = O.WebhookObserver(secret, on_report, host=host, port=port, allow_remote=allow_remote, source="webhook",
                           clock=lambda: clock_ns() / 1e9, payment_key=RUN_KEY, hop_key=SEQ_KEY)
    return wh, list


# ------------------------------------------------------------------ SNTP

@dataclass(frozen=True)
class ClockSample:
    offset_s: float    # true time minus this host's clock: add it to the host's timestamps
    rtt_s: float       # round-trip delay of the exchange, server processing excluded


@dataclass(frozen=True)
class ClockOffset:
    server: str
    samples: int
    offset_s: float            # median of the samples
    uncertainty_s: float       # max(half the median round trip, half the spread of the offsets)
    rtt_median_s: float
    rtt_min_s: float
    spread_s: float


def _to_ntp(ns: int) -> bytes:
    secs, rem = divmod(ns, 10 ** 9)
    return struct.pack("!II", secs + NTP_UNIX_EPOCH_S, (rem << 32) // 10 ** 9)


def _from_ntp(b: bytes) -> int:
    secs, frac = struct.unpack("!II", b)
    return (secs - NTP_UNIX_EPOCH_S) * 10 ** 9 + ((frac * 10 ** 9) >> 32)


def sntp_query(server: str, *, port: int = NTP_PORT, timeout_s: float = 2.0,
               sock_factory: Callable[[], Any] = lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM),
               clock_ns: ClockNs = time.time_ns) -> ClockSample:
    """One SNTP exchange (RFC 4330 client mode, version 4). The request carries the local transmit time, which the
    server echoes as its originate timestamp: a reply that does not echo it is refused, as are replies in server
    mode other than 4, with leap indicator 3 (clock not synchronised), stratum 0 (kiss-of-death), or without server
    timestamps. With t0 = local send, t1 = server receive, t2 = server send, t3 = local receive,
    offset = ((t1 - t0) + (t2 - t3)) / 2 and round trip = (t3 - t0) - (t2 - t1); the true offset lies within half the
    round trip of the estimate. ``socket.timeout`` or any other ``OSError`` is raised as ``ClockError``."""
    sock = sock_factory()
    try:
        sock.settimeout(timeout_s)
        t0 = clock_ns()
        req = bytearray(48)
        req[0] = (4 << 3) | 3                      # leap 0, version 4, mode 3 (client)
        req[40:48] = _to_ntp(t0)
        try:
            sock.sendto(bytes(req), (server, port))
            data, _ = sock.recvfrom(512)
        except OSError as e:
            raise ClockError(f"no SNTP answer from {server}: {type(e).__name__}") from None
        t3 = clock_ns()
    finally:
        sock.close()
    if len(data) < 48:
        raise ClockError("short SNTP reply")
    if data[0] & 7 != 4 or data[0] >> 6 == 3 or data[1] == 0:
        raise ClockError("SNTP reply refused: not a synchronised server-mode answer")
    if data[24:32] != bytes(req[40:48]):
        raise ClockError("SNTP reply does not echo the request: refused")
    if data[32:40] == bytes(8) or data[40:48] == bytes(8):
        raise ClockError("SNTP reply without server timestamps")
    t1, t2 = _from_ntp(data[32:40]), _from_ntp(data[40:48])
    rtt = (t3 - t0) - (t2 - t1)
    if rtt < 0:
        raise ClockError("negative round trip: refused")
    return ClockSample(((t1 - t0) + (t2 - t3)) / 2e9, rtt / 1e9)


def measure_offset(server: str = DEFAULT_NTP_SERVER, samples: int = 8, *, min_ok: int = 3, spacing_s: float = 1.0,
                   sleep: Sleep = time.sleep, **kw: Any) -> ClockOffset:
    """Median clock offset over ``samples`` exchanges ``spacing_s`` apart (servers rate-limit clients that ask
    faster), with its uncertainty. Failed samples are dropped; fewer than ``min_ok`` good ones is a ``ClockError``."""
    if samples < min_ok or min_ok < 1:
        raise ValueError("samples must be at least min_ok, and min_ok at least 1")
    got: List[ClockSample] = []
    for i in range(samples):
        if i:
            sleep(spacing_s)
        try:
            got.append(sntp_query(server, **kw))
        except ClockError:
            continue
    if len(got) < min_ok:
        raise ClockError(f"only {len(got)} of {samples} SNTP samples from {server}; need {min_ok}")
    offs = [s.offset_s for s in got]
    rtts = [s.rtt_s for s in got]
    spread = max(offs) - min(offs)
    rtt_med = statistics.median(rtts)
    return ClockOffset(server, len(got), statistics.median(offs), max(rtt_med / 2.0, spread / 2.0), rtt_med,
                       min(rtts), spread)


def clock_row(host: str, asked: int, co: ClockOffset) -> Dict[str, Any]:
    return {"host": _name(host, "host label"), "time_utc": utc(), "server": co.server, "samples_asked": asked,
            "samples_ok": co.samples, "offset_s": co.offset_s, "uncertainty_s": co.uncertainty_s,
            "rtt_median_s": co.rtt_median_s, "rtt_min_s": co.rtt_min_s, "spread_s": co.spread_s}


# ------------------------------------------------------------------ command line

@dataclass
class Env:
    """Everything the command line touches outside the process, replaceable in tests."""
    http: Optional[O.HttpClient] = None
    sleep: Sleep = time.sleep
    clock_ns: ClockNs = time.time_ns
    sock_factory: Callable[[], Any] = field(default=lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
    environ: Mapping[str, str] = field(default_factory=lambda: os.environ)


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="stripe_observers", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--host-label", required=True, help="name of this machine in the data (for example vm, laptop)")
        p.add_argument("--pilot", action="store_true", help="write to the pilot directory; never reported")
        p.add_argument("--dry-run", action="store_true", help="validate, print the plan, send and write nothing")
        p.add_argument("--heartbeat", default=None, help="JSON file updated after every step")

    p = sub.add_parser("produce", help="create the test payments")
    common(p)
    p.add_argument("--n", type=int, default=500)
    p.add_argument("--run-id", default=None, help="default: a new id (with --resume: the one in the file)")
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--pause", type=float, default=1.0, help="seconds each worker waits between payments")
    p.add_argument("--resume", action="store_true", help="continue the file: positions already in it are skipped")

    p = sub.add_parser("observe", help="watch for the run's payments and record when each is first seen")
    common(p)
    p.add_argument("--role", choices=ROLES, required=True)
    p.add_argument("--run-id", required=True)
    p.add_argument("--n", type=int, default=500, help="payments expected: the observer stops when it has seen them")
    p.add_argument("--interval", type=float, default=DEFAULT_INTERVAL_S, help="seconds between polls (poll roles)")
    p.add_argument("--idle", type=float, default=180.0, help="stop after this many seconds without a new payment")
    p.add_argument("--timeout", type=float, default=7200.0, help="stop after this many seconds in all")
    p.add_argument("--lookback", type=float, default=DEFAULT_LOOKBACK_S, help="seconds before start to read from")
    p.add_argument("--resume", action="store_true", help="continue an existing file (no duplicates)")
    p.add_argument("--bind", default="127.0.0.1", help="webhook role: address to bind")
    p.add_argument("--port", type=int, default=8080, help="webhook role: port")
    p.add_argument("--allow-remote", action="store_true", help="webhook role: bind to a non-loopback address")

    p = sub.add_parser("clock", help="measure this host's clock offset against an NTP server")
    common(p)
    p.add_argument("--server", default=DEFAULT_NTP_SERVER)
    p.add_argument("--samples", type=int, default=8)
    return ap


def _plan(lines: Sequence[str], registration: str) -> int:
    print("dry run: nothing is sent or written")
    for ln in lines:
        print(" ", ln)
    print(f"  registration: {registration}")
    return 0


def _registration_state(pilot: bool) -> str:
    if pilot:
        return "pilot (not reported)"
    from ..prereg import p2_status

    s = p2_status()
    return "locked, unchanged" if s["ok"] else f"REFUSED: {s['reason']}"


def main(argv: Optional[Sequence[str]] = None, env: Optional[Env] = None) -> int:
    env = env or Env()
    args = _parser().parse_args(argv)
    try:
        return _dispatch(args, env)
    except (GuardError, ClockError, ValueError) as e:
        print(f"refused: {e}")
        return 2


def _dispatch(args: argparse.Namespace, env: Env) -> int:
    _name(args.host_label, "host label")
    if args.cmd == "clock":
        if args.dry_run:
            return _plan([f"measure the clock offset of host {args.host_label!r} against {args.server} "
                                f"({args.samples} samples)", f"append to {clock_file(args.host_label)}"],
                         _registration_state(args.pilot))
        out = os.path.join(require_registration(args.pilot), clock_file(args.host_label))
        co = measure_offset(args.server, args.samples, sleep=env.sleep, sock_factory=env.sock_factory,
                            clock_ns=env.clock_ns)
        append_rows(out, [clock_row(args.host_label, args.samples, co)])
        print(f"offset {co.offset_s:+.6f} s, uncertainty {co.uncertainty_s:.6f} s ({co.samples} samples) -> {out}")
        return 0

    key = env.environ.get("STRIPE_SECRET_KEY")
    require_stripe_test_key(key)

    def api() -> StripeApi:
        return StripeApi(key, env.http, sleep=env.sleep)

    if args.cmd == "produce":
        reg = _registration_state(args.pilot)
        if args.dry_run:
            run = args.run_id or "<new run id>"
            return _plan([f"create {args.n} test card payments on {args.workers} workers, pause {args.pause} s",
                                f"run {run}, metadata {RUN_KEY}=<run> {SEQ_KEY}=<0..{args.n - 1}>, "
                                f"host {args.host_label!r}",
                                f"write {PRODUCER_FILE}"], reg)
        out = os.path.join(require_registration(args.pilot), PRODUCER_FILE)
        rows = read_rows(out)
        if rows and not args.resume:
            raise ValueError(f"{out} already holds rows; pass --resume to continue it (or choose another directory)")
        run_id = args.run_id
        if args.resume and rows:
            ids = run_ids(rows)
            if run_id is None and len(ids) != 1:
                raise ValueError(f"{out} holds runs {ids}; pass --run-id")
            run_id = run_id or ids[0]
        run_id = run_id or new_run_id(env.clock_ns)
        made = produce(api, run_id, args.n, out, args.host_label, workers=args.workers, pause_s=args.pause,
                       clock_ns=env.clock_ns, sleep=env.sleep,
                       beat=(lambda **st: heartbeat(args.heartbeat, **st)) if args.heartbeat else None)
        print(f"run {run_id}: wrote {made} rows to {out}")
        return 0

    # observe
    interval = args.interval if args.role != "webhook" else 1.0
    secret = env.environ.get("STRIPE_WEBHOOK_SECRET", "")
    if args.role == "webhook" and not secret:
        raise ValueError("the webhook role needs STRIPE_WEBHOOK_SECRET in the environment")
    if args.dry_run:
        return _plan([f"observe run {args.run_id} as {args.role!r} on host {args.host_label!r}: expect "
                            f"{args.n}, poll every {interval} s, stop after {args.idle} s idle or {args.timeout} s",
                            f"write {obs_file(args.role)}, {RUNS_FILE}"], _registration_state(args.pilot))
    out_dir = require_registration(args.pilot)
    path = os.path.join(out_dir, obs_file(args.role))
    existing = read_rows(path)
    if existing and not args.resume:
        raise ValueError(f"{path} already holds rows; pass --resume to continue it (or choose another directory)")
    prior = [int(r["since_unix"]) for r in existing if r["run"] == args.run_id]
    since = min(prior) if prior else int(env.clock_ns() / 1e9 - args.lookback)
    rec = Recorder(path, args.run_id, args.role, args.host_label, 0.0 if args.role == "webhook" else interval, since)
    beat = (lambda **st: heartbeat(args.heartbeat, **st)) if args.heartbeat else None
    kw = dict(expect=args.n, interval_s=interval, idle_s=args.idle, timeout_s=args.timeout, clock_ns=env.clock_ns,
              sleep=env.sleep, runs_path=os.path.join(out_dir, RUNS_FILE), beat=beat)
    wh = None
    try:
        if args.role == "events":
            step: Callable[[], Sequence[Sighting]] = EventsScan(api(), args.run_id, since, env.clock_ns)
        elif args.role == "objects":
            step = ObjectScan(api(), args.run_id, since, env.clock_ns)
        else:
            wh, step = webhook_step(secret, rec, host=args.bind, port=args.port, allow_remote=args.allow_remote,
                                    clock_ns=env.clock_ns)
            wh.start()
        s = observe(step, rec, **kw)
    finally:
        if wh is not None:
            wh.stop()
    print(f"{args.role}: saw {s['seen']} of {s['expected']} payments in {s['polls']} polls "
          f"({s['errors']} errors), stopped on {s['stopped']} -> {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
