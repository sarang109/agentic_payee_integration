"""Matched-control hold policies and their evaluation (Paper 2, MERIDIAN-R).

The first collection compared a held route with an unheld one, which mostly shows that manual payouts keep money
reachable. A fair comparison gives every policy the same control: the same manual payouts, the same observers and
permissions, the same faults, *and the same threat model when the hold is chosen*. What differs is how each policy
turns the development data into a hold and what it claims about the result.

  FixedHold         an operator's constant: the least value of a grid whose recovery on the development data meets
                    the target under the development scenario; a refusal if no grid value does
  EmpiricalHold     the development data's own quantile of the time to a final undo under the development scenario;
                    a refusal if the data never reach the target
  MeridianPlanned   ``scheduler2.plan_hold_with_finality`` with the certified lower bound on the action's success
                    (Clopper-Pearson, end to end), timing from the development samples of every observer with f of
                    them suppressed, and Lemma F's finality horizon; it refuses when the evidence cannot reach the
                    target
  OracleReplay      knows each diversion's realised completion time and holds exactly as long: the least hold any
                    policy could use, a reference that no deployment can execute

One development scenario (``Scenario("development", suppress_fastest=f)``) selects every policy's hold: f = 0 is nominal
operation, f = 1 lets the adversary suppress one observer. ``freeze(..., nominal_baselines=True)`` adds
``fixed-nominal`` and ``empirical-nominal``, the ordinary nominal baselines, labelled so that they are not read as
matched to the threat model. Two further baselines isolate what is more than a longer hold: ``match_hold`` (a fixed hold
equal to a reference policy's value-weighted mean hold) and ``match_cost`` (a fixed hold with the reference's total
holding cost).

Estimates are not guarantees. Every policy states its claim in separate parts (``Claim``): the development point
estimate of recovery at its hold, a certified lower bound (only when the procedure that produced the number supports
one), the confidence level of that bound, the recovery it asserts, and the basis. A baseline supplies a point estimate
and asserts nothing. MERIDIAN-R asserts the planner's value, whose success factor is a Clopper-Pearson bound and whose
timing factor is a plug-in estimate from the development samples: that product has no confidence statement, so it is
not reported as a certified bound. A certified bound is produced in one place, ``confirm``, for the claims registered
before the confirmation data were collected.

``freeze`` fixes every parameter from the development data and returns a digest that a registration can pin;
``evaluate`` scores a policy on evaluation data under a ``Scenario`` of the adversary (observers suppressed or delayed).
Denominators are stated, not implied (``Metrics``): ``n`` is every payment, ``n_run`` the payments the policy ran
(``n_run + refused == n``; recovered + late + unresolved + action_failed == n_run), and ``n_independent`` the distinct
independent observations. A resampled trace repeats observations and repeating one adds no evidence, so the bound counts
each source once and its scope is the replay distribution of those observations, never a population. Reading a bound
against the target:

  the evidence does not establish the target     the lower bound is below the target
  the evidence contradicts the target            the upper bound is below it (a statement about the population only
                                                 under the confirmation plan's sampling assumptions; on a replay it is
                                                 a statement about the replay)

A policy is not required to win: equal recovery with a shorter hold, or a refusal where the evidence is short, is a
correct result. ``Observation`` times are seconds since the diversion.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from ..core.canon import digest
from .certify import cp_lower, cp_upper, trials_needed
from .escrow import delayed_catch, mc_catch
from .scheduler2 import plan_hold_with_finality
from .window import empirical

INF = math.inf
DEFAULT_GRID = (1.0, 2.0, 3.0, 5.0, 10.0, 20.0, 30.0, 60.0, 120.0, 300.0, 600.0, 1800.0, 3600.0, 86_400.0)
PHI = 0.02 / 3600          # delay cost per second as a fraction of the amount (the planner's default)
MINOR_UNIT = 0.01
SCOPE_REPLAY = "replay-distribution"
SCOPE_CONFIRMATION = "confirmation-sample"


@dataclass(frozen=True)
class Observation:
    """One diversion as measured: the first report of each observer, the decision and action latencies and whether the
    undo held at finality. ``horizon_s`` is the action's finality horizon (0 for a transfer reversal). ``source``
    identifies the independent observation the record came from (a resampled trace repeats it); ``amount_basis`` says
    whether ``amount`` was measured or assigned."""

    amount: int
    reports: Tuple[Tuple[str, float], ...]
    decision_s: float = 0.0
    action_s: float = 0.0
    horizon_s: float = 0.0
    ok: bool = True
    source: Optional[str] = None
    amount_basis: str = "unspecified"

    def completion(self, scenario: "Scenario") -> float:
        """Seconds from the diversion to a final undo under ``scenario``; inf if no observer reports in time to act."""
        times = sorted(t + scenario.delay_s for _, t in self.reports if math.isfinite(t))
        if scenario.silent or len(times) <= scenario.suppress_fastest:
            return INF
        return times[scenario.suppress_fastest] + self.decision_s + self.action_s + self.horizon_s

    def with_amount(self, amount: int, basis: str) -> "Observation":
        return Observation(amount, self.reports, self.decision_s, self.action_s, self.horizon_s, self.ok, self.source,
                           basis)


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


def development_scenario(f: int) -> Scenario:
    """The threat model every policy's hold is developed for: ``f`` observers may be suppressed (0: nominal)."""
    if not isinstance(f, int) or isinstance(f, bool) or f < 0:
        raise ValueError("f must be a non-negative integer")
    return Scenario("development", suppress_fastest=f)


def completion_times(events: Sequence[Observation], scenario: Scenario = NOMINAL) -> np.ndarray:
    return np.array([e.completion(scenario) for e in events], dtype=float)


# ------------------------------------------------------------------ what a policy says about itself

@dataclass(frozen=True)
class Claim:
    """A policy's statement about its own recovery, in separate parts.

    estimated_recovery       development point estimate of recovery at the policy's hold (no confidence statement)
    certified_lower_bound    a bound with a confidence level, present only if the procedure supports one
    confidence_level         the level of that bound (None when there is no bound)
    claimed_recovery         the recovery the policy asserts (None: it asserts nothing)
    claim_basis              what the numbers rest on
    """

    estimated_recovery: Optional[float] = None
    certified_lower_bound: Optional[float] = None
    confidence_level: Optional[float] = None
    claimed_recovery: Optional[float] = None
    claim_basis: str = "none"

    def row(self) -> Dict[str, Any]:
        return dict(self.__dict__)


# ------------------------------------------------------------------ policies

class Policy:
    """Interface. ``hold_s`` is None when the policy refuses to plan the route; ``claim_record`` is what it says about
    the result at that hold; ``reference`` marks a non-executable comparison."""

    name = ""
    reference = False

    def hold_s(self, amount: int, obs: Optional[Observation] = None) -> Optional[float]:
        raise NotImplementedError

    def claim_record(self, amount: int) -> Claim:
        return Claim()

    def claim(self, amount: int) -> Optional[float]:
        """The recovery the policy asserts at its hold (None: none, or it refused)."""
        return self.claim_record(amount).claimed_recovery

    def refusal(self, amount: int) -> str:
        return ""

    def params(self) -> Dict[str, Any]:
        return {}


@dataclass(frozen=True)
class FixedHold(Policy):
    """A constant hold. ``seconds`` None: the development data's grid never reached the target, so the policy refuses
    (``achieved`` is the best development recovery the grid reached). ``estimate`` is the development recovery at the
    hold. ``development`` names the scenario the hold was developed for."""

    seconds: Optional[float]
    target: Optional[float]
    name: str = "fixed"
    estimate: Optional[float] = None
    achieved: Optional[float] = None
    development: str = "unspecified"

    def hold_s(self, amount: int, obs: Optional[Observation] = None) -> Optional[float]:
        return self.seconds

    def claim_record(self, amount: int) -> Claim:
        if self.seconds is None:
            return Claim(self.achieved, None, None, None, "refused: " + self.refusal(amount))
        return Claim(self.estimate, None, None, None, "development point estimate; no confidence statement")

    def refusal(self, amount: int) -> str:
        if self.seconds is not None:
            return ""
        return (f"development-infeasible: no grid value reached {self.target} under {self.development} "
                f"(best development recovery {self.achieved})")

    def params(self) -> Dict[str, Any]:
        return {"seconds": self.seconds, "target": self.target, "estimate": self.estimate, "achieved": self.achieved,
                "development": self.development}


@dataclass(frozen=True)
class EmpiricalHold(Policy):
    """The development data's own quantile of the time to a final undo. ``seconds`` None: too few development
    diversions were ever undone to reach the target quantile, so the policy refuses."""

    seconds: Optional[float]
    quantile: float
    n_dev: int
    name: str = "empirical"
    estimate: Optional[float] = None
    achieved: Optional[float] = None
    development: str = "unspecified"

    def hold_s(self, amount: int, obs: Optional[Observation] = None) -> Optional[float]:
        return self.seconds

    def claim_record(self, amount: int) -> Claim:
        if self.seconds is None:
            return Claim(self.achieved, None, None, None, "refused: " + self.refusal(amount))
        return Claim(self.estimate, None, None, None, "development point estimate; no confidence statement")

    def refusal(self, amount: int) -> str:
        if self.seconds is not None:
            return ""
        return (f"development-infeasible: only {self.achieved} of the development diversions were undone under "
                f"{self.development}, below the {self.quantile} quantile")

    def params(self) -> Dict[str, Any]:
        return {"seconds": self.seconds, "quantile": self.quantile, "n_dev": self.n_dev, "estimate": self.estimate,
                "achieved": self.achieved, "development": self.development}


class MeridianPlanned(Policy):
    """The hold of ``plan_hold_with_finality`` per amount. The timing curve is Monte Carlo over the development
    samples of the observers (``f`` suppressed); the success bound is the certified lower bound on the development
    outcomes. Holds are cached per amount. The planner's value multiplies a Clopper-Pearson bound by a plug-in timing
    estimate, so it is asserted but not reported as a certified bound."""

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
                        "n_mc": n_mc, "seed": seed, "k": self.k, "n": len(dev), "observers": names,
                        "development": f"suppress-{f}"}

    def plan(self, amount: int):
        if amount not in self._cache:
            self._cache[amount] = plan_hold_with_finality(
                self._timing, cp_lower(self.k, self._dev_n, self.delta), self.horizon_s, self.target,
                amount=amount * MINOR_UNIT, prior=self.prior, phi=self.phi)
        return self._cache[amount]

    def hold_s(self, amount: int, obs: Optional[Observation] = None) -> Optional[float]:
        p = self.plan(amount)
        return p.hold_s if p.mode == "PLAN" else None

    def claim_record(self, amount: int) -> Claim:
        p = self.plan(amount)
        if p.mode != "PLAN":
            return Claim(None, None, None, None, "refused: " + p.reason)
        plug_in = (self.k / self._dev_n) * delayed_catch(self._timing, self.horizon_s)(p.hold_s) if self._dev_n else 0.0
        return Claim(min(1.0, plug_in), None, None, p.value,
                     f"planner value: Clopper-Pearson lower bound on action success (delta {self.delta}) times a "
                     "plug-in timing estimate from the development samples; the product has no confidence statement")

    def refusal(self, amount: int) -> str:
        p = self.plan(amount)
        return "" if p.mode == "PLAN" else p.reason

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

    def params(self) -> Dict[str, Any]:
        return {"slack_s": self.slack_s, "scenario": self.scenario.name}


# ------------------------------------------------------------------ freezing on development data

@dataclass(frozen=True)
class Frozen:
    """Every executable policy with its parameters fixed from the development data, the development scenario they
    were all fixed under, and a digest of those parameters and of the data they came from, so an evaluation can be
    tied to what was frozen before it."""

    policies: Tuple[Policy, ...]
    dev_digest: str
    digest: str
    scenario: Scenario = NOMINAL
    dev_sources: Tuple[str, ...] = ()

    def by_name(self, name: str) -> Policy:
        return next(p for p in self.policies if p.name == name)


def observation_digest(e: Observation) -> str:
    return digest([e.amount, [list(r) for r in e.reports], e.decision_s, e.action_s, e.horizon_s, e.ok])


def dataset_digest(events: Sequence[Observation]) -> str:
    return digest([[e.amount, [list(r) for r in e.reports], e.decision_s, e.action_s, e.horizon_s, e.ok]
                   for e in events])


_dev_digest = dataset_digest


def select_fixed(dev: Sequence[Observation], target: float, grid: Sequence[float],
                 scenario: Scenario) -> Tuple[Optional[float], float]:
    """(the least grid value whose development recovery under ``scenario`` meets ``target``, that recovery); the hold
    is None, with the best recovery the grid reached, when no grid value does."""
    comp = completion_times(dev, scenario)
    ok = np.array([e.ok for e in dev])
    best = 0.0
    for g in sorted(grid):
        rate = float(np.mean(ok & (comp <= g)))
        best = max(best, rate)
        if rate >= target:
            return float(g), rate
    return None, best


def select_empirical(dev: Sequence[Observation], target: float,
                     scenario: Scenario) -> Tuple[Optional[float], float]:
    """(the target's order statistic of the development completion times under ``scenario``, the development
    recovery at it); None, with the share of diversions ever undone, when too few were undone to reach the target."""
    comp = completion_times(dev, scenario)
    ok = np.array([e.ok for e in dev])
    finite = np.sort(comp[np.isfinite(comp) & ok])
    n = len(dev)
    need = max(1, math.ceil(target * n))
    if len(finite) < need:
        return None, len(finite) / n
    sec = float(finite[need - 1])
    return sec, float(np.mean(ok & (comp <= sec)))


def freeze(dev: Sequence[Observation], target: float, *, grid: Sequence[float] = DEFAULT_GRID, f: int = 1,
           delta: float = 0.05, horizon_s: float = 0.0, n_mc: int = 50_000, seed: int = 0,
           nominal_baselines: bool = False) -> Frozen:
    """Fix FixedHold, EmpiricalHold and MeridianPlanned from ``dev`` only, all for the same development scenario
    (``f`` suppressed observers). ``nominal_baselines`` adds the ordinary nominal baselines (f = 0), named
    ``fixed-nominal`` and ``empirical-nominal``. The oracle has nothing to fix."""
    if not dev:
        raise ValueError("development data is empty")
    if not 0.0 < target < 1.0:
        raise ValueError("target must be in (0, 1)")
    sc = development_scenario(f)
    label = f"suppress-{f}"
    fx, fx_est = select_fixed(dev, target, grid, sc)
    em, em_est = select_empirical(dev, target, sc)
    n = len(dev)
    pols: List[Policy] = [FixedHold(fx, target, "fixed", fx_est if fx is not None else None, fx_est, label),
                          EmpiricalHold(em, target, n, "empirical", em_est if em is not None else None, em_est, label),
                          MeridianPlanned(dev, target, f=f, delta=delta, horizon_s=horizon_s, n_mc=n_mc, seed=seed)]
    if nominal_baselines:
        nom = development_scenario(0)
        fn, fn_est = select_fixed(dev, target, grid, nom)
        en, en_est = select_empirical(dev, target, nom)
        pols += [FixedHold(fn, target, "fixed-nominal", fn_est if fn is not None else None, fn_est, "suppress-0"),
                 EmpiricalHold(en, target, n, "empirical-nominal", en_est if en is not None else None, en_est,
                               "suppress-0")]
    dd = dataset_digest(dev)
    sources = tuple(sorted({e.source for e in dev if e.source is not None}))
    body = {"dev": dd, "development_scenario": {"suppress_fastest": sc.suppress_fastest, "delay_s": sc.delay_s},
            "policies": [[p.name, p.params()] for p in pols], "grid": list(grid)}
    return Frozen(tuple(pols), dd, digest(body), sc, sources)


# ------------------------------------------------------------------ equal-hold and equal-cost baselines

def mean_hold(policy: Policy, events: Sequence[Observation]) -> float:
    """Value-weighted mean hold of ``policy`` over the payments it runs (refusals hold nothing)."""
    held = [(e.amount, policy.hold_s(e.amount, e)) for e in events]
    held = [(a, h) for a, h in held if h is not None]
    tot = sum(a for a, _ in held)
    return sum(a * h for a, h in held) / tot if tot else 0.0


def holding_cost(policy: Policy, events: Sequence[Observation], phi: float = PHI) -> float:
    return sum(e.amount * MINOR_UNIT * phi * h for e in events if (h := policy.hold_s(e.amount, e)) is not None)


def match_hold(reference: Policy, events: Sequence[Observation]) -> FixedHold:
    """A fixed hold equal to ``reference``'s value-weighted mean hold on ``events`` (equal holding time). Recovery
    beyond this baseline is not explained by holding longer on average."""
    h = mean_hold(reference, events)
    return FixedHold(h, None, f"fixed@hold-of-{reference.name}", None, None, f"matched to {reference.name}")


def match_cost(reference: Policy, events: Sequence[Observation], phi: float = PHI) -> FixedHold:
    """A fixed hold over *every* payment with the same total holding cost as ``reference`` (which pays nothing for the
    payments it refuses): equal cost, not equal time."""
    total = sum(e.amount for e in events) * MINOR_UNIT * phi
    h = holding_cost(reference, events, phi) / total if total > 0 else 0.0
    return FixedHold(h, None, f"fixed@cost-of-{reference.name}", None, None, f"matched to {reference.name}")


def hold_grid_policies(grid: Sequence[float] = DEFAULT_GRID) -> List[FixedHold]:
    """One fixed hold per grid value: the same hold-duration grid for the trade-off curve."""
    return [FixedHold(float(g), None, f"grid-{g:g}s", None, None, "grid") for g in sorted(grid)]


# ------------------------------------------------------------------ confirmation

def required_confirmation_n(target: float, delta: float, *, failures: int = 0, claims: int = 1,
                            n_max: int = 1_000_000) -> int:
    """The least number of independent confirmation observations for which ``failures`` misses still leave a
    Clopper-Pearson lower bound of at least ``target`` at the per-claim level ``delta / claims``.

    The familiar 299 (target 0.99, delta 0.05, no failures) is for one fixed configuration whose claim and sampling plan
    were fixed before collection. Confirming several policies or scenarios at once needs the confidence split between
    the claims (a union bound here), so ``claims`` raises the number; failures raise it further."""
    if not 0.0 < target < 1.0 or not 0.0 < delta < 1.0:
        raise ValueError("target and delta must be in (0, 1)")
    if failures < 0 or claims < 1:
        raise ValueError("failures must be >= 0 and claims >= 1")
    d = delta / claims
    if failures == 0:
        return trials_needed(target, d)
    n = max(failures + 1, trials_needed(target, d))
    while cp_lower(n - failures, n, d) < target:
        n += 1
        if n > n_max:
            raise ValueError("no sample size up to n_max reaches the target with that many failures")
    return n


class ConfirmationError(ValueError):
    """The confirmation inputs break the freeze-then-confirm rule."""


def check_confirmation_inputs(frozen: Frozen, events: Sequence[Observation], *, expected_digest: str,
                              sampling_plan: str) -> None:
    """Refuse a confirmation that could have influenced policy selection or does not match what was registered."""
    if not sampling_plan or not sampling_plan.strip():
        raise ConfirmationError("a confirmation names its sampling plan")
    if not expected_digest or frozen.digest != expected_digest:
        raise ConfirmationError("the frozen policy digest does not match the registered digest: the policies were "
                                "changed after registration, so nothing is confirmed")
    if not events:
        raise ConfirmationError("the confirmation dataset is empty")
    if any(e.source is None for e in events) or not frozen.dev_sources:
        raise ConfirmationError("every development and confirmation observation needs a source id, so that overlap can "
                                "be excluded")
    if dataset_digest(events) == frozen.dev_digest:
        raise ConfirmationError("the confirmation dataset is the development dataset")
    overlap = set(frozen.dev_sources) & {e.source for e in events}
    if overlap:
        raise ConfirmationError(f"{len(overlap)} confirmation observation(s) are also in the development data: "
                                "a confirmation observation must not influence policy selection")


# ------------------------------------------------------------------ evaluation

@dataclass(frozen=True)
class Metrics:
    """One policy under one scenario on one evaluation set. Denominators: ``n`` all payments, ``n_run`` those the
    policy ran, ``n_independent`` distinct independent observations among the payments it ran (the bound's n)."""

    policy: str
    scenario: str
    n: int
    refused: int                 # payments the policy declined to plan (no hold, no exposure)
    n_run: int
    recovered: int
    late: int                    # reported, but after the hold ended
    unresolved: int              # no observer reported
    action_failed: int           # reported in time, but the undo did not hold at finality
    recovered_fraction: float    # recovered / n_run: the share of payments run whose diversion was undone
    refused_fraction: float      # refused / n
    recovered_value: float       # share of the value of the payments run that was recovered
    residual_value: float        # 1 - recovered_value (of the payments run)
    residual_amount: int         # minor units of the payments run that were not recovered
    mean_hold_s: float           # value-weighted, over the payments run
    p95_hold_s: float            # per payment, over the payments run
    max_hold_s: float
    holding_cost: float          # sum of amount * phi * hold over the payments run, in major units
    amount_basis: str            # measured, assigned, mixed or unspecified
    n_independent: int
    inference_scope: str
    confidence_level: float      # of recovery_lo and recovery_hi
    recovery_lo: float           # one-sided Clopper-Pearson lower bound on the recovery rate, over independent obs.
    recovery_hi: float
    certified_lower_bound: Optional[float]   # recovery_lo for a registered confirmation claim, else None
    policy_estimate: Optional[float]         # the policy's development point estimate at its hold
    claimed_recovery: Optional[float]        # the lowest recovery the policy asserted over the amounts
    claim_basis: str
    claim_made: bool                         # the policy asserted a recovery at or above the target
    claim_not_established: bool              # asserted >= target and the lower bound is below it
    claim_contradicted: bool                 # asserted >= target and the upper bound is below it
    target_established: bool                 # the lower bound reaches the target (whether or not it was claimed)
    target_contradicted: bool                # the upper bound is below the target

    def row(self) -> Dict[str, Any]:
        return dict(self.__dict__)


def _basis(events: Sequence[Observation]) -> str:
    seen = {e.amount_basis for e in events}
    return next(iter(seen)) if len(seen) == 1 else ("mixed" if seen else "unspecified")


def evaluate(policy: Policy, events: Sequence[Observation], scenario: Scenario = NOMINAL, *, target: float,
             delta: float = 0.05, phi: float = PHI, scope: str = SCOPE_REPLAY, certify: bool = False) -> Metrics:
    """Score ``policy`` on ``events`` under ``scenario``. Refused payments are neither recovered nor residual: the
    route is not run, which is the correct outcome where the evidence is short.

    The bounds count each distinct ``source`` once (events without a source are each independent), so a resampled
    trace does not add observations. ``certify`` (set by ``confirm`` for a registered claim) reports the lower bound
    as a certified one; without it the bound only describes ``scope``."""
    rec = late = unres = failed = refused = 0
    val = tot = 0.0
    hold_w = cost = 0.0
    holds: List[float] = []
    claims: List[Claim] = []
    rec_ind = run_ind = 0
    sources: set = set()
    seen_run: set = set()
    for i, e in enumerate(events):
        h = policy.hold_s(e.amount, e)
        claims.append(policy.claim_record(e.amount))
        key = e.source if e.source is not None else ("#", i)
        sources.add(key)
        if h is None:
            refused += 1
            continue
        t = e.completion(scenario)
        tot += e.amount
        hold_w += e.amount * h
        holds.append(h)
        cost += e.amount * MINOR_UNIT * phi * h
        won = False
        if not math.isfinite(t):
            unres += 1
        elif t > h:
            late += 1
        elif not e.ok:
            failed += 1
        else:
            rec += 1
            val += e.amount
            won = True
        if key not in seen_run:
            seen_run.add(key)
            run_ind += 1
            rec_ind += int(won)
    run = len(events) - refused
    asserted = [c.claimed_recovery for c in claims if c.claimed_recovery is not None]
    claimed = min(asserted) if asserted else None
    ests = [c.estimated_recovery for c in claims if c.estimated_recovery is not None]
    estimate = min(ests) if ests else None
    basis = claims[0].claim_basis if claims else "none"
    lo = cp_lower(rec_ind, run_ind, delta) if run_ind else 0.0
    hi = cp_upper(rec_ind, run_ind, delta) if run_ind else 1.0
    made = claimed is not None and claimed >= target and run > 0
    return Metrics(
        policy.name, scenario.name, len(events), refused, run, rec, late, unres, failed,
        rec / run if run else 0.0, refused / len(events) if events else 0.0,
        val / tot if tot else 0.0, 1.0 - val / tot if tot else 0.0, int(round(tot - val)),
        hold_w / tot if tot else 0.0, float(np.percentile(holds, 95)) if holds else 0.0, max(holds) if holds else 0.0,
        cost, _basis(events), len(sources), scope, 1.0 - delta, lo, hi, lo if certify and run_ind else None,
        estimate, claimed, basis, bool(made), bool(made and lo < target), bool(made and hi < target),
        bool(run_ind and lo >= target), bool(run_ind and hi < target))


def confirm(frozen: Frozen, events: Sequence[Observation], scenarios: Sequence[Scenario], *, target: float,
            expected_digest: str, sampling_plan: str, claims: Sequence[Tuple[str, str]], delta: float = 0.05,
            phi: float = PHI, extra: Sequence[Policy] = ()) -> List[Metrics]:
    """Evaluate every frozen policy, without retuning, on a confirmation dataset collected after the freeze.

    ``claims`` lists the (policy, scenario) pairs the registration confirms. Only those get a certified lower bound,
    each at the level ``delta / len(claims)`` (a union bound over the registered claims); every other row is reported
    as exploratory with its bound at ``delta``. ``extra`` are policies derived from the frozen ones for the comparison
    at equal hold or cost (``match_hold``, ``match_cost``, the grid): they are exploratory by construction."""
    check_confirmation_inputs(frozen, events, expected_digest=expected_digest, sampling_plan=sampling_plan)
    names = {p.name for p in frozen.policies}
    scs = {s.name for s in scenarios}
    if not claims:
        raise ConfirmationError("a confirmation registers at least one claim")
    for p, s in claims:
        if p not in names or s not in scs:
            raise ConfirmationError(f"claim ({p}, {s}) is not a frozen policy under an evaluated scenario")
    registered = set(claims)
    d_claim = delta / len(registered)
    out: List[Metrics] = []
    for sc in scenarios:
        for pol in list(frozen.policies) + list(extra) + ([OracleReplay(sc)]):
            reg = (pol.name, sc.name) in registered
            out.append(evaluate(pol, events, sc, target=target, delta=d_claim if reg else delta, phi=phi,
                                scope=SCOPE_CONFIRMATION if reg else SCOPE_REPLAY, certify=reg))
    return out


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
