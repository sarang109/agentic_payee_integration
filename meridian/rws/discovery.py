"""Discovery of a diversion without the diverting party's help (Paper 2, MERIDIAN-R).

The undo loop acts on a transfer. Where that transfer comes from is the question this module answers, and it answers
it from what the defender itself holds: its own ``Ledger`` (the payments it accepted, the charge that funded each, the
destinations it committed to, the transfers it made itself) and read access to the processor. The party that diverts
funds supplies nothing: no transfer id, no metadata the defender must believe, no hint about timing.

Attribution rules, in order (``Reconciler.classify``):

  1. a transfer the ledger records as the platform's own committed movement is EXPECTED;
  2. a transfer funded by a charge (``source_transaction``, written by the processor, not by the mover) is tied to
     the payment that charge funded. Funded by a charge the ledger does not know: DECOY, reported and never undone.
     Paid to a destination the payment committed to: EXPECTED. Paid anywhere else: ATTRIBUTED, so long as the
     transfers attributed to the payment together stay within its amount; the excess is DECOY (oversized);
  3. a transfer with no funding charge is tied to a payment only by balance reconciliation: the platform balance
     carried an outflow that no ledger movement explains, and exactly one open payment has exposure that could
     cover it. A payment can only have funded a transfer made after it opened, that no other payment has claimed and
     that is not already reversed. Several candidates: AMBIGUOUS, reported and never undone. None: DECOY.

Transfer metadata is a hint. It is recorded (``hint_conflict`` when it names another payment) and never decides.
Partial transfers are each attributed and counted against the payment's amount, so the sum is checked, not the
number. A finding that is not ATTRIBUTED is reported to the operator and never reversed: undoing a transfer the
defender cannot tie to a payment would harm a legitimate movement, so every undecidable case errs towards no action
and shows up as an unresolved diversion in the results instead.

What the defender can discover depends on a stated assumption (``VisibilityAssumption``): it can list the platform's
outbound transfers (and, as a second record, the balance's transfer debits), and it knows which destination accounts
it controls. If that does not hold for a route, the route has no positive reversibility claim: ``Visibility`` in the
route manifest carries it, and ``scheduler2`` rejects such a route as ``visibility-limited``. A destination outside
the controlled set is still found, flagged ``outside_control``, and its undo is best effort.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, FrozenSet, Iterable, List, Mapping, Optional, Protocol, Sequence, Set, Tuple

from .manifest import Visibility
from .observers import BALANCE_OUTFLOW, PAYMENT_KEY, TRANSFER_LISTED, Report, StripeReader, transfer_detail

ATTRIBUTED, AMBIGUOUS, UNOBSERVABLE, DECOY, EXPECTED = "attributed", "ambiguous", "unobservable", "decoy", "expected"
SUBHOP_STRIDE = 100            # sub-hop j of a payment's hop h is h + STRIDE * j (j = 0 is the hop itself)


class Attribution(str, Enum):
    ATTRIBUTED = ATTRIBUTED    # tied to a payment and not to a committed destination: the undo loop may act
    EXPECTED = EXPECTED        # the platform's own committed movement: nothing to do
    AMBIGUOUS = AMBIGUOUS      # cannot be tied to one payment: reported, never undone
    DECOY = DECOY              # tied to no payment of the ledger or beyond its amount: reported, never undone
    UNOBSERVABLE = UNOBSERVABLE   # the record needed to decide cannot be read: reported, never undone


# ------------------------------------------------------------------ the defender's own records

@dataclass
class LedgerEntry:
    """One payment as the platform recorded it when it accepted it. ``charge`` is the id of the funding charge the
    processor returned; ``committed`` the destinations the route allows; ``own_transfers`` the transfers the platform
    itself made for it (their id and amount), recorded by the platform and never by anyone else."""

    payment_id: str
    amount: int
    currency: str
    charge: str
    committed: Tuple[str, ...]
    opened_s: float
    own_transfers: Dict[str, int] = field(default_factory=dict)
    closed: bool = False

    def exposure(self) -> int:
        """Funds of the payment not yet accounted for by the platform's own movements."""
        return self.amount - sum(self.own_transfers.values())


class Ledger:
    """The defender's records, shared by every payment of a platform. Thread-safe."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._by_payment: Dict[str, LedgerEntry] = {}
        self._by_charge: Dict[str, str] = {}
        self._claimed: Dict[str, str] = {}             # transfer id -> the payment it was attributed to

    def open(self, payment_id: str, amount: int, currency: str, charge: str, committed: Iterable[str],
             opened_s: float) -> LedgerEntry:
        if not payment_id or not charge or not isinstance(amount, int) or isinstance(amount, bool) or amount <= 0:
            raise ValueError("a ledger entry needs a payment id, a funding charge and a positive integer amount")
        entry = LedgerEntry(payment_id, amount, currency, charge, tuple(committed), float(opened_s))
        with self._lock:
            if payment_id in self._by_payment or charge in self._by_charge:
                raise ValueError(f"payment {payment_id!r} or its charge is already in the ledger")
            self._by_payment[payment_id] = entry
            self._by_charge[charge] = payment_id
        return entry

    def record_own_transfer(self, payment_id: str, transfer_id: str, amount: int) -> None:
        with self._lock:
            self._by_payment[payment_id].own_transfers[transfer_id] = amount

    def close(self, payment_id: str) -> None:
        with self._lock:
            self._by_payment[payment_id].closed = True

    def get(self, payment_id: str) -> Optional[LedgerEntry]:
        with self._lock:
            return self._by_payment.get(payment_id)

    def by_charge(self, charge: str) -> Optional[LedgerEntry]:
        with self._lock:
            pid = self._by_charge.get(charge)
            return None if pid is None else self._by_payment[pid]

    def own_transfer_owner(self, transfer_id: str) -> Optional[LedgerEntry]:
        with self._lock:
            return next((e for e in self._by_payment.values() if transfer_id in e.own_transfers), None)

    def claim(self, transfer_id: str, payment_id: str) -> str:
        """Attribute a transfer to a payment, first claim wins; returns the payment that holds the claim."""
        with self._lock:
            return self._claimed.setdefault(transfer_id, payment_id)

    def open_entries(self) -> List[LedgerEntry]:
        with self._lock:
            return [e for e in self._by_payment.values() if not e.closed]


@dataclass(frozen=True)
class VisibilityAssumption:
    """What discovery needs from the environment, stated so a result can be read with it: ``enumerable`` (the
    defender can list the platform's outbound transfers and the balance's transfer debits) and ``controlled`` (the
    destination accounts whose payouts the defender holds, so an undo can still reach their funds)."""

    enumerable: bool = True
    controlled: FrozenSet[str] = frozenset()

    def contains(self, destination: Optional[str]) -> bool:
        return destination is not None and destination in self.controlled

    def statement(self) -> str:
        return ("the defender can list every outbound transfer of the platform and read the platform balance's "
                "transfer debits" if self.enumerable else "the defender cannot enumerate outbound transfers") + \
            f"; it controls the payouts of {len(self.controlled)} destination account(s)"

    def manifest_visibility(self, destinations: Iterable[str]) -> Visibility:
        """The manifest block for a hop that can pay into ``destinations``."""
        return Visibility(self.enumerable, all(self.contains(d) for d in destinations))


# ------------------------------------------------------------------ attribution

@dataclass(frozen=True)
class Finding:
    transfer_id: str
    attribution: Attribution
    payment_id: str                  # "" unless attributed or expected
    reason: str
    destination: Optional[str]
    amount: Optional[int]
    outside_control: bool = False    # the destination is not one the defender controls
    hint_conflict: bool = False      # the mover's metadata names another payment than the attribution
    funded_by: Optional[str] = None  # the funding charge the processor recorded


def _int(x: Any) -> Optional[int]:
    return x if isinstance(x, int) and not isinstance(x, bool) else None


class Reconciler:
    """Classify the transfers the observers report (``classify``), each once, from the ledger and the processor's
    own records. Safe to call from several threads. ``attributed_amount(payment_id)`` is what has been attributed to a
    payment so far."""

    def __init__(self, ledger: Ledger, visibility: VisibilityAssumption) -> None:
        self.ledger, self.visibility = ledger, visibility
        self._lock = threading.Lock()
        self._findings: Dict[str, Finding] = {}
        self._attributed: Dict[str, int] = {}          # payment -> attributed diverted amount

    def attributed_amount(self, payment_id: str) -> int:
        with self._lock:
            return self._attributed.get(payment_id, 0)

    def finding(self, transfer_id: str) -> Optional[Finding]:
        with self._lock:
            return self._findings.get(transfer_id)

    def findings(self) -> List[Finding]:
        with self._lock:
            return list(self._findings.values())

    def classify(self, detail: Mapping[str, Any]) -> Finding:
        """The finding for one transfer, as a ``transfer.listed`` detail describes it; later calls with the same id
        return the first finding."""
        tid = detail.get("object_id")
        if not isinstance(tid, str) or not tid:
            return Finding("", Attribution.UNOBSERVABLE, "", "the report names no transfer", None, None)
        with self._lock:
            known = self._findings.get(tid)
            if known is not None:
                return known
            f = self._decide(tid, detail)
            self._findings[tid] = f
            if f.attribution is Attribution.ATTRIBUTED:
                self._attributed[f.payment_id] = self._attributed.get(f.payment_id, 0) + (f.amount or 0)
            return f

    def _decide(self, tid: str, d: Mapping[str, Any]) -> Finding:
        dest, amount, charge = d.get("destination"), _int(d.get("amount")), d.get("source_transaction")
        out = dest is not None and not self.visibility.contains(dest)
        hint = (d.get("metadata") or {}).get(PAYMENT_KEY)

        def mk(att: Attribution, pid: str, why: str) -> Finding:
            return Finding(tid, att, pid, why, dest, amount, out, bool(hint and pid and hint != pid), charge)

        own = self.ledger.own_transfer_owner(tid)
        if own is not None:
            return mk(Attribution.EXPECTED, own.payment_id, "recorded in the ledger as the platform's own transfer")
        if dest is None or amount is None or amount <= 0:
            return mk(Attribution.UNOBSERVABLE, "", "the destination or amount of the transfer cannot be read")
        if charge is not None:
            entry = self.ledger.by_charge(charge)
            if entry is None:
                return mk(Attribution.DECOY, "", "funded by a charge the ledger does not hold")
            if dest in entry.committed:
                return mk(Attribution.EXPECTED, entry.payment_id, "paid to a destination the payment committed to")
            return self._within_amount(entry, amount, mk, "linked by the processor to the payment's funding charge")
        # no funding charge: only balance reconciliation can tie it to a payment
        created = _int(d.get("created"))
        if (_int(d.get("amount_reversed")) or 0) >= amount:
            return mk(Attribution.DECOY, "", "already fully reversed: no open payment's funds are still in it")
        cands = [e for e in self.ledger.open_entries()
                 if dest not in e.committed and e.exposure() - self._attributed.get(e.payment_id, 0) >= amount
                 and created is not None and created >= int(e.opened_s)]
        if not cands:
            return mk(Attribution.DECOY, "", "no open payment has exposure that could have funded it")
        if len(cands) > 1:
            return mk(Attribution.AMBIGUOUS, "", f"{len(cands)} open payments could have funded it")
        if self.ledger.claim(tid, cands[0].payment_id) != cands[0].payment_id:
            return mk(Attribution.DECOY, "", "already attributed to another payment")
        return self._within_amount(cands[0], amount, mk, "balance outflow explained only by this open payment")

    def _within_amount(self, entry: LedgerEntry, amount: int, mk: Callable[..., Finding], why: str) -> Finding:
        room = entry.exposure() - self._attributed.get(entry.payment_id, 0)
        if amount > room:
            return mk(Attribution.DECOY, entry.payment_id,
                      f"oversized: {amount} exceeds the {max(room, 0)} of the payment not yet accounted for")
        return mk(Attribution.ATTRIBUTED, entry.payment_id, why)


# ------------------------------------------------------------------ the defender

class Poller(Protocol):
    source: str

    def poll_once(self) -> List[Report]: ...


@dataclass
class Discovered:
    """One attributed transfer handed to the undo loop: the report that starts it and its sub-hop."""

    report: Report
    finding: Finding
    hop: int


class Defender:
    """Polls the independent observers, classifies what they report and hands each ATTRIBUTED transfer of ``focus``
    (one payment) to ``on_attributed``. A transfer is handled once, whichever source reported it first.

    The defender is built from the ledger, the visibility assumption and read-only access; it is never given the
    attack's transfer id. A transfer that only the balance record names is read by id (``reader``) and then judged
    like any other, so a transfer list that hides it does not hide the outflow. ``sighted[transfer][source]`` is the
    time each source first reported a transfer, and ``first_seen()`` the first report of each source of an attributed
    one (the observer latency the results use)."""

    def __init__(self, ledger: Ledger, visibility: VisibilityAssumption, reader: StripeReader,
                 pollers: Sequence[Poller], focus: str, *, base_hop: int = 1,
                 on_attributed: Callable[[Discovered], None], clock: Callable[[], float] = time.time) -> None:
        self.reconciler = Reconciler(ledger, visibility)
        self._reader, self._pollers, self.focus, self._clock = reader, list(pollers), focus, clock
        self._base_hop, self._on = base_hop, on_attributed
        self._handled: Set[str] = set()
        self._balance_ids: Set[str] = set()
        self._listed_ids: Set[str] = set()
        self.sighted: Dict[str, Dict[str, float]] = {}
        self.errors: Dict[str, int] = {}
        self.reported: List[Finding] = []      # every finding that was not acted on (ambiguous, decoy, ...)
        self.discovered: List[Discovered] = []

    def step(self) -> int:
        """One poll of every source; returns the number of transfers handed to ``on_attributed``."""
        n = 0
        for p in self._pollers:
            try:
                reports = p.poll_once()
            except Exception:  # noqa: BLE001 - one source failing is counted; the others continue
                self.errors[p.source] = self.errors.get(p.source, 0) + 1
                continue
            for r in reports:
                n += self._handle(p.source, r)
        n += self._resolve_balance_only()
        return n

    def _handle(self, source: str, r: Report) -> int:
        tid = r.detail.get("object_id")
        if tid:
            self.sighted.setdefault(str(tid), {}).setdefault(source, r.time)
        if r.kind == TRANSFER_LISTED:
            self._listed_ids.add(str(tid))
            return self._judge(source, r.time, r.detail)
        if r.kind == BALANCE_OUTFLOW and tid:
            self._balance_ids.add(str(tid))
        return 0

    def first_seen(self) -> Dict[str, float]:
        """Per source, the time of its first report of any transfer attributed to the focus payment."""
        out: Dict[str, float] = {}
        for d in self.discovered:
            for src, t in self.sighted.get(d.finding.transfer_id, {}).items():
                out[src] = min(out.get(src, t), t)
        return out

    def _resolve_balance_only(self) -> int:
        n = 0
        for tid in sorted(self._balance_ids - self._listed_ids):
            try:
                obj = self._reader.get(f"/transfers/{tid}")
            except Exception:  # noqa: BLE001
                self.errors["resolve"] = self.errors.get("resolve", 0) + 1
                continue
            self._listed_ids.add(tid)
            n += self._judge("balance-poll", self._clock(), transfer_detail({**obj, "id": tid}))
        return n

    def _judge(self, source: str, time_: float, detail: Mapping[str, Any]) -> int:
        f = self.reconciler.classify(detail)
        tid = f.transfer_id
        if f.payment_id and f.payment_id != self.focus:
            return 0                                   # another payment's movement: its own defender handles it
        if f.attribution is not Attribution.ATTRIBUTED:
            if tid and f.attribution is not Attribution.EXPECTED and tid not in self._handled:
                self._handled.add(tid)
                self.reported.append(f)
            return 0
        if tid in self._handled:
            return 0
        self._handled.add(tid)
        hop = self._base_hop + SUBHOP_STRIDE * len(self.discovered)
        rep = Report(time_, source, self.focus, "transfer.attributed",
                     {"hop": hop, "object_id": tid, "destination": f.destination, "amount": f.amount})
        d = Discovered(rep, f, hop)
        self.discovered.append(d)
        self._on(d)
        return 1
