"""The undo loop under faults: journal and restart, reconcile before retry, partial reversals, ablation switches."""

import pytest

from meridian.core.keys import KeyPair
from meridian.rws import respond as R
from meridian.rws.journal import Journal
from meridian.rws.observers import Report
from tests.test_respond import PAY, REFUND, REVERSAL, Clock, report

KEY = KeyPair.from_seed(b"verifier")


class Crash(BaseException):
    pass


class Flaky(R.SimulatedAdapter):
    """Acts, then fails the call: the processor has done it, the caller does not know."""

    def __init__(self, clock, scripts, *, after_effect=1, crash=False, lookup=True):
        super().__init__(clock, scripts)
        self.after_effect, self.crash, self.requests = after_effect, crash, 0
        if not lookup:
            self.lookup = None

    def act(self, action, payment_id, hop, key):
        self.requests += 1
        res = super().act(action, payment_id, hop, key)
        if self.after_effect > 0 and not res.replayed:
            self.after_effect -= 1
            raise Crash("died") if self.crash else TimeoutError("timed out")
        return res


def make(adapter, clock, plan, tmp_path=None, **kw):
    journal = Journal(str(tmp_path / "j.jsonl"), fsync=False) if tmp_path is not None else None
    return R.UndoLoop(PAY, [plan], adapter, key=KEY, clock=clock, sleep=clock.sleep, journal=journal, **kw), journal


PLAN = R.HopPlan(1, REVERSAL, REFUND, decision_delay_s=0.0, observers=("webhook", "events"), amount_minor=1000)
OK = {"transfer_reversal": R.Script("reversed", returned=("reversed",), back_minor=1000),
      "refund": R.Script("pending", ((3.0, "succeeded"),), returned=("succeeded",), back_minor=1000)}


# ------------------------------------------------------------------ reconcile before retry

def test_a_timeout_after_the_processor_acted_is_reconciled_not_repeated(tmp_path):
    clock = Clock()
    adapter = Flaky(clock, OK)
    loop, j = make(adapter, clock, PLAN, tmp_path, retries=2)
    out = loop.on_report(report(1.0))
    assert out.status == R.UNDONE and len(adapter.acted) == 1 and adapter.requests == 1
    assert out.actions[0].replayed is True                      # the action was found, not issued again
    assert loop.errors == [(1, "transfer_reversal", "TimeoutError")]
    assert [r["kind"] for r in j.records()] == ["intent", "error", "result", "outcome"]


def test_without_lookup_the_retry_uses_the_same_key_and_the_processor_replays(tmp_path):
    clock = Clock()
    adapter = Flaky(clock, OK, lookup=False)
    loop, _ = make(adapter, clock, PLAN, tmp_path, retries=2)
    out = loop.on_report(report(1.0))
    assert out.status == R.UNDONE and len(adapter.acted) == 1 and adapter.requests == 2
    keys = {c[3] for c in adapter.calls}
    assert len(keys) == 1


def test_without_retries_the_error_reaches_the_caller_and_the_next_report_reconciles(tmp_path):
    clock = Clock()
    adapter = Flaky(clock, OK)
    loop, _ = make(adapter, clock, PLAN, tmp_path)               # retries = 0, as before this change
    with pytest.raises(TimeoutError):
        loop.on_report(report(1.0))
    assert loop.outcomes == {}
    out = loop.on_report(report(2.0, source="events"))
    assert out.status == R.UNDONE and len(adapter.acted) == 1


def test_a_persistent_error_exhausts_the_retries_and_is_raised(tmp_path):
    clock = Clock()

    class Down(R.SimulatedAdapter):
        def act(self, *a):
            raise ConnectionError("down")

    loop, j = make(Down(clock, OK), clock, PLAN, tmp_path, retries=2, backoff_s=1.0)
    with pytest.raises(ConnectionError):
        loop.on_report(report(1.0))
    assert len(loop.errors) == 3 and clock.t >= 1.0 + 1.0 + 2.0   # backoff 1 s then 2 s
    assert loop.outcomes == {} and j.records("outcome") == []


# ------------------------------------------------------------------ restart

def test_a_restarted_loop_reconciles_the_request_on_record_and_does_not_act_twice(tmp_path):
    clock = Clock()
    adapter = Flaky(clock, OK, crash=True)
    loop, j = make(adapter, clock, PLAN, tmp_path)
    with pytest.raises(Crash):
        loop.on_report(report(1.0))
    j.close()
    clock.sleep(10.0)
    loop2, j2 = make(adapter, clock, PLAN, tmp_path)             # a new process on the same journal
    out = loop2.on_report(report(1.0))
    assert out.status == R.UNDONE and len(adapter.acted) == 1
    assert out.actions[0].issued_ms == 1000                       # the horizon runs from the original request
    assert R.verify_outcome(loop2.signed[1], KEY.public)
    # and a second restart finds the finished hop and does nothing
    j2.close()
    loop3, j3 = make(adapter, clock, PLAN, tmp_path)
    assert loop3.on_report(report(1.0)) is None and loop3.signed[1] == loop2.signed[1]
    assert len(adapter.acted) == 1 and j3.records("outcome").__len__() == 1


def test_a_restart_after_the_result_but_before_the_outcome_does_not_ask_again(tmp_path):
    clock = Clock()
    adapter = R.SimulatedAdapter(clock, OK)
    loop, j = make(adapter, clock, PLAN, tmp_path)
    loop.on_report(report(1.0))
    kept = [r for r in j.records() if r["kind"] != "outcome"]
    j.close()
    p = tmp_path / "j2.jsonl"
    with Journal(str(p), fsync=False) as j2:                      # the journal as it was before the outcome record
        for r in kept:
            j2.append(r["kind"], r["payment"], r["hop"], **{k: v for k, v in r.items()
                                                           if k not in ("v", "kind", "payment", "hop", "seq", "prev")})
    clock2 = Clock(50.0)
    adapter2 = R.SimulatedAdapter(clock2, OK)
    loop2 = R.UndoLoop(PAY, [PLAN], adapter2, key=KEY, clock=clock2, sleep=clock2.sleep,
                       journal=Journal(str(p), fsync=False))
    out = loop2.on_report(report(1.0))
    assert out.status == R.UNDONE and adapter2.calls == []


# ------------------------------------------------------------------ partial reversals and outcome versions

def test_a_partial_reversal_is_partial_with_its_residual_and_signs_as_version_2():
    clock = Clock()
    scripts = dict(OK, transfer_reversal=R.Script("reversed", returned=("reversed",), back_minor=400))
    loop, _ = make(R.SimulatedAdapter(clock, scripts), clock, PLAN)
    out = loop.on_report(report(1.0))
    assert out.status == R.PARTIAL and (out.recovered_minor, out.residual_minor, out.amount_minor) == (400, 600, 1000)
    body = loop.signed[1]["body"]
    assert body["v"] == R.OUTCOME_VERSION_2 and body["residual_minor"] == 600 and body["status"] == "partial"
    assert R.verify_outcome(loop.signed[1], KEY.public)
    tampered = {**loop.signed[1], "body": {**body, "residual_minor": 0}}
    assert not R.verify_outcome(tampered, KEY.public)


def test_a_full_reversal_with_amounts_is_undone_with_zero_residual():
    clock = Clock()
    loop, _ = make(R.SimulatedAdapter(clock, OK), clock, PLAN)
    out = loop.on_report(report(1.0))
    assert out.status == R.UNDONE and out.residual_minor == 0 and out.recovered_minor == 1000


def test_outcomes_without_amounts_are_version_1_and_unchanged():
    clock = Clock()
    plan = R.HopPlan(1, REVERSAL, REFUND, observers=("webhook",))
    loop, _ = make(R.SimulatedAdapter(clock, OK), clock, plan)
    loop.on_report(report(1.0))
    body = loop.signed[1]["body"]
    assert body["v"] == R.OUTCOME_VERSION and set(body) == {
        "v", "payment_id", "hop", "first_report", "decision_delay_ms", "actions", "fallback_used", "status",
        "balance_ok"}
    assert R.verify_outcome(loop.signed[1], KEY.public)
    assert not R.verify_outcome({**loop.signed[1], "body": {**body, "v": "meridian-r/undo-outcome/9"}}, KEY.public)


def test_amounts_are_validated():
    with pytest.raises(ValueError):
        R.HopPlan(1, REVERSAL, amount_minor=0)
    with pytest.raises(ValueError):
        R.HopPlan(1, REVERSAL, amount_minor=True)


# ------------------------------------------------------------------ ablation switches

def test_without_finality_tracking_a_provisional_success_counts_and_the_later_failure_is_missed():
    scripts = {"refund": R.Script("succeeded", ((100.0, "failed"),), returned=("succeeded",), back_minor=1000),
               "transfer_reversal": R.Script("reversed", returned=("reversed",), back_minor=1000)}
    plan = R.HopPlan(1, REFUND, REVERSAL, observers=("webhook",), horizon_s=130.0)
    for tracking, expect in ((True, R.UNDONE), (False, R.UNDONE)):
        clock = Clock()
        adapter = R.SimulatedAdapter(clock, scripts)
        loop, _ = make(adapter, clock, plan, finality_tracking=tracking)
        out = loop.on_report(report(1.0))
        clock.sleep(1000)
        funds = sum(1 for r in adapter._taken[(PAY, 1)] if adapter.state(r) in scripts[adapter._issued[r][1]].returned)
        assert out.status == expect
        assert (funds == 1) == tracking                # the claim holds only when the failure was followed
        assert out.fallback_used == tracking


def test_without_the_fallback_a_refused_action_is_not_undone():
    scripts = {"transfer_reversal": R.Script("refused", returned=("reversed",)), "refund": OK["refund"]}
    for enabled, expect in ((True, R.UNDONE), (False, R.NOT_UNDONE)):
        clock = Clock()
        loop, _ = make(R.SimulatedAdapter(clock, scripts), clock, PLAN, fallback_enabled=enabled)
        assert loop.on_report(report(1.0)).status == expect


# ------------------------------------------------------------------ review regressions

class DiesBeforeActing(R.SimulatedAdapter):
    """The first request dies before the processor has done anything (the request never arrived)."""

    def __init__(self, clock, scripts):
        super().__init__(clock, scripts)
        self.dead = True

    def act(self, action, payment_id, hop, key):
        if self.dead:
            self.dead = False
            raise Crash("died before the request left")
        return super().act(action, payment_id, hop, key)


def test_the_finality_horizon_restarts_when_the_processor_held_nothing_under_the_key(tmp_path):
    refund_plan = R.HopPlan(1, REFUND, None, observers=("webhook",), amount_minor=1000)
    scripts = {"refund": R.Script("pending", ((100.0, "failed"),), returned=("succeeded",), back_minor=1000)}
    clock = Clock()
    adapter = DiesBeforeActing(clock, scripts)
    loop, j = make(adapter, clock, refund_plan, tmp_path)
    with pytest.raises(Crash):
        loop.on_report(report(1.0))
    j.close()
    clock.sleep(60.0)                                              # the restart: nothing is held under the key
    loop2, _ = make(adapter, clock, refund_plan, tmp_path)
    out = loop2.on_report(report(1.0))
    assert len(adapter.acted) == 1 and out.actions[0].replayed is False
    assert out.actions[0].issued_ms == 61_000                       # the horizon runs from the request that took effect
    assert out.status == R.NOT_UNDONE                              # the refund that failed at +100 s is seen


class Refuses(R.SimulatedAdapter):
    def act(self, action, payment_id, hop, key):
        from meridian.rws.enforce import ContextViolation
        self.calls.append((action, payment_id, hop, key, self._clock()))
        raise ContextViolation(payment_id, hop, ["context-incompatible:hold"])


def test_a_context_refusal_is_not_retried_and_does_not_back_off(tmp_path):
    from meridian.rws.enforce import ContextViolation
    clock = Clock()
    adapter = Refuses(clock, OK)
    loop, _ = make(adapter, clock, PLAN, tmp_path, retries=3, backoff_s=5.0)
    with pytest.raises(ContextViolation):
        loop.on_report(report(1.0))
    assert len(adapter.calls) == 1 and len(loop.errors) == 1
    assert clock.t == 1.0                                           # the report time only: no backoff sleep
