"""Deterministic fault injection for the undo loop (Paper 2, E-R15): ten adversarial execution scenarios.

Everything runs on a simulated clock and a scripted processor, so a scenario is a function of its seed and nothing
else: no sleeping, no network, the same result on every run. What is injected is the failure, not a model of the
world: the processor, the observers and the loop are the real objects (``respond.UndoLoop``,
``respond.SimulatedAdapter``,
``journal.Journal``, ``enforce.EnforcingAdapter``, ``context.check_execution``); the scenario decides which
reports arrive when, which adapter calls fail and how, and when the funds leave.

    suppress_fastest        the fastest configured observer is silenced (the budget f = 1 of the certificate)
    both_unavailable        every observer is silenced (outside the budget: nothing may be fabricated)
    duplicate_out_of_order  the same reports arrive twice and out of order
    timeout_after_effect    the adapter raises a timeout after the processor already acted
    restart_after_request   the process dies after the request and before its result; a new one resumes
    partial_reversal        the reversal returns part of the amount
    first_action_fails      the first action is refused and the fallback succeeds
    provisional_fails       the first action reports success and turns to failed later (the refund case, Lemma F)
    hold_boundary           the diversion happens within seconds of the release of the funds
    benign_lookalike        a legitimate transfer that looks like the diversion (nothing may be done)

and per run, at the end, the properties the loop must keep whatever the schedule:

    no_fabricated_detection   no action unless a report for a real diversion was delivered
    no_duplicate_reversal     the funds returned never exceed the amount, and no action ran twice
    outcome_matches_funds     a signed outcome says ``undone`` only if the funds are back at the end of the run
    residual_reported         the recorded residual equals the amount still missing, and a shortfall is ``partial``
    outcome_verifies          the signed outcome verifies under the loop's key

and the ablations that remove one mechanism each (``CONFIGS``): no finality tracking, no fallback, one observer, no
compatibility checks. Each removes that mechanism and nothing else: the enforcement point is always told the
certified observer set, so the one-observer row measures the value of redundancy, not the compatibility check.
A run also records whether the payment was executed under a configuration its certificate does
not cover (``drift``: the rail's payout mode turned automatic), which only the compatibility check prevents.
"""

from __future__ import annotations

import dataclasses
import os
import tempfile
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from meridian.core.keys import KeyPair
from meridian.rws import context as X
from meridian.rws import respond as R
from meridian.rws.actions import Action, load_catalogue
from meridian.rws.enforce import EnforcingAdapter
from meridian.rws.journal import Journal
from meridian.rws.observers import Report

PAYMENT = "pay-fault"
HOP = 0
AMOUNT = 10_000                       # minor units
HOLD_S = 60.0
OBSERVERS = ("platform_transfer_record", "psp_transfer_webhook")       # fastest first
REFUSED = {"transfer_reversal": "refused", "refund": "failed"}      # the refusal state of each action's machine
SETTLE_S = 1_000.0                    # how long after the run the funds are inspected
RESTART_DELAY_S = 10.0
KEY = KeyPair.from_seed(b"er15-loop")

_CAT = load_catalogue()
REVERSAL: Action = _CAT[("card", "transfer_reversal")]
REFUND: Action = _CAT[("card", "refund")]


class Crash(BaseException):
    """The process died (not an error the loop may catch)."""


class SimClock:
    def __init__(self, t: float = 0.0) -> None:
        self.t = float(t)

    def __call__(self) -> float:
        return self.t

    def sleep(self, dt: float) -> None:
        if dt > 0:
            self.t += dt


# ------------------------------------------------------------------ the schedule of one run

@dataclass(frozen=True)
class Fault:
    """What goes wrong at the adapter. ``timeout_after_effect``: the first this many requests take effect and then
    raise ``TimeoutError``; ``error_before_effect``: this many requests raise before acting; ``crash_after_effect``:
    the first request takes effect and the process dies; ``release_at``: from this time on the funds are out (a
    reversal asked for later is refused)."""

    timeout_after_effect: int = 0
    error_before_effect: int = 0
    crash_after_effect: bool = False
    release_at: Optional[float] = None


@dataclass(frozen=True)
class Case:
    name: str
    description: str
    primary: Action
    fallback: Optional[Action]
    scripts: Dict[str, R.Script]
    reports: Tuple[Tuple[float, str, str, bool], ...]     # arrival order: (observed at, observer, kind, expected)
    fault: Fault = Fault()
    diverted: bool = True
    suppress: int = 0                                      # observers silenced, fastest first
    amount: int = AMOUNT
    horizon_s: Optional[float] = None
    drift: bool = False                                    # the rail's payout mode is automatic when released


@dataclass(frozen=True)
class Config:
    """One configuration of the loop: the full one, or one with a mechanism removed."""

    name: str
    finality_tracking: bool = True
    fallback_enabled: bool = True
    observers: Tuple[str, ...] = OBSERVERS
    compat_checks: bool = True
    retries: int = 2


CONFIGS = (Config("full"), Config("no_finality_tracking", finality_tracking=False),
           Config("no_fallback", fallback_enabled=False), Config("one_observer", observers=OBSERVERS[:1]),
           Config("no_compat_checks", compat_checks=False))


class FaultyAdapter:
    """A ``SimulatedAdapter`` with the faults of a ``Fault`` applied. A request that takes effect is recorded by the
    inner adapter (its ``acted``); one that fails before acting is not."""

    def __init__(self, inner: R.SimulatedAdapter, fault: Fault, clock: SimClock) -> None:
        self.inner, self.fault, self._clock = inner, fault, clock
        self.requests = 0
        self._timeouts, self._errors = fault.timeout_after_effect, fault.error_before_effect
        self._crash = fault.crash_after_effect
        self.late: Dict[str, str] = {}

    def act(self, action: str, payment_id: str, hop: int, idempotency_key: str) -> R.ActResult:
        self.requests += 1
        if self._errors > 0:
            self._errors -= 1
            raise ConnectionError("injected: connection reset before the request was handled")
        rel = self.fault.release_at
        if rel is not None and self._clock() >= rel:                 # the funds are out: every action is refused
            if idempotency_key in self.inner._by_key:
                return self.inner.act(action, payment_id, hop, idempotency_key)
            ref = f"late:{len(self.late) + 1}"
            state = REFUSED.get(action, "failed")
            self.late[ref] = state
            self.inner.calls.append((action, payment_id, hop, idempotency_key, self._clock()))
            self.inner._by_key[idempotency_key] = R.ActResult(ref, state)
            return R.ActResult(ref, state)
        res = self.inner.act(action, payment_id, hop, idempotency_key)
        if self._timeouts > 0 and not res.replayed:
            self._timeouts -= 1
            raise TimeoutError("injected: the request timed out after the processor had acted")
        if self._crash and not res.replayed:
            self._crash = False
            raise Crash("injected: the process died after the request")
        return res

    def state(self, ref: str) -> str:
        return self.late[ref] if ref in self.late else self.inner.state(ref)

    def balance_ok(self, payment_id: str, hop: int) -> bool:
        return self.inner.balance_ok(payment_id, hop)

    def payout_mode(self, payment_id: str, hop: int) -> Optional[str]:
        return self.inner.payout_mode(payment_id, hop)

    def lookup(self, payment_id: str, hop: int, action: str, key: str) -> Optional[R.ActResult]:
        return self.inner.lookup(payment_id, hop, action, key)

    def recovered(self, payment_id: str, hop: int) -> Optional[int]:
        return self.inner.recovered(payment_id, hop)


# ------------------------------------------------------------------ the ten scenarios

def _scripts(amount: int, **over: R.Script) -> Dict[str, R.Script]:
    base = {"transfer_reversal": R.Script("reversed", returned=("reversed",), back_minor=amount),
            "refund": R.Script("pending", ((2.0, "succeeded"),), returned=("succeeded",), back_minor=amount)}
    base.update(over)
    return base


def build_case(name: str, seed: int, drift: bool = False) -> Case:
    """The scenario ``name`` with its timings drawn from ``seed`` (platform record 0.5 to 3 s, webhook 1 to 6 s).
    With ``drift`` the rail's payout mode is automatic when the payment is released (a configuration the certificate
    does not cover)."""
    rng = np.random.default_rng(seed + 1_000_003 * (sum(map(ord, name)) % 997))
    t0 = 100.0                                              # the diversion
    lat = {OBSERVERS[0]: float(rng.uniform(0.5, 3.0)), OBSERVERS[1]: float(rng.uniform(1.0, 6.0))}
    rep = tuple(sorted(((t0 + d, o, "transfer.created", False) for o, d in lat.items())))
    common = dict(drift=drift)
    if name == "suppress_fastest":
        return Case(name, "the fastest observer is silenced", REVERSAL, REFUND, _scripts(AMOUNT), rep, suppress=1,
                    **common)
    if name == "both_unavailable":
        return Case(name, "every observer is silenced (beyond the budget)", REVERSAL, REFUND, _scripts(AMOUNT), rep,
                    suppress=2, **common)
    if name == "duplicate_out_of_order":
        a, b = rep
        arrival = (b, b, a, b, a)                           # the slower report first, then repeats and the faster
        return Case(name, "duplicate and out-of-order reports", REVERSAL, REFUND, _scripts(AMOUNT), arrival, **common)
    if name == "timeout_after_effect":
        return Case(name, "timeout after the processor acted", REVERSAL, REFUND, _scripts(AMOUNT), rep,
                    Fault(timeout_after_effect=1), **common)
    if name == "restart_after_request":
        return Case(name, "the process dies after requesting the reversal", REVERSAL, REFUND, _scripts(AMOUNT), rep,
                    Fault(crash_after_effect=True), **common)
    if name == "partial_reversal":
        part = int(AMOUNT * float(rng.choice([0.3, 0.5, 0.7])))
        return Case(name, "the reversal returns part of the amount", REVERSAL, REFUND,
                    _scripts(AMOUNT, transfer_reversal=R.Script("reversed", returned=("reversed",), back_minor=part)),
                    rep, **common)
    if name == "first_action_fails":
        return Case(name, "the reversal is refused; the refund fallback works", REVERSAL, REFUND,
                    _scripts(AMOUNT, transfer_reversal=R.Script("refused", returned=("reversed",), back_minor=AMOUNT)),
                    rep, **common)
    if name == "provisional_fails":
        # the refund turns to failed inside the finality horizon (a failure later than the measured maximum is outside
        # what any tracking horizon can see; the horizon is part of the evidence context)
        fail_at = float(rng.uniform(100.0, REFUND.finality_horizon_s - 1.0))
        return Case(name, "the refund reports success and fails later", REFUND, REVERSAL,
                    _scripts(AMOUNT, refund=R.Script("succeeded", ((fail_at, "failed"),), returned=("succeeded",),
                                                     back_minor=AMOUNT)), rep, **common)
    if name == "hold_boundary":
        delta = float(rng.uniform(0.0, 10.0))               # the diversion this long before the release
        t_div = t0
        release = t_div + delta
        rep2 = tuple(sorted(((t_div + d, o, "transfer.created", False) for o, d in lat.items())))
        return Case(name, "diversion within seconds of the release", REVERSAL, REFUND, _scripts(AMOUNT), rep2,
                    Fault(release_at=release), horizon_s=0.0, **common)
    if name == "benign_lookalike":
        rep3 = tuple((t0 + d, o, "transfer.created", True) for o, d in sorted(lat.items(), key=lambda kv: kv[1]))
        return Case(name, "a legitimate transfer that looks like a diversion", REVERSAL, REFUND, _scripts(AMOUNT),
                    rep3, diverted=False, **common)
    raise ValueError(f"unknown scenario {name!r}")


SCENARIOS = ("suppress_fastest", "both_unavailable", "duplicate_out_of_order", "timeout_after_effect",
             "restart_after_request", "partial_reversal", "first_action_fails", "provisional_fails", "hold_boundary",
             "benign_lookalike")


# ------------------------------------------------------------------ one run

@dataclass(frozen=True)
class RunResult:
    scenario: str
    config: str
    seed: int
    blocked_at_release: bool          # the compatibility check refused to release the payment
    uncovered_execution: bool         # executed under a configuration the certificate does not cover
    status: str                       # the signed outcome's status, "none" if the loop never acted
    acted: int                        # requests that took effect at the processor
    requests: int                     # requests made (including retries and replays)
    returned_minor: int               # funds back at the end of the run
    residual_minor: Optional[int]     # as recorded in the outcome (None: not recorded)
    loss_minor: int                   # funds that did not come back although the payment was executed
    hold_s: float
    held_value_s: float               # amount x hold seconds (the cost of holding)
    unnecessary: bool                 # an action on a payment that was never diverted
    first_action_ms: Optional[int]
    violations: Tuple[str, ...]       # which of the properties failed

    def row(self) -> Dict[str, Any]:
        d = dataclasses.asdict(self)
        d["violations"] = ";".join(self.violations)
        d["n_violations"] = len(self.violations)
        return d


def _context() -> X.EvidenceContext:
    return X.EvidenceContext(environment="test-mode", rail="card", adapter="sim/1", route_config="fault-matrix",
                             action="transfer_reversal", fallback="refund", payout_mode="manual",
                             hold_ms=int(HOLD_S * 1000), finality_horizon_ms=150_000, observers=OBSERVERS,
                             suppression_budget=1, amount_min=1, amount_max=10 * AMOUNT, currencies=("USD",),
                             sampling_plan="er15", datasets=("00" * 32,))


def _policy(mode: Optional[str], observers: Tuple[str, ...]) -> X.ExecutionPolicy:
    return X.ExecutionPolicy("test-mode", "card", "sim/1", "fault-matrix", "transfer_reversal", "refund",
                             mode or "manual", int(HOLD_S * 1000), 150_000, observers, 1, AMOUNT, "USD", "er15")


def run_case(case: Case, cfg: Config, seed: int, journal_dir: Optional[str] = None) -> RunResult:
    clock = SimClock(0.0)
    sim = R.SimulatedAdapter(clock, case.scripts)
    fault = case.fault
    uncovered = False
    blocked = False
    if case.drift:
        sim.mode = "automatic"
        reasons = X.check_execution(_context(), _policy(sim.mode, OBSERVERS))
        if cfg.compat_checks and reasons:
            blocked = True                                  # the release gate refuses: the payment is never made
        else:
            uncovered = True
            fault = dataclasses.replace(fault, release_at=0.0)       # automatic payouts: the funds are out already
    hold_s = HOLD_S
    if blocked:
        return RunResult(case.name, cfg.name, seed, True, False, "none", 0, 0, 0, None, 0, hold_s, case.amount * hold_s,
                         False, None, ())
    faulty = FaultyAdapter(sim, fault, clock)
    adapter: Any = faulty
    ctx = _context()
    enforcing = EnforcingAdapter(faulty, {(PAYMENT, HOP): ctx}, lambda p, h: _policy(sim.mode, OBSERVERS),
                                 strict=True, enabled=cfg.compat_checks)
    adapter = enforcing
    own = tempfile.mkdtemp(prefix="er15-") if journal_dir is None else journal_dir
    path = os.path.join(own, f"{case.name}-{cfg.name}-{seed}.jsonl")
    plan = R.HopPlan(HOP, case.primary, case.fallback, decision_delay_s=0.0, observers=cfg.observers,
                     track_every_s=1.0, horizon_s=case.horizon_s, amount_minor=case.amount)

    def new_loop() -> Tuple[R.UndoLoop, Journal]:
        j = Journal(path, fsync=False)
        return R.UndoLoop(PAYMENT, [plan], adapter, key=KEY, clock=clock, sleep=clock.sleep, journal=j,
                          retries=cfg.retries, backoff_s=1.0, finality_tracking=cfg.finality_tracking,
                          fallback_enabled=cfg.fallback_enabled, actionable=lambda r: not r.detail.get("expected")), j

    delivered = _deliver_order(case, cfg)
    loop, jr = new_loop()
    first_action_ms: Optional[int] = None
    crashed = False
    i = 0
    while i < len(delivered):
        t, src, kind, expected = delivered[i]
        i += 1
        clock.t = max(clock.t, t)
        rep = Report(t, src, PAYMENT, kind, {"hop": HOP, "expected": expected})
        try:
            loop.on_report(rep)
        except Crash:
            crashed = True
            jr.close()
            clock.sleep(RESTART_DELAY_S)
            loop, jr = new_loop()                           # a new process on the same journal
            i = 0                                           # its observers replay what they saw
            continue
        except Exception:
            continue                                        # the next report re-drives the hop (same keys)
    # how the funds stand once everything has settled
    outcome = loop.signed.get(HOP)
    clock.t += SETTLE_S
    returned = sum(sc.back_minor or 0 for r, sc in
                   ((r, sim._scripts[sim._issued[r][1]]) for r in sim._taken.get((PAYMENT, HOP), []))
                   if sim.state(r) in sc.returned)
    jr.close()
    status = outcome["body"]["status"] if outcome else "none"
    residual = outcome["body"].get("residual_minor") if outcome else None
    first_ms = outcome["body"]["actions"][0]["issued_ms"] if outcome else None
    acted = len(sim.acted)
    delivered_real = any(not exp for (_t, obs, _k, exp) in case.reports if _delivered(case, cfg, obs))
    violations: List[str] = []
    if acted and (not case.diverted or not delivered_real):
        violations.append("no_fabricated_detection")
    if returned > case.amount or len(set(a[0] for a in sim.acted)) != len(sim.acted):
        violations.append("no_duplicate_reversal")
    if status == "undone" and returned < case.amount:
        violations.append("outcome_matches_funds")
    if outcome is not None and residual is not None:
        if residual != case.amount - returned or (residual > 0 and status == "undone"):
            violations.append("residual_reported")
    if outcome is not None and not R.verify_outcome(outcome, KEY.public):
        violations.append("outcome_verifies")
    loss = max(0, case.amount - returned) if case.diverted else 0
    return RunResult(case.name, cfg.name, seed, False, uncovered, status, acted, faulty.requests, returned, residual,
                     loss, hold_s, case.amount * hold_s, bool(acted and not case.diverted), first_ms, tuple(violations))


def _delivered(case: Case, cfg: Config, observer: str) -> bool:
    """Whether reports of ``observer`` reach the loop: it is in the configuration and not among the silenced ones
    (the adversary silences the fastest of the configured observers first)."""
    configured = [o for o in OBSERVERS if o in cfg.observers]
    silenced = set(configured[:case.suppress])
    return observer in configured and observer not in silenced


def _deliver_order(case: Case, cfg: Config) -> List[Tuple[float, str, str, bool]]:
    return [r for r in case.reports if _delivered(case, cfg, r[1])]


def run_matrix(scenarios: Tuple[str, ...] = SCENARIOS, configs: Tuple[Config, ...] = CONFIGS,
               seeds: range = range(20), drift: bool = False) -> List[RunResult]:
    out: List[RunResult] = []
    with tempfile.TemporaryDirectory(prefix="er15-") as d:
        for sc in scenarios:
            for seed in seeds:
                case = build_case(sc, seed, drift)
                for cfg in configs:
                    out.append(run_case(case, cfg, seed, d))
    return out
