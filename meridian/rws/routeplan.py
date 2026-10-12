"""Route-level value of response (Paper 2, T3), built on Paper 1's committed route.

A route has deviable hops D and controlled hops C (hops a verifier action can
still reach: void, transfer reversal, payout hold, escrow). For hop j the
per-hop value L_j is T1's window value if j is in C and has at least f_j + 1
relevant observers, and 0 otherwise.

A verifier policy is evidence-triggered if it acts on hop j no earlier than
the first unsuppressed relevant report for hop j plus the decision delay.

(a) Among evidence-triggered policies, acting on the first actionable report
    maximizes the undo event pointwise.
(b) Against an adversary that fixes the hop in advance and suppresses
    adaptively within it, the optimal worst-case undo probability is
    min_{j in D} L_j.
(c) If the hop is chosen after the delays are seen, the value lies in
    [max{0, 1 - sum_{j in D} (1 - L_j)}, min_{j in D} L_j].
(d) If D is not a subset of C the value is 0 for every policy.

Model assumptions: delays, windows and success events are defined for every
hop; d_v, S_j and W_j do not depend on when the verifier acts; an undo of a
hop-j deviation results only from an action on hop j.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from ..core.canon import digest
from ..core.decision import Payment
from ..core.routes import RouteBundle

ADAPTIVE_WITHIN_HOP = "hop-fixed/adaptive-suppression"
ADAPTIVE_HOP = "hop-adaptive"


@dataclass(frozen=True)
class RouteHop:
    """One custody transfer of the committed route: ``src`` sends to ``dst``."""

    index: int
    src: str
    dst: str


@dataclass
class HopSpec:
    hop: RouteHop
    deviable: bool
    controlled: bool
    action: str                       # void | transfer_reversal | payout_hold | escrow | none
    observers: List[str] = field(default_factory=list)
    f: int = 0
    value: float = 0.0                # T1 window value (or its certified lower bound) if controlled
    window_s: Optional[float] = None  # response window or escrow/hold length, seconds

    @property
    def L(self) -> float:
        if not self.controlled or len(self.observers) < self.f + 1:
            return 0.0
        return self.value


@dataclass(frozen=True)
class RouteValue:
    lower: float
    upper: float
    weakest: Optional[int]   # index of the hop attaining the minimum
    adversary: str
    uncontrolled: Tuple[int, ...]


def route_commitment_hash(bundle: RouteBundle, payment: Payment) -> str:
    """Digest of what Paper 1 commits before release: the payment, the binding
    token, every authority edge, the custodians' signed commitments (with
    signatures) and the terminal identity binding."""
    body = {
        "pid": payment.payment_id,
        "payee": payment.payee,
        "amt": payment.amount,
        "cur": payment.currency,
        "beta": bundle.rap.binding.digest if bundle.rap.binding is not None else None,
        "edges": [e.eid for e in bundle.rap.edges],
        "onward": [e.eid for e in bundle.onward],
        "commitments": sorted(({**c.body(), "sig": c.sig.hex()} for c in bundle.commitments),
                              key=lambda b: (b["h"], b["next"])),
        "terminal": bundle.terminal.eid if bundle.terminal is not None else None,
    }
    return digest(body)


def hops_from_bundle(bundle: RouteBundle, payment: Payment) -> List[RouteHop]:
    """Hop 0 is payer -> payee p; then each custodian's committed onward hop,
    ending at the committed terminal account."""
    hops = [RouteHop(0, "payer", payment.payee)]
    by_h = {c.custodian: c for c in bundle.commitments}
    for h in bundle.custodians():
        c = by_h.get(h)
        if c is not None:
            hops.append(RouteHop(len(hops), h, c.next_hop))
    return hops


def route_value(specs: Sequence[HopSpec], adversary: str = ADAPTIVE_WITHIN_HOP) -> RouteValue:
    deviable = [s for s in specs if s.deviable]
    unc = tuple(s.hop.index for s in deviable if not s.controlled)
    if not deviable:
        return RouteValue(1.0, 1.0, None, adversary, ())
    weakest = min(deviable, key=lambda s: (s.L, s.hop.index))
    upper = weakest.L
    if adversary == ADAPTIVE_WITHIN_HOP:
        return RouteValue(upper, upper, weakest.hop.index, adversary, unc)
    if adversary == ADAPTIVE_HOP:
        lower = max(0.0, 1.0 - sum(1.0 - s.L for s in deviable))
        return RouteValue(lower, upper, weakest.hop.index, adversary, unc)
    raise ValueError(f"unknown adversary class {adversary}")


def plan_route(bundle: RouteBundle, payment: Payment, spec_for: Callable[[RouteHop], HopSpec],
               adversary: str = ADAPTIVE_WITHIN_HOP) -> Tuple[str, List[HopSpec], RouteValue]:
    """Route hash, per-hop specs and the T3 value for a committed route."""
    specs = [spec_for(h) for h in hops_from_bundle(bundle, payment)]
    return route_commitment_hash(bundle, payment), specs, route_value(specs, adversary)


def undo_event(action_time: float, d_v: float, window: float, success: bool) -> bool:
    """Undo of a hop deviation: the action lands within the window and succeeds."""
    return success and action_time + d_v <= window


def first_report_action(report_times: Sequence[float], suppressed: Sequence[int], decision: float) -> float:
    """Earliest action time of any evidence-triggered policy: the first
    unsuppressed report plus the decision delay (inf if every report is
    suppressed)."""
    sup = set(suppressed)
    live = [x for i, x in enumerate(report_times) if i not in sup]
    return (min(live) if live else float("inf")) + decision


def adaptive_suppression(report_times: Sequence[float], f: int) -> List[int]:
    """The realization-aware adversary suppresses the f fastest reports."""
    order = sorted(range(len(report_times)), key=lambda i: report_times[i])
    return order[:f]
