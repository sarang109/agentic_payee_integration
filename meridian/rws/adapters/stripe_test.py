"""Stripe test mode: authorization and void latency, and the post-authorization actions of Paper 2 (refund, transfer
reversal, manual payouts, polling to finality), plus a simulator with the same interface.

Live mode is used only when STRIPE_SECRET_KEY starts with ``sk_test_``; a live-mode or restricted key is refused.
Nothing here ever captures a real payment. Every request goes through an injectable ``HttpClient`` (default:
``requests``), every wait through an injectable clock and sleep, so tests drive the real code paths with fake
transports.

Lemma F: a refund Stripe reports as ``succeeded`` can later turn ``failed`` (E-R1). ``poll_until_final`` therefore
treats a refund's ``succeeded`` as provisional and returns success only when the finality horizon has passed without a
failure; ``StripeSimulator`` reproduces both asynchronous refund cards (success after a delay, and success followed by
failure) with configurable delays on its injected clock.

``StripeUndoAdapter`` is the ``respond.Adapter`` for these backends.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Mapping, NamedTuple, Optional, Tuple

import numpy as np

from ..observers import USER_AGENT, HttpClient, HttpResponse, RequestsHttp
from ..respond import ActResult

API = "https://api.stripe.com/v1"
PM_VISA = "pm_card_visa"
PM_FUNDS_AVAILABLE = "pm_card_bypassPending"   # a charge whose funds are available at once
PM_ASYNC_OK = "pm_card_pendingRefund"           # refunds stay pending, then succeed
PM_ASYNC_FAIL = "pm_card_refundFail"            # refunds report succeeded, then fail
REFUND_ASYNC_OK_S = 124.5                        # median settle time measured in E-R1
REFUND_ASYNC_FAIL_S = 130.0                      # about 130 s from succeeded to failed (E-R1)
RETRIES = 6


class StripeError(RuntimeError):
    """An error answered by the API (its code, or message)."""


class RateLimited(StripeError):
    pass


class _Machine(NamedTuple):
    path: str
    final_failure: Tuple[str, ...]
    final_success: Tuple[str, ...]
    provisional_success: Tuple[str, ...]


# Statuses by object kind (config/atlas.yaml, state_machines). A refund's succeeded is provisional.
_MACHINES = {
    "refund": _Machine("/refunds/{id}", ("failed", "canceled"), (), ("succeeded",)),
    "void": _Machine("/payment_intents/{id}", (), ("canceled",), ()),
}


def _poll_final(kind: str, obj_id: str, fetch: Callable[[], str], horizon_s: float, timeout_s: Optional[float],
                every_s: float, clock: Callable[[], float], sleep: Callable[[float], None]) -> Dict:
    m = _MACHINES.get(kind)
    if m is None:
        raise ValueError(f"cannot poll {kind!r} to finality; kinds: {sorted(_MACHINES)}")
    if horizon_s < 0 or every_s <= 0:
        raise ValueError("horizon_s must be non-negative and every_s positive")
    timeout = horizon_s if timeout_s is None else timeout_s
    t0, seen = clock(), []
    while True:
        status = fetch()
        t = clock() - t0
        if not seen or seen[-1][1] != status:
            seen.append((round(t, 3), status))
        if status in m.final_failure or status in m.final_success:
            outcome, reason = ("succeeded" if status in m.final_success else "failed"), "final-state"
        elif status in m.provisional_success and t >= horizon_s:
            outcome, reason = "succeeded", "horizon"
        elif t >= timeout:
            outcome, reason = "unresolved", "timeout"
        else:
            sleep(every_s)
            continue
        return {"kind": kind, "id": obj_id, "final_state": None if outcome == "unresolved" else status,
                "last_state": status, "outcome": outcome, "reason": reason, "settle_s": t, "transitions": seen}


class _FinalPolling:
    clock: Callable[[], float]
    sleep: Callable[[float], None]

    def object_status(self, kind: str, obj_id: str, account: Optional[str] = None) -> str:
        raise NotImplementedError

    def poll_until_final(self, kind: str, obj_id: str, *, horizon_s: float, timeout_s: Optional[float] = None,
                         every_s: float = 0.5, account: Optional[str] = None) -> Dict:
        """Poll a refund or a void until its outcome is final. Start it right after the action: ``horizon_s`` (the
        finality horizon) and ``timeout_s`` (default: the horizon) are measured from the first poll. Final failure
        states end it as ``failed``; a void's ``canceled`` is final success; a refund's ``succeeded`` is success only
        once ``horizon_s`` has passed without a change (Lemma F). Still ``pending`` at the timeout is ``unresolved``.
        Returns kind, id, outcome (succeeded, failed or unresolved), final_state, reason, settle_s and the
        (seconds, status) transitions."""
        return _poll_final(kind, obj_id, lambda: self.object_status(kind, obj_id, account), horizon_s, timeout_s,
                           every_s, self.clock, self.sleep)


def _payout_interval(interval: str) -> str:
    if interval != "manual":
        raise ValueError("only manual payouts hold funds; interval must be 'manual'")
    return interval


class StripeTestMode(_FinalPolling):
    backend = "stripe-test-mode"

    def __init__(self, key: Optional[str] = None, http: Optional[HttpClient] = None, *,
                 clock: Callable[[], float] = time.perf_counter,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        key = key or os.environ.get("STRIPE_SECRET_KEY", "")
        if not key.startswith("sk_test_"):
            raise RuntimeError("a Stripe *test* secret key (sk_test_...) is required")
        self._key = key
        self.http = http or RequestsHttp()
        self.clock, self.sleep = clock, sleep

    def __repr__(self) -> str:
        return "StripeTestMode()"

    def _once(self, method: str, path: str, data: Optional[Mapping], account: Optional[str],
              idempotency_key: Optional[str]) -> HttpResponse:
        headers = {"User-Agent": USER_AGENT}
        if account:
            headers["Stripe-Account"] = account
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        return self.http.request(method, f"{API}{path}", headers=headers, auth=(self._key, ""), timeout=30.0,
                                 data=data if method == "POST" else None, params=data if method == "GET" else None)

    def _call(self, method: str, path: str, data: Optional[Mapping] = None, account: Optional[str] = None,
              idempotency_key: Optional[str] = None) -> Tuple[dict, bool, float]:
        """(object, replayed, latency of the attempt that answered). A rate-limited attempt is retried with backoff
        and its time is not counted."""
        for attempt in range(RETRIES):
            t0 = self.clock()
            r = self._once(method, path, data, account, idempotency_key)
            lat = self.clock() - t0
            out = r.json() if r.body else {}
            if isinstance(out, dict) and "error" in out:
                err = out["error"] or {}
                code = err.get("code") or err.get("message", "stripe error")
                if r.status == 429:
                    self.sleep(0.5 * 2 ** attempt)
                    continue
                raise StripeError(code)
            if r.status >= 400:
                raise StripeError(f"http {r.status}")
            return out, r.headers.get("idempotent-replayed") == "true", lat
        raise RateLimited("rate_limit")

    def get(self, path: str, params: Optional[Mapping] = None, account: Optional[str] = None) -> dict:
        return self._call("GET", path, params, account)[0]

    def _post(self, path: str, data: dict) -> dict:
        return self._call("POST", path, data)[0]

    def authorize(self, amount: int, currency: str = "usd", metadata: Optional[dict] = None) -> Dict:
        t0 = self.clock()
        data = {"amount": amount, "currency": currency, "payment_method": PM_VISA, "confirm": "true",
                "capture_method": "manual", "payment_method_types[]": "card"}
        for k, v in (metadata or {}).items():
            data[f"metadata[{k}]"] = v
        pi = self._post("/payment_intents", data)
        return {"id": pi["id"], "status": pi["status"], "latency_s": self.clock() - t0}

    def void(self, pi_id: str, idempotency_key: Optional[str] = None) -> Dict:
        t0 = self.clock()
        pi = self._call("POST", f"/payment_intents/{pi_id}/cancel", {}, idempotency_key=idempotency_key)[0]
        return {"status": pi["status"], "latency_s": self.clock() - t0, "ok": pi["status"] == "canceled"}

    def charge(self, amount: int, payment_method: str = PM_VISA, currency: str = "usd",
               metadata: Optional[dict] = None, transfer_group: Optional[str] = None) -> Dict:
        """A captured payment (automatic capture): what a refund or a funded transfer needs."""
        data: Dict[str, Any] = {"amount": amount, "currency": currency, "payment_method": payment_method,
                                "confirm": "true", "payment_method_types[]": "card"}
        if transfer_group:
            data["transfer_group"] = transfer_group
        for k, v in (metadata or {}).items():
            data[f"metadata[{k}]"] = v
        pi, _, lat = self._call("POST", "/payment_intents", data)
        return {"id": pi["id"], "status": pi["status"], "charge": pi.get("latest_charge"), "latency_s": lat}

    def transfer(self, destination: str, amount: int, *, source_transaction: Optional[str] = None,
                 transfer_group: Optional[str] = None, currency: str = "usd",
                 metadata: Optional[dict] = None) -> Dict:
        data: Dict[str, Any] = {"amount": amount, "currency": currency, "destination": destination}
        if source_transaction:
            data["source_transaction"] = source_transaction
        if transfer_group:
            data["transfer_group"] = transfer_group
        for k, v in (metadata or {}).items():
            data[f"metadata[{k}]"] = v
        tr, _, lat = self._call("POST", "/transfers", data)
        return {"id": tr["id"], "amount": tr.get("amount", amount), "latency_s": lat}

    def refund(self, payment_intent: str, *, amount: Optional[int] = None,
               idempotency_key: Optional[str] = None) -> Dict:
        """Refund a captured payment. ``status`` is the first reported state (``pending`` or ``succeeded``): it is
        not the outcome, follow it with ``poll_until_final``. ``replayed`` is True when the idempotency key had been
        used and the earlier refund came back."""
        data: Dict[str, Any] = {"payment_intent": payment_intent}
        if amount is not None:
            data["amount"] = amount
        rf, replayed, lat = self._call("POST", "/refunds", data, idempotency_key=idempotency_key)
        return {"id": rf["id"], "status": rf["status"], "latency_s": lat, "replayed": replayed}

    def transfer_reversal(self, transfer_id: str, amount: int, *, idempotency_key: Optional[str] = None) -> Dict:
        """Take back ``amount`` of a transfer to a connected account. A refused reversal (over-reversal, already
        fully reversed) raises ``StripeError``."""
        rev, replayed, lat = self._call("POST", f"/transfers/{transfer_id}/reversals", {"amount": amount},
                                        idempotency_key=idempotency_key)
        return {"id": rev["id"], "status": "reversed", "amount": rev["amount"], "latency_s": lat,
                "replayed": replayed, "ok": rev["amount"] == amount}

    def set_payout_schedule(self, account: str, interval: str = "manual") -> Dict:
        """Put a connected account on manual payouts, so funds stay in its balance until a payout is requested."""
        self._call("POST", f"/accounts/{account}",
                   {"settings[payouts][schedule][interval]": _payout_interval(interval)})
        return {"account": account, "interval": interval}

    def object_status(self, kind: str, obj_id: str, account: Optional[str] = None) -> str:
        m = _MACHINES.get(kind)
        if m is None:
            raise ValueError(f"unknown kind {kind!r}; kinds: {sorted(_MACHINES)}")
        return self.get(m.path.format(id=obj_id), None, account)["status"]

    def funds_returned(self, kind: str, target_id: str) -> bool:
        """Whether the funds an undo targeted are back: ``refund`` and ``void`` take a PaymentIntent id,
        ``transfer_reversal`` a transfer id."""
        if kind == "transfer_reversal":
            tr = self.get(f"/transfers/{target_id}")
            return tr["amount_reversed"] >= tr["amount"]
        if kind == "refund":
            ch = self.get(f"/payment_intents/{target_id}", {"expand[]": "latest_charge"})["latest_charge"]
            return ch["amount_refunded"] >= ch["amount"]
        if kind == "void":
            return self.object_status("void", target_id) == "canceled"
        raise ValueError(f"unknown kind {kind!r}")


@dataclass
class StripeSimulator(_FinalPolling):
    """Same interface; latencies drawn from the card profile assumptions. The asynchronous refund cards follow the
    state machines measured in E-R1 on ``clock``: ``PM_ASYNC_OK`` refunds are pending until ``async_ok_delay_s``
    and then succeeded; ``PM_ASYNC_FAIL`` refunds are succeeded until ``async_fail_delay_s`` and then failed; any
    other card's refunds are succeeded at once."""

    rng: np.random.Generator
    auth_median_s: float = 0.9
    void_median_s: float = 1.2
    void_success: float = 0.995
    backend: str = "simulator"
    intents: Dict[str, str] = field(default_factory=dict)
    action_median_s: float = 1.1
    async_ok_delay_s: float = REFUND_ASYNC_OK_S
    async_fail_delay_s: float = REFUND_ASYNC_FAIL_S
    clock: Callable[[], float] = time.time
    sleep: Callable[[float], None] = time.sleep
    payments: Dict[str, dict] = field(default_factory=dict)
    refunds: Dict[str, dict] = field(default_factory=dict)
    transfers: Dict[str, dict] = field(default_factory=dict)
    payout_schedules: Dict[str, str] = field(default_factory=dict)
    _idem: Dict[str, dict] = field(default_factory=dict)

    def _id(self, prefix: str) -> str:
        return f"{prefix}_sim_{len(self.intents) + len(self.refunds) + len(self.transfers) + 1:08d}"

    def _latency(self, median: float) -> float:
        return float(median * np.exp(self.rng.normal(0, 0.3)))

    def authorize(self, amount: int, currency: str = "usd", metadata: Optional[dict] = None) -> Dict:
        pid = f"pi_sim_{len(self.intents) + 1:08d}"
        self.intents[pid] = "requires_capture"
        return {"id": pid, "status": "requires_capture",
                "latency_s": float(self.auth_median_s * np.exp(self.rng.normal(0, 0.3)))}

    def void(self, pi_id: str, idempotency_key: Optional[str] = None) -> Dict:
        if (done := self._replay(idempotency_key)) is not None:
            return done
        ok = bool(self.rng.random() < self.void_success)
        self.intents[pi_id] = "canceled" if ok else "requires_capture"
        out = {"status": self.intents[pi_id], "ok": ok,
               "latency_s": float(self.void_median_s * np.exp(self.rng.normal(0, 0.4)))}
        if idempotency_key:
            self._idem[idempotency_key] = out
        return out

    def charge(self, amount: int, payment_method: str = PM_VISA, currency: str = "usd",
               metadata: Optional[dict] = None, transfer_group: Optional[str] = None) -> Dict:
        pid = f"pi_sim_{len(self.intents) + 1:08d}"
        self.intents[pid] = "succeeded"
        self.payments[pid] = {"amount": amount, "pm": payment_method}
        return {"id": pid, "status": "succeeded", "charge": f"ch_{pid[3:]}",
                "latency_s": self._latency(self.auth_median_s)}

    def transfer(self, destination: str, amount: int, *, source_transaction: Optional[str] = None,
                 transfer_group: Optional[str] = None, currency: str = "usd",
                 metadata: Optional[dict] = None) -> Dict:
        tid = self._id("tr")
        self.transfers[tid] = {"amount": amount, "reversed": 0, "destination": destination}
        return {"id": tid, "amount": amount, "latency_s": self._latency(self.action_median_s)}

    def _refund_status(self, rf: dict, now: float) -> str:
        elapsed = now - rf["issued"]
        if rf["pm"] == PM_ASYNC_OK:
            return "succeeded" if elapsed >= self.async_ok_delay_s else "pending"
        if rf["pm"] == PM_ASYNC_FAIL:
            return "failed" if elapsed >= self.async_fail_delay_s else "succeeded"
        return "succeeded"

    def _replay(self, key: Optional[str]) -> Optional[Dict]:
        return {**self._idem[key], "replayed": True} if key and key in self._idem else None

    def refund(self, payment_intent: str, *, amount: Optional[int] = None,
               idempotency_key: Optional[str] = None) -> Dict:
        if (done := self._replay(idempotency_key)) is not None:
            return done
        pay = self.payments.get(payment_intent)
        if pay is None:
            raise StripeError("resource_missing")
        now = self.clock()
        if any(r["pi"] == payment_intent and self._refund_status(r, now) != "failed" for r in self.refunds.values()):
            raise StripeError("charge_already_refunded")
        rid = self._id("re")
        self.refunds[rid] = {"pi": payment_intent, "pm": pay["pm"], "issued": now}
        out = {"id": rid, "status": self._refund_status(self.refunds[rid], now),
               "latency_s": self._latency(self.action_median_s), "replayed": False}
        if idempotency_key:
            self._idem[idempotency_key] = out
        return out

    def transfer_reversal(self, transfer_id: str, amount: int, *, idempotency_key: Optional[str] = None) -> Dict:
        if (done := self._replay(idempotency_key)) is not None:
            return done
        tr = self.transfers.get(transfer_id)
        if tr is None:
            raise StripeError("resource_missing")
        if amount > tr["amount"] - tr["reversed"]:
            raise StripeError("amount_too_large")
        tr["reversed"] += amount
        out = {"id": f"trr_{transfer_id[3:]}_{tr['reversed']}", "status": "reversed", "amount": amount,
               "latency_s": self._latency(self.action_median_s), "replayed": False, "ok": True}
        if idempotency_key:
            self._idem[idempotency_key] = out
        return out

    def set_payout_schedule(self, account: str, interval: str = "manual") -> Dict:
        self.payout_schedules[account] = _payout_interval(interval)
        return {"account": account, "interval": interval}

    def object_status(self, kind: str, obj_id: str, account: Optional[str] = None) -> str:
        if kind == "refund":
            return self._refund_status(self.refunds[obj_id], self.clock())
        if kind == "void":
            return self.intents[obj_id]
        raise ValueError(f"unknown kind {kind!r}; kinds: {sorted(_MACHINES)}")

    def funds_returned(self, kind: str, target_id: str) -> bool:
        if kind == "transfer_reversal":
            tr = self.transfers[target_id]
            return tr["reversed"] >= tr["amount"]
        if kind == "refund":
            now = self.clock()
            return any(r["pi"] == target_id and self._refund_status(r, now) == "succeeded"
                       for r in self.refunds.values())
        if kind == "void":
            return self.intents[target_id] == "canceled"
        raise ValueError(f"unknown kind {kind!r}")


def card_backend(rng: np.random.Generator):
    key = os.environ.get("STRIPE_SECRET_KEY", "")
    if key.startswith("sk_test_"):
        return StripeTestMode(key)
    return StripeSimulator(rng)


def measure_void_latency(backend, n: int = 30, amount: int = 1234) -> List[Dict]:
    out = []
    for i in range(n):
        a = backend.authorize(amount, metadata={"meridian_run": "e6", "i": str(i)})
        v = backend.void(a["id"])
        out.append({"auth_s": a["latency_s"], "void_s": v["latency_s"], "void_ok": v["ok"], "backend": backend.backend})
    return out


# ------------------------------------------------------------------ the undo loop's adapter

@dataclass(frozen=True)
class StripeTarget:
    """What an undo of one (payment, hop) acts on: the PaymentIntent to refund or void, and the transfer to
    reverse with its amount in minor units."""

    payment_intent: Optional[str] = None
    transfer: Optional[str] = None
    amount: Optional[int] = None
    account: Optional[str] = None       # the connected account that holds the funds: its payout schedule is read


_REFUSED = {"refund": "failed", "transfer_reversal": "refused", "void": "cancel-refused"}


class StripeUndoAdapter:
    """``respond.Adapter`` over a Stripe backend (``StripeTestMode`` or ``StripeSimulator``). ``refund``, ``void``
    and ``transfer_reversal`` act on the target registered for the (payment, hop); the idempotency key goes to the
    API, so a repeated call returns the first action's object. An action the API refuses is not an error of the
    loop: it is a final failed state (refund ``failed``, reversal ``refused``, void ``cancel-refused``).

    ``state`` reports the object's status (a refund's ``succeeded`` is provisional, see Lemma F); a transfer
    reversal that was accepted is ``reversed``. ``balance_ok`` is True when any action taken on the hop has put the
    funds back (refunded charge, fully reversed transfer, canceled authorization)."""

    def __init__(self, stripe, targets: Mapping[Tuple[str, int], StripeTarget]) -> None:
        self._stripe, self._targets = stripe, dict(targets)
        self._taken: Dict[Tuple[str, int], List[Tuple[str, str]]] = {}

    def register(self, payment_id: str, hop: int, target: StripeTarget) -> None:
        """Add the target of a hop found after the adapter was built (a diversion the defender discovered)."""
        self._targets[(payment_id, hop)] = target

    def act(self, action: str, payment_id: str, hop: int, idempotency_key: str) -> ActResult:
        t = self._targets.get((payment_id, hop))
        if t is None:
            raise ValueError(f"no Stripe target registered for payment {payment_id!r} hop {hop}")
        if action not in _REFUSED:
            raise ValueError(f"Stripe adapter cannot take action {action!r}; actions: {sorted(_REFUSED)}")
        target = t.transfer if action == "transfer_reversal" else t.payment_intent
        if target is None or (action == "transfer_reversal" and t.amount is None):
            raise ValueError(f"target of payment {payment_id!r} hop {hop} lacks what {action} needs")
        self._taken.setdefault((payment_id, hop), []).append((action, target))
        try:
            if action == "refund":
                r = self._stripe.refund(target, idempotency_key=idempotency_key)
                return ActResult(f"refund:{r['id']}", r["status"], bool(r.get("replayed")))
            if action == "transfer_reversal":
                r = self._stripe.transfer_reversal(target, t.amount, idempotency_key=idempotency_key)
                return ActResult(f"transfer_reversal:{r['id']}", r["status"], bool(r.get("replayed")))
            r = self._stripe.void(target, idempotency_key=idempotency_key)
            return ActResult(f"void:{target}", r["status"], bool(r.get("replayed")))
        except StripeError as e:
            return ActResult(f"refused:{action}:{e}", _REFUSED[action], False)

    def state(self, ref: str) -> str:
        kind, _, rest = ref.partition(":")
        if kind == "refused":
            return _REFUSED[rest.partition(":")[0]]
        if kind == "transfer_reversal":
            return "reversed"
        return self._stripe.object_status(kind, rest)

    def balance_ok(self, payment_id: str, hop: int) -> bool:
        return any(self._stripe.funds_returned(a, tgt) for a, tgt in self._taken.get((payment_id, hop), []))

    def lookup(self, payment_id: str, hop: int, action: str, idempotency_key: str) -> Optional[ActResult]:
        """The action Stripe already holds for the hop, read from Stripe's own list: a reversal of the hop's transfer
        or a refund of its payment. The loop is the only actor on these objects, so any such object is taken to be its
        own earlier request (Stripe keeps no listing by idempotency key)."""
        t = self._targets.get((payment_id, hop))
        get = getattr(self._stripe, "get", None)
        if t is None or get is None:
            return None
        if action == "transfer_reversal" and t.transfer:
            rows = (get(f"/transfers/{t.transfer}/reversals", {"limit": 100}) or {}).get("data") or []
            return ActResult(f"transfer_reversal:{rows[0]['id']}", "reversed", True) if rows else None
        if action == "refund" and t.payment_intent:
            rows = (get("/refunds", {"payment_intent": t.payment_intent, "limit": 100}) or {}).get("data") or []
            return ActResult(f"refund:{rows[0]['id']}", rows[0]["status"], True) if rows else None
        return None

    def recovered(self, payment_id: str, hop: int) -> Optional[int]:
        """Minor units back for the hop according to Stripe now: the larger of what the transfer has had reversed
        and what the charge has had refunded (a reversal returns the money to the platform, a refund to the payer;
        they are not added). None when nothing was tried or the backend cannot read."""
        get = getattr(self._stripe, "get", None)
        taken = self._taken.get((payment_id, hop), [])
        if get is None or not taken:
            return None
        best = 0
        for action, target in taken:
            if action == "transfer_reversal":
                best = max(best, int(get(f"/transfers/{target}")["amount_reversed"]))
            elif action == "refund":
                ch = get(f"/payment_intents/{target}", {"expand[]": "latest_charge"})["latest_charge"]
                best = max(best, int(ch["amount_refunded"]))
        return best

    def payout_mode(self, payment_id: str, hop: int) -> Optional[str]:
        """The payout schedule of the account that holds the hop's funds, read now: "manual" or "automatic". None when
        the target names no account or the backend cannot read it."""
        t = self._targets.get((payment_id, hop))
        get = getattr(self._stripe, "get", None)
        if t is None or t.account is None or get is None:
            return None
        interval = (((get(f"/accounts/{t.account}") or {}).get("settings") or {}).get("payouts") or {}).get(
            "schedule", {}).get("interval")
        if not isinstance(interval, str):
            return None
        return "manual" if interval == "manual" else "automatic"
