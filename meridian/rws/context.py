"""Evidence context and execution policy (Paper 2, MERIDIAN-R; certificate ``meridian-r/3``).

A certified value is a statement about one configuration: the rail and adapter the outcomes were collected on, the
action and its fallback, the payout mode, the hold and finality horizon in force, the observers that were running and
how many an adversary could silence, the amounts and currencies sampled, the sampling plan and the datasets. A
payment executed under a different configuration is not covered by it. This module makes the configuration an object
that the evidence is bound to and that execution is checked against.

``EvidenceContext`` is what the evidence was collected under; its canonical hash goes into the certificate's evidence
block. ``ExecutionPolicy`` is what the platform is about to do for one payment. ``check_execution`` is the
compatibility table: it returns the reasons the policy is not covered by the context, empty when it is.

    field                  rule (policy against context)                              reason
    environment            equal                                                      environment-mismatch
    rail, adapter          equal (adapter carries its version)                        rail-mismatch, adapter-mismatch
    route_config           equal                                                      route-config-mismatch
    action                 equal                                                      action-mismatch
    fallback               context has none: the policy may have any (a fallback      fallback-unavailable,
                           only adds probability); context has one: the policy must   fallback-mismatch
                           have the same one
    payout_mode            equal (a manual-payout certificate with automatic          payout-mode-mismatch
                           payouts on is not covered)
    hold                   policy hold >= evidence hold (T1: the catch is             hold-shorter-than-evidence
                           nondecreasing in the hold); no hold counts as shortest
    finality horizon       policy tracks at least the evidence's horizon              horizon-shorter-than-evidence
    observers              the policy runs every observer the evidence had            observer-missing
    suppression budget     policy's assumed suppressed observers <= the evidence's    suppression-budget-exceeds
    amount, currency       amount within [min, max], currency among the evidence's    amount-out-of-range,
                                                                                      currency-mismatch
    sampling plan          equal when the policy names one                            sampling-plan-mismatch

What a compatible execution gives (proposition in docs/paper2/proofs.md): under honest evidence (A1), an adapter that
executes the declared policy (A2) and the monotonicity of the catch in the hold, the observer set and the
suppression budget and of the success probability in the fallback (A3), the probability of an undo under the policy
is at least that under the context. The statistical validity of the bound and the truthfulness of the
evidence are separate assumptions; this module only ties the bound to the configuration it was derived for.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from ..core.canon import digest

CONTEXT_VERSION = "meridian-r/context/1"
ENVIRONMENTS = ("test-mode", "testnet", "production")
PAYOUT_MODES = ("manual", "automatic", "none")
CONTEXT_FIELDS = ("v", "environment", "rail", "adapter", "route_config", "action", "fallback", "payout_mode", "hold_ms",
                  "finality_horizon_ms", "observers", "suppression_budget", "amount_min", "amount_max", "currencies",
                  "sampling_plan", "datasets")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_CCY = re.compile(r"^[A-Z]{3}$")
MAX_INT = 10 ** 15


def _is_int(x: Any) -> bool:
    return isinstance(x, int) and not isinstance(x, bool)


def _text(x: Any, what: str) -> str:
    if not isinstance(x, str) or not x.strip():
        raise ValueError(f"context: {what} must be a non-empty string")
    return x


def _opt_ms(x: Any, what: str) -> Optional[int]:
    if x is None:
        return None
    if not _is_int(x) or not 0 <= x <= MAX_INT:
        raise ValueError(f"context: {what} must be a non-negative integer or null")
    return x


def _names(x: Iterable[str], what: str, pattern: Optional["re.Pattern"] = None) -> Tuple[str, ...]:
    items = tuple(x)
    for s in items:
        _text(s, what)
        if pattern is not None and not pattern.match(s):
            raise ValueError(f"context: {what} entry {s!r} is malformed")
    if len(set(items)) != len(items):
        raise ValueError(f"context: {what} has duplicates")
    return tuple(sorted(items))


@dataclass(frozen=True)
class EvidenceContext:
    """What a body of evidence was collected under. Lists are stored sorted, so the hash does not depend on the order
    in which observers, currencies or datasets are named."""

    environment: str
    rail: str
    adapter: str
    route_config: str
    action: str
    fallback: Optional[str]
    payout_mode: str
    hold_ms: Optional[int]
    finality_horizon_ms: int
    observers: Tuple[str, ...]
    suppression_budget: int
    amount_min: int
    amount_max: int
    currencies: Tuple[str, ...]
    sampling_plan: str
    datasets: Tuple[str, ...]

    def __post_init__(self) -> None:
        if self.environment not in ENVIRONMENTS:
            raise ValueError(f"context: environment must be one of {', '.join(ENVIRONMENTS)}")
        for k in ("rail", "adapter", "route_config", "action", "sampling_plan"):
            _text(getattr(self, k), k)
        if self.fallback is not None:
            _text(self.fallback, "fallback")
            if self.fallback == self.action:
                raise ValueError("context: fallback must differ from the action")
        if self.payout_mode not in PAYOUT_MODES:
            raise ValueError(f"context: payout_mode must be one of {', '.join(PAYOUT_MODES)}")
        _opt_ms(self.hold_ms, "hold_ms")
        if not _is_int(self.finality_horizon_ms) or not 0 <= self.finality_horizon_ms <= MAX_INT:
            raise ValueError("context: finality_horizon_ms must be a non-negative integer")
        object.__setattr__(self, "observers", _names(self.observers, "observers"))
        if not self.observers:
            raise ValueError("context: at least one observer")
        if not _is_int(self.suppression_budget) or not 0 <= self.suppression_budget < len(self.observers):
            raise ValueError("context: suppression_budget must be an integer below the number of observers")
        if not (_is_int(self.amount_min) and _is_int(self.amount_max) and 0 < self.amount_min <= self.amount_max
                <= MAX_INT):
            raise ValueError("context: amounts are positive integers with amount_min <= amount_max")
        object.__setattr__(self, "currencies", _names(self.currencies, "currencies", _CCY))
        if not self.currencies:
            raise ValueError("context: at least one currency")
        object.__setattr__(self, "datasets", _names(self.datasets, "datasets", _HEX64))

    def body(self) -> Dict[str, Any]:
        return {"v": CONTEXT_VERSION, "environment": self.environment, "rail": self.rail, "adapter": self.adapter,
                "route_config": self.route_config, "action": self.action, "fallback": self.fallback,
                "payout_mode": self.payout_mode, "hold_ms": self.hold_ms,
                "finality_horizon_ms": self.finality_horizon_ms, "observers": list(self.observers),
                "suppression_budget": self.suppression_budget, "amount_min": self.amount_min,
                "amount_max": self.amount_max, "currencies": list(self.currencies),
                "sampling_plan": self.sampling_plan, "datasets": list(self.datasets)}

    def hash(self) -> str:
        return digest(self.body())

    @classmethod
    def from_body(cls, d: Mapping[str, Any]) -> "EvidenceContext":
        """Parse a context body (as signed in a certificate). Anything malformed raises ValueError."""
        if not isinstance(d, Mapping) or set(d) != set(CONTEXT_FIELDS):
            raise ValueError("context: the fields are exactly " + ", ".join(CONTEXT_FIELDS))
        if d["v"] != CONTEXT_VERSION:
            raise ValueError(f"context: version must be {CONTEXT_VERSION!r}")
        for k in ("observers", "currencies", "datasets"):
            if not isinstance(d[k], list) or not all(isinstance(x, str) for x in d[k]):
                raise ValueError(f"context: {k} must be a list of strings")
            if list(d[k]) != sorted(d[k]):
                raise ValueError(f"context: {k} must be sorted")
        try:
            return cls(d["environment"], d["rail"], d["adapter"], d["route_config"], d["action"], d["fallback"],
                       d["payout_mode"], d["hold_ms"], d["finality_horizon_ms"], tuple(d["observers"]),
                       d["suppression_budget"], d["amount_min"], d["amount_max"], tuple(d["currencies"]),
                       d["sampling_plan"], tuple(d["datasets"]))
        except TypeError as e:
            raise ValueError(f"context: {e}") from e


@dataclass(frozen=True)
class ExecutionPolicy:
    """What the platform is about to do for one payment. ``fallback`` is the fallback action actually configured and
    available (None if there is none); ``hold_ms`` None means the funds are not held; ``horizon_ms`` is how long the
    undo loop will track an action to its final state; ``suppression_budget`` is the number of observers the threat
    model lets an adversary silence."""

    environment: str
    rail: str
    adapter: str
    route_config: str
    action: str
    fallback: Optional[str]
    payout_mode: str
    hold_ms: Optional[int]
    horizon_ms: int
    observers: Tuple[str, ...]
    suppression_budget: int
    amount: int
    currency: str
    sampling_plan: Optional[str] = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "observers", tuple(sorted(self.observers)))
        if self.payout_mode not in PAYOUT_MODES:
            raise ValueError(f"execution policy: payout_mode must be one of {', '.join(PAYOUT_MODES)}")
        if not _is_int(self.amount) or self.amount <= 0:
            raise ValueError("execution policy: amount must be a positive integer in minor units")


def check_execution(ctx: EvidenceContext, pol: ExecutionPolicy) -> List[str]:
    """The reasons ``pol`` is not covered by ``ctx`` (the table in the module notes), in table order; empty if none."""
    why: List[str] = []
    if pol.environment != ctx.environment:
        why.append("environment-mismatch")
    if pol.rail != ctx.rail:
        why.append("rail-mismatch")
    if pol.adapter != ctx.adapter:
        why.append("adapter-mismatch")
    if pol.route_config != ctx.route_config:
        why.append("route-config-mismatch")
    if pol.action != ctx.action:
        why.append("action-mismatch")
    if ctx.fallback is not None and pol.fallback != ctx.fallback:
        why.append("fallback-unavailable" if pol.fallback is None else "fallback-mismatch")
    if pol.payout_mode != ctx.payout_mode:
        why.append("payout-mode-mismatch")
    if ctx.hold_ms is not None and (pol.hold_ms is None or pol.hold_ms < ctx.hold_ms):
        why.append("hold-shorter-than-evidence")
    if pol.horizon_ms < ctx.finality_horizon_ms:
        why.append("horizon-shorter-than-evidence")
    if set(ctx.observers) - set(pol.observers):
        why.append("observer-missing")
    if pol.suppression_budget > ctx.suppression_budget:
        why.append("suppression-budget-exceeds")
    if not ctx.amount_min <= pol.amount <= ctx.amount_max:
        why.append("amount-out-of-range")
    if pol.currency not in ctx.currencies:
        why.append("currency-mismatch")
    if pol.sampling_plan is not None and pol.sampling_plan != ctx.sampling_plan:
        why.append("sampling-plan-mismatch")
    return why


REASONS = ("environment-mismatch", "rail-mismatch", "adapter-mismatch", "route-config-mismatch", "action-mismatch",
           "fallback-unavailable", "fallback-mismatch", "payout-mode-mismatch", "hold-shorter-than-evidence",
           "horizon-shorter-than-evidence", "observer-missing", "suppression-budget-exceeds", "amount-out-of-range",
           "currency-mismatch", "sampling-plan-mismatch")


def conflicts(ctx: EvidenceContext, hop: Mapping[str, Any], body: Mapping[str, Any]) -> List[str]:
    """Fields of a certificate hop (or the certificate itself) that disagree with the context its evidence is bound
    to. A certificate whose hop says one thing and whose context another has no single meaning, so it is refused."""
    bad: List[str] = []
    if hop.get("action") != ctx.action:
        bad.append("action")
    if hop.get("fallback") != ctx.fallback:
        bad.append("fallback")
    if hop.get("f") != ctx.suppression_budget:
        bad.append("f")
    if sorted(o.get("name") for o in hop.get("observers", []) if isinstance(o, Mapping)) != list(ctx.observers):
        bad.append("observers")
    h_hold = hop.get("hold_ms")
    if ctx.hold_ms is not None and (h_hold is None or h_hold < ctx.hold_ms):
        bad.append("hold")             # the claim cannot be for a shorter hold than the evidence was collected under
    h_hor = hop.get("finality_horizon_ms")
    if h_hor is not None and h_hor > ctx.finality_horizon_ms:
        bad.append("finality_horizon")  # the plan watches longer than the evidence counted failures
    if body.get("environment") != ctx.environment:
        bad.append("environment")
    if body.get("sampling_plan") != ctx.sampling_plan:
        bad.append("sampling_plan")
    listed = set((body.get("datasets") or {}).values())
    if not set(ctx.datasets) <= listed:
        bad.append("datasets")
    ev = hop.get("evidence") or {}
    own = [h for h in ([ev["dataset"]] if "dataset" in ev else []) + list(ev.get("pooled_from", []))]
    if any(h not in ctx.datasets for h in own):
        bad.append("evidence_dataset")
    return bad


# ------------------------------------------------------------------ building a context from a plan

@dataclass(frozen=True)
class ContextSpec:
    """The parts of a context that do not come from a planned hop: where and how the evidence was collected."""

    environment: str
    adapter: str
    route_config: str
    sampling_plan: str
    datasets: Tuple[str, ...]
    amount_min: int
    amount_max: int
    currencies: Tuple[str, ...]


def payout_mode_of(action: str) -> str:
    """The payout mode a control action implies: a payout hold keeps payouts manual; other actions say nothing."""
    return "manual" if action in ("payout_hold", "payout_cancel") else "none"


def hop_context(spec: ContextSpec, hop: Any, plan: Any, *, horizon_s: Optional[float] = None) -> EvidenceContext:
    """The context a planned manifest hop is certified under. ``hop`` is a ``manifest.ManifestHop`` and ``plan`` its
    ``ManifestHopPlan``: the action, fallback, observers, f, hold and finality horizon are the plan's own, so issuance
    and enforcement read one source."""
    ctl = hop.control
    if ctl is None:
        raise ValueError("a hop without a control has no context")
    hold_ms = None if plan.hold_s is None else int(round(plan.hold_s * 1000))
    hz = plan.horizon_s if horizon_s is None else horizon_s
    return EvidenceContext(spec.environment, hop.rail, spec.adapter, spec.route_config, ctl.action,
                           plan.fallback, payout_mode_of(ctl.action), hold_ms, int(round(hz * 1000)),
                           tuple(o.name for o in hop.observers), hop.f, spec.amount_min, spec.amount_max,
                           spec.currencies, spec.sampling_plan, spec.datasets)
