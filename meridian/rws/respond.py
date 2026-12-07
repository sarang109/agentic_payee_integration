"""The undo loop (Paper 2, MERIDIAN-R): first relevant report, action, finality, fallback, signed outcome.

T3(a): a verifier policy is evidence-triggered if it acts on hop j no earlier than the first unsuppressed relevant
report for j plus the decision delay d_d, and acting on that first report maximizes the undo event. ``UndoLoop``
implements it for one payment: it does nothing until a report relevant to a hop arrives (a payment whose observers
are all suppressed is never acted on; that is the price of being evidence-triggered), then waits until report time
plus d_d and takes the hop's action once.

Lemma F: the undo is the action's *final* success, not its first reported one. After acting, the loop follows the
action's state until it is final: a final state ends it; a provisional success (a refund ``succeeded``) counts only
once the finality horizon h_a has passed without a change; a state that is still provisional at the horizon is
``unresolved``. If the final outcome is a failure, the hop's declared fallback is issued once and followed the same
way (the measured case: a refund reports ``succeeded``, then ``failed`` about 130 s later, and a transfer reversal
takes over). An unresolved action does not trigger the fallback: its outcome is unknown, and a second action could
return the money twice.

Idempotency: every action carries a key derived from (payment id, hop, action), so a repeated report, a second
observer or a restarted loop reaches the adapter with the same key and the adapter returns the first action
instead of acting again.

``UndoOutcome`` records what was done, with times as integer milliseconds on the loop's clock; it is signed over its
canonical encoding (no floats) and appended to the decision log.

Faults (Priority 4 additions, all optional and off by default so existing behaviour is unchanged):

* ``journal`` (``journal.Journal``): the loop writes its intent before it asks the processor to act, and its result
  and signed outcome after. A loop restarted on the same journal does not act again on a finished hop, and for an
  action requested but not recorded as finished it reconciles first and continues tracking from the *original*
  request time (the finality horizon is not restarted).
* Reconcile before retry: when the adapter raises (a timeout can arrive after the processor acted), the loop first
  asks the adapter for the action it may already have taken (optional ``Adapter.lookup``), and otherwise retries
  with the same idempotency key, up to ``retries`` times. It never issues a second action under a new key.
* Partial reversals: with the hop's ``amount_minor`` and the adapter's optional ``recovered`` read, the outcome
  records ``recovered_minor`` and ``residual_minor``; a reversal that returned less than the amount is ``partial``,
  not ``undone``. The residual is reported; the loop does not act on it by itself.
* Ablations for the evaluation (never for operation): ``finality_tracking=False`` counts a provisional success as
  final, ``fallback_enabled=False`` never issues the fallback.
"""

from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional, Protocol, Sequence, Tuple

from ..core.canon import b64u, canonical, digest, unb64u
from ..core.decision_log import DecisionLog
from ..core.keys import KeyPair, PublicKey
from .actions import FAILED, SUCCEEDED, Action
from .journal import Journal, resume_state
from .observers import Report

UNRESOLVED = "unresolved"
UNDONE, NOT_UNDONE = "undone", "not_undone"
PARTIAL = "partial"
OUTCOME_VERSION = "meridian-r/undo-outcome/1"          # outcomes without amounts: unchanged byte for byte
OUTCOME_VERSION_2 = "meridian-r/undo-outcome/2"        # outcomes that record the amount recovered and the residual
_SIGN_PREFIX = OUTCOME_VERSION.encode() + b"|"
_PREFIXES = {v: v.encode() + b"|" for v in (OUTCOME_VERSION, OUTCOME_VERSION_2)}


@dataclass(frozen=True)
class ActResult:
    ref: str                  # handle for ``Adapter.state``
    status: str               # first reported state
    replayed: bool = False    # the idempotency key had been used: the earlier action came back, nothing new was done


class Adapter(Protocol):
    """What the undo loop needs from a rail."""

    def act(self, action: str, payment_id: str, hop: int, idempotency_key: str) -> ActResult:
        """Take ``action`` on a hop. Called again with the same key it must not act again."""

    def state(self, ref: str) -> str:
        """The action's current state, one of the states of its ``actions.Action``."""

    def balance_ok(self, payment_id: str, hop: int) -> bool:
        """Whether the funds are back under the verifier's control, checked on the rail itself."""

    # Optional reads (an adapter without them keeps working):
    #   lookup(payment_id, hop, action, idempotency_key) -> Optional[ActResult]
    #       the action the processor already holds under that key (None if none), read from the processor's own
    #       records; the loop calls it after an error and after a restart, before it asks again.
    #   recovered(payment_id, hop) -> Optional[int]
    #       minor units back under the verifier's control for the hop so far (None if it cannot tell).

    # An adapter may also offer ``payout_mode(payment_id, hop) -> Optional[str]`` ("manual", "automatic", "none";
    # None when it cannot tell): the payout mode the rail is in right now. ``enforce.EnforcingAdapter`` reads it to
    # check the configuration a certificate was issued for. It is optional, so existing adapters need not change.


def idempotency_key(payment_id: str, hop: int, action: str) -> str:
    """Deterministic key for one action on one hop of one payment (the same on every report and every restart)."""
    return "mr-" + digest({"payment": payment_id, "hop": hop, "action": action})[:40]


def _ms(t: float) -> int:
    return int(round(t * 1000))


@dataclass(frozen=True)
class HopPlan:
    """What the loop does on a hop. ``observers`` are the sources whose reports count (None: any source).
    ``horizon_s`` overrides the action's catalogue finality horizon (the catalogue value comes from measured
    quantiles; take the largest settle time you have seen, plus a margin)."""

    hop: int
    action: Action
    fallback: Optional[Action] = None
    decision_delay_s: float = 0.0
    observers: Optional[Tuple[str, ...]] = None
    track_every_s: float = 1.0
    horizon_s: Optional[float] = None
    amount_minor: Optional[int] = None       # the amount at risk on the hop, for the partial-reversal accounting

    def __post_init__(self) -> None:
        if self.hop < 0:
            raise ValueError("hop must be non-negative")
        if self.amount_minor is not None and (not isinstance(self.amount_minor, int)
                                              or isinstance(self.amount_minor, bool) or self.amount_minor <= 0):
            raise ValueError("amount_minor must be a positive integer")
        if not (math.isfinite(self.decision_delay_s) and self.decision_delay_s >= 0):
            raise ValueError("decision_delay_s must be finite and non-negative")
        if not (math.isfinite(self.track_every_s) and self.track_every_s > 0):
            raise ValueError("track_every_s must be positive")
        if self.horizon_s is not None and not (math.isfinite(self.horizon_s) and self.horizon_s >= 0):
            raise ValueError("horizon_s must be finite and non-negative")
        if self.fallback is not None and self.fallback.name == self.action.name:
            raise ValueError("the fallback must be a different action")

    def horizon(self, action: Action) -> float:
        if action is self.action and self.horizon_s is not None:
            return self.horizon_s
        return action.finality_horizon_s or 0.0


@dataclass(frozen=True)
class ActionRecord:
    action: str
    idempotency_key: str
    issued_ms: int
    replayed: bool
    transitions: Tuple[Tuple[int, str], ...]     # (ms, state) at the first report and at every change
    provisional_success: bool                    # the first report was a success state (Lemma F: not yet an undo)
    final: Optional[str]                         # the final state; None if unresolved
    result: str                                  # succeeded | failed | unresolved

    def body(self) -> Dict[str, Any]:
        return {"action": self.action, "key": self.idempotency_key, "issued_ms": self.issued_ms,
                "replayed": self.replayed, "transitions": [[t, s] for t, s in self.transitions],
                "provisional": self.transitions[0][1], "provisional_success": self.provisional_success,
                "final": self.final, "result": self.result}


@dataclass(frozen=True)
class UndoOutcome:
    payment_id: str
    hop: int
    first_report_ms: int
    first_report_source: str
    first_report_kind: str
    decision_delay_ms: int
    actions: Tuple[ActionRecord, ...]
    fallback_used: bool
    status: str                                  # undone | partial | not_undone | unresolved
    balance_ok: bool
    amount_minor: Optional[int] = None           # the amount at risk, when the plan states it
    recovered_minor: Optional[int] = None        # minor units back under the verifier's control (adapter's read)
    residual_minor: Optional[int] = None         # amount_minor - recovered_minor, never negative

    def body(self) -> Dict[str, Any]:
        v2 = self.recovered_minor is not None
        body = {"v": OUTCOME_VERSION_2 if v2 else OUTCOME_VERSION, "payment_id": self.payment_id, "hop": self.hop,
                "first_report": {"ms": self.first_report_ms, "source": self.first_report_source,
                                 "kind": self.first_report_kind},
                "decision_delay_ms": self.decision_delay_ms, "actions": [a.body() for a in self.actions],
                "fallback_used": self.fallback_used, "status": self.status, "balance_ok": self.balance_ok}
        if v2:
            body.update({"amount_minor": self.amount_minor, "recovered_minor": self.recovered_minor,
                         "residual_minor": self.residual_minor})
        return body


def sign_outcome(outcome: UndoOutcome, key: KeyPair) -> Dict[str, Any]:
    body = outcome.body()
    return {"type": "undo_outcome", "body": body, "signer": key.kid, "alg": key.alg,
            "sig": b64u(key.sign(_PREFIXES[body["v"]] + canonical(body)))}


def verify_outcome(signed: Mapping[str, Any], public: PublicKey) -> bool:
    """True if the signature covers exactly this body and the signer is ``public``."""
    try:
        if signed["type"] != "undo_outcome" or signed["signer"] != public.kid or signed["alg"] != public.alg:
            return False
        prefix = _PREFIXES.get(signed["body"].get("v"))
        if prefix is None:
            return False
        return public.verify(unb64u(signed["sig"]), prefix + canonical(signed["body"]))
    except (KeyError, TypeError, ValueError, AttributeError):
        return False


def _hop_of(report: Report) -> Optional[int]:
    h = report.detail.get("hop")
    return h if isinstance(h, int) and not isinstance(h, bool) else None


class UndoLoop:
    """The undo loop for one payment. Feed it reports with ``on_report`` (from an observer callback or a queue);
    it blocks until the hop's outcome is final, so call it from a worker thread, not from a webhook handler.

    ``actionable`` filters the reports that may start an undo (default: every report for the hop from a listed
    observer). ``clock`` and ``sleep`` are injectable; ``clock`` must be the clock the reports' times are on."""

    def __init__(self, payment_id: str, plans: Sequence[HopPlan], adapter: Adapter, *, key: KeyPair,
                 log: Optional[DecisionLog] = None, clock: Callable[[], float] = time.time,
                 sleep: Callable[[float], None] = time.sleep,
                 hop_of: Callable[[Report], Optional[int]] = _hop_of,
                 actionable: Callable[[Report], bool] = lambda r: True,
                 journal: Optional[Journal] = None, retries: int = 0, backoff_s: float = 1.0,
                 finality_tracking: bool = True, fallback_enabled: bool = True) -> None:
        if not payment_id:
            raise ValueError("payment_id is required")
        if len({p.hop for p in plans}) != len(plans):
            raise ValueError("one plan per hop")
        self.payment_id, self.log, self.key = payment_id, log, key
        self._plans = {p.hop: p for p in plans}
        self._adapter, self._clock, self._sleep = adapter, clock, sleep
        self._hop_of, self._actionable = hop_of, actionable
        self._lock = threading.Lock()
        self._claimed: set = set()
        self.outcomes: Dict[int, UndoOutcome] = {}
        self.signed: Dict[int, Dict[str, Any]] = {}
        if retries < 0 or not math.isfinite(backoff_s) or backoff_s < 0:
            raise ValueError("retries and backoff_s must be non-negative")
        self._journal, self._retries, self._backoff = journal, retries, backoff_s
        self._finality_tracking, self._fallback_enabled = finality_tracking, fallback_enabled
        self._resume: Dict[int, Dict[str, Any]] = {}
        self.errors: List[Tuple[int, str, str]] = []     # (hop, action, kind of error) of every adapter error
        if journal is not None:
            for hop in self._plans:
                st = resume_state(journal.for_hop(payment_id, hop))
                self._resume[hop] = st
                if st["outcome"] is not None:           # finished before the restart: nothing more to do
                    self.signed[hop] = dict(st["outcome"])
                    self._claimed.add(hop)

    def on_report(self, report: Report) -> Optional[UndoOutcome]:
        """Handle one report. Returns the hop's outcome if this report started the undo and it has finished, None
        if the report was irrelevant or the hop had already been claimed by an earlier report."""
        if report.payment_id != self.payment_id:
            return None
        hop = self._hop_of(report)
        plan = self._plans.get(hop) if hop is not None else None
        if plan is None or not self._actionable(report):
            return None
        if plan.observers is not None and report.source not in plan.observers:
            return None
        with self._lock:
            if hop in self._claimed:
                return None
            self._claimed.add(hop)
        try:
            wait = report.time + plan.decision_delay_s - self._clock()
            if wait > 0:
                self._sleep(wait)
            outcome = self._undo(plan, report)
        except BaseException:
            with self._lock:
                self._claimed.discard(hop)    # nothing final was recorded; a later report may retry (same keys)
            if self._journal is not None:     # what is now on record decides what the retry reconciles
                self._resume[hop] = resume_state(self._journal.for_hop(self.payment_id, hop))
            raise
        self.outcomes[hop] = outcome
        self.signed[hop] = sign_outcome(outcome, self.key)
        if self._journal is not None:
            self._journal.append("outcome", self.payment_id, hop, signed=self.signed[hop])
        if self.log is not None:
            self.log.append(self.signed[hop])
        return outcome

    def _undo(self, plan: HopPlan, report: Report) -> UndoOutcome:
        records = [self._take(plan, plan.action)]
        if records[0].result == FAILED and plan.fallback is not None and self._fallback_enabled:
            records.append(self._take(plan, plan.fallback))
        if any(r.result == SUCCEEDED for r in records):
            status = UNDONE
        elif any(r.result == UNRESOLVED for r in records):
            status = UNRESOLVED
        else:
            status = NOT_UNDONE
        recovered = residual = None
        read = getattr(self._adapter, "recovered", None)
        if plan.amount_minor is not None and read is not None:
            got = read(self.payment_id, plan.hop)
            if got is not None:
                recovered = max(0, min(int(got), plan.amount_minor))
                residual = plan.amount_minor - recovered
                if status == UNDONE and residual > 0:
                    status = PARTIAL          # the action succeeded but returned less than the hop's amount
        return UndoOutcome(self.payment_id, plan.hop, _ms(report.time), report.source, report.kind,
                           _ms(plan.decision_delay_s), tuple(records), len(records) > 1, status,
                           bool(self._adapter.balance_ok(self.payment_id, plan.hop)), plan.amount_minor, recovered,
                           residual)

    def _request(self, plan: HopPlan, action: Action, key: str, resumed: bool) -> ActResult:
        """Ask the adapter to act, reconciling before any retry: after an error (or after a restart with the request
        on record) the processor may already hold the action, so look for it before asking again, and always ask with
        the same key."""
        attempt = 0
        look = getattr(self._adapter, "lookup", None)
        while True:
            try:
                if (attempt or resumed) and look is not None:
                    found = look(self.payment_id, plan.hop, action.name, key)
                    if found is not None:
                        return ActResult(found.ref, found.status, True)
                return self._adapter.act(action.name, self.payment_id, plan.hop, key)
            except Exception as e:                      # a crash (BaseException) leaves the intent on the journal
                kind = type(e).__name__
                self.errors.append((plan.hop, action.name, kind))
                if self._journal is not None:
                    self._journal.append("error", self.payment_id, plan.hop, action=action.name, key=key, error=kind)
                if attempt >= self._retries or getattr(e, "retryable", True) is False:
                    raise                               # a refusal that asking again cannot change is not retried
                attempt += 1
                self._sleep(self._backoff * attempt)

    def _take(self, plan: HopPlan, action: Action) -> ActionRecord:
        key = idempotency_key(self.payment_id, plan.hop, action.name)
        st = self._resume.get(plan.hop, {"pending": {}, "results": {}})
        if key in st["results"]:                        # finished before a restart: do not act, do not wait
            return _record_from_body(st["results"][key]["record"])
        prior = st["pending"].get(key)
        issued = prior["issued_ms"] / 1000.0 if prior else self._clock()
        if self._journal is not None and prior is None:
            self._journal.append("intent", self.payment_id, plan.hop, action=action.name, key=key,
                                 issued_ms=_ms(issued))
        res = self._request(plan, action, key, prior is not None)
        if prior is not None and not res.replayed:
            issued = self._clock()      # the processor held nothing under the key: the request took effect only now
        deadline = issued + plan.horizon(action)
        status = res.status
        seen = [(_ms(self._clock()), status)]
        while True:
            now = self._clock()
            if status in action.final_states:
                final, result = status, SUCCEEDED if status in action.success_states else FAILED
                break
            if status in action.success_states and (now >= deadline or not self._finality_tracking):
                final, result = status, SUCCEEDED          # provisional success that survived its horizon
                break
            if now >= deadline:
                final, result = None, UNRESOLVED
                break
            self._sleep(min(plan.track_every_s, deadline - now))
            status = self._adapter.state(res.ref)
            if status != seen[-1][1]:
                seen.append((_ms(self._clock()), status))
        rec = ActionRecord(action.name, key, _ms(issued), res.replayed, tuple(seen),
                           res.status in action.success_states, final, result)
        if self._journal is not None:
            self._journal.append("result", self.payment_id, plan.hop, action=action.name, key=key, record=rec.body())
        return rec


def _record_from_body(b: Mapping[str, Any]) -> ActionRecord:
    """Inverse of ``ActionRecord.body`` (the journal stores bodies)."""
    return ActionRecord(b["action"], b["key"], b["issued_ms"], b["replayed"],
                        tuple((int(t), str(s)) for t, s in b["transitions"]), b["provisional_success"], b["final"],
                        b["result"])


# ------------------------------------------------------------------ deterministic adapter for tests

@dataclass(frozen=True)
class Script:
    """How a simulated action behaves: ``first`` is the state it reports when issued, ``changes`` are
    (seconds after issue, state) steps, and ``returned`` are the states in which the funds are back."""

    first: str
    changes: Tuple[Tuple[float, str], ...] = ()
    returned: Tuple[str, ...] = ()
    back_minor: Optional[int] = None      # minor units the action returns when it reaches a ``returned`` state

    def at(self, elapsed_s: float) -> str:
        state = self.first
        for delay, s in sorted(self.changes):
            if elapsed_s >= delay:
                state = s
        return state


class SimulatedAdapter:
    """``Adapter`` driven by per-action ``Script``s on an injected clock. Idempotent on the key, like a PSP:
    ``calls`` counts every call, ``acted`` only the ones that did something."""

    def __init__(self, clock: Callable[[], float], scripts: Mapping[str, Script]) -> None:
        self._clock, self._scripts = clock, dict(scripts)
        self._by_key: Dict[str, ActResult] = {}
        self._issued: Dict[str, Tuple[float, str]] = {}      # ref -> (issue time, action)
        self._taken: Dict[Tuple[str, int], List[str]] = {}
        self.mode = "manual"                                      # what ``payout_mode`` reports; tests may change it
        self.calls: List[Tuple[str, str, int, str, float]] = []   # (action, payment, hop, key, time)
        self.acted: List[Tuple[str, str, int, float]] = []        # (action, payment, hop, time)

    def act(self, action: str, payment_id: str, hop: int, idempotency_key: str) -> ActResult:
        now = self._clock()
        self.calls.append((action, payment_id, hop, idempotency_key, now))
        if idempotency_key in self._by_key:
            first = self._by_key[idempotency_key]
            return ActResult(first.ref, first.status, True)
        script = self._scripts[action]
        ref = f"sim:{len(self._by_key) + 1}"
        self._by_key[idempotency_key] = ActResult(ref, script.first)
        self._issued[ref] = (now, action)
        self._taken.setdefault((payment_id, hop), []).append(ref)
        self.acted.append((action, payment_id, hop, now))
        return ActResult(ref, script.first)

    def state(self, ref: str) -> str:
        issued, action = self._issued[ref]
        return self._scripts[action].at(self._clock() - issued)

    def balance_ok(self, payment_id: str, hop: int) -> bool:
        return any(self.state(r) in self._scripts[self._issued[r][1]].returned
                   for r in self._taken.get((payment_id, hop), []))

    def payout_mode(self, payment_id: str, hop: int) -> Optional[str]:
        return self.mode

    def lookup(self, payment_id: str, hop: int, action: str, idempotency_key: str) -> Optional[ActResult]:
        """The action already held under ``idempotency_key`` (what a processor's own records would show)."""
        first = self._by_key.get(idempotency_key)
        return ActResult(first.ref, first.status, True) if first is not None else None

    def recovered(self, payment_id: str, hop: int) -> Optional[int]:
        got = [self._scripts[self._issued[r][1]] for r in self._taken.get((payment_id, hop), [])]
        sized = [sc for r, sc in zip(self._taken.get((payment_id, hop), []), got) if sc.back_minor is not None]
        if not sized:
            return None
        return sum(sc.back_minor for r, sc in zip(self._taken.get((payment_id, hop), []), got)
                   if sc.back_minor is not None and self.state(r) in sc.returned)
