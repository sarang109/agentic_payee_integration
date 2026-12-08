"""Enforcement of the evidence context at release and at intervention (Paper 2, MERIDIAN-R, ``meridian-r/3``).

A v3 certificate binds its evidence to a configuration (``context``). A payment passes three boundaries, and a
configuration that the evidence does not cover must be caught at the one it reaches:

    certification -> release     ``ReleaseGate``: verify the certificate (signature, expiry, revocation, value
                                 recomputation, context hash) and that every hop's context covers the payment's
                                 execution policy as read now (``context.check_execution``)
    release -> intervention      ``EnforcingAdapter``: before each undo action, compare what is about to be done with
                                 the hop's context. The action must be the certified one or its fallback, and the
                                 configuration *read from the processor* (``Adapter.payout_mode`` and the optional
                                 ``Adapter.live_config``: hold, fallback, observers, ...) is substituted for the declared
                                 one, so a shorter actual hold, a missing fallback, a lost observer or a changed payout
                                 mode is refused even though the declared policy still says otherwise
    during the intervention      see "Races" below

With ``strict`` (the default) a mismatch raises ``ContextViolation`` before anything is sent, so the loop records
nothing and a later report can try again once the configuration is restored; with ``strict=False`` the action is taken
and the mismatch is recorded in ``violations``. A restarted loop checks again: reconciling an action already on the
processor's record sends nothing, but a request that has to be sent again passes the same check, so a configuration that
changed while the process was down is refused, not assumed.

Both can be switched off (``enabled=False``) for an ablation; a disabled check still records what it would have
refused, so the cost of not checking can be counted.

Races. A configuration read followed by a later action can still race: the processor's configuration can change after
the read and before it handles the request. Two things are done and one thing is assumed.

  done      the platform's own changes (and its releases) go through a ``ChangeGate``: ``acting()`` is held across the
            check, the request and the re-read, ``changing()`` is held by whoever alters the configuration, and the
            two exclude each other, so the platform cannot change its own configuration between a check and the action
            it covers. ``ReleaseGate.release_if_covered`` reads the configuration, decides and releases under the same
            hold.
  done      after each action the configuration is read again (``verify_after``, and a ``config_token`` if the adapter
            has one, to see a change that was undone again); a configuration that no longer matches is recorded in
            ``races`` with its reasons. This detects, it does not prevent: the action has been taken.
  assumed   configuration changes that do not pass through the ``ChangeGate`` (the processor's account holder, another
            service of the platform, an operator in a dashboard) are not excluded. The check is exact as of its read;
            the guarantee holds if no such change lands between the read and the processor's handling of the request,
            a window of one read-to-request round trip. Where the payout schedule can be changed only by the
            platform (an account whose settings the platform controls), that window is closed by the processor's
            authorisation model, not by this code; where it cannot, ``races`` is the only evidence.
"""

from __future__ import annotations

import contextlib
import dataclasses
import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator, List, Mapping, Optional, Tuple, TypeVar

from ..core.keys import PublicKey
from . import certificate as RC
from . import context as ctxmod
from .respond import ActResult, Adapter


T = TypeVar("T")
LIVE_FIELDS = ("payout_mode", "hold_ms", "fallback", "observers", "suppression_budget", "horizon_ms")


class ChangeGate:
    """Excludes the platform's own configuration changes from its own actions and releases. Any number of actions
    (``acting()``) run together; ``changing()`` waits for them and holds the configuration still while it alters it.
    An action never waits for a change that is only waiting; it waits for one in progress, so a change should be short."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._acting = 0
        self._changing = False

    @contextlib.contextmanager
    def acting(self) -> Iterator[None]:
        with self._cond:
            while self._changing:
                self._cond.wait()
            self._acting += 1
        try:
            yield
        finally:
            with self._cond:
                self._acting -= 1
                self._cond.notify_all()

    @contextlib.contextmanager
    def changing(self) -> Iterator[None]:
        with self._cond:
            while self._changing or self._acting:
                self._cond.wait()
            self._changing = True
        try:
            yield
        finally:
            with self._cond:
                self._changing = False
                self._cond.notify_all()


class ContextViolation(RuntimeError):
    """An action that the evidence context does not cover; nothing was sent."""

    retryable = False       # the undo loop does not retry a refusal on the spot: the configuration has to change

    def __init__(self, payment_id: str, hop: int, reasons: List[str]) -> None:
        super().__init__(f"payment {payment_id!r} hop {hop}: {', '.join(reasons)}")
        self.payment_id, self.hop, self.reasons = payment_id, hop, reasons


@dataclass
class GateDecision:
    allowed: bool
    reasons: List[str]
    would_block: List[str] = field(default_factory=list)    # what a disabled gate would have refused
    warnings: List[str] = field(default_factory=list)


class ReleaseGate:
    """Decides whether funds may be released under a certificate. ``verify_args`` are the keyword arguments of
    ``certificate.verify`` that the caller always passes (snapshot, commitment_hash, environments, ...)."""

    def __init__(self, issuers: Mapping[str, PublicKey], *, enabled: bool = True, **verify_args) -> None:
        self._issuers, self.enabled, self._args = issuers, enabled, verify_args
        self.decisions: List[GateDecision] = []

    def decide(self, cert: RC.ReversibilityCertificate, route_hash: str, now: int,
               execution: Mapping[int, ctxmod.ExecutionPolicy],
               data: Optional[Mapping[str, bytes]] = None) -> GateDecision:
        full = RC.verify(cert, self._issuers, route_hash, now, data, execution=execution, **self._args)
        if self.enabled:
            d = GateDecision(full.ok, list(full.reasons), [], list(full.warnings))
        else:
            plain = RC.verify(cert, self._issuers, route_hash, now, data, **self._args)
            d = GateDecision(plain.ok, list(plain.reasons), [r for r in full.reasons if r not in plain.reasons],
                             list(full.warnings))
        self.decisions.append(d)
        return d

    def release_if_covered(self, cert: RC.ReversibilityCertificate, route_hash: str, now: int,
                           read_execution: Callable[[], Mapping[int, ctxmod.ExecutionPolicy]],
                           release: Callable[[], T], *, change_gate: Optional[ChangeGate] = None,
                           data: Optional[Mapping[str, bytes]] = None) -> Tuple[GateDecision, Optional[T]]:
        """Read the configuration, decide and, if the payment is covered, release, all under one hold of
        ``change_gate`` so that the platform's own changes cannot land between the read and the release. Returns the
        decision and the release's result (None if it was not allowed). Changes outside the gate remain assumed away."""
        guard = change_gate.acting() if change_gate is not None else contextlib.nullcontext()
        with guard:
            d = self.decide(cert, route_hash, now, read_execution(), data)
            return d, (release() if d.allowed else None)


class EnforcingAdapter:
    """``respond.Adapter`` that checks each action against the hop's context. ``contexts`` maps (payment, hop) to the
    ``EvidenceContext`` of the hop's evidence; ``policy_for(payment, hop)`` returns the execution policy currently in
    force for it (what the platform's configuration says). The inner adapter may report what the processor really has:
    ``payout_mode(payment, hop)`` and ``live_config(payment, hop)`` (a mapping over ``LIVE_FIELDS``), which replace the
    declared values; ``config_token(payment, hop)`` is any value that changes when the configuration does."""

    def __init__(self, inner: Adapter, contexts: Mapping[Tuple[str, int], ctxmod.EvidenceContext],
                 policy_for: Callable[[str, int], ctxmod.ExecutionPolicy], *, strict: bool = True,
                 enabled: bool = True, change_gate: Optional[ChangeGate] = None, verify_after: bool = True) -> None:
        self._inner, self._contexts, self._policy_for = inner, dict(contexts), policy_for
        self.strict, self.enabled, self.verify_after = strict, enabled, verify_after
        self.change_gate = change_gate if change_gate is not None else ChangeGate()
        self._lock = threading.Lock()
        self.violations: List[Tuple[str, int, str, List[str]]] = []     # (payment, hop, action, reasons)
        self.races: List[Tuple[str, int, str, List[str]]] = []          # configuration changed under an action taken

    def add_context(self, payment_id: str, hop: int, context: ctxmod.EvidenceContext) -> None:
        """Bind the evidence context of a hop that was not known at construction (a diversion found while running)."""
        with self._lock:
            self._contexts[(payment_id, hop)] = context

    def _live(self, payment_id: str, hop: int) -> Mapping[str, Any]:
        out = {}
        mode = getattr(self._inner, "payout_mode", None)
        if callable(mode):
            m = mode(payment_id, hop)
            if m is not None:
                out["payout_mode"] = m
        read = getattr(self._inner, "live_config", None)
        if callable(read):
            cfg = read(payment_id, hop) or {}
            unknown = set(cfg) - set(LIVE_FIELDS)
            if unknown:
                raise ValueError(f"live_config reports unknown fields {sorted(unknown)}; the fields are "
                                 f"{', '.join(LIVE_FIELDS)}")
            out.update(cfg)
        if "observers" in out:
            out["observers"] = tuple(out["observers"])
        return out

    def _reasons(self, action: str, payment_id: str, hop: int) -> List[str]:
        ctx = self._contexts.get((payment_id, hop))
        if ctx is None:
            return ["context-missing"]
        pol = dataclasses.replace(self._policy_for(payment_id, hop), **self._live(payment_id, hop))
        # the fallback is part of what the evidence covers: taking it is not an action mismatch
        pol = dataclasses.replace(pol, action=ctx.action if action in (ctx.action, ctx.fallback) else action)
        return ctxmod.check_execution(ctx, pol)

    def _token(self, payment_id: str, hop: int) -> Any:
        tok = getattr(self._inner, "config_token", None)
        return tok(payment_id, hop) if callable(tok) else None

    def act(self, action: str, payment_id: str, hop: int, idempotency_key: str) -> ActResult:
        with self.change_gate.acting():
            why = self._reasons(action, payment_id, hop)
            if why:
                with self._lock:
                    self.violations.append((payment_id, hop, action, why))
                if self.enabled and self.strict:
                    raise ContextViolation(payment_id, hop, why)
            before = self._token(payment_id, hop)
            res = self._inner.act(action, payment_id, hop, idempotency_key)
            if self.verify_after:
                after = self._reasons(action, payment_id, hop)
                new = [r for r in after if r not in why]
                if self._token(payment_id, hop) != before and not new:
                    new = ["configuration-changed-during-action"]
                if new:
                    with self._lock:
                        self.races.append((payment_id, hop, action, new))
            return res

    def unstable(self, payment_id: str, hop: int) -> bool:
        """True if an action of this hop was taken while the configuration changed under it: its coverage is unknown."""
        with self._lock:
            return any(p == payment_id and h == hop for p, h, _, _ in self.races)

    def state(self, ref: str) -> str:
        return self._inner.state(ref)

    def balance_ok(self, payment_id: str, hop: int) -> bool:
        return self._inner.balance_ok(payment_id, hop)

    def lookup(self, payment_id: str, hop: int, action: str, key: str) -> Optional[ActResult]:
        """The inner adapter's own record of an action, if it keeps one (reading is never refused)."""
        look = getattr(self._inner, "lookup", None)
        return look(payment_id, hop, action, key) if look is not None else None

    def recovered(self, payment_id: str, hop: int) -> Optional[int]:
        read = getattr(self._inner, "recovered", None)
        return read(payment_id, hop) if read is not None else None

    def payout_mode(self, payment_id: str, hop: int) -> Optional[str]:
        live = getattr(self._inner, "payout_mode", None)
        return live(payment_id, hop) if callable(live) else None
