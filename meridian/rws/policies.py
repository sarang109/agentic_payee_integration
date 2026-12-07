"""Matched-control hold policies and their evaluation (Paper 2, MERIDIAN-R).

The first collection compared a held route with an unheld one, which mostly shows that manual payouts keep money
reachable. A fair comparison gives every policy the same control: the same manual payouts, the same observers and
permissions, the same faults. What differs is how long each policy holds the funds and what it claims about the result.

  FixedHold         an operator's constant, the least value of a grid whose recovery on the development data meets
                    the target (no confidence statement)
  EmpiricalHold     the development data's own quantile of the time to a final undo, at the target
  MeridianPlanned   ``scheduler2.plan_hold_with_finality`` with the certified lower bound on the action's success
                    (Clopper-Pearson, end to end), timing from the development samples of every observer with f of
                    them suppressed, and Lemma F's finality horizon; it refuses when the evidence cannot reach the
                    target
  OracleReplay      knows each diversion's realised completion time and holds exactly as long: the least hold any
                    policy could use, a reference that no deployment can execute

``freeze`` fixes every parameter from the development data and returns a digest that a registration can pin;
``evaluate`` then scores a policy on evaluation data under a ``Scenario`` of the adversary (observers suppressed or
delayed). The metrics: funds recovered by the end of the hold (value-weighted, with the Clopper-Pearson interval of the
count), residual exposure, hold duration and the amount-weighted holding cost, diversions still unresolved when the
observers never report, and the policy's claim. A claim of reversibility at or above the target is *unsupported* when
the evaluation's one-sided lower bound is below the target and *refuted* when its upper bound is.

A policy is not required to win: equal recovery with a shorter hold, or a refusal where the evidence is short, is a
correct result. ``Observation`` times are seconds since the diversion.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from ..core.canon import digest
from .certify import cp_lower, cp_upper
from .escrow import mc_catch
from .scheduler2 import ActionEvidence, plan_hold_with_finality
from .window import empirical

INF = math.inf
DEFAULT_GRID = (1.0, 2.0, 3.0, 5.0, 10.0, 20.0, 30.0, 60.0, 120.0, 300.0, 600.0, 1800.0, 3600.0, 86_400.0)
PHI = 0.02 / 3600          # delay cost per second as a fraction of the amount (the planner's default)
MINOR_UNIT = 0.01


@dataclass(frozen=True)
class Observation:
    """One diversion as measured: the first report of each observer, the decision and action latencies and whether the
    undo held at finality. ``horizon_s`` is the action's finality horizon (0 for a transfer reversal)."""

    amount: int
    reports: Tuple[Tuple[str, float], ...]
    decision_s: float = 0.0
    action_s: float = 0.0
    horizon_s: float = 0.0
    ok: bool = True

    def completion(self, scenario: "Scenario") -> float:
        """Seconds from the diversion to a final undo under ``scenario``; inf if no observer reports in time to act."""
        times = sorted(t + scenario.delay_s for _, t in self.reports if math.isfinite(t))
        if scenario.silent or len(times) <= scenario.suppress_fastest:
            return INF
        return times[scenario.suppress_fastest] + self.decision_s + self.action_s + self.horizon_s


@dataclass(frozen=True)
class Scenario:
    """The adversary's reach over the observers: the ``suppress_fastest`` earliest reports are dropped (the adaptive
    suppression of f), every report is delayed by ``delay_s`` (a listing lag, or a delay placed near the hold), or all
    of them are silenced."""

    name: str
    suppress_fastest: int = 0
    delay_s: float = 0.0
    silent: bool = False


NOMINAL = Scenario("nominal")


def completion_times(events: Sequence[Observation], scenario: Scenario = NOMINAL) -> np.ndarray:
    return np.array([e.completion(scenario) for e in events], dtype=float)


# ------------------------------------------------------------------ policies

class Policy:
    """Interface. ``hold_s`` is None when the policy refuses to plan the route; ``claim`` is the reversibility it
    asserts at that hold (None: it asserts nothing); ``reference`` marks a non-executable comparison."""

    name = ""
    reference = False

    def hold_s(self, amount: int, obs: Optional[Observation] = None) -> Optional[float]:
        raise NotImplementedError

    def claim(self, amount: int) -> Optional[float]:
        return None

    def params(self) -> Dict[str, Any]:
        return {}


@dataclass(frozen=True)
class FixedHold(Policy):
    seconds: float
    target: float
    name: str = "fixed"

    def hold_s(self, amount: int, obs: Optional[Observation] = None) -> Optional[float]:
        return self.seconds

    def claim(self, amount: int) -> Optional[float]:
        return self.target            # the operator's belief; nothing in the policy supports it

    def params(self) -> Dict[str, Any]:
        return {"seconds": self.seconds, "target": self.target}


@dataclass(frozen=True)
class EmpiricalHold(Policy):
    seconds: float
    quantile: float
    n_dev: int
    name: str = "empirical"

    def hold_s(self, amount: int, obs: Optional[Observation] = None) -> Optional[float]:
        return self.seconds

    def claim(self, amount: int) -> Optional[float]:
        return self.quantile          # the development data's own recovery rate at that hold: a point estimate

    def params(self) -> Dict[str, Any]:
        return {"seconds": self.seconds, "quantile": self.quantile, "n_dev": self.n_dev}


class MeridianPlanned(Policy):
    """The hold of ``plan_hold_with_finality`` per amount. The timing curve is Monte Carlo over the development
    samples of the observers (``f`` suppressed); the success bound is the certified lower bound on the development
    outcomes. Holds are cached per amount."""

    name = "meridian-r"

    def __init__(self, dev: Sequence[Observation], target: float, *, f: int = 1, delta: float = 0.05,
                 horizon_s: float = 0.0, prior: float = 0.002, phi: float = PHI, n_mc: int = 50_000,
                 seed: int = 0) -> None:
        names = sorted({n for e in dev for n, _ in e.reports})
        # an observer that did not report in a diversion keeps its infinite delay: dropping those samples would model
        # an observer that sometimes never reports as one that always does, and shorten the hold the plan needs
        samp = [empirical([dict(e.reports).get(n, INF) for e in dev] or [INF]) for n in names]
        self.target, self.f, self.delta, self.horizon_s = target, f, delta, horizon_s
        self.prior, self.phi, self._dev_n = prior, phi, len(dev)
        self.k = sum(1 for e in dev if e.ok)
        self._timing = mc_catch(samp, f, empirical([e.decision_s for e in dev] or [0.0]),
                                empirical([e.action_s for e in dev] or [0.0]), 1.0, n_mc, seed)
        self._cache: Dict[int, Any] = {}
        self._params = {"target": target, "f": f, "delta": delta, "horizon_s": horizon_s, "prior": prior, "phi": phi,
                        "n_mc": n_mc, "seed": seed, "k": self.k, "n": len(dev), "observers": names}

    def plan(self, amount: int):
        if amount not in self._cache:
            self._cache[amount] = plan_hold_with_finality(
                self._timing, cp_lower(self.k, self._dev_n, self.delta), self.horizon_s, self.target,
                amount=amount * MINOR_UNIT, prior=self.prior, phi=self.phi)
        return self._cache[amount]

    def hold_s(self, amount: int, obs: Optional[Observation] = None) -> Optional[float]:
        p = self.plan(amount)
        return p.hold_s if p.mode == "PLAN" else None

    def claim(self, amount: int) -> Optional[float]:
        p = self.plan(amount)
        return p.value if p.mode == "PLAN" else None

    def refusal(self, amount: int) -> str:
        return self.plan(amount).reason

    def params(self) -> Dict[str, Any]:
        return dict(self._params)


class OracleReplay(Policy):
    name = "oracle"
    reference = True

    def __init__(self, scenario: Scenario = NOMINAL, slack_s: float = 0.0) -> None:
        self.scenario, self.slack_s = scenario, slack_s

    def hold_s(self, amount: int, obs: Optional[Observation] = None) -> Optional[float]:
        if obs is None:
            raise ValueError("the oracle needs the diversion it holds for")
        t = obs.completion(self.scenario)
        return t + self.slack_s if math.isfinite(t) else 0.0

    def claim(self, amount: int) -> Optional[float]:
        return None

    def params(self) -> Dict[str, Any]:
        return {"slack_s": self.slack_s, "scenario": self.scenario.name}


# ------------------------------------------------------------------ freezing on development data

@dataclass(frozen=True)
class Frozen:
    """Every executable policy with its parameters fixed from the development data, and a digest of those parameters
    and of the data they came from, so an evaluation can be tied to what was frozen before it."""

    policies: Tuple[Policy, ...]
    dev_digest: str
    digest: str

    def by_name(self, name: str) -> Policy:
        return next(p for p in self.policies if p.name == name)


def _dev_digest(dev: Sequence[Observation]) -> str:
    return digest([[e.amount, [list(r) for r in e.reports], e.decision_s, e.action_s, e.horizon_s, e.ok]
                   for e in dev])


def freeze(dev: Sequence[Observation], target: float, *, grid: Sequence[float] = DEFAULT_GRID, f: int = 1,
           delta: float = 0.05, horizon_s: float = 0.0, n_mc: int = 50_000, seed: int = 0) -> Frozen:
    """Fix FixedHold, EmpiricalHold and MeridianPlanned from ``dev`` only. The oracle has nothing to fix."""
    if not dev:
        raise ValueError("development data is empty")
    if not 0.0 < target < 1.0:
        raise ValueError("target must be in (0, 1)")
    comp = completion_times(dev)
    ok = np.array([e.ok for e in dev])
    fixed_s = next((g for g in sorted(grid) if float(np.mean(ok & (comp <= g))) >= target), max(grid))
    finite = np.sort(comp[np.isfinite(comp) & ok])
    n = len(dev)
    need = max(1, math.ceil(target * n))                 # the target's order statistic of the development sample
    emp_s = float(finite[need - 1]) if len(finite) >= need else float(finite[-1] if len(finite) else max(grid))
    pols: Tuple[Policy, ...] = (FixedHold(fixed_s, target), EmpiricalHold(emp_s, target, n),
                                MeridianPlanned(dev, target, f=f, delta=delta, horizon_s=horizon_s, n_mc=n_mc,
                                                seed=seed))
    dd = _dev_digest(dev)
    return Frozen(pols, dd, digest({"dev": dd, "policies": [[p.name, p.params()] for p in pols], "grid": list(grid)}))


# ------------------------------------------------------------------ evaluation

@dataclass(frozen=True)
class Metrics:
    policy: str
    scenario: str
    n: int
    refused: int                 # payments the policy declined to plan (no hold, no exposure)
    recovered: int
    late: int                    # reported, but after the hold ended
    unresolved: int              # no observer reported
    action_failed: int           # reported in time, but the undo did not hold at finality
    recovered_value: float       # share of the value diverted that was recovered
    residual_value: float
    mean_hold_s: float           # value-weighted
    holding_cost: float          # sum of amount * phi * hold over the evaluated payments, in major units
    recovery_lo: float           # one-sided Clopper-Pearson lower bound on the recovery rate
    recovery_hi: float
    claim: Optional[float]       # the lowest claim the policy made over the amounts
    claim_unsupported: bool
    claim_refuted: bool

    def row(self) -> Dict[str, Any]:
        return dict(self.__dict__)


def evaluate(policy: Policy, events: Sequence[Observation], scenario: Scenario = NOMINAL, *, target: float,
             delta: float = 0.05, phi: float = PHI) -> Metrics:
    """Score ``policy`` on ``events`` under ``scenario``. Refused payments are neither recovered nor residual: the
    route is not run, which is the correct outcome where the evidence is short."""
    rec = late = unres = failed = refused = 0
    val = tot = 0.0
    hold_w = cost = 0.0
    claims: List[float] = []
    for e in events:
        h = policy.hold_s(e.amount, e)
        c = policy.claim(e.amount)
        if c is not None:
            claims.append(c)
        if h is None:
            refused += 1
            continue
        t = e.completion(scenario)
        tot += e.amount
        hold_w += e.amount * h
        cost += e.amount * MINOR_UNIT * phi * h
        if not math.isfinite(t):
            unres += 1
        elif t > h:
            late += 1
        elif not e.ok:
            failed += 1
        else:
            rec += 1
            val += e.amount
    run = len(events) - refused
    claim = min(claims) if claims else None
    lo = cp_lower(rec, run, delta) if run else 0.0
    hi = cp_upper(rec, run, delta) if run else 1.0
    asserts = claim is not None and claim >= target and run > 0
    return Metrics(policy.name, scenario.name, len(events), refused, rec, late, unres, failed,
                   val / tot if tot else 0.0, 1.0 - val / tot if tot else 0.0, hold_w / tot if tot else 0.0, cost,
                   lo, hi, claim, bool(asserts and lo < target), bool(asserts and hi < target))


def benign_cost(policy: Policy, amounts: Iterable[int], false_actions: int = 0, *, phi: float = PHI) -> Dict[str, Any]:
    """What the policy costs the payments that were never attacked: every one is held for the policy's hold, and
    ``false_actions`` of them were wrongly undone."""
    if policy.reference:
        raise ValueError(f"{policy.name} is a reference, not an executable policy: it has no hold without the "
                         "diversion it knows about, so it has no cost on payments that were never attacked")
    amts = list(amounts)
    holds = [policy.hold_s(a) for a in amts]
    held = [(a, h) for a, h in zip(amts, holds) if h is not None]
    return {"policy": policy.name, "n": len(amts), "refused": len(amts) - len(held), "false_actions": false_actions,
            "mean_hold_s": sum(a * h for a, h in held) / sum(a for a, _ in held) if held else 0.0,
            "holding_cost": sum(a * MINOR_UNIT * phi * h for a, h in held)}
