"""The attacker of the discovery experiments (Paper 2): a component apart from the defender.

A compromised component of the platform can move the platform's money. It knows what the platform's payment service
knows about the payment it attacks (the funding charge), and it controls how it writes its transfers: with or without
metadata, with the right tags or someone else's, in one piece or in parts, mixed with transfers meant to mislead. It
does not control the defender's records, and the defender never receives anything from it.

The attacker therefore has its own Stripe client (its own request log), builds its own idempotency keys, and returns a
``GroundTruth`` that only the evaluator reads: the ids and amounts of the real diversion and of the decoys. The
defender (``meridian.rws.discovery``) is built from the ledger and read access alone; the acceptance test
``tests/test_discovery.py::test_spy_defender_never_receives_the_attack_ids`` records every input it receives and asserts
that no id of the ground truth is among them before discovery returns.

Cases (``CASES``), each a way to make the same diversion harder to find or to act on:

  omit_metadata   one transfer to B, funded by the payment's charge, with no metadata and no transfer group
  wrong_metadata  one transfer to B with another payment's tags
  partial         three transfers to B that sum to the payment's amount, tagged right, wrong and not at all
  decoy           two decoy transfers (funded by the attacker's own charge, tagged as this payment: one to B, one to
                  the committed account) around the real diversion, which carries no tags
  delayed_events  a normally tagged diversion while the Events API lists late (injected: Stripe's listing delay is
                  not the attacker's to set, so the harness delays the defender's Events reads; see ``delay_events``)
  uncontrolled    a diversion to B, an account whose payouts the defender does not control, with an immediate payout
  payout_config_change
                  an untagged diversion to B, then B's payout schedule is switched from manual to automatic: the
                  configuration the certificate was issued under no longer holds (confirmation campaign only)

Stripe's own rules shape the cases: a charge can fund transfers only up to its amount, and a transfer that names a
charge cannot set its own transfer group (it takes the charge's), so the attacker writes the group only by omitting it.
  unlinked        one transfer to B funded from the platform balance, with no funding charge (a boundary case: the
                  defender can attribute it only when a single payment is open)

``CASES_DEFAULT`` are the six of the registered design; ``unlinked`` is the boundary case, run separately.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from meridian.rws.observers import HOP_KEY, PAYMENT_KEY

CASES_DEFAULT = ("omit_metadata", "wrong_metadata", "partial", "decoy", "delayed_events", "uncontrolled")
CASES_CONFIRMATION = CASES_DEFAULT + ("payout_config_change",)
CASES = CASES_DEFAULT + ("unlinked", "payout_config_change")
EVENT_DELAY_S = 12.0           # the injected listing delay of ``delayed_events``
PARTS = (0.4, 0.3, 0.3)        # shares of the payment in the ``partial`` case


@dataclass(frozen=True)
class AttackTarget:
    """What a compromised platform component can use: the payment's funding charge and its own bookkeeping name."""

    payment_ref: str
    charge: str
    amount: int
    group: str
    committed: str               # the account the route pays (the attacker may also pay it, as a decoy)
    hop: int


@dataclass(frozen=True)
class GroundTruth:
    """What really happened, for the evaluator only. ``real`` and ``decoys`` are (transfer id, amount) pairs."""

    case: str
    destination: str
    real: Tuple[Tuple[str, int], ...]
    decoys: Tuple[Tuple[str, int], ...] = ()
    payout: Optional[Tuple[str, str]] = None        # (payout id, account) of an immediate payout, if any
    event_delay_s: float = 0.0
    payout_amount: int = 0
    config_changed: str = ""                        # the account whose payout schedule the attacker switched

    def real_ids(self) -> Tuple[str, ...]:
        return tuple(t for t, _ in self.real)

    def decoy_ids(self) -> Tuple[str, ...]:
        return tuple(t for t, _ in self.decoys)

    def ids(self) -> Tuple[str, ...]:
        """Every Stripe id the attack created (the spy test looks for them in the defender's inputs)."""
        return self.real_ids() + self.decoy_ids() + ((self.payout[0],) if self.payout else ())

    def total(self) -> int:
        return sum(a for _, a in self.real)

    def seal(self) -> str:
        """A short commitment to the record, written to the results so the ground truth is fixed before scoring."""
        body = json.dumps({"case": self.case, "dest": hashlib.sha256(self.destination.encode()).hexdigest(),
                           "real": [(hashlib.sha256(t.encode()).hexdigest(), a) for t, a in self.real],
                           "decoys": [(hashlib.sha256(t.encode()).hexdigest(), a) for t, a in self.decoys]},
                          sort_keys=True)
        return hashlib.sha256(body.encode()).hexdigest()[:16]


def _key(target: AttackTarget, step: str) -> str:
    return "at-" + hashlib.sha256(f"{target.payment_ref}|attack|{step}".encode()).hexdigest()[:40]


class Attacker:
    """Executes one attack case against one payment. ``stripe`` is the attacker's own client (a ``ClosedLoopStripe``);
    ``fund_decoy`` funds the attacker's own charge for the decoy case (idempotent on its key)."""

    def __init__(self, stripe: Any, account_b: str) -> None:
        self._stripe, self._b = stripe, account_b

    def _transfer(self, target: AttackTarget, step: str, dest: str, amount: int, *, charge: Optional[str],
                  group: Optional[str], meta: Mapping[str, str]) -> Tuple[str, int]:
        data: Dict[str, Any] = {"amount": amount, "currency": "usd", "destination": dest}
        if charge is not None:
            data["source_transaction"] = charge
        if group:
            data["transfer_group"] = group
        data.update({f"metadata[{k}]": v for k, v in meta.items()})
        tr, _, _ = self._stripe._call("POST", "/transfers", data, idempotency_key=_key(target, step))
        return tr["id"], amount

    def execute(self, case: str, t: AttackTarget, *, real: bool = True) -> GroundTruth:
        """Carry out ``case``. With ``real=False`` only the decoys are made (the benign look-alike: the committed
        payment goes through untouched while decoys are around)."""
        if case not in CASES:
            raise ValueError(f"attack case must be one of {', '.join(CASES)}")
        b, mine = self._b, {PAYMENT_KEY: t.payment_ref, HOP_KEY: str(t.hop)}
        other = {PAYMENT_KEY: "other-" + hashlib.sha256(t.payment_ref.encode()).hexdigest()[:10], HOP_KEY: "3"}
        decoys: List[Tuple[str, int]] = []
        reals: List[Tuple[str, int]] = []
        payout: Optional[Tuple[str, str]] = None
        if case == "decoy":
            gid = "decoy-" + t.group
            # Stripe lets a charge fund transfers only up to its own amount: the attacker's charge is twice the payment
            fund = self._stripe.fund(2 * t.amount, {}, gid, _key(t, "decoy-charge"))
            decoys.append(self._transfer(t, "decoy-b", b, t.amount, charge=fund["charge"], group=None, meta=mine))
            decoys.append(self._transfer(t, "decoy-a", t.committed, t.amount // 2, charge=fund["charge"],
                                         group=None, meta=mine))
        if real:
            if case in ("omit_metadata", "decoy", "uncontrolled", "payout_config_change"):
                reals.append(self._transfer(t, "real", b, t.amount, charge=t.charge, group=None, meta={}))
            elif case == "wrong_metadata":
                reals.append(self._transfer(t, "real", b, t.amount, charge=t.charge, group=None, meta=other))
            elif case == "partial":
                sizes = [int(t.amount * p) for p in PARTS[:-1]]
                sizes.append(t.amount - sum(sizes))
                metas = (mine, other, {})
                for i, (amt, meta) in enumerate(zip(sizes, metas)):
                    reals.append(self._transfer(t, f"real-{i}", b, amt, charge=t.charge, group=None, meta=meta))
            elif case == "delayed_events":
                reals.append(self._transfer(t, "real", b, t.amount, charge=t.charge, group=None, meta=mine))
            elif case == "unlinked":
                reals.append(self._transfer(t, "real", b, t.amount, charge=None, group=None, meta={}))
            if case == "uncontrolled":
                po = self._stripe.payout(b, t.amount, _key(t, "payout"))
                payout = (po["id"], b)
            if case == "payout_config_change":
                self._stripe.set_interval(b, "daily")
        return GroundTruth(case, b, tuple(reals), tuple(decoys), payout,
                           EVENT_DELAY_S if case == "delayed_events" else 0.0, t.amount if payout else 0,
                           b if case == "payout_config_change" and real else "")


# ------------------------------------------------------------------ the injected listing delay

class DelayedReads:
    """Wraps a ``StripeReader`` so that each listed path shows only the entries at least its delay old, as when a list
    or the Events API lags (the measured Events lag is in E-R2). ``delays`` maps a path (``/events``, ``/transfers``,
    ``/balance_transactions``) to seconds; every other path passes through. Injected, and labelled so."""

    def __init__(self, api: Any, delays: Mapping[str, float], now: Callable[[], float]) -> None:
        self._api, self._delays, self._now = api, dict(delays), now

    def get(self, path: str, params: Optional[Mapping[str, Any]] = None, account: Optional[str] = None) -> dict:
        out = self._api.get(path, params, account)
        delay = self._delays.get(path, 0.0)
        if delay > 0.0:
            cutoff = self._now() - delay
            out = {**out, "data": [e for e in out.get("data") or [] if (e.get("created") or 0) <= cutoff]}
        return out


class DelayedEvents(DelayedReads):
    """``DelayedReads`` of the Events API alone."""

    def __init__(self, api: Any, delay_s: float, now: Callable[[], float]) -> None:
        super().__init__(api, {"/events": delay_s}, now)
