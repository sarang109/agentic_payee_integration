"""Enforcement of the evidence context at release and at intervention (Paper 2, MERIDIAN-R, ``meridian-r/3``).

A v3 certificate binds its evidence to a configuration (``context``). Two places can check that a payment is executed
under it:

``ReleaseGate``       before funds are released under a certificate: verify the certificate (signature, expiry,
                      revocation, value recomputation, context hash) and that every hop's context covers the payment's
                      execution policy (``context.check_execution``). Funds are released only if both hold.

``EnforcingAdapter``  around a ``respond.Adapter``: before each undo action, compare what is about to be done with
                      the hop's context: the action must be the certified one or its fallback, the payout mode read
                      from the rail must be the certified one (``Adapter.payout_mode``, optional), and the rest of the
                      execution policy must still hold. With ``strict`` (the default) a mismatch raises
                      ``ContextViolation`` before anything is sent, so the loop records nothing and a later
                      report can try again once the configuration is restored; with ``strict=False`` the action is
                      taken and the mismatch is recorded in ``violations``.

Both can be switched off (``enabled=False``) for an ablation; a disabled check still records what it would have
refused, so the cost of not checking can be counted.
"""

from __future__ import annotations

import dataclasses
import threading
from dataclasses import dataclass, field
from typing import Callable, List, Mapping, Optional, Tuple

from ..core.keys import PublicKey
from . import certificate as RC
from . import context as ctxmod
from .respond import ActResult, Adapter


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


class EnforcingAdapter:
    """``respond.Adapter`` that checks each action against the hop's context. ``contexts`` maps (payment, hop) to the
    ``EvidenceContext`` of the hop's evidence; ``policy_for(payment, hop)`` returns the execution policy currently in
    force for it (what the platform's configuration says)."""

    def __init__(self, inner: Adapter, contexts: Mapping[Tuple[str, int], ctxmod.EvidenceContext],
                 policy_for: Callable[[str, int], ctxmod.ExecutionPolicy], *, strict: bool = True,
                 enabled: bool = True) -> None:
        self._inner, self._contexts, self._policy_for = inner, dict(contexts), policy_for
        self.strict, self.enabled = strict, enabled
        self._lock = threading.Lock()
        self.violations: List[Tuple[str, int, str, List[str]]] = []     # (payment, hop, action, reasons)

    def _reasons(self, action: str, payment_id: str, hop: int) -> List[str]:
        ctx = self._contexts.get((payment_id, hop))
        if ctx is None:
            return ["context-missing"]
        pol = self._policy_for(payment_id, hop)
        live = getattr(self._inner, "payout_mode", None)
        if callable(live):
            mode = live(payment_id, hop)
            if mode is not None:
                pol = dataclasses.replace(pol, payout_mode=mode)
        # the fallback is part of what the evidence covers: taking it is not an action mismatch
        pol = dataclasses.replace(pol, action=ctx.action if action in (ctx.action, ctx.fallback) else action)
        return ctxmod.check_execution(ctx, pol)

    def act(self, action: str, payment_id: str, hop: int, idempotency_key: str) -> ActResult:
        why = self._reasons(action, payment_id, hop)
        if why:
            with self._lock:
                self.violations.append((payment_id, hop, action, why))
            if self.enabled and self.strict:
                raise ContextViolation(payment_id, hop, why)
        return self._inner.act(action, payment_id, hop, idempotency_key)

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
