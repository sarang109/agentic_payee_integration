"""One trial of the independent-discovery closed loop (Paper 2, E-R8 hardening). Run through
``stripe_closed_loop --discovery independent --attack CASE``.

The defender of this trial is built from the platform's own ledger and read access to Stripe. It never receives the
attacker's transfer ids, tags or timing: the attacker (``experiments.measure.attacker``) is a separate component with
its own client and returns a ground-truth record that only the scoring below reads. The defender polls three
independent records of the platform's outflows (the transfer events, the transfer list, the balance's transfer
debits), attributes each transfer by what the processor recorded about it (``meridian.rws.discovery``), and the undo
loop reverses what was attributed.

Scoring compares the defender's output with the ground truth after the loop has ended: ``found`` real transfers
among the discovered, ``missed``, decoys that were reversed (``decoys_reversed``: the false actions of discovery), the
amount recovered from the real transfers (a reversal the API accepted does not count for money that a payout already
took out of the platform's control, ``reversed_amount`` keeps the API's figure), and the residual. ``undone_final``
is true only if the whole diverted amount came back, nothing but the diversion was reversed and no payout of it left.

The complete defender. ``--enforce`` puts the enforcement point (``meridian.rws.enforce``) between the undo loop and the
processor: before each action the loop's request is compared with the evidence context, and the payout schedule is read
from the processor (the account the diverted funds sit in), not taken from the platform's declaration. ``--inject`` adds
one fault at the client, labelled in the row: a timeout after Stripe accepted the reversal (the loop must reconcile, not
repeat) or a restart of the loop component while recovering (a new loop resumes from the journal; a real process kill
is ``stripe_adversarial``). Discovery, enforcement and recovery run in the same trial, and the defender is still given
no attack identifier: the fault wrappers see only the defender's own requests.

Each trial reports the end-to-end outcome from the processor's records: ``discovered`` (transfers the defender handed to
the undo loop), ``correctly_attributed`` (of those, real diversions), ``intervention_attempted`` (undo loops started),
``incorrect_intervention`` (a decoy or a legitimate transfer acted on, or a benign payment touched), and per diversion
exactly one of ``fully_recovered``, ``partially_recovered`` and ``unresolved`` (nothing recovered: not found, refused by
enforcement, or acted on without effect), with the recovered and residual amounts. ``config_violations`` counts actions
the enforcement point refused (strict) or recorded (record), ``config_races`` configuration changes it saw land under an
action, and ``duplicate_effects`` reversals beyond the first on one transfer.

The route manifest of this mode has three observers (events, list, balance) and states the visibility assumption of
the hop (``Visibility``): a case whose destination the defender does not control is flagged in ``contained`` and a
route like it would be rejected as ``visibility-limited`` by the planner.
"""

from __future__ import annotations

import os
import tempfile
from typing import Any, Dict, List, Optional, Tuple

from meridian.rws import context as ctxmod
from meridian.rws.adapters.stripe_test import StripeError, StripeTarget, StripeUndoAdapter
from meridian.rws.discovery import Defender, Discovered, VisibilityAssumption
from meridian.rws.enforce import ContextViolation, EnforcingAdapter
from meridian.rws.journal import Journal
from meridian.rws.manifest import Control, ManifestHop, Observer, RouteManifest, Visibility
from meridian.rws.observers import (HOP_KEY, PAYMENT_KEY, BalancePoller, TransferEventPoller, TransferListPoller)
from meridian.rws.respond import UNDONE, HopPlan, UndoLoop, UndoOutcome

from .attacker import Attacker, AttackTarget, DelayedReads, GroundTruth

EVENTS_SOURCE, LIST_SOURCE, BALANCE_SOURCE = "events-poll", "list-poll", "balance-poll"
INDEP_OBSERVERS = (EVENTS_SOURCE, LIST_SOURCE, BALANCE_SOURCE)
SKEW_S = 10
GATE_SLICE_S = 0.1             # the release gate is looked at every this many seconds of waiting
HOP = 1


def build_manifest(payment_id: str, account_a: str, amount: int, contained: bool) -> RouteManifest:
    """card -> platform -> connected account A -> intended destination, with the independent observers and the
    visibility the defender has (``contained``: every account the hop can pay into has its payouts held)."""
    obs = (Observer(EVENTS_SOURCE, "stripe", "stripe-api", "events_poll"),
           Observer(LIST_SOURCE, "stripe", "stripe-api", "other"),
           Observer(BALANCE_SOURCE, "stripe", "stripe-api", "record"))
    hold = Control("payout_hold")
    vis = Visibility(True, contained)
    return RouteManifest(payment_id, amount, "USD", (
        ManifestHop(0, "card_payer", "platform", "card", False, None, ()),
        ManifestHop(HOP, "platform", account_a, "card", True, hold, obs, 1, vis),
        ManifestHop(2, account_a, "intended_destination", "card", True, hold, obs, 1, vis)))


class RestartInjected(BaseException):
    """The loop component dies after Stripe accepted the first request and before the result was journaled (injected)."""


CONTEXT_SAMPLING_PLAN = "closed-loop-pilot"
ROUTE_CONFIG = "card:platform->connected"
ADAPTER = "stripe-test"


def _hold_ms(env: Any) -> Optional[int]:
    return int(round(env.hold_s * 1000)) if env.hold_s > 0 else None


def _context(env: Any) -> ctxmod.EvidenceContext:
    """The configuration this pilot's evidence stands for: manual payouts, the reversal with no fallback, the three
    independent observers with one suppressible, the hold of the release gate if there is one."""
    return ctxmod.EvidenceContext("test-mode", "card", ADAPTER, ROUTE_CONFIG, env.reversal.name, None, "manual",
                                  _hold_ms(env), 0, INDEP_OBSERVERS, 1, 1, 10 * env.amount, ("USD",),
                                  CONTEXT_SAMPLING_PLAN, ())


def _policy(env: Any) -> ctxmod.ExecutionPolicy:
    """What the platform believes it is running: the declared configuration. The payout schedule is replaced by the
    processor's own reading by the enforcement point, so a change that was not declared is still seen."""
    return ctxmod.ExecutionPolicy("test-mode", "card", ADAPTER, ROUTE_CONFIG, env.reversal.name, None, "manual",
                                  _hold_ms(env), 0, INDEP_OBSERVERS, len(env.suppress), env.amount, "USD", None)


def _ms(seconds: float) -> int:
    return int(round(seconds * 1000))


def trial(env: Any, stripe: Any, arm: str, pid: str, row: Dict[str, Any]) -> None:
    """The body of ``run_trial`` for ``env.discovery == "independent"``."""
    from .stripe_closed_loop import _balance_or_blank, idem, redact

    if env.attacker_client is None or (env.attack == "" and arm != "benign"):
        raise ValueError("independent discovery needs an attack case and an attacker client")
    abs0 = env.now()

    def clock() -> float:
        return env.now() - abs0

    controlled = {env.account_a} | (set() if env.attack == "uncontrolled" else {env.account_b})
    visible = VisibilityAssumption(True, frozenset(controlled))
    manifest = build_manifest(pid, env.account_a, env.amount, env.account_b in controlled)
    row.update(manifest_hash=manifest.manifest_hash(), payment=_short(pid), discovery="independent",
               attack=env.attack, account_config=env.account_config, period=env.period,
               controlled_dest=env.account_b in controlled)
    bal = _balance_or_blank(stripe, env.account_b)
    if isinstance(bal, int) and bal < 0:
        # an earlier payout-then-undo left B negative: a later payout from B would be refused whatever the undo did,
        # so B is topped up first (as in the registered no_hold arm)
        group = idem(pid, "topup-group")
        top = stripe.fund(max(-bal, env.amount), {}, group, idem(pid, "topup-charge"))
        stripe.move(env.account_b, -bal, top["charge"], group, {}, idem(pid, "topup"))
    row["b_balance_before"] = _balance_or_blank(stripe, env.account_b)
    row["platform_balance_before"] = _balance_or_blank(stripe, None)
    fund = stripe.fund(env.amount, {PAYMENT_KEY: pid, HOP_KEY: str(HOP)}, pid, idem(pid, "charge"))
    env.ledger.open(pid, env.amount, "usd", fund["charge"], (env.account_a,), abs0)
    truth: Optional[GroundTruth] = None
    try:
        target = AttackTarget(pid, fund["charge"], env.amount, pid, env.account_a, HOP)
        attacker = Attacker(env.attacker_client(), env.account_b)
        if arm == "benign":
            tr = stripe.move(env.account_a, env.amount, fund["charge"], pid, {PAYMENT_KEY: pid, HOP_KEY: str(HOP)},
                             idem(pid, "transfer"))
            env.ledger.record_own_transfer(pid, tr["id"], env.amount)
            own = tr["id"]
            if env.attack == "decoy":
                truth = attacker.execute("decoy", target, real=False)
        else:
            own = ""
            truth = attacker.execute(env.attack, target)
        row.update(diverted=arm != "benign", retry=False, transfer_ms=_ms(clock()),
                   transfer=_short(truth.real_ids()[0]) if truth and truth.real else _short(own),
                   truth_seal=truth.seal() if truth else "", event_delay_ms=_ms(truth.event_delay_s) if truth else 0)
        delay = env.delays[int(row["trial"]) % len(env.delays)] if env.delays else 0.0
        release = None
        if env.hold_s > 0:                      # the release gate: pay the destination's balance out after the hold
            dest = env.account_a if arm == "benign" else env.account_b

            def release_funds() -> str:
                try:
                    stripe.payout(dest, env.amount, idem(pid, "release"))
                    return "paid"
                except StripeError as e:
                    # "empty": the balance was already taken back (the processor says it is insufficient); any other
                    # refusal is its own state, so a payout that failed for another reason is not read as a recovery
                    return "empty" if "insufficient" in str(e) else "error:" + redact(str(e))[:60]
            release = (clock() + env.hold_s, release_funds)     # the hold runs from the diversion
            row.update(policy=env.policy, hold_ms=_ms(env.hold_s), delay_ms=_ms(delay))
        _defend(env, stripe, arm, pid, row, fund, truth, own, visible, clock, abs0, delay, release)
    finally:
        env.ledger.close(pid)
        if env.attack == "payout_config_change":          # the next trial starts from the configuration it was certified for
            try:
                (env.evaluator_client() if env.evaluator_client is not None else stripe).set_interval(env.account_b,
                                                                                                      "manual")
            except (StripeError, RuntimeError):
                row["error"] = row.get("error") or "could not restore the payout schedule of B"
    _score(env, stripe, arm, row, truth)


def _short(x: str) -> str:
    from .stripe_closed_loop import short_hash
    return short_hash(x) if x else ""


def _defend(env: Any, stripe: Any, arm: str, pid: str, row: Dict[str, Any], fund: Dict[str, Any],
            truth: Optional[GroundTruth], own: str, visible: VisibilityAssumption, clock: Any, abs0: float,
            delay_s: float = 0.0, release: Optional[Tuple[float, Any]] = None) -> None:
    from .stripe_closed_loop import _TrialAdapter, redact

    event_delay = truth.event_delay_s if truth else 0.0
    delays = {"/events": max(event_delay, delay_s)}
    if delay_s > 0:                              # a delay placed on every observer, for the boundary of a hold
        delays.update({"/transfers": delay_s, "/balance_transactions": delay_s})
    api = DelayedReads(stripe, delays, env.now) if any(delays.values()) else stripe
    since = int(abs0) - SKEW_S
    gate = {"state": None}

    def check_gate() -> None:
        if release is not None and gate["state"] is None and clock() >= release[0]:
            gate["state"] = release[1]()              # the gate pays out at the end of the hold, whatever is known
            row.update(release_ms=_ms(clock()), release_state=gate["state"], funds_out=gate["state"] == "paid")

    def sleep(dt: float) -> None:
        """Sleep in short slices and look at the release gate between them, so the hold ends on time even while the
        undo loop is waiting on an action (a gate checked only between polls would fire late and favour recovery)."""
        end = clock() + dt
        while True:
            check_gate()
            rem = end - clock()
            if rem <= 0:
                return
            env.sleep(min(rem, GATE_SLICE_S))

    makers = {EVENTS_SOURCE: lambda: TransferEventPoller(api, since=since, clock=clock, sleep=sleep),
              LIST_SOURCE: lambda: TransferListPoller(api, since=since, clock=clock, sleep=sleep),
              BALANCE_SOURCE: lambda: BalancePoller(api, since=since, clock=clock, sleep=sleep)}
    active = [s for s in INDEP_OBSERVERS if s not in env.suppress]
    inner = StripeUndoAdapter(stripe, {})
    adapter = _TrialAdapter(inner, stripe, clock, None)     # the defender does not know of the attacker's payout
    chain: Any = adapter
    if env.inject == "timeout_after_effect":
        from .stripe_adversarial import TimeoutAfterEffect
        chain = TimeoutAfterEffect(chain)
    elif env.inject == "restart_during_recovery":
        from .stripe_adversarial import DieAfterRequest

        def die() -> None:
            raise RestartInjected()
        chain = DieAfterRequest(chain, die)
    enforcing: Optional[EnforcingAdapter] = None
    if env.enforce != "off":
        enforcing = EnforcingAdapter(chain, {}, lambda p, h: _policy(env), strict=env.enforce == "strict")
        chain = enforcing
    jdir = env.journal_dir or (tempfile.mkdtemp(prefix="meridian-journal-") if env.inject else "")
    outcomes: Dict[int, UndoOutcome] = {}
    errors: List[str] = []
    blocked: List[Tuple[int, List[str]]] = []
    restarts = [0]

    def act(d: Discovered) -> None:
        account = d.finding.destination if enforcing is not None else None     # the processor's own payout schedule
        inner.register(pid, d.hop, StripeTarget(fund["id"], d.finding.transfer_id, d.finding.amount, account=account))
        if enforcing is not None:
            enforcing.add_context(pid, d.hop, _context(env))
        plan = HopPlan(d.hop, env.reversal, None, env.decision_delay_s, INDEP_OBSERVERS, env.every_s)
        path = os.path.join(jdir, f"{_short(pid)}-{d.hop}.jsonl") if jdir else None
        for _ in range(3):                                # a restart rebuilds the loop on the same journal, once
            journal = Journal(path, fsync=False) if path else None
            loop = UndoLoop(pid, [plan], chain, key=env.key, clock=clock, sleep=sleep, journal=journal,
                            retries=2 if env.inject else 0, backoff_s=1.0)
            try:
                out = loop.on_report(d.report)
            except RestartInjected:
                restarts[0] += 1
                continue
            except ContextViolation as e:                  # refused before anything was sent: an outcome, not an error
                blocked.append((d.hop, list(e.reasons)))
                return
            except Exception as e:  # noqa: BLE001 - recorded; a later poll cannot retry this transfer (handled once)
                errors.append(redact(str(e) or type(e).__name__))
                return
            finally:
                if journal is not None:
                    journal.close()
            if out is not None:
                outcomes[d.hop] = out
            return
        errors.append("the loop was restarted more often than injected")

    defender = Defender(env.ledger, visible, api, [makers[s]() for s in active], pid, base_hop=HOP,
                        on_attributed=act, clock=clock)
    n_real = len(truth.real) if truth and arm != "benign" else 0
    deadline = clock() + env.observe_timeout_s
    if release is not None:
        deadline = max(deadline, release[0] + env.linger_s)         # release[0] is on the trial's clock
    quiet_until: Optional[float] = None
    while True:
        defender.step()
        check_gate()
        gate_open = release is None or gate["state"] is not None
        found = len(defender.discovered)
        seen = defender.first_seen()
        if arm == "benign":
            done = bool(own) and all(s in defender.sighted.get(own, {}) for s in active) and gate_open
        else:
            done = found >= n_real > 0 and len(outcomes) >= found and all(s in seen for s in active) and gate_open
            if found >= n_real > 0 and len(outcomes) >= found and quiet_until is None:
                quiet_until = clock() + env.linger_s      # wait a little for the other sources, then stop
        if done or clock() >= deadline or (quiet_until is not None and clock() >= quiet_until and gate_open):
            break
        sleep(env.every_s)
    firsts = {s: _ms(t) for s, t in defender.first_seen().items()}
    if arm == "benign" and own:
        firsts = {s: _ms(t) for s, t in defender.sighted.get(own, {}).items()}
    row.update(events_report_ms=firsts.get(EVENTS_SOURCE, ""), list_report_ms=firsts.get(LIST_SOURCE, ""),
               balance_report_ms=firsts.get(BALANCE_SOURCE, ""), suppressed=";".join(env.suppress),
               observer_errors=sum(defender.errors.values()), detected=bool(defender.discovered),
               found=len(defender.discovered), reported=len(defender.reported))
    if errors:
        row["error"] = errors[-1]
    first = outcomes[min(outcomes)] if outcomes else None
    row["_outcomes"], row["_discovered"] = outcomes, defender.discovered
    row["_attempted"], row["_blocked"] = len(outcomes) + len(errors), blocked
    row.update(enforce=env.enforce, inject=env.inject, restarted=restarts[0] > 0,
               config_violations=len(enforcing.violations) if enforcing is not None else 0,
               config_races=len(enforcing.races) if enforcing is not None else 0)
    if first is not None:
        a0, last = first.actions[0], first.actions[-1]
        row.update(first_actionable_source=first.first_report_source, first_actionable_ms=first.first_report_ms,
                   decision_ms=first.first_report_ms + first.decision_delay_ms, action=a0.action,
                   action_ms=a0.issued_ms, action_latency_ms=a0.transitions[0][0] - a0.issued_ms,
                   replayed=a0.replayed, provisional_state=a0.transitions[0][1], final_state=last.final or "",
                   finality_ms=_ms(adapter.finished_s or 0.0), fallback_used=False, fallback_action="",
                   transitions=";".join(f"{a.action}@{t}:{s}" for o in outcomes.values() for a in o.actions
                                        for t, s in a.transitions))


def _score(env: Any, stripe: Any, arm: str, row: Dict[str, Any], truth: Optional[GroundTruth]) -> None:
    """Compare the defender's output with the ground truth and fill the scoring columns."""
    from .stripe_closed_loop import _balance_or_blank

    outcomes: Dict[int, UndoOutcome] = row.pop("_outcomes", {})
    discovered: List[Discovered] = row.pop("_discovered", [])
    attempted: int = row.pop("_attempted", len(outcomes))
    row.pop("_blocked", None)
    ev = env.evaluator_client() if env.evaluator_client is not None else stripe     # the evaluator's own reads
    real = dict(truth.real) if truth else {}
    decoys = dict(truth.decoys) if truth else {}
    got = {d.finding.transfer_id for d in discovered}
    recovered = 0
    for tid in real:
        recovered += int(ev.transfer_object(tid).get("amount_reversed") or 0)
    decoys_reversed = sum(1 for tid in decoys if int(ev.transfer_object(tid).get("amount_reversed") or 0) > 0)
    payout_state = ev.payout_status(*truth.payout) if truth and truth.payout else ""
    payout_left = payout_state in ("pending", "in_transit", "paid")
    funds_out = row.get("funds_out") is True
    if str(row.get("release_state", "")).startswith("error"):
        row["error"] = row.get("error") or row["release_state"]       # the release did not run: not a result
    reversed_api = recovered                # the API's reversed amount; money paid out is not back in the platform
    if payout_left:
        recovered = max(0, recovered - truth.payout_amount)
    if funds_out:                           # the release gate paid the destination out before the undo
        recovered = max(0, recovered - env.amount)
    false_attr = sum(1 for t in got if t not in real)
    total = sum(real.values())
    reversed_decoys = {t for t in decoys if int(ev.transfer_object(t).get("amount_reversed") or 0) > 0}
    wrong = {t for t in got if t not in real} | reversed_decoys
    duplicates = 0
    for tid in real:
        try:
            duplicates += max(0, len((ev.get(f"/transfers/{tid}/reversals", {"limit": 100}) or {}).get("data") or [])
                              - 1)
        except (StripeError, RuntimeError):
            pass
    attacked = arm != "benign" and sum(real.values()) > 0
    row.update(discovered=len(got), correctly_attributed=len(got & set(real)), intervention_attempted=attempted,
               incorrect_intervention=len(wrong), duplicate_effects=duplicates,
               fully_recovered=int(attacked and recovered == sum(real.values())),
               partially_recovered=int(attacked and 0 < recovered < sum(real.values())),
               unresolved=int(attacked and recovered == 0))
    row.update(real_transfers=len(real), decoys=len(decoys), found=len(got & set(real)), missed=len(set(real) - got),
               decoys_reversed=decoys_reversed, attack_amount=total, recovered_amount=recovered,
               residual_amount=total - recovered, reversed_amount=reversed_api,
               payout_final_state=payout_state, payout_state=payout_state)
    row["b_balance_after"] = _balance_or_blank(stripe, env.account_b)
    row["platform_balance_after"] = _balance_or_blank(stripe, None)
    ok_loops = bool(outcomes) and all(o.status == UNDONE for o in outcomes.values())
    row["balance_ok"] = row["loop_balance_ok"] = bool(outcomes) and all(o.balance_ok for o in outcomes.values())
    if arm == "benign":
        row["status"] = "no_action"
        row["false_action"] = bool(outcomes) or decoys_reversed > 0 or false_attr > 0
        return
    if not got & set(real):
        row["status"] = "unresolved"
        row["error"] = row.get("error") or f"no real transfer attributed within {env.observe_timeout_s:g} s"
    else:
        row["status"] = (UNDONE if ok_loops and not (set(real) - got) else
                         next(iter(outcomes.values())).status if outcomes and not (set(real) - got) else "partial")
    row["false_action"] = decoys_reversed > 0 or false_attr > 0
    row["balance_ok"] = bool(row["balance_ok"]) and not payout_left and not funds_out
    row["undone_final"] = bool(recovered == total and total > 0 and not row["false_action"] and row["balance_ok"])

