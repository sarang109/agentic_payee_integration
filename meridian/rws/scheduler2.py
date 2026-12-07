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

Finality (Lemma F). ``plan_hold_with_finality`` sizes the hold of one hop so that it covers detection, decision,
the first action a, its finality horizon h_a and, when declared, the fallback b:
tau + d_a + h_a + d_b <= W. The undo probability is with_fallback(s_a, s_b) times the timing probability, with s_a
and s_b counted at finality. A hold shorter than detection + decision + d_a + h_a would release funds on a
provisional success and is rejected as unsafe (Lemma F iii). ``plan_manifest`` applies it to every deviable hop of a
``RouteManifest`` with certified success bounds (Clopper-Pearson or anytime-valid) and returns the T3 route value,
or REJECT with a machine-readable reason: ``control-limited`` (no unilateral control on a deviable hop, T3(d), or a
timing cap no hold removes), ``visibility-limited`` (the manifest declares that a deviable hop cannot be enumerated
by the verifier or can pay into an account outside its control, so a diversion may not be found or undone) or
``evidence-limited`` (the control exists but its certified success bound is below the
target, so no hold reaches it; Proposition E gives the further clean outcomes needed).
"""

from __future__ import annotations

import dataclasses
import itertools
from dataclasses import asdict, dataclass, field
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from .actions import Action, load_catalogue
from .certify import budget, cp_lower, cs_lower, cs_trials_needed, with_fallback
from .context import ContextSpec, EvidenceContext, hop_context
from .escrow import Catch, delayed_catch, hold_for_target, mc_catch, optimal_window
from .manifest import ManifestHop, RouteManifest
from .rails import load_profiles
from .routeplan import ADAPTIVE_HOP, RouteValue, route_value
from .window import Sampler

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


# ------------------------------------------------- Lemma F: holds that cover finality and the fallback

EVIDENCE_LIMITED = "evidence-limited"   # the certified success bound is below the target: no hold reaches it
CONTROL_LIMITED = "control-limited"     # no unilateral control, or a timing cap that no hold removes
VISIBILITY_LIMITED = "visibility-limited"   # a deviation could go unfound (not enumerable) or leave through an
                                            # account outside the verifier's control
UNSAFE_HOLD = "unsafe-hold"             # a declared hold would release funds before the first action is final
HOLD_TOO_SHORT = "hold-too-short"       # a declared hold is safe but cannot reach the target; a longer one can
_ZERO_FAILURES = "zero further failures assumed"


@dataclass(frozen=True)
class Fallback:
    """Second action b on the same hop, tried when the first one's final state is a failure."""

    success: float            # Pr[S_b final | first action failed at finality], timing excluded
    latency_s: float          # d_b, a bound that holds surely (a measured maximum, not a quantile)
    horizon_s: float = 0.0    # h_b: watched after the hold ends, not covered by it (Lemma F ii)

    def __post_init__(self) -> None:
        if not 0.0 <= self.success <= 1.0:
            raise ValueError("fallback success must be in [0, 1]")
        if not (self.latency_s >= 0.0 and self.horizon_s >= 0.0):
            raise ValueError("fallback latency_s and horizon_s must be non-negative")


@dataclass(frozen=True)
class HoldPlan:
    mode: str                         # PLAN | REJECT
    hold_s: Optional[float]           # None when REJECT
    value: float                      # undo probability at hold_s (at w_max for a REJECT; 0 for an unsafe hold)
    success: float                    # with_fallback(s_a, s_b): the cap no hold can exceed
    reason: str = ""                  # "" | evidence-limited | control-limited | unsafe-hold | hold-too-short
    min_hold_s: float = 0.0           # lead_floor + h_a (+ d_b with the fallback): shortest hold both legs fit in
    watch_s: float = 0.0              # keep watching this long after the first action reports: h_a (+ d_b + h_b)
    hold_needed_s: Optional[float] = None   # hold-too-short: the least hold that reaches the target


def plan_hold_with_finality(timing: Catch, success: float, horizon_s: float, target: float, *,
                            fallback: Optional[Fallback] = None, hold_s: Optional[float] = None,
                            lead_floor_s: float = 0.0, amount: float = 0.0, prior: float = 0.0, phi: float = 0.0,
                            w_max: float = 7 * 86_400.0) -> HoldPlan:
    """Size (or check) the hold of one deviable hop under Lemma F.

    ``timing(w)`` = Pr[detection + decision + d_a <= w], success not included (``mc_catch`` with s_e = 1; the first
    action's latency d_a may be random). ``success`` = Pr[S_a final] and ``horizon_s`` = h_a. With ``fallback`` the
    hold must also cover d_b, and the cap on the undo probability is with_fallback(success, fallback.success).
    The catch used is cap * timing(w - h_a - d_b), a lower bound when d_a is random (Lemma F ii).

    Without ``hold_s`` the hold is the least one reaching ``target`` (and at least the T4 cost minimum for
    ``amount``, ``prior`` and ``phi``, as in ``schedule_route``); the plan is REJECT with ``evidence-limited``
    when the cap is below the target and ``control-limited`` when the cap allows it but no hold up to ``w_max``
    reaches it. With ``hold_s`` that hold is checked: below lead_floor_s + h_a it is ``unsafe-hold`` (Lemma F iii:
    detection + decision + d_a + h_a is a lower bound on the time to finality; ``lead_floor_s`` bounds
    detection + decision + d_a from below, 0 if unknown), below the target ``hold-too-short`` with the hold
    needed. Timing bounds d_b and h_a are inputs the caller vouches for."""
    if not 0.0 <= success <= 1.0:
        raise ValueError("success must be in [0, 1]")
    if not 0.0 < target < 1.0:
        raise ValueError("target must be in (0, 1)")
    if not (horizon_s >= 0.0 and lead_floor_s >= 0.0):
        raise ValueError("horizon_s and lead_floor_s must be non-negative")
    cap = success if fallback is None else with_fallback(success, fallback.success)
    shift = horizon_s + (0.0 if fallback is None else fallback.latency_s)
    watch = horizon_s + (0.0 if fallback is None else fallback.latency_s + fallback.horizon_s)
    shifted = delayed_catch(timing, shift)

    def c(w: float) -> float:
        return cap * shifted(w)

    floor = lead_floor_s + horizon_s
    common = dict(success=cap, min_hold_s=lead_floor_s + shift, watch_s=watch)
    if hold_s is not None and hold_s < floor:
        return HoldPlan(REJECT, None, 0.0, reason=UNSAFE_HOLD, **common)
    sized = schedule_route([HopInput(0, True, [HopOption(HOLD, c, phi=phi, w_max=w_max)])], amount, prior,
                           target=target)
    needed = sized.hops[0].hold_s if sized.mode == "PLAN" else None
    if hold_s is None and needed is not None:
        return HoldPlan("PLAN", needed, c(needed), **common)
    if hold_s is not None and c(hold_s) >= target:
        return HoldPlan("PLAN", hold_s, c(hold_s), **common)
    if cap < target:
        reason = EVIDENCE_LIMITED
    else:
        reason = HOLD_TOO_SHORT if needed is not None else CONTROL_LIMITED
    return HoldPlan(REJECT, None, c(w_max if hold_s is None else hold_s), reason=reason, hold_needed_s=needed,
                    **common)


# ------------------------------------------------- manifest planner

CLOPPER_PEARSON, ANYTIME = "cp", "cs"
_MINOR_UNIT = 0.01


@dataclass(frozen=True)
class ActionEvidence:
    """Clean outcomes at finality of one action: ``successes`` of ``n``, certified at confidence 1 - ``delta`` by
    end-to-end Clopper-Pearson (``cp``) or the anytime-valid ``cs_lower`` with mixing parameter ``alpha`` (``cs``).
    ``horizon_s`` overrides the Atlas finality horizon; ``latency_s`` is a sure bound on the action's latency, which a
    fallback action needs (the hold must cover it). For a fallback, count outcomes after a failed first action."""

    successes: int
    n: int
    method: str = CLOPPER_PEARSON
    delta: float = 0.05
    alpha: float = 1.0
    horizon_s: Optional[float] = None
    latency_s: Optional[float] = None

    def __post_init__(self) -> None:
        if int(self.n) != self.n or int(self.successes) != self.successes or not 0 <= self.successes <= self.n:
            raise ValueError("need integers 0 <= successes <= n")
        if self.method not in (CLOPPER_PEARSON, ANYTIME):
            raise ValueError(f"method must be {CLOPPER_PEARSON!r} or {ANYTIME!r}")
        if not 0.0 < self.delta < 1.0:
            raise ValueError("delta must be in (0, 1)")
        for name in ("horizon_s", "latency_s"):
            v = getattr(self, name)
            if v is not None and not v >= 0.0:
                raise ValueError(f"{name} must be non-negative")

    def lower(self) -> float:
        if self.method == CLOPPER_PEARSON:
            return cp_lower(self.successes, self.n, self.delta)
        return cs_lower(self.successes, self.n, self.delta, self.alpha)

    def more_outcomes(self, bound: float) -> int:
        """Further clean outcomes (zero further failures) after which the lower bound reaches ``bound``."""
        k = self.n - self.successes
        if self.method == CLOPPER_PEARSON and k == 0:
            need = budget(bound, self.delta).end_to_end
        elif self.method == ANYTIME:
            need = cs_trials_needed(bound, self.delta, self.alpha, k)
        else:
            lo, hi = k, max(2 * k, k + 1)       # Clopper-Pearson with k failures: bisect on n, bound is monotone
            while cp_lower(hi - k, hi, self.delta) < bound:
                lo, hi = hi, 2 * hi
            while hi - lo > 1:
                mid = (lo + hi) // 2
                lo, hi = (lo, mid) if cp_lower(mid - k, mid, self.delta) >= bound else (mid, hi)
            need = hi
        return max(0, need - self.n)


Evidence = Mapping[Union[str, Tuple[str, str]], ActionEvidence]


@dataclass(frozen=True)
class ManifestHopPlan:
    index: int
    mode: str                          # PLAN | REJECT
    action: Optional[str]
    fallback: Optional[str]            # the fallback actually counted (None if absent, unusable or without evidence)
    hold_s: Optional[float]
    value: float                       # certified L_j at hold_s (at w_max for a REJECT, 0 without control)
    confidence: float                  # 1 - the deltas of the bounds used (union bound)
    horizon_s: float = 0.0
    reason: str = ""
    detail: str = ""
    more_outcomes: Optional[int] = None   # evidence-limited: further clean outcomes of ``action`` needed
    context: Optional[EvidenceContext] = None   # the configuration the plan was made under (see ``context``)


@dataclass(frozen=True)
class ManifestPlan:
    mode: str                          # PLAN | REJECT
    manifest_hash: str
    target: float
    hops: Tuple[ManifestHopPlan, ...]  # deviable hops only
    route_value: float                 # T3(b): minimum over deviable hops (hop fixed in advance)
    route_value_adaptive_lower: float  # T3(c): union-bound lower end (hop chosen after the delays are seen)
    weakest: Optional[int]
    confidence: float                  # 1 - the deltas of every bound used (union bound over hops)
    reason: str = ""                   # control-limited before evidence-limited before the rest
    assumption: str = _ZERO_FAILURES

    def to_dict(self) -> Dict[str, object]:
        """Machine-readable form (JSON-serialisable)."""
        return {"mode": self.mode, "manifest_hash": self.manifest_hash, "target": self.target, "reason": self.reason,
                "route_value": self.route_value, "route_value_adaptive_lower": self.route_value_adaptive_lower,
                "weakest": self.weakest, "confidence": self.confidence, "assumption": self.assumption,
                "hops": [{k: v for k, v in asdict(h).items() if k != "context" or v is not None} for h in self.hops]}


def rail_timing(hop: ManifestHop, action_latency: Sampler, n: int = 50_000, seed: int = 0) -> Catch:
    """timing(w) = Pr[d_(f+1) + decision + d_a <= w] for a hop whose observers are named as in config/rails.yaml
    (the rail's profile gives their latencies and the decision latency), with ``action_latency`` for d_a."""
    prof = load_profiles()[hop.rail]
    by_name = {o.name: o.latency for o in prof.observers}
    missing = [o.name for o in hop.observers if o.name not in by_name]
    if missing:
        raise ValueError(f"hop {hop.index}: observers {', '.join(missing)} are not in the {hop.rail} profile")
    return mc_catch([by_name[o.name] for o in hop.observers], hop.f, prof.decision, action_latency, 1.0, n, seed)


def _lookup(evidence: Evidence, rail: str, action: str) -> Optional[ActionEvidence]:
    return evidence.get((rail, action), evidence.get(action))


def _horizon(ev: Optional[ActionEvidence], cat: Optional[Action]) -> float:
    if ev is not None and ev.horizon_s is not None:
        return ev.horizon_s
    return cat.finality_horizon_s if cat is not None and cat.finality_horizon_s is not None else 0.0


def _reject(hop: ManifestHop, reason: str, detail: str, action: Optional[str] = None) -> ManifestHopPlan:
    return ManifestHopPlan(hop.index, REJECT, action, None, None, 0.0, 1.0, reason=reason, detail=detail)


def _plan_hop(hop: ManifestHop, target: float, evidence: Evidence, catalogue: Mapping[Tuple[str, str], Action],
              timing: Callable[[ManifestHop], Catch], amount: float, prior: float, phi: float,
              w_max: float) -> ManifestHopPlan:
    ctl = hop.control
    if ctl is None:
        return _reject(hop, CONTROL_LIMITED, "deviable hop without a control: T3(d) gives route value 0")
    v = hop.visibility
    if v is not None and not (v.enumerable and v.contained):
        why = ("the verifier cannot enumerate this hop's outbound movements, so a diversion that omits or forges "
               "its tags may not be found" if not v.enumerable else
               "the hop can pay into an account outside the verifier's control, so a diversion found there may not "
               "be undone")
        return _reject(hop, VISIBILITY_LIMITED, why, ctl.action)
    if len(hop.observers) < hop.f + 1:
        return _reject(hop, CONTROL_LIMITED, f"{len(hop.observers)} observers cannot report with f = {hop.f} "
                       "suppressed, so no evidence-triggered action is taken", ctl.action)
    cat = catalogue.get((hop.rail, ctl.action))
    if cat is not None and cat.unilateral is False:
        return _reject(hop, CONTROL_LIMITED, f"the Atlas lists {ctl.action} on {hop.rail} as not unilateral: "
                       "the verifier cannot start it", ctl.action)
    ev = _lookup(evidence, hop.rail, ctl.action) or ActionEvidence(0, 0)
    first = ev.lower()
    fb, fb_ev, fb_cat = None, None, None
    if ctl.fallback is not None:
        fb_ev, fb_cat = _lookup(evidence, hop.rail, ctl.fallback), catalogue.get((hop.rail, ctl.fallback))
        if fb_ev is not None and fb_ev.lower() > 0.0 and not (fb_cat is not None and fb_cat.unilateral is False):
            if fb_ev.latency_s is None:
                raise ValueError(f"hop {hop.index}: evidence for the fallback {ctl.fallback} needs latency_s "
                                 "(a sure bound on its latency; the hold must cover it)")
            fb = Fallback(fb_ev.lower(), fb_ev.latency_s, _horizon(fb_ev, fb_cat))
    h_a = _horizon(ev, cat)
    hp = plan_hold_with_finality(timing(hop), first, h_a, target, fallback=fb, hold_s=ctl.hold_s, amount=amount,
                                 prior=prior, phi=phi, w_max=w_max)
    conf = 1.0 - ev.delta - (fb_ev.delta if fb is not None else 0.0)
    counted = ctl.fallback if fb is not None else None
    more, detail = None, ""
    if hp.reason == EVIDENCE_LIMITED:
        q = fb.success if fb is not None else 0.0
        more = ev.more_outcomes((target - q) / (1.0 - q)) if q < target else 0
        detail = (f"certified success {hp.success:.4f} < target {target} (n = {ev.n}, {ev.method}); {more} more "
                  f"clean outcomes of {ctl.action} are needed ({_ZERO_FAILURES})")
        if ev.n == 0:
            detail = f"no evidence for {ctl.action}; " + detail
    elif hp.reason == UNSAFE_HOLD:
        detail = f"hold {ctl.hold_s} s is shorter than detection + decision + d_a + h_a (h_a = {h_a} s): unsafe"
    elif hp.reason == HOLD_TOO_SHORT:
        detail = f"hold {ctl.hold_s} s is safe but below the target; {hp.hold_needed_s} s reaches it"
    elif hp.reason == CONTROL_LIMITED:
        detail = f"certified success {hp.success:.4f} allows the target but no hold up to {w_max} s reaches it"
    return ManifestHopPlan(hop.index, hp.mode, ctl.action, counted, hp.hold_s, hp.value, conf, h_a, hp.reason,
                           detail, more)


def plan_manifest(manifest: RouteManifest, evidence: Evidence, target: float, *,
                  timing: Callable[[ManifestHop], Catch], catalogue: Optional[Mapping[Tuple[str, str], Action]] = None,
                  prior: float = 0.002, phi: float = 0.02 / 3600, minor_unit: float = _MINOR_UNIT,
                  w_max: float = 7 * 86_400.0, context: Optional[ContextSpec] = None) -> ManifestPlan:
    """Plan every deviable hop of ``manifest`` for a certified route value >= ``target``.

    ``evidence`` maps an action name, or a (rail, action) pair (checked first), to its ``ActionEvidence``: the
    clean outcomes at finality of the hop's control action (and, for a declared fallback, of the fallback after a
    failed first action). ``timing(hop)`` gives Pr[detection + decision + d_a <= w] for the hop (see ``rail_timing``).
    Finality horizons come from the evidence, else from ``catalogue`` (the Atlas, loaded when omitted), else 0.

    Each hop is planned by ``plan_hold_with_finality`` with the certified lower bound as success probability; a
    declared ``control.hold_s`` is checked, an absent one sized. The route value is ``routeplan.route_value``
    over the hops' certified values: the minimum for a hop fixed in advance (T3b) and the union-bound lower end for a
    hop chosen after the delays are seen (T3c). The plan is REJECT if any hop is, with the reason of the worst
    hop: control-limited, else evidence-limited (the further clean outcomes needed assume zero further failures),
    else unsafe-hold or hold-too-short. ``amount`` for the T4 cost term is the manifest amount times ``minor_unit``.

    With ``context`` (a ``context.ContextSpec``: environment, adapter, route configuration, sampling plan, datasets,
    amount and currency conditions) every planned hop also carries the ``EvidenceContext`` it was planned under, so the
    certificate that is issued and the execution policy that is enforced read one source."""
    if not 0.0 < target < 1.0:
        raise ValueError("target must be in (0, 1)")
    cat = load_catalogue() if catalogue is None else catalogue
    amount = manifest.amount * minor_unit
    plans = {h.index: _plan_hop(h, target, evidence, cat, timing, amount, prior, phi, w_max)
             for h in manifest.hops if h.deviable}
    if context is not None:
        by_index = {h.index: h for h in manifest.hops}
        def _with_context(i: int, p: ManifestHopPlan) -> ManifestHopPlan:
            if p.mode == REJECT:
                return p
            try:
                return dataclasses.replace(p, context=hop_context(context, by_index[i], p))
            except ValueError as e:        # a configuration that cannot be described is refused, not raised
                return _reject(by_index[i], CONTROL_LIMITED, f"evidence context cannot be formed: {e}", p.action)

        plans = {i: _with_context(i, p) for i, p in plans.items()}
    deviable = tuple(plans.values())
    rv: RouteValue = route_value(manifest.to_hop_specs(lambda h: plans[h.index].value if h.index in plans else 1.0),
                                 ADAPTIVE_HOP)
    bad = [p for p in deviable if p.mode == REJECT]
    reason = next((r for r in (CONTROL_LIMITED, VISIBILITY_LIMITED, EVIDENCE_LIMITED)
                   if any(p.reason == r for p in bad)),
                  bad[0].reason if bad else "")
    conf = max(0.0, 1.0 - sum(1.0 - p.confidence for p in deviable))
    return ManifestPlan(REJECT if bad else "PLAN", manifest.manifest_hash(), target, deviable, rv.upper, rv.lower,
                        rv.weakest, conf, reason)
