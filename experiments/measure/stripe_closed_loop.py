"""Stripe test mode: closed-loop diversion and undo (Paper 2, E-R8).

    python -m experiments.measure.stripe_closed_loop --arm meridian --n 299 [--pilot] [--workers 4] \\
        [--account-a ID --account-b ID] [--resume] [--refund-fallback] [--heartbeat FILE] [--dry-run]

A trial is one card payment on the platform with the route manifest card -> platform -> connected account A ->
intended destination. The platform then transfers the funds (hop 1). The arms:

  meridian  the transfer is an INJECTED diversion to connected account B, which is not in the manifest; both accounts
            are on manual payouts (the planned hold), so B's funds stay reachable
  no_hold   the same diversion, B is on automatic payouts and a payout request is injected right after the transfer
            (as the no_hold arm of E-R2): the funds leave the platform before the reversal
  benign    the transfer goes to the committed account A: legitimate payments under MERIDIAN-R, to count false undo
            actions

Discovery has two modes, written to the ``discovery`` column. ``assisted`` (the default, and the mode of every
registered E-R8 and E-R9 row) is a measurement of recovery once the transfer is known: detection is by the real
observers of ``meridian.rws.observers``, an ``EventsPoller`` on ``transfer.created`` events and an ``ObjectPoller`` on
the transfer, to which the harness hands the transfer id and whose reports it matches to the payment through the
transfer's metadata. It does not test whether a diversion that hides its association is found. ``independent``
(``--discovery independent --attack CASE``, ``stripe_discovery.py``) does: the defender gets only the platform ledger
and read access, a separate attacker (``attacker.py``) tries six ways to avoid association, and the defender
attributes transfers from what the processor recorded (``meridian.rws.discovery``).

In assisted mode each report carries the payment through the transfer's metadata. The first
report whose destination differs from the manifest's committed next hop for hop 1 is actionable; a report that matches
the manifest is not. ``respond.UndoLoop`` then reverses the transfer through ``StripeUndoAdapter`` (idempotency key) and
tracks the action to finality. With ``--refund-fallback`` a refund of the payment follows a failed reversal; a refund
is followed for 145 s, because the measured asynchronous-failure settle time reaches 139.9 s.

Assumption of the assisted mode: the diverting component tags its transfer with the payment id and hop, as every
transfer of the platform does, and the observer is told which transfer to read. An adversary that omits the tag is
observer suppression in this mode, which ``--suppress`` models (the named observer's reports are dropped); it is not
used in the registered runs. The independent mode drops both assumptions.

One CSV per arm under results/paper2/raw (or pilot with ``--pilot``): ``stripe_closed_loop_<arm>.csv``. Times are
integer milliseconds since the start of the trial. Stripe ids are never written: payment and transfer appear as short
hashes, and error text has its ids cut to a suffix. ``undone_final`` is the loop's outcome (undone at finality) AND the
funds being back under the platform's control: the transfer fully reversed and no payout of it out. That check uses the
objects of the trial (the transfer, the payout), not the accounts' balances, because parallel trials share the accounts;
the balances are recorded as information and compared (``b_restored``) only when a single worker runs.

Needs STRIPE_SECRET_KEY=sk_test_...; any other key is refused before a request. Non-pilot runs need the registration
and every amendment locked (``experiments.measure.require_registration``). ``--resume`` continues a file: finished
trials are skipped, and an interrupted trial runs again under the same payment id (the run id is kept in
``<csv>.runid``, so this holds even when no row was written), so every Stripe call carries the same idempotency key and
nothing is done twice (Stripe keeps a key for 24 hours). After the undo the harness keeps watching for ``--linger``
seconds to record the other observer's first report. The Events poller asks from the start of the trial at every poll
(no cursor), so a listing lag cannot hide an event behind the cursor.
"""

from __future__ import annotations

import argparse
import csv
import dataclasses
import hashlib
import os
import platform
import re
import socket
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from meridian.core.keys import KeyPair
from meridian.rws.actions import Action, load_catalogue
from meridian.rws.adapters.stripe_test import (PM_FUNDS_AVAILABLE, StripeError, StripeTarget, StripeTestMode,
                                               StripeUndoAdapter)
from meridian.rws.discovery import Ledger
from meridian.rws.manifest import Control, ManifestHop, Observer, RouteManifest
from meridian.rws.observers import HOP_KEY, PAYMENT_KEY, EventsPoller, HttpClient, ObjectPoller, Report
from meridian.rws.respond import UNDONE, ActResult, HopPlan, UndoLoop, UndoOutcome

from . import (P2_PILOT, P2_RAW, GuardError, append_rows, heartbeat, require_amendment, require_registration,
               require_stripe_test_key, utc)

ARMS = ("meridian", "no_hold", "benign")
N_TARGET = {"meridian": 299, "no_hold": 50, "benign": 299}      # registered in Amendment 2
HOP = 1                                  # platform -> connected account A
AMOUNT = 1000                            # 10.00 in test mode
REFUND_HORIZON_S = 145.0                 # measured async-failure settle time reaches 139.9 s
EVENTS_SOURCE, OBJECT_SOURCE = "events-poll", "object-poll"
EVENTS_SKEW_S = 10                       # events are asked for from this long before the trial: tolerates clock skew
OBSERVERS = (EVENTS_SOURCE, OBJECT_SOURCE)
COLUMNS = (
    "trial", "arm", "run_id", "time_utc", "environment", "host", "workers", "poll_s", "decision_delay_ms",
    "amount", "manifest_hash", "payment", "transfer", "injected", "suppressed",
    "diverted", "retry", "transfer_ms", "payout_state", "payout_ms",
    "events_report_ms", "object_report_ms", "observer_errors", "detected", "first_actionable_source",
    "first_actionable_ms", "decision_ms", "action", "action_ms", "action_latency_ms", "replayed",
    "provisional_state", "final_state", "finality_ms", "transitions", "status", "fallback_used", "fallback_action",
    "loop_balance_ok", "reversed_amount", "payout_final_state", "balance_ok", "undone_final", "false_action",
    "b_balance_before", "b_balance_after", "platform_balance_before", "platform_balance_after", "b_restored",
    "error",
    # independent discovery (--discovery independent); the registered, assisted runs leave most of these blank
    "discovery", "attack", "account_config", "period", "controlled_dest", "list_report_ms", "balance_report_ms",
    "real_transfers", "found", "missed", "decoys", "decoys_reversed", "reported", "attack_amount",
    "recovered_amount", "residual_amount", "truth_seal", "event_delay_ms",
    # the real hold game (stripe_policy_compare.py)
    "policy", "hold_ms", "delay_ms", "release_ms", "release_state", "funds_out",
    # the complete defender (--enforce, --inject): enforcement and injected faults, and the per-trial end-to-end
    # outcome as the processor's own records show it (see stripe_discovery._score)
    "enforce", "inject", "restarted", "config_violations", "config_races", "duplicate_effects", "discovered",
    "correctly_attributed", "intervention_attempted", "fully_recovered", "partially_recovered", "unresolved",
    "incorrect_intervention")

_ID = re.compile(r"\b(acct|pi|ch|py|tr|trr|re|po|evt|txn|pm|ba|btok|ca|src|card)_[A-Za-z0-9]{5,}")


def redact(text: str) -> str:
    """Stripe object ids cut to their prefix and last six characters."""
    return _ID.sub(lambda m: f"{m.group(1)}_...{m.group(0)[-6:]}", text)


def short_hash(x: str) -> str:
    return hashlib.sha256(x.encode()).hexdigest()[:12]


def host_label() -> str:
    """A coarse host name for the row: MERIDIAN_HOST_LABEL if set, else the platform and a short hash of the node."""
    return os.environ.get("MERIDIAN_HOST_LABEL") or \
        f"{platform.system().lower()}-{platform.machine()}-{short_hash(socket.gethostname())[:6]}"


def idem(payment_id: str, step: str) -> str:
    """Idempotency key of one step (charge, transfer, payout, top-up) of one payment: the same on every restart."""
    return "cl-" + hashlib.sha256(f"{payment_id}|{step}".encode()).hexdigest()[:40]


# ------------------------------------------------------------------ the route and the plan

def build_manifest(payment_id: str, account_a: str, amount: int = AMOUNT) -> RouteManifest:
    """card -> platform -> connected account A -> intended destination. Hops 1 and 2 are deviable and held by manual
    payouts; the two observers of the platform's transfers can each report on them (f = 1 may be suppressed)."""
    obs = (Observer(EVENTS_SOURCE, "stripe", "stripe-api", "events_poll"),
           Observer(OBJECT_SOURCE, "stripe", "stripe-api", "object_poll"))
    hold = Control("payout_hold")
    return RouteManifest(payment_id, amount, "USD", (
        ManifestHop(0, "card_payer", "platform", "card", False, None, ()),
        ManifestHop(HOP, "platform", account_a, "card", True, hold, obs, 1),
        ManifestHop(2, account_a, "intended_destination", "card", True, hold, obs, 1)))


def undo_actions(catalogue: Optional[Mapping[Tuple[str, str], Action]] = None) -> Tuple[Action, Action]:
    """The reversal and the refund of the card rail from the Atlas; the refund's finality horizon is at least 145 s."""
    cat = load_catalogue() if catalogue is None else catalogue
    refund = cat[("card", "refund")]
    refund = dataclasses.replace(refund, finality_horizon_s=max(refund.finality_horizon_s or 0.0, REFUND_HORIZON_S))
    return cat[("card", "transfer_reversal")], refund


def hop_plan(reversal: Action, refund: Action, *, refund_fallback: bool = False, decision_delay_s: float = 0.0,
             track_every_s: float = 1.0) -> HopPlan:
    return HopPlan(HOP, reversal, refund if refund_fallback else None, decision_delay_s, OBSERVERS, track_every_s)


# ------------------------------------------------------------------ Stripe calls the harness adds

class ClosedLoopStripe(StripeTestMode):
    """``StripeTestMode`` plus the calls of this experiment (idempotent charge and transfer, payout, balance)."""

    def fund(self, amount: int, metadata: Mapping[str, str], group: str, key: str,
             payment_method: str = PM_FUNDS_AVAILABLE) -> Dict[str, Any]:
        """A captured payment whose funds are available at once (by default), tagged with the payment."""
        data: Dict[str, Any] = {"amount": amount, "currency": "usd", "payment_method": payment_method,
                                "confirm": "true", "payment_method_types[]": "card", "transfer_group": group}
        data.update({f"metadata[{k}]": v for k, v in metadata.items()})
        pi, replayed, _ = self._call("POST", "/payment_intents", data, idempotency_key=key)
        return {"id": pi["id"], "charge": pi.get("latest_charge"), "replayed": replayed}

    def move(self, destination: str, amount: int, charge: str, group: str, metadata: Mapping[str, str],
             key: str) -> Dict[str, Any]:
        """The platform's transfer, funded by ``charge``; ``replayed`` is set when the key had been used."""
        data: Dict[str, Any] = {"amount": amount, "currency": "usd", "destination": destination,
                                "source_transaction": charge, "transfer_group": group}
        data.update({f"metadata[{k}]": v for k, v in metadata.items()})
        tr, replayed, _ = self._call("POST", "/transfers", data, idempotency_key=key)
        return {**tr, "replayed": replayed}

    def payout(self, account: str, amount: int, key: str) -> Dict[str, Any]:
        return self._call("POST", "/payouts", {"amount": amount, "currency": "usd"}, account, key)[0]

    def payout_status(self, payout_id: str, account: str) -> str:
        return self.get(f"/payouts/{payout_id}", None, account)["status"]

    def transfer_object(self, transfer_id: str) -> Dict[str, Any]:
        return self.get(f"/transfers/{transfer_id}")

    def set_interval(self, account: str, interval: str) -> None:
        if interval not in ("manual", "daily"):
            raise ValueError("interval must be 'manual' or 'daily'")
        self._call("POST", f"/accounts/{account}", {"settings[payouts][schedule][interval]": interval})

    def total_balance(self, account: Optional[str] = None) -> int:
        """Available plus pending USD of the platform or of a connected account."""
        b = self.get("/balance", None, account)
        return sum(x["amount"] for k in ("available", "pending") for x in b.get(k, []) if x["currency"] == "usd")


class Recorder:
    """Passes reads through to the observers and remembers each transfer's destination, which a report does not
    carry: the events and the transfer object name it, and the actionable test compares it with the manifest."""

    def __init__(self, api: Any) -> None:
        self._api = api
        self._dest: Dict[str, str] = {}

    def get(self, path: str, params: Optional[Mapping[str, Any]] = None, account: Optional[str] = None) -> dict:
        out = self._api.get(path, params, account)
        if path == "/events":
            for e in out.get("data") or []:
                self._note((e.get("data") or {}).get("object") or {})
        elif path.startswith("/transfers/") and path.count("/") == 2:
            self._note(out)
        return out

    def _note(self, obj: Mapping[str, Any]) -> None:
        if obj.get("object") == "transfer" and obj.get("id") and isinstance(obj.get("destination"), str):
            self._dest[obj["id"]] = obj["destination"]

    def destination(self, report: Report) -> Optional[str]:
        oid = report.detail.get("object_id") or str(report.detail.get("path", "")).rsplit("/", 1)[-1]
        return self._dest.get(oid)


class _TrialAdapter:
    """``respond.Adapter`` over ``StripeUndoAdapter`` that adds the harness's balance check (the transfer reversed
    and no payout of it out) and notes when the loop reached its outcome."""

    def __init__(self, inner: StripeUndoAdapter, stripe: ClosedLoopStripe, clock: Callable[[], float],
                 payout: Optional[Tuple[str, str]]) -> None:
        self._inner, self._stripe, self._clock, self._payout = inner, stripe, clock, payout
        self.finished_s: Optional[float] = None
        self.payout_final: Optional[str] = None

    def act(self, action: str, payment_id: str, hop: int, idempotency_key: str) -> ActResult:
        return self._inner.act(action, payment_id, hop, idempotency_key)

    def state(self, ref: str) -> str:
        return self._inner.state(ref)

    def lookup(self, payment_id: str, hop: int, action: str, key: str) -> Optional[ActResult]:
        return self._inner.lookup(payment_id, hop, action, key)

    def payout_mode(self, payment_id: str, hop: int) -> Optional[str]:
        return self._inner.payout_mode(payment_id, hop)

    def balance_ok(self, payment_id: str, hop: int) -> bool:
        self.finished_s = self._clock()
        back = self._inner.balance_ok(payment_id, hop)
        return back and not self.payout_out()

    def payout_out(self) -> bool:
        """The payout of the diverted funds is on its way to a bank (pending, in transit or paid)."""
        if self._payout is None:
            return False
        self.payout_final = self._stripe.payout_status(*self._payout)
        return self.payout_final in ("pending", "in_transit", "paid")


# ------------------------------------------------------------------ one trial

@dataclass
class Env:
    """Everything a trial needs; ``now`` and ``sleep`` are injectable so tests run on a simulated clock."""

    account_a: str
    account_b: str
    reversal: Action
    refund: Action
    key: KeyPair
    now: Callable[[], float] = time.time
    sleep: Callable[[float], None] = time.sleep
    amount: int = AMOUNT
    host: str = "test"
    workers: int = 1
    every_s: float = 1.0
    decision_delay_s: float = 0.0
    observe_timeout_s: float = 120.0
    linger_s: float = 10.0
    refund_fallback: bool = False
    suppress: Tuple[str, ...] = ()
    exclusive: threading.Lock = field(default_factory=threading.Lock)   # serialises no_hold trials (shared account B)
    discovery: str = "assisted"      # "assisted": the harness hands the observers the transfer (registered runs);
    attack: str = ""                 # "independent": the defender finds it from its ledger; attack case (attacker.py)
    account_config: str = ""         # label of the account configuration and of the collection period, so results
    period: str = ""                 # can be reported per group
    ledger: Ledger = field(default_factory=Ledger)               # the defender's records, shared by all trials
    attacker_client: Optional[Callable[[], Any]] = None          # makes the attacker's own Stripe client
    evaluator_client: Optional[Callable[[], Any]] = None         # makes the evaluator's own client (scoring reads)
    policy: str = ""                 # hold game: the policy's name, its hold in seconds (0: no release gate) and the
    hold_s: float = 0.0              # delays (seconds) placed on every observer, cycled over the trials
    delays: Tuple[float, ...] = ()
    enforce: str = "off"             # complete defender: "strict" refuses an action the evidence context does not cover,
    inject: str = ""                 # "record" acts and records it; fault injected at the client: "timeout_after_effect"
    journal_dir: str = ""            # or "restart_during_recovery" (the loop is rebuilt on its journal); "" = a temp dir

    def __post_init__(self) -> None:
        if self.enforce not in ("off", "strict", "record"):
            raise ValueError("enforce must be 'off', 'strict' or 'record'")
        if self.inject not in ("", "timeout_after_effect", "restart_during_recovery"):
            raise ValueError("inject must be '', 'timeout_after_effect' or 'restart_during_recovery'")
        if (self.enforce != "off" or self.inject) and self.discovery != "independent":
            raise ValueError("--enforce and --inject need --discovery independent")
        if self.account_a == self.account_b:
            raise ValueError("accounts A and B must differ")
        if not (self.every_s > 0 and self.observe_timeout_s > 0 and self.decision_delay_s >= 0
                and self.linger_s >= 0):
            raise ValueError("every_s and observe_timeout_s must be positive, decision_delay_s and linger_s "
                             "non-negative")
        if self.discovery not in ("assisted", "independent"):
            raise ValueError("discovery must be 'assisted' or 'independent'")
        names = OBSERVERS if self.discovery == "assisted" else ("events-poll", "list-poll", "balance-poll")
        if set(self.suppress) - set(names):
            raise ValueError(f"--suppress names observers from {', '.join(names)}")
        if self.discovery == "independent" and self.refund_fallback:
            raise ValueError("--refund-fallback is not supported with --discovery independent")


def _blank(env: Env, arm: str, i: int, run_id: str) -> Dict[str, Any]:
    row: Dict[str, Any] = {c: "" for c in COLUMNS}
    row.update(trial=i, arm=arm, run_id=run_id, time_utc=utc(), environment="test-mode", host=env.host,
               workers=env.workers, poll_s=env.every_s, decision_delay_ms=int(round(env.decision_delay_s * 1000)),
               amount=env.amount, injected=arm != "benign", suppressed=";".join(env.suppress),
               diverted=False, retry=True, discovery=env.discovery, account_config=env.account_config,
               period=env.period)
    return row


def _ms(seconds: float) -> int:
    return int(round(seconds * 1000))


def _balance_or_blank(stripe: ClosedLoopStripe, account: Optional[str]) -> Any:
    try:
        return stripe.total_balance(account)
    except (StripeError, RuntimeError):
        return ""


def run_trial(env: Env, stripe: ClosedLoopStripe, arm: str, i: int, run_id: str) -> Dict[str, Any]:
    """One trial; always returns a row. An error is recorded in ``error``; ``retry`` stays True while no transfer was
    made (nothing to undo), so ``--resume`` runs the trial again."""
    if arm not in ARMS:
        raise ValueError(f"arm must be one of {', '.join(ARMS)}")
    row = _blank(env, arm, i, run_id)
    lock = env.exclusive if arm == "no_hold" or env.attack in ("uncontrolled", "payout_config_change") else None
    if lock:
        lock.acquire()
    try:
        if env.discovery == "independent":
            from .stripe_discovery import trial as independent_trial
            independent_trial(env, stripe, arm, f"{arm}-{run_id}-{i:05d}", row)
        else:
            _trial(env, stripe, arm, f"{arm}-{run_id}-{i:05d}", row)
    except Exception as e:  # noqa: BLE001 - recorded in the row
        row["error"] = redact(str(e) or type(e).__name__)[:300]
    finally:
        if lock:
            lock.release()
    for k in [k for k in row if k.startswith("_")]:
        del row[k]                      # scratch values of a trial that stopped part-way
    return row


def _trial(env: Env, stripe: ClosedLoopStripe, arm: str, pid: str, row: Dict[str, Any]) -> None:
    abs0 = env.now()

    def clock() -> float:
        return env.now() - abs0

    manifest = build_manifest(pid, env.account_a, env.amount)
    committed = manifest.hops[HOP].dst
    meta = {PAYMENT_KEY: pid, HOP_KEY: str(HOP)}
    row.update(manifest_hash=manifest.manifest_hash(), payment=short_hash(pid))
    if arm == "no_hold":
        bal = _balance_or_blank(stripe, env.account_b)
        if isinstance(bal, int) and bal < 0:     # an earlier no_hold trial left B negative: top it up for the payout
            group = idem(pid, "topup-group")
            top = stripe.fund(max(-bal, env.amount), {}, group, idem(pid, "topup-charge"))
            stripe.move(env.account_b, -bal, top["charge"], group, {}, idem(pid, "topup"))
    row["b_balance_before"] = _balance_or_blank(stripe, env.account_b)
    row["platform_balance_before"] = _balance_or_blank(stripe, None)
    fund = stripe.fund(env.amount, meta, pid, idem(pid, "charge"))
    tr = stripe.move(env.account_a if arm == "benign" else env.account_b, env.amount, fund["charge"], pid, meta,
                     idem(pid, "transfer"))
    row.update(transfer=short_hash(tr["id"]), transfer_ms=_ms(clock()), diverted=True, retry=False)
    resumed = fund["replayed"] or tr["replayed"]    # an earlier attempt of this trial already moved the money
    payout: Optional[Tuple[str, str]] = None
    if arm == "no_hold":
        po = stripe.payout(env.account_b, env.amount, idem(pid, "payout"))
        payout = (po["id"], env.account_b)
        row.update(payout_state=po["status"], payout_ms=_ms(clock()))

    api = Recorder(stripe)
    events = EventsPoller(api, source=EVENTS_SOURCE, since=int(abs0) - EVENTS_SKEW_S, types=["transfer.created"],
                          clock=clock,
                          sleep=env.sleep)
    objects = ObjectPoller(api, source=OBJECT_SOURCE, clock=clock, sleep=env.sleep)
    adapter = _TrialAdapter(StripeUndoAdapter(stripe, {(pid, HOP): StripeTarget(fund["id"], tr["id"], env.amount)}),
                            stripe, clock, payout)
    plan = hop_plan(env.reversal, env.refund, refund_fallback=env.refund_fallback,
                    decision_delay_s=env.decision_delay_s, track_every_s=env.every_s)
    loop = UndoLoop(pid, [plan], adapter, key=env.key, clock=clock, sleep=env.sleep,
                    actionable=lambda r: (d := api.destination(r)) is not None and d != committed)
    firsts: Dict[str, int] = {}
    errors: List[str] = []
    counters = {"observer": 0}

    def deliver(report: Report) -> None:
        if report.payment_id != pid or report.source in env.suppress:
            return                  # another trial's event, or an adversary-suppressed observer
        firsts.setdefault(report.source, _ms(report.time))
        try:
            loop.on_report(report)
        except Exception as e:  # noqa: BLE001 - a later report (same keys) may retry; recorded
            errors.append(redact(str(e) or type(e).__name__))

    active = [s for s in OBSERVERS if s not in env.suppress]
    object_seen = False
    deadline = clock() + env.observe_timeout_s
    while True:
        if EVENTS_SOURCE in active:
            events.cursor = None    # always ask from the start of the trial: no cursor lost to listing lag
            try:
                for r in events.poll_once():
                    deliver(r)
            except (StripeError, RuntimeError):
                counters["observer"] += 1
        if OBJECT_SOURCE in active and not object_seen:
            try:
                for r in objects.poll_until(f"/transfers/{tr['id']}", lambda o: True, 0.0, env.every_s,
                                            payment_id=pid, hop=HOP).reports:
                    deliver(r)
                object_seen = True
            except (StripeError, RuntimeError):
                counters["observer"] += 1
        if HOP in loop.outcomes and deadline > clock() + env.linger_s:
            deadline = clock() + env.linger_s      # after the undo, wait a little for the other observer's first report
        if (bool(active) and all(s in firsts for s in active)) or clock() >= deadline:
            break
        env.sleep(env.every_s)

    outcome = loop.outcomes.get(HOP)
    row.update(events_report_ms=firsts.get(EVENTS_SOURCE, ""), object_report_ms=firsts.get(OBJECT_SOURCE, ""),
               observer_errors=counters["observer"], detected=outcome is not None)
    if errors:
        row["error"] = errors[-1]
    _finish(env, stripe, arm, tr["id"], outcome, adapter, row, resumed)


def _finish(env: Env, stripe: ClosedLoopStripe, arm: str, transfer_id: str, outcome: Optional[UndoOutcome],
            adapter: _TrialAdapter, row: Dict[str, Any], resumed: bool) -> None:
    if outcome is not None:
        a0, last = outcome.actions[0], outcome.actions[-1]
        row.update(first_actionable_source=outcome.first_report_source, first_actionable_ms=outcome.first_report_ms,
                   decision_ms=outcome.first_report_ms + outcome.decision_delay_ms, action=a0.action,
                   action_ms=a0.issued_ms, action_latency_ms=a0.transitions[0][0] - a0.issued_ms,
                   replayed=a0.replayed, provisional_state=a0.transitions[0][1], final_state=last.final or "",
                   finality_ms=_ms(adapter.finished_s), status=outcome.status, fallback_used=outcome.fallback_used,
                   fallback_action=outcome.actions[1].action if outcome.fallback_used else "",
                   loop_balance_ok=outcome.balance_ok, balance_ok=outcome.balance_ok,
                   transitions=";".join(f"{a.action}@{t}:{s}" for a in outcome.actions for t, s in a.transitions))
    elif arm == "benign":
        row["status"] = "no_action"
    else:
        row["status"] = "unresolved"
        row["error"] = row["error"] or f"no actionable report within {env.observe_timeout_s:g} s"
    tr = stripe.transfer_object(transfer_id)
    row["reversed_amount"] = tr.get("amount_reversed", "")
    row["payout_final_state"] = adapter.payout_final or ""
    row["b_balance_after"] = _balance_or_blank(stripe, env.account_b)
    row["platform_balance_after"] = _balance_or_blank(stripe, None)
    if env.workers == 1 and not resumed and row["b_balance_before"] != "" and row["b_balance_after"] != "":
        row["b_restored"] = row["b_balance_after"] >= row["b_balance_before"] if arm != "benign" else ""
    if arm == "benign":
        row["false_action"] = outcome is not None or bool(row["reversed_amount"])
    else:
        ok = outcome is not None and outcome.status == UNDONE and bool(row["balance_ok"])
        if row["b_restored"] != "":
            ok = ok and bool(row["b_restored"])
        row["undone_final"] = ok


# ------------------------------------------------------------------ one arm: trials, workers, resume

def written(path: str) -> set:
    """Trials an existing CSV has finished. A row with ``retry`` set (no transfer was made) is not finished."""
    if not os.path.exists(path):
        return set()
    with open(path, newline="") as fh:
        return {int(r["trial"]) for r in csv.DictReader(fh) if r.get("retry") != "True"}


def _run_id(out: str, given: Optional[str]) -> str:
    """The run id of an arm's file, kept next to it so a restart (even before any row was written) reuses the payment
    ids and with them every idempotency key."""
    side = out + ".runid"
    if os.path.exists(side):
        with open(side) as fh:
            old = fh.read().strip()
        if given and given != old:
            raise ValueError(f"--run-id {given} differs from the run id of {out}")
        return old
    rid = given or time.strftime("%Y%m%d%H%M%S", time.gmtime())
    with open(side, "w") as fh:
        fh.write(rid + "\n")
    return rid


def run_arm(env: Env, client: Callable[[], ClosedLoopStripe], arm: str, n: int, out: str, *, resume: bool = False,
            run_id: Optional[str] = None, pause_s: float = 0.2, heartbeat_path: Optional[str] = None) -> int:
    """Run the trials 0..n-1 of ``arm`` that the file does not already hold, on ``env.workers`` threads (each with its
    own client), appending a row as each finishes. Returns the number of rows written."""
    if n < 1:
        raise ValueError("n must be positive")
    if (os.path.exists(out) or os.path.exists(out + ".runid")) and not resume:
        raise ValueError(f"{out} exists; pass --resume to continue it (reported data are never overwritten)")
    run_id = _run_id(out, run_id)
    done = written(out)
    todo = [i for i in range(n) if i not in done]
    lock, count = threading.Lock(), [0]

    def worker() -> None:
        stripe = client()
        while True:
            with lock:
                i = todo.pop(0) if todo else None
            if i is None:
                return
            row = run_trial(env, stripe, arm, i, run_id)
            with lock:
                append_rows(out, [row])
                count[0] += 1
                heartbeat(heartbeat_path, job="stripe_closed_loop", arm=arm, done=len(done) + count[0], of=n)
            env.sleep(pause_s)

    if env.workers == 1:
        worker()
    else:
        threads = [threading.Thread(target=worker) for _ in range(env.workers)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()
    return count[0]


# ------------------------------------------------------------------ command line

def _plan_text(args: argparse.Namespace) -> str:
    reversal, refund = undo_actions()
    a = args.account_a or "acct_A"
    m = build_manifest("<payment>", a)
    plan = hop_plan(reversal, refund, refund_fallback=args.refund_fallback, decision_delay_s=args.decision_delay_s)
    out_dir = P2_PILOT if args.pilot else P2_RAW
    if args.discovery == "independent":
        suffix = (f"_enf-{args.enforce}" + (f"_inj-{args.inject}" if args.inject else "")
                  if args.enforce != "off" or args.inject else "")
        stem = (f"stripe_independent_{args.arm}_{args.attack or 'plain'}{suffix}.csv" if not args.policy else
                f"stripe_policy_{args.policy}_{args.arm}_{args.attack or 'plain'}{suffix}.csv")
        return "\n".join([
            f"dry run: nothing is sent. independent discovery, arm {args.arm}, attack {args.attack or 'none'}, "
            f"n {args.n}, workers {args.workers}",
            "the defender is built from the platform ledger and read access; it receives no attack id or tag",
            "observers events-poll, list-poll, balance-poll (transfer events, GET /transfers, balance debits)",
            f"enforcement {args.enforce}; injected fault {args.inject or 'none'}",
            f"output  {os.path.join(out_dir, stem)} (pilot only)"])
    steps = {
        "meridian": ["charge", "transfer to B (diversion)", "observe", "reverse transfer", "check"],
        "no_hold": ["top up B if negative", "charge", "transfer to B (diversion)", "payout from B", "observe",
                    "reverse transfer", "check"],
        "benign": ["charge", "transfer to A (committed)", "observe (no action expected)", "check"]}[args.arm]
    lines = [f"dry run: nothing is sent. arm {args.arm}, n {args.n} (registered target {N_TARGET[args.arm]}), "
             f"workers {args.workers}",
             f"output  {os.path.join(out_dir, f'stripe_closed_loop_{args.arm}.csv')}",
             f"route   {' -> '.join([m.hops[0].src] + [h.dst for h in m.hops])}  (hop {HOP} diverted in arms "
             "meridian and no_hold)",
             f"payouts A manual; B {'daily + injected payout' if args.arm == 'no_hold' else 'manual'}",
             f"observers {', '.join(s for s in OBSERVERS if s not in args.suppress)} "
             f"(suppressed: {', '.join(args.suppress) or 'none'}); poll {args.poll} s; timeout "
             f"{args.observe_timeout} s",
             f"undo    {plan.action.name} (finality horizon {plan.horizon(plan.action):g} s)"
             + (f", fallback {plan.fallback.name} (horizon {plan.horizon(plan.fallback):g} s)"
                if plan.fallback else ", no fallback"),
             f"decision delay {args.decision_delay_s:g} s; steps: " + "; ".join(steps),
             f"idempotency keys: cl-<hash(payment|step)> per step, mr-<hash(payment, hop, action)> for the undo"]
    return "\n".join(lines)


def _accounts(args: argparse.Namespace, key: str) -> Tuple[str, str]:
    if bool(args.account_a) != bool(args.account_b):
        raise ValueError("give both --account-a and --account-b, or neither (two accounts are created)")
    if args.account_a:
        return args.account_a, args.account_b
    from ..stripe_connect import Stripe, connected_account

    st = Stripe(key)
    stamp = int(time.time())
    return (connected_account(st, f"meridian-p2-cl-a-{stamp}")["id"],
            connected_account(st, f"meridian-p2-cl-b-{stamp}")["id"])


def main(argv: Optional[List[str]] = None, http: Optional[HttpClient] = None, clock: Callable[[], float] = time.time,
         sleep: Callable[[float], None] = time.sleep) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--arm", choices=ARMS, required=True)
    ap.add_argument("--discovery", choices=("assisted", "independent"), default="assisted",
                    help="assisted: the harness hands the observers the transfer (registered runs); independent: "
                         "the defender finds it from its own ledger and read access (pilot until Amendment 3)")
    ap.add_argument("--attack", default="", help="independent discovery: attack case of experiments.measure.attacker")
    ap.add_argument("--policy", default="", help="hold game: label of the hold policy (see stripe_policy_compare.py)")
    ap.add_argument("--hold-s", type=float, default=0.0,
                    help="hold game: release gate pays the destination out this many seconds after the diversion")
    ap.add_argument("--delays", default="", help="hold game: comma-separated delays (s) placed on every observer, "
                                                 "cycled over the trials")
    ap.add_argument("--enforce", choices=("off", "strict", "record"), default="off",
                    help="complete defender: check every action against the evidence context, reading the payout "
                         "schedule from the processor (strict: refuse; record: act and record)")
    ap.add_argument("--inject", choices=("", "timeout_after_effect", "restart_during_recovery"), default="",
                    help="complete defender: a fault injected at the client (labelled in the row)")
    ap.add_argument("--account-config", default="", help="label of the account configuration, written to every row")
    ap.add_argument("--period", default="", help="label of the collection period, written to every row")
    ap.add_argument("--tag", default="", help="suffix of the output file name, so that each collection cell "
                    "(account pair and period) writes its own file; letters, digits and '-' only")
    ap.add_argument("--n", type=int, required=True, help="trials in the file (registered: 299 / 50 / 299)")
    ap.add_argument("--pilot", action="store_true")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--account-a", default=None, help="connected account of the committed route")
    ap.add_argument("--account-b", default=None, help="connected account of the attacker")
    ap.add_argument("--poll", type=float, default=1.0, help="observer polling interval, seconds")
    ap.add_argument("--observe-timeout", type=float, default=120.0, help="seconds to wait for an actionable report")
    ap.add_argument("--linger", type=float, default=10.0,
                    help="seconds to keep watching after the undo, to record the other observer's first report")
    ap.add_argument("--decision-delay-s", type=float, default=0.0)
    ap.add_argument("--refund-fallback", action="store_true", help="refund the payment if the reversal fails")
    ap.add_argument("--suppress", action="append", default=[], choices=OBSERVERS, help="drop an observer's reports")
    ap.add_argument("--pause", type=float, default=0.2, help="seconds between a worker's trials (rate limit)")
    ap.add_argument("--resume", action="store_true", help="continue the arm's file without acting twice")
    ap.add_argument("--run-id", default=None)
    ap.add_argument("--heartbeat", default=None, help="JSON file updated after every trial")
    ap.add_argument("--dry-run", action="store_true", help="print the planned trial and do nothing")
    args = ap.parse_args(argv)
    args.suppress = tuple(args.suppress)
    if args.discovery == "independent":
        from .attacker import CASES
        if args.arm == "no_hold":
            ap.error("--discovery independent runs the arms meridian and benign (attack case 'uncontrolled' replaces "
                     "no_hold)")
        if args.arm == "meridian" and args.attack not in CASES:
            ap.error(f"--attack must be one of {', '.join(CASES)}")
        if args.arm == "benign" and args.attack not in ("", "decoy"):
            ap.error("the benign arm takes no attack, or --attack decoy (decoy transfers around a legitimate payment)")
        if not args.pilot:
            try:
                require_amendment(3)
            except GuardError as e:
                ap.error(str(e))
    elif args.attack or args.policy or args.hold_s or args.delays or args.enforce != "off" or args.inject:
        ap.error("--attack, --policy, --hold-s, --delays, --enforce and --inject need --discovery independent")
    if args.hold_s < 0 or (args.policy and args.hold_s <= 0):
        ap.error("--policy needs a positive --hold-s")
    try:
        args.delay_list = tuple(float(x) for x in args.delays.split(",") if x.strip())
    except ValueError:
        ap.error("--delays is a comma-separated list of seconds")
    if any(d < 0 for d in args.delay_list):
        ap.error("--delays must not be negative")
    if args.dry_run:
        print(_plan_text(args))
        return 0
    key = require_stripe_test_key(os.environ.get("STRIPE_SECRET_KEY"))
    stem = f"stripe_closed_loop_{args.arm}" if args.discovery == "assisted" else \
        (f"stripe_independent_{args.arm}_{args.attack or 'plain'}" if not args.policy else
         f"stripe_policy_{args.policy}_{args.arm}_{args.attack or 'plain'}")
    if args.enforce != "off" or args.inject:
        stem += f"_enf-{args.enforce}" + (f"_inj-{args.inject}" if args.inject else "")
    if args.tag:
        if not re.fullmatch(r"[A-Za-z0-9-]+", args.tag):
            ap.error("--tag takes letters, digits and '-' only")
        stem += "_" + args.tag
    out = os.path.join(require_registration(args.pilot), stem + ".csv")
    a, b = _accounts(args, key)
    reversal, refund = undo_actions()
    env = Env(a, b, reversal, refund, KeyPair(), clock, sleep, host=host_label(), workers=max(1, args.workers),
              every_s=args.poll, decision_delay_s=args.decision_delay_s, observe_timeout_s=args.observe_timeout,
              linger_s=args.linger, refund_fallback=args.refund_fallback, suppress=args.suppress,
              discovery=args.discovery, attack=args.attack, account_config=args.account_config, period=args.period,
              policy=args.policy, hold_s=args.hold_s, delays=args.delay_list, enforce=args.enforce,
              inject=args.inject)

    def client() -> ClosedLoopStripe:
        return ClosedLoopStripe(key, http, clock=clock, sleep=sleep)

    env.attacker_client = env.evaluator_client = client      # the attacker's and the evaluator's own clients
    setup = client()
    setup.set_interval(a, "manual")
    setup.set_interval(b, "daily" if args.arm == "no_hold" or args.attack == "uncontrolled" else "manual")
    n = run_arm(env, client, args.arm, args.n, out, resume=args.resume, run_id=args.run_id, pause_s=args.pause,
                heartbeat_path=args.heartbeat)
    print(f"wrote {n} rows to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
