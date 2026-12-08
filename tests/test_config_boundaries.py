"""Configuration changes between certification, release and intervention (Paper 2, MERIDIAN-R, ``meridian-r/3``).

Each unsupported configuration is caught at the boundary it reaches: the release gate (certification -> release), the
enforcing adapter reading the processor's own configuration (release -> intervention), and the restart of a loop with an
unresolved action. A change that lands between a check and the action it covers is serialised for the platform's own
changes and detected, not prevented, for every other; the tests state which."""

import threading

import pytest

from meridian.core.keys import KeyPair
from meridian.rws import context as X
from meridian.rws import enforce as EF
from meridian.rws import respond as R
from meridian.rws.journal import Journal
from tests.test_context import ISSUERS, MANIFEST, NOW, ctx, make3, pol, snapshot
from tests.test_respond import PAY, REFUND, REVERSAL, Clock, report

LOOP_KEY = KeyPair.from_seed(b"boundary-loop")

# the seven configurations of the plan, as (execution policy changes, the reason the table gives)
CASES = {
    "shorter actual hold": (dict(hold_ms=60_000), "hold-shorter-than-evidence"),
    "no hold at all": (dict(hold_ms=None), "hold-shorter-than-evidence"),
    "missing fallback": (dict(fallback=None), "fallback-unavailable"),
    "different payout mode": (dict(payout_mode="automatic"), "payout-mode-mismatch"),
    "missing observer": (dict(observers=("platform_transfer_record",)), "observer-missing"),
    "amount outside the evidence": (dict(amount=100_001), "amount-out-of-range"),
    "currency outside the evidence": (dict(currency="EUR"), "currency-mismatch"),
    "shorter finality horizon": (dict(horizon_ms=1_000), "horizon-shorter-than-evidence"),
}
LIVE = {k: v for k, v in CASES.items() if k not in ("amount outside the evidence", "currency outside the evidence")}


# ------------------------------------------------------------------ certification -> release

@pytest.mark.parametrize("name", list(CASES))
def test_the_release_gate_refuses_each_unsupported_configuration(name):
    changes, reason = CASES[name]
    gate = EF.ReleaseGate(ISSUERS, snapshot=snapshot())
    cert = make3()
    assert gate.decide(cert, MANIFEST, NOW, {0: pol()}).allowed
    d = gate.decide(cert, MANIFEST, NOW, {0: pol(**changes)})
    assert not d.allowed and d.reasons == [f"context-incompatible:0:{reason}"]


def test_a_gate_that_is_off_records_what_it_would_have_refused():
    gate = EF.ReleaseGate(ISSUERS, enabled=False, snapshot=snapshot())
    d = gate.decide(make3(), MANIFEST, NOW, {0: pol(**CASES["missing fallback"][0])})
    assert d.allowed and d.would_block == ["context-incompatible:0:fallback-unavailable"]


def test_release_if_covered_reads_decides_and_releases_under_one_hold():
    gate, change = EF.ReleaseGate(ISSUERS, snapshot=snapshot()), EF.ChangeGate()
    calls = []
    d, out = gate.release_if_covered(make3(), MANIFEST, NOW, lambda: {0: pol()}, lambda: calls.append("released") or 7,
                                     change_gate=change)
    assert d.allowed and out == 7 and calls == ["released"]
    d, out = gate.release_if_covered(make3(), MANIFEST, NOW, lambda: {0: pol(payout_mode="automatic")},
                                     lambda: calls.append("released again"), change_gate=change)
    assert not d.allowed and out is None and calls == ["released"]      # a refused payment is not released
    # the platform cannot change its configuration while the release is running
    entered, proceed, order = threading.Event(), threading.Event(), []

    def slow_release():
        entered.set()
        proceed.wait(5)
        order.append("release")

    t = threading.Thread(target=lambda: gate.release_if_covered(make3(), MANIFEST, NOW, lambda: {0: pol()}, slow_release,
                                                                change_gate=change))
    t.start()
    assert entered.wait(5)
    changer = threading.Thread(target=lambda: (change.changing().__enter__(), order.append("change")))
    changer.start()
    changer.join(0.2)
    assert order == [] and changer.is_alive()                   # the change waits for the release
    proceed.set()
    t.join(5)
    changer.join(5)
    assert order == ["release", "change"]


# ------------------------------------------------------------------ release -> intervention

class Processor:
    """A processor that reports its own configuration (the values the platform's declaration may no longer match)."""

    def __init__(self, **live):
        self.live, self.sent, self.token = dict(live), [], 0
        self.on_act = None

    def act(self, action, payment_id, hop, key):
        self.sent.append((action, key))
        if self.on_act:
            self.on_act(self)
        return R.ActResult("ref:1", "reversed")

    def state(self, ref):
        return "reversed"

    def balance_ok(self, payment_id, hop):
        return True

    def live_config(self, payment_id, hop):
        return dict(self.live)

    def config_token(self, payment_id, hop):
        return self.token


def adapter(inner, declared=None, **kw):
    declared = declared or pol()
    return EF.EnforcingAdapter(inner, {("p", 0): ctx()}, lambda p, h: declared, **kw)


@pytest.mark.parametrize("name", list(LIVE))
def test_the_processors_own_configuration_overrides_a_declaration_that_still_looks_covered(name):
    changes, reason = LIVE[name]
    inner = Processor(**{k: v for k, v in changes.items()})
    adp = adapter(inner)                                       # the declared policy is the covered one
    with pytest.raises(EF.ContextViolation) as e:
        adp.act("transfer_reversal", "p", 0, "k1")
    assert e.value.reasons == [reason] and inner.sent == []     # nothing was sent
    inner.live = {}                                              # the processor is back to what was certified
    assert adp.act("transfer_reversal", "p", 0, "k2").status == "reversed" and len(inner.sent) == 1
    assert adp.races == [] and [v[3] for v in adp.violations] == [[reason]]


@pytest.mark.parametrize("name,changes", [("amount", dict(amount=100_001)), ("currency", dict(currency="EUR"))])
def test_a_payment_outside_the_evidence_context_is_refused_at_intervention(name, changes):
    inner = Processor()
    adp = adapter(inner, declared=pol(**changes))
    with pytest.raises(EF.ContextViolation) as e:
        adp.act("transfer_reversal", "p", 0, "k")
    assert e.value.reasons == [{"amount": "amount-out-of-range", "currency": "currency-mismatch"}[name]]
    assert inner.sent == []


def test_a_configuration_that_changes_after_release_is_refused_at_the_next_action():
    gate = EF.ReleaseGate(ISSUERS, snapshot=snapshot())
    inner = Processor()
    adp = adapter(inner)
    assert gate.decide(make3(), MANIFEST, NOW, {0: pol()}).allowed         # covered at release
    inner.live["payout_mode"] = "automatic"                                  # the rail changes after the funds are released
    with pytest.raises(EF.ContextViolation) as e:
        adp.act("transfer_reversal", "p", 0, "k")
    assert e.value.reasons == ["payout-mode-mismatch"] and inner.sent == []


def test_a_live_configuration_with_an_unknown_field_is_an_error_not_a_pass():
    inner = Processor(payout_schedule="daily")
    with pytest.raises(ValueError, match="unknown fields"):
        adapter(inner).act("transfer_reversal", "p", 0, "k")
    assert inner.sent == []


def test_a_live_configuration_can_only_make_the_policy_weaker_than_declared_never_stronger_than_certified():
    inner = Processor(hold_ms=600_000, observers=("platform_transfer_record", "psp_transfer_webhook", "extra"))
    assert adapter(inner).act("transfer_reversal", "p", 0, "k").status == "reversed"       # a stronger one is covered


# ------------------------------------------------------------------ during the intervention

def test_a_change_that_lands_under_an_action_is_recorded_not_prevented():
    inner = Processor()
    inner.on_act = lambda p: p.live.update(payout_mode="automatic")         # an outside change, after the read
    adp = adapter(inner)
    assert adp.act("transfer_reversal", "p", 0, "k").status == "reversed"    # the check passed and the action was taken
    assert adp.violations == [] and adp.races == [("p", 0, "transfer_reversal", ["payout-mode-mismatch"])]
    assert adp.unstable("p", 0) and not adp.unstable("p", 1)


def test_a_change_that_was_undone_again_is_seen_through_the_token():
    inner = Processor()

    def flip(p):
        p.live["payout_mode"] = "automatic"
        p.token += 1
        p.live.clear()
        p.token += 1

    inner.on_act = flip
    adp = adapter(inner)
    adp.act("transfer_reversal", "p", 0, "k")
    assert adp.races == [("p", 0, "transfer_reversal", ["configuration-changed-during-action"])]
    quiet = adapter(Processor(), verify_after=False)
    quiet._inner.on_act = flip
    quiet.act("transfer_reversal", "p", 0, "k")
    assert quiet.races == []                                                  # the re-read can be switched off


def test_the_platforms_own_change_waits_for_an_action_and_an_action_waits_for_a_change():
    inner = Processor()
    inside, proceed, order = threading.Event(), threading.Event(), []

    def slow(p):
        inside.set()
        proceed.wait(5)
        order.append("action-done")

    inner.on_act = slow
    adp = adapter(inner)
    t = threading.Thread(target=lambda: adp.act("transfer_reversal", "p", 0, "k"))
    t.start()
    assert inside.wait(5)

    def change():
        with adp.change_gate.changing():
            order.append("changed")

    c = threading.Thread(target=change)
    c.start()
    c.join(0.2)
    assert c.is_alive() and order == []                       # a change waits for the action it would race
    proceed.set()
    t.join(5)
    c.join(5)
    assert order == ["action-done", "changed"]
    # and the other way round: while a change is in progress no action starts
    started, release, log = threading.Event(), threading.Event(), []

    def hold_change():
        with adp.change_gate.changing():
            started.set()
            release.wait(5)
            log.append("change-ends")

    h = threading.Thread(target=hold_change)
    h.start()
    assert started.wait(5)
    inner.on_act = None
    a = threading.Thread(target=lambda: (adp.act("transfer_reversal", "p", 0, "k2"), log.append("acted")))
    a.start()
    a.join(0.2)
    assert a.is_alive() and log == []
    release.set()
    h.join(5)
    a.join(5)
    assert log == ["change-ends", "acted"]


# ------------------------------------------------------------------ restart with an unresolved action

PLAN = R.HopPlan(1, REVERSAL, REFUND, decision_delay_s=0.0, observers=("webhook", "events"), amount_minor=1000)
SCRIPTS = {"transfer_reversal": R.Script("reversed", returned=("reversed",), back_minor=1000),
           "refund": R.Script("pending", ((3.0, "succeeded"),), returned=("succeeded",), back_minor=1000)}


class Crash(BaseException):
    pass


class DiesBeforeActing(R.SimulatedAdapter):
    """The process dies with the request not yet delivered: the processor holds nothing under the key."""

    died = False

    def act(self, action, payment_id, hop, key):
        if not self.died:
            self.died = True
            raise Crash("died")
        return super().act(action, payment_id, hop, key)


def enforced_loop(sim, clock, path):
    adp = EF.EnforcingAdapter(sim, {(PAY, 1): ctx()}, lambda p, h: pol())
    return R.UndoLoop(PAY, [PLAN], adp, key=LOOP_KEY, clock=clock, sleep=clock.sleep,
                      journal=Journal(str(path), fsync=False)), adp


def test_a_restart_into_a_changed_configuration_refuses_to_resend_and_resumes_when_it_is_restored(tmp_path):
    clock = Clock()
    sim = DiesBeforeActing(clock, SCRIPTS)
    loop, _ = enforced_loop(sim, clock, tmp_path / "j.jsonl")
    with pytest.raises(Crash):
        loop.on_report(report(1.0))
    assert sim.acted == []                                       # the intent is journalled, nothing reached the processor
    clock.sleep(30.0)
    sim.mode = "automatic"                                       # the configuration changed while the process was down
    loop2, adp2 = enforced_loop(sim, clock, tmp_path / "j.jsonl")
    with pytest.raises(EF.ContextViolation) as e:
        loop2.on_report(report(1.0))
    assert e.value.reasons == ["payout-mode-mismatch"] and sim.acted == [] and loop2.outcomes == {}
    sim.mode = "manual"
    out = loop2.on_report(report(1.0))
    assert out.status == R.UNDONE and len(sim.acted) == 1       # resumed once; the action was taken exactly once
    assert adp2.races == []


def test_a_restart_that_finds_the_action_on_record_sends_nothing_even_if_the_configuration_changed(tmp_path):
    clock = Clock()
    sim = R.SimulatedAdapter(clock, SCRIPTS)
    first = R.SimulatedAdapter.act

    class AfterEffect(R.SimulatedAdapter):
        crashed = False

        def act(self, *a):
            res = first(self, *a)
            if not self.crashed:
                self.crashed = True
                raise Crash("died after the processor acted")
            return res

    sim = AfterEffect(clock, SCRIPTS)
    loop, _ = enforced_loop(sim, clock, tmp_path / "j.jsonl")
    with pytest.raises(Crash):
        loop.on_report(report(1.0))
    assert len(sim.acted) == 1
    clock.sleep(10.0)
    sim.mode = "automatic"                                       # changed while down: the funds are already being returned
    loop2, adp = enforced_loop(sim, clock, tmp_path / "j.jsonl")
    out = loop2.on_report(report(1.0))
    assert out.status == R.UNDONE and len(sim.acted) == 1       # reconciled from the processor's record, not re-sent
    assert adp.violations == []                                  # reading an action on record is never refused
