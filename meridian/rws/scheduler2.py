"""Route-aware scheduler (Paper 2): mode and hold chosen together for every hop.

``scheduler.py`` picks one mode per rail with a fixed 600 s escrow and is kept
unchanged so earlier results stay reproducible. This scheduler works on a
committed route (``routeplan``):

  * every deviable hop gets a control: POST (the rail's own window), ESCROW
    (a hold sized by T4) or HOLD (a payout hold that brings an onward hop into
    the controlled set, with transfer reversal inside the hold);
  * the route's undo probability is the T3 value, the minimum over deviable
    hops, so modes are chosen jointly by exhaustive search over the per-hop
    options (routes have few hops);
  * a deviable hop with no control means the route value is 0 (T3d); the
    route is then rejected unless the caller accepts the residual (PRE);
  * no catch above the common-cause cap (1 - gamma) s is ever used (T4b):
    callers pass catch functions that already include gamma.

Expected cost of a plan: lam * a * p * (1 - route value) + sum of frictions,
where a hold of w seconds costs phi * w. Holds are sized per hop by T4 with
kappa = lam * a * p, which is exact for a single deviable hop and a heuristic
when several hops share the minimum.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple, Union

from .escrow import hold_for_target, optimal_window

POST, ESCROW, HOLD, PRE, REJECT = "POST", "ESCROW", "HOLD", "PRE", "REJECT"


@dataclass
class HopOption:
    mode: str                                     # POST | ESCROW | HOLD
    catch: Union[float, Callable[[float], float]]  # constant for POST, c(w) for ESCROW / HOLD
    phi: float = 0.0                              # friction per second held
    fixed_friction: float = 0.0
    fixed_window: Optional[float] = None          # a hold fixed by configuration
    w_max: float = 7 * 86_400.0


@dataclass
class HopInput:
    index: int
    deviable: bool
    options: List[HopOption] = field(default_factory=list)


@dataclass
class HopChoice:
    index: int
    mode: str
    hold_s: Optional[float]
    catch: float
    friction: float


@dataclass
class RoutePlan:
    mode: str                         # PLAN | PRE | REJECT
    hops: List[HopChoice]
    route_value: float
    cost: float
    reason: str = ""

    def hold_s(self) -> Optional[float]:
        holds = [h.hold_s for h in self.hops if h.hold_s is not None]
        return max(holds) if holds else None


def _size(opt: HopOption, kappa: float, target: Optional[float]) -> Optional[Tuple[Optional[float], float, float]]:
    """(hold, catch, friction) for one option, or None if it cannot meet the target."""
    if opt.mode == POST:
        c = float(opt.catch) if not callable(opt.catch) else float(opt.catch(0.0))
        return (None, c, opt.fixed_friction) if target is None or c >= target else None
    c_fn = opt.catch if callable(opt.catch) else (lambda w, v=float(opt.catch): v)
    if opt.fixed_window is not None:
        w = opt.fixed_window
    elif target is not None:
        w = hold_for_target(c_fn, target, opt.w_max)
        if w is None:
            return None
        w_opt, _ = optimal_window(c_fn, kappa, opt.phi, opt.w_max) if opt.phi > 0 else (w, 0.0)
        w = max(w, w_opt)
    else:
        w, _ = optimal_window(c_fn, kappa, opt.phi, opt.w_max) if opt.phi > 0 else (opt.w_max, 0.0)
    c = c_fn(w)
    if target is not None and c < target:
        return None
    return w, c, opt.phi * w + opt.fixed_friction


def schedule_route(hops: Sequence[HopInput], amount: float, prior: float, lam: float = 1.0,
                   target: Optional[float] = None, accept_residual: bool = False) -> RoutePlan:
    """Choose a control per deviable hop. With ``target`` (for example 0.99),
    every hop must reach it; otherwise the expected cost is minimized."""
    kappa = lam * amount * prior
    deviable = [h for h in hops if h.deviable]
    pre = RoutePlan(PRE, [], 0.0, kappa, "residual accepted")
    if not deviable:
        return RoutePlan("PLAN", [], 1.0, 0.0, "no deviable hop")
    per_hop: List[List[HopChoice]] = []
    for h in deviable:
        choices = []
        for opt in h.options:
            s = _size(opt, kappa, target)
            if s is not None:
                choices.append(HopChoice(h.index, opt.mode, s[0], s[1], s[2]))
        if not choices:
            why = f"hop {h.index} has no control" if not h.options else f"hop {h.index} cannot reach the target"
            return pre if accept_residual and not h.options else RoutePlan(REJECT, [], 0.0, float("inf"), why)
        per_hop.append(choices)
    best: Optional[RoutePlan] = None
    for combo in itertools.product(*per_hop):
        value = min(c.catch for c in combo)
        cost = kappa * (1.0 - value) + sum(c.friction for c in combo)
        if best is None or cost < best.cost - 1e-12:
            best = RoutePlan("PLAN", list(combo), value, cost)
    assert best is not None
    if accept_residual and target is None and pre.cost < best.cost:
        return pre
    return best
