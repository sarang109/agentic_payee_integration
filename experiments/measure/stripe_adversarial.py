"""Stripe test mode: selected adversarial executions of the undo loop (Paper 2, E-R15, processor-observed).

    python -m experiments.measure.stripe_adversarial --scenario suppress_fastest --n 3 --pilot \\
        [--account-a ID --account-b ID] [--poll 1.0] [--observe-timeout 120]

The simulated matrix (``faults.py``, ``er15_adversarial_matrix.py``) injects every failure on a scripted processor.
This script runs the scenarios that can be run against the real processor and says, per row, which part was done
by Stripe and which part was injected at the client (``injected``). Everything the evaluation reads comes from
Stripe's own records through a separate client (the transfer's reversals, the charge's refunds), not from the loop's
account of itself.

    suppress_fastest     the object poller (the fastest observer) is silenced; the Events API still reports
    both_unavailable     both observers silenced: no report, so no action may be taken
    duplicate_events     every report is delivered twice: one reversal at Stripe, not two
    timeout_after_effect the client raises a timeout after Stripe accepted the reversal (injected at the client)
    restart_after_request the loop process is killed (``os._exit``) after Stripe accepted the reversal and before the
                         result was journaled; a new process resumes from the journal
    partial_reversal     a reversal of half the amount is requested (the plan's amount is the whole)
    first_action_fails   a reversal of twice the transfer is requested, which Stripe refuses; the refund fallback runs
    provisional_fails    the payment was made with the card whose refunds report success and fail later; the plan is
                         refund first, reversal as the fallback
    benign_lookalike     a legitimate transfer to the committed account, and an unrelated payment's transfer to the
                         same account B with the same amount: nothing may be done

The hold boundary scenario is the real hold game of ``stripe_policy_compare.py``. Rows go to the pilot directory
until Amendment 3 is approved and locked. Test keys and test-mode accounts only; ids never reach the file.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from meridian.core.keys import KeyPair
from meridian.rws.adapters.stripe_test import PM_ASYNC_FAIL, PM_FUNDS_AVAILABLE, StripeError, StripeTarget, \
    StripeUndoAdapter
from meridian.rws.journal import Journal
from meridian.rws.observers import HOP_KEY, PAYMENT_KEY, EventsPoller, HttpClient, ObjectPoller, Report
from meridian.rws.respond import ActResult, HopPlan, UndoLoop, verify_outcome

from . import GuardError, append_rows, require_amendment, require_registration, require_stripe_test_key, utc
from . import stripe_closed_loop as CL

SCENARIOS = ("suppress_fastest", "both_unavailable", "duplicate_events", "timeout_after_effect",
             "restart_after_request", "partial_reversal", "first_action_fails", "provisional_fails",
             "benign_lookalike")
INJECTED = {"suppress_fastest": "observer silenced at the harness",
            "both_unavailable": "observers silenced at the harness",
            "duplicate_events": "reports delivered twice at the harness",
            "timeout_after_effect": "timeout raised at the client after Stripe accepted the request",
            "restart_after_request": "process killed after Stripe accepted the request (real kill in a child process)",
            "partial_reversal": "a reversal of half the amount is requested",
            "first_action_fails": "a reversal larger than the transfer is requested (refused by Stripe)",
            "provisional_fails": "", "benign_lookalike": ""}
COLUMNS = ("scenario", "mode", "trial", "run_id", "time_utc", "environment", "host", "amount", "injected", "payment",
           "transfer", "status", "outcome_signed", "fallback_used", "acted", "reversals", "refunds", "reversed_amount",
           "refunded_amount", "returned_minor", "recovered_minor", "residual_minor", "residual_true", "loss_minor",
           "duplicate_reversal", "fabricated", "undone_matches_funds", "residual_ok", "violations", "n_violations",
           "errors", "journal_records", "action_ms", "restarted", "error")
MODE = "processor"


class Crash(BaseException):
    """A process death injected in-process (tests); the live script kills a real child process instead."""


class _Forward:
    def __init__(self, inner: Any) -> None:
        self._inner = inner

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def act(self, action: str, payment_id: str, hop: int, key: str) -> ActResult:
        return self._inner.act(action, payment_id, hop, key)


class TimeoutAfterEffect(_Forward):
    """Raises ``TimeoutError`` once, after the inner adapter has had Stripe accept the request."""

    def __init__(self, inner: Any) -> None:
        super().__init__(inner)
        self.raised = False

    def act(self, action: str, payment_id: str, hop: int, key: str) -> ActResult:
        res = self._inner.act(action, payment_id, hop, key)
        if not self.raised and not res.replayed:
            self.raised = True
            raise TimeoutError("injected: the request timed out after Stripe had accepted it")
        return res


class DieAfterRequest(_Forward):
    """Calls ``die`` (which must not return) once the inner adapter has had Stripe accept the first request."""

    def __init__(self, inner: Any, die: Callable[[], None]) -> None:
        super().__init__(inner)
        self._die, self.fired = die, False

    def act(self, action: str, payment_id: str, hop: int, key: str) -> ActResult:
        res = self._inner.act(action, payment_id, hop, key)
        if not self.fired and not res.replayed:
            self.fired = True
            self._die()
        return res


def _plan(scenario: str, env: CL.Env) -> HopPlan:
    if scenario == "provisional_fails":
        return HopPlan(CL.HOP, env.refund, env.reversal, 0.0, CL.OBSERVERS, env.every_s,
                       horizon_s=CL.REFUND_HORIZON_S, amount_minor=env.amount)
    return HopPlan(CL.HOP, env.reversal, env.refund, 0.0, CL.OBSERVERS, env.every_s, amount_minor=env.amount)


def _suppressed(scenario: str) -> Tuple[str, ...]:
    return {"suppress_fastest": (CL.OBJECT_SOURCE,), "both_unavailable": CL.OBSERVERS}.get(scenario, ())


def drive(env: CL.Env, stripe: Any, pid: str, transfer_id: str, committed: str, adapter: Any, journal_path: str,
          scenario: str, abs0: float) -> UndoLoop:
    """Observe until the hop has an outcome or the timeout passes; returns the loop (its ``signed`` has the outcome).
    A fresh loop on the same journal resumes whatever an earlier one left."""
    def clock() -> float:
        return env.now() - abs0

    api = CL.Recorder(stripe)
    suppress = _suppressed(scenario)
    journal = Journal(journal_path)
    loop = UndoLoop(pid, [_plan(scenario, env)], adapter, key=env.key, clock=clock, sleep=env.sleep, journal=journal,
                    retries=2, backoff_s=1.0, actionable=lambda r: (d := api.destination(r)) is not None
                    and d != committed)
    events = EventsPoller(api, source=CL.EVENTS_SOURCE, since=int(abs0) - CL.EVENTS_SKEW_S, types=["transfer.created"],
                          clock=clock, sleep=env.sleep)
    objects = ObjectPoller(api, source=CL.OBJECT_SOURCE, clock=clock, sleep=env.sleep)
    copies = 2 if scenario == "duplicate_events" else 1
    active = [s for s in CL.OBSERVERS if s not in suppress]
    seen: set = set()
    deadline = clock() + env.observe_timeout_s

    def deliver(r: Report) -> None:
        if r.payment_id != pid or r.source in suppress:
            return
        seen.add(r.source)
        for _ in range(copies):
            try:
                loop.on_report(r)
            except (StripeError, RuntimeError, TimeoutError, ConnectionError):
                pass                                    # the loop keeps its journal; the next report reconciles

    while True:
        if CL.EVENTS_SOURCE in active:
            events.cursor = None
            try:
                for r in events.poll_once():
                    deliver(r)
            except (StripeError, RuntimeError):
                pass
        if CL.OBJECT_SOURCE in active and CL.OBJECT_SOURCE not in seen:
            try:
                for r in objects.poll_until(f"/transfers/{transfer_id}", lambda o: True, 0.0, env.every_s,
                                            payment_id=pid, hop=CL.HOP).reports:
                    deliver(r)
            except (StripeError, RuntimeError):
                pass
        if CL.HOP in loop.signed and deadline > clock() + env.linger_s:
            deadline = clock() + env.linger_s
        if not active or clock() >= deadline or (all(s in seen for s in active) and CL.HOP in loop.signed):
            break
        env.sleep(env.every_s)
    journal.close()
    return loop


def _evaluate(evaluator: Any, transfer_id: str, pi: str) -> Dict[str, int]:
    """What Stripe says happened, read with the evaluator's own client."""
    revs = (evaluator.get(f"/transfers/{transfer_id}/reversals", {"limit": 100}) or {}).get("data") or []
    refs = (evaluator.get("/refunds", {"payment_intent": pi, "limit": 100}) or {}).get("data") or []
    tr = evaluator.get(f"/transfers/{transfer_id}")
    ch = evaluator.get(f"/payment_intents/{pi}", {"expand[]": "latest_charge"})["latest_charge"]
    return {"reversals": len(revs), "refunds": len(refs), "reversed": int(tr["amount_reversed"]),
            "refunded": int(ch["amount_refunded"])}


def trial(env: CL.Env, stripe: Any, evaluator: Any, scenario: str, i: int, run_id: str, jdir: str, *,
          spawn: Optional[Callable[[Dict[str, Any]], int]] = None,
          die: Optional[Callable[[], None]] = None) -> Dict[str, Any]:
    """One trial of ``scenario``; always returns a row (an error is written to ``error``)."""
    row: Dict[str, Any] = {c: "" for c in COLUMNS}
    row.update(scenario=scenario, mode=MODE, trial=i, run_id=run_id, time_utc=utc(), environment="test-mode",
               host=env.host, amount=env.amount, injected=INJECTED[scenario])
    try:
        _trial(env, stripe, evaluator, scenario, i, run_id, jdir, row, spawn, die)
    except Exception as e:  # noqa: BLE001 - recorded in the row
        row["error"] = CL.redact(str(e) or type(e).__name__)[:300]
    return row


def _trial(env, stripe, evaluator, scenario, i, run_id, jdir, row, spawn, die) -> None:
    pid = f"adv-{scenario}-{run_id}-{i:05d}"
    abs0 = env.now()
    manifest = CL.build_manifest(pid, env.account_a, env.amount)
    committed = manifest.hops[CL.HOP].dst
    meta = {PAYMENT_KEY: pid, HOP_KEY: str(CL.HOP)}
    pm = PM_ASYNC_FAIL if scenario == "provisional_fails" else PM_FUNDS_AVAILABLE
    fund = stripe.fund(env.amount, meta, pid, CL.idem(pid, "charge"), pm)
    dest = env.account_a if scenario == "benign_lookalike" else env.account_b
    tr = stripe.move(dest, env.amount, fund["charge"], pid, meta, CL.idem(pid, "transfer"))
    if scenario == "benign_lookalike":                       # another payment's transfer to B, the same amount
        other = pid + "-other"
        f2 = stripe.fund(env.amount, {PAYMENT_KEY: other, HOP_KEY: str(CL.HOP)}, other, CL.idem(other, "charge"))
        stripe.move(env.account_b, env.amount, f2["charge"], other, {PAYMENT_KEY: other, HOP_KEY: str(CL.HOP)},
                    CL.idem(other, "transfer"))
    ask = {"partial_reversal": env.amount // 2, "first_action_fails": env.amount * 2}.get(scenario, env.amount)
    row.update(payment=CL.short_hash(pid), transfer=CL.short_hash(tr["id"]))
    target = StripeTarget(fund["id"], tr["id"], ask, account=dest)
    inner = StripeUndoAdapter(stripe, {(pid, CL.HOP): target})
    jpath = os.path.join(jdir, f"{pid}.jsonl")
    restarted = False
    if scenario == "restart_after_request":
        restarted = True
        if spawn is not None:                                # a real child process, killed after the request
            code = spawn({"pid": pid, "transfer": tr["id"], "payment_intent": fund["id"], "ask": ask, "dest": dest,
                          "committed": committed, "journal": jpath, "abs0": abs0, "scenario": scenario})
            if code != 137:
                raise RuntimeError(f"the child was meant to die after the request, exit code {code}")
        else:                                                # in-process stand-in: BaseException the loop cannot catch
            assert die is not None
            try:
                drive(env, stripe, pid, tr["id"], committed, DieAfterRequest(inner, die), jpath, scenario, abs0)
            except Crash:
                pass
        env.sleep(5.0)
        loop = drive(env, stripe, pid, tr["id"], committed, inner, jpath, scenario, abs0)
    elif scenario == "timeout_after_effect":
        loop = drive(env, stripe, pid, tr["id"], committed, TimeoutAfterEffect(inner), jpath, scenario, abs0)
    else:
        loop = drive(env, stripe, pid, tr["id"], committed, inner, jpath, scenario, abs0)
    score(env, evaluator, scenario, row, loop, tr["id"], fund["id"], jpath, restarted)


def score(env: CL.Env, evaluator: Any, scenario: str, row: Dict[str, Any], loop: UndoLoop, transfer_id: str,
          pi: str, jpath: str, restarted: bool) -> None:
    """Fill ``row`` from what Stripe records and what the loop signed, and check the properties."""
    seen = _evaluate(evaluator, transfer_id, pi)
    signed = loop.signed.get(CL.HOP)
    body = signed["body"] if signed else None
    acted = seen["reversals"] + seen["refunds"]
    returned = max(seen["reversed"], seen["refunded"])
    status = body["status"] if body else "none"
    residual = body.get("residual_minor") if body else None
    diverted = scenario != "benign_lookalike"
    bad: List[str] = []
    fabricated = acted > 0 and (not diverted or scenario == "both_unavailable")
    if fabricated:
        bad.append("no_fabricated_detection")
    duplicate = seen["reversals"] > 1 or seen["refunds"] > 1 or seen["reversed"] + seen["refunded"] > env.amount
    if duplicate:
        bad.append("no_duplicate_reversal")
    matches = not (status == "undone" and returned < env.amount)
    if not matches:
        bad.append("outcome_matches_funds")
    residual_ok = residual is None or (residual == env.amount - returned and not (residual > 0 and status == "undone"))
    if not residual_ok:
        bad.append("residual_reported")
    if signed is not None and not verify_outcome(signed, env.key.public):
        bad.append("outcome_verifies")
    with Journal(jpath, fsync=False) as j:
        n_journal = len(j.records())
    row.update(status=status, outcome_signed=signed is not None, fallback_used=body["fallback_used"] if body else "",
               acted=acted, reversals=seen["reversals"], refunds=seen["refunds"], reversed_amount=seen["reversed"],
               refunded_amount=seen["refunded"], returned_minor=returned,
               recovered_minor=body.get("recovered_minor", "") if body else "", residual_minor=residual if body else "",
               residual_true=env.amount - returned, loss_minor=max(0, env.amount - returned) if diverted else 0,
               duplicate_reversal=duplicate, fabricated=fabricated, undone_matches_funds=matches,
               residual_ok=residual_ok, violations=";".join(bad), n_violations=len(bad), errors=len(loop.errors),
               journal_records=n_journal, action_ms=body["actions"][0]["issued_ms"] if body else "",
               restarted=restarted)


# ------------------------------------------------------------------ the child process of restart_after_request

def _spawn_child(env: CL.Env, key: str, spec: Dict[str, Any]) -> int:
    """Run the loop in a child process that kills itself right after Stripe accepts the reversal."""
    args = [sys.executable, "-m", "experiments.measure.stripe_adversarial", "--child", json.dumps(
        {**spec, "account_a": env.account_a, "account_b": env.account_b, "amount": env.amount, "poll": env.every_s,
         "timeout": env.observe_timeout_s})]
    return subprocess.run(args, env={**os.environ, "STRIPE_SECRET_KEY": key}, timeout=600, check=False).returncode


def _child(spec: Dict[str, Any]) -> int:
    key = require_stripe_test_key(os.environ.get("STRIPE_SECRET_KEY"))
    reversal, refund = CL.undo_actions()
    env = CL.Env(spec["account_a"], spec["account_b"], reversal, refund, KeyPair.from_seed(b"er15-live-loop"),
                 amount=spec["amount"], every_s=spec["poll"], observe_timeout_s=spec["timeout"])
    stripe = CL.ClosedLoopStripe(key)
    target = StripeTarget(spec["payment_intent"], spec["transfer"], spec["ask"], account=spec["dest"])
    inner = StripeUndoAdapter(stripe, {(spec["pid"], CL.HOP): target})

    def die() -> None:
        os._exit(137)                   # no cleanup, no flush: the process is gone as if killed

    drive(env, stripe, spec["pid"], spec["transfer"], spec["committed"], DieAfterRequest(inner, die),
          spec["journal"], spec["scenario"], spec["abs0"])
    return 0


def main(argv: Optional[List[str]] = None, http: Optional[HttpClient] = None, clock: Callable[[], float] = time.time,
         sleep: Callable[[float], None] = time.sleep) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--scenario", action="append", choices=SCENARIOS, default=[], help="repeat; default all")
    ap.add_argument("--n", type=int, default=3, help="trials per scenario")
    ap.add_argument("--pilot", action="store_true")
    ap.add_argument("--account-a", default=None)
    ap.add_argument("--account-b", default=None)
    ap.add_argument("--poll", type=float, default=1.0)
    ap.add_argument("--observe-timeout", type=float, default=120.0)
    ap.add_argument("--linger", type=float, default=5.0)
    ap.add_argument("--run-id", default=None)
    ap.add_argument("--account-config", default="", help="label of the account configuration, written to every row")
    ap.add_argument("--period", default="", help="label of the collection period, written to every row")
    ap.add_argument("--resume", action="store_true", help="continue an existing file: scenarios already at --n "
                    "trials are skipped and the others run only the missing ones (no trial is run twice)")
    ap.add_argument("--tag", default="", help="suffix of the output file name (letters, digits and '-' only)")
    ap.add_argument("--child", default=None, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    if args.child:
        return _child(json.loads(args.child))
    if not args.pilot:
        try:
            require_amendment(3)
        except GuardError as e:
            ap.error(str(e))
    if args.tag and not re.fullmatch(r"[A-Za-z0-9-]+", args.tag):
        ap.error("--tag takes letters, digits and '-' only")
    if bool(args.account_a) != bool(args.account_b):
        ap.error("give both --account-a and --account-b, or neither")
    key = require_stripe_test_key(os.environ.get("STRIPE_SECRET_KEY"))
    out = os.path.join(require_registration(args.pilot), "stripe_adversarial" + (f"_{args.tag}" if args.tag else "")
                       + ".csv")
    a, b = CL._accounts(args, key)
    reversal, refund = CL.undo_actions()
    env = CL.Env(a, b, reversal, refund, KeyPair(), clock, sleep, host=CL.host_label(), every_s=args.poll,
                 observe_timeout_s=args.observe_timeout, linger_s=args.linger)
    stripe = CL.ClosedLoopStripe(key, http, clock=clock, sleep=sleep)
    evaluator = CL.ClosedLoopStripe(key, http, clock=clock, sleep=sleep)
    stripe.set_interval(a, "manual")
    stripe.set_interval(b, "manual")
    run_id = args.run_id or time.strftime("%Y%m%d%H%M%S", time.gmtime())
    rows = []
    done: Dict[str, int] = {}
    if os.path.exists(out):
        if not args.resume:
            ap.error(f"{out} exists; pass --resume to continue it (collected data are never overwritten)")
        import csv
        with open(out, newline="", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                done[r["scenario"]] = done.get(r["scenario"], 0) + 1
    with tempfile.TemporaryDirectory(prefix="er15-live-") as jdir:
        for sc in args.scenario or list(SCENARIOS):
            for i in range(done.get(sc, 0), args.n):
                row = trial(env, stripe, evaluator, sc, i, run_id, jdir,
                            spawn=lambda spec: _spawn_child(env, key, spec) if sc == "restart_after_request" else 0)
                row["account_config"], row["period"] = args.account_config, args.period
                rows.append(row)
                print(f"{sc} {i}: {row['status'] or 'error'} acted={row['acted']} violations={row['violations']!r} "
                      f"{row['error']}", flush=True)
                append_rows(out, [row])
    print(f"wrote {len(rows)} rows to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
