"""The undo loop (Paper 2, T3(a) and Lemma F) on a deterministic adapter and a simulated clock: evidence-triggered
timing, idempotency, finality tracking, the fallback, the signed outcome and the decision log."""

import json

import pytest

from meridian.core.decision_log import DecisionLog
from meridian.core.keys import ES256, KeyPair
from meridian.rws import respond as R
from meridian.rws.actions import Action
from meridian.rws.observers import Report
from meridian.rws.routeplan import adaptive_suppression, first_report_action

# the refund state machine of config/atlas.yaml (card): succeeded is provisional
REFUND = Action("refund", "card", True, None, ("pending", "requires_action", "succeeded"), ("failed", "canceled"),
                ("succeeded",), 140.0, "transfer_reversal")
REVERSAL = Action("transfer_reversal", "card", True, None, (), ("reversed", "refused"), ("reversed",), 0.0)
PAY = "pay_1"


class Clock:
    def __init__(self, t=0.0):
        self.t = t

    def __call__(self):
        return self.t

    def sleep(self, dt):
        assert dt >= 0
        self.t += dt


SYNC_OK = R.Script("succeeded", returned=("succeeded", "reversed"))
ASYNC_FAIL = R.Script("succeeded", ((130.0, "failed"),), returned=("succeeded",))
ASYNC_OK = R.Script("pending", ((124.5, "succeeded"),), returned=("succeeded",))
REVERSED = R.Script("reversed", returned=("reversed",))
STUCK = R.Script("pending")


def setup(scripts, plan=None, clock=None, **kw):
    clock = clock or Clock()
    adapter = R.SimulatedAdapter(clock, scripts)
    plan = plan or R.HopPlan(1, REFUND, REVERSAL, decision_delay_s=2.0, observers=("webhook", "events"),
                             track_every_s=1.0)
    loop = R.UndoLoop(PAY, [plan], adapter, key=KeyPair.from_seed(b"verifier"), clock=clock, sleep=clock.sleep, **kw)
    return loop, adapter, clock


def report(t, source="webhook", hop=1, payment=PAY, kind="transfer.created"):
    return Report(t, source, payment, kind, {"hop": hop})


# ------------------------------------------------------------------ T3(a): evidence-triggered

def test_no_action_without_a_report():
    loop, adapter, clock = setup({"refund": SYNC_OK})
    clock.sleep(10_000)
    assert adapter.calls == [] and loop.outcomes == {}


@pytest.mark.parametrize("rep", [
    report(1.0, payment="pay_other"),                        # another payment
    report(1.0, hop=0),                                      # a hop with no plan
    report(1.0, source="attacker"),                          # not one of the hop's observers
    Report(1.0, "webhook", PAY, "transfer.created", {}),     # names no hop
    Report(1.0, "webhook", PAY, "transfer.created", {"hop": True}),
])
def test_irrelevant_reports_do_not_act(rep):
    loop, adapter, _ = setup({"refund": SYNC_OK})
    assert loop.on_report(rep) is None and adapter.calls == []


def test_actionable_filter_can_hold_back_benign_reports():
    loop, adapter, _ = setup({"refund": SYNC_OK}, actionable=lambda r: r.kind == "transfer.created")
    assert loop.on_report(report(1.0, kind="charge.succeeded")) is None and adapter.calls == []
    assert loop.on_report(report(1.0)) is not None and len(adapter.acted) == 1


def test_acts_at_first_report_plus_decision_delay_and_never_before():
    loop, adapter, clock = setup({"refund": SYNC_OK})
    out = loop.on_report(report(5.0))
    assert adapter.acted[0][3] == 7.0                                    # 5 s report + 2 s decision delay
    assert out.first_report_ms == 5000 and out.decision_delay_ms == 2000 and out.actions[0].issued_ms == 7000
    # a report already older than its delay is acted on at once, never in the past
    loop, adapter, clock = setup({"refund": SYNC_OK}, clock=Clock(100.0))
    loop.on_report(report(5.0))
    assert adapter.acted[0][3] == 100.0


def test_suppressed_observers_cannot_make_the_loop_act():
    times = [5.0, 7.0, 9.0]
    names = ["webhook", "events", "poll"]
    plan = R.HopPlan(1, REFUND, REVERSAL, decision_delay_s=2.0, observers=tuple(names))
    for f in (0, 1, 2):
        suppressed = adaptive_suppression(times, f)
        loop, adapter, _ = setup({"refund": SYNC_OK}, plan=plan)
        for i, t in enumerate(times):
            if i not in suppressed:                                       # the adversary drops these reports
                loop.on_report(report(t, source=names[i]))
        assert adapter.acted[0][3] == first_report_action(times, suppressed, 2.0)
    loop, adapter, clock = setup({"refund": SYNC_OK}, plan=plan)
    assert first_report_action(times, adaptive_suppression(times, 3), 2.0) == float("inf")
    clock.sleep(10_000)                                                   # all three suppressed: no report, no act
    assert adapter.calls == []


# ------------------------------------------------------------------ idempotency

def test_idempotency_key_is_derived_from_payment_hop_and_action():
    k = R.idempotency_key(PAY, 1, "refund")
    assert k == R.idempotency_key(PAY, 1, "refund") and k.startswith("mr-")
    assert len({k, R.idempotency_key(PAY, 2, "refund"), R.idempotency_key(PAY, 1, "transfer_reversal"),
                R.idempotency_key("pay_2", 1, "refund")}) == 4


def test_repeated_and_parallel_reports_act_once():
    loop, adapter, _ = setup({"refund": SYNC_OK})
    first = loop.on_report(report(5.0))
    assert loop.on_report(report(5.0)) is None and loop.on_report(report(6.0, source="events")) is None
    assert len(adapter.calls) == 1 and len(adapter.acted) == 1 and loop.outcomes[1] is first


def test_restarted_loop_reaches_the_adapter_with_the_same_key_and_does_not_act_twice():
    clock = Clock()
    adapter = R.SimulatedAdapter(clock, {"refund": SYNC_OK})
    plan = R.HopPlan(1, REFUND, None, observers=None)
    outs = []
    for _ in range(2):                                                    # the second loop is a restarted process
        loop = R.UndoLoop(PAY, [plan], adapter, key=KeyPair.from_seed(b"v"), clock=clock, sleep=clock.sleep)
        outs.append(loop.on_report(report(0.0)))
    assert len(adapter.calls) == 2 and len(adapter.acted) == 1
    assert adapter.calls[0][3] == adapter.calls[1][3] == R.idempotency_key(PAY, 1, "refund")
    assert [o.actions[0].replayed for o in outs] == [False, True]


def test_a_failed_call_releases_the_hop_so_a_later_report_can_retry():
    clock = Clock()

    class Flaky(R.SimulatedAdapter):
        n = 0

        def act(self, *a):
            Flaky.n += 1
            if Flaky.n == 1:
                raise ConnectionError("down")
            return super().act(*a)

    adapter = Flaky(clock, {"refund": SYNC_OK})
    loop = R.UndoLoop(PAY, [R.HopPlan(1, REFUND)], adapter, key=KeyPair.from_seed(b"v"), clock=clock,
                      sleep=clock.sleep)
    with pytest.raises(ConnectionError):
        loop.on_report(report(0.0))
    assert loop.outcomes == {} and loop.on_report(report(1.0)).status == "undone"
    assert len(adapter.acted) == 1


# ------------------------------------------------------------------ Lemma F: finality and fallback

def test_provisional_success_counts_only_at_the_finality_horizon():
    loop, adapter, clock = setup({"refund": SYNC_OK})
    out = loop.on_report(report(0.0))
    rec = out.actions[0]
    assert rec.provisional_success and rec.final == "succeeded" and rec.result == "succeeded"
    assert out.status == "undone" and not out.fallback_used and out.balance_ok
    assert clock.t >= 2.0 + REFUND.finality_horizon_s                    # it waited out the horizon


def test_provisional_success_then_failure_triggers_the_fallback_exactly_once():
    loop, adapter, clock = setup({"refund": ASYNC_FAIL, "transfer_reversal": REVERSED})
    out = loop.on_report(report(0.0))
    refund, reversal = out.actions
    assert refund.provisional_success and refund.transitions[0][1] == "succeeded"
    assert [s for _, s in refund.transitions] == ["succeeded", "failed"]
    assert refund.final == "failed" and refund.result == "failed"        # reported success is not an undo
    assert reversal.action == "transfer_reversal" and reversal.final == "reversed" and reversal.result == "succeeded"
    assert out.fallback_used and out.status == "undone" and out.balance_ok
    assert [a[0] for a in adapter.acted] == ["refund", "transfer_reversal"]
    assert refund.idempotency_key != reversal.idempotency_key
    # repeated reports afterwards do nothing
    loop.on_report(report(300.0))
    loop.on_report(report(301.0, source="events"))
    assert len(adapter.acted) == 2


def test_fallback_that_also_fails_is_not_undone_and_acts_no_third_time():
    loop, adapter, _ = setup({"refund": ASYNC_FAIL, "transfer_reversal": R.Script("refused")})
    out = loop.on_report(report(0.0))
    assert out.fallback_used and out.status == "not_undone" and not out.balance_ok
    assert [a.result for a in out.actions] == ["failed", "failed"] and len(adapter.acted) == 2


def test_final_failure_without_a_fallback_is_recorded_as_not_undone():
    plan = R.HopPlan(1, REFUND, None, observers=None)
    loop, adapter, _ = setup({"refund": R.Script("pending", ((3.0, "failed"),))}, plan=plan)
    out = loop.on_report(report(0.0))
    assert out.status == "not_undone" and not out.fallback_used and not out.balance_ok
    assert len(out.actions) == 1 and out.actions[0].final == "failed" and len(adapter.acted) == 1


def test_timeout_before_finality_is_unresolved_and_triggers_no_fallback():
    loop, adapter, clock = setup({"refund": STUCK, "transfer_reversal": REVERSED})
    out = loop.on_report(report(0.0))
    rec = out.actions[0]
    assert out.status == "unresolved" and rec.result == "unresolved" and rec.final is None
    assert not out.fallback_used and len(adapter.acted) == 1             # unknown outcome: a second could double-refund
    assert clock.t == pytest.approx(2.0 + REFUND.finality_horizon_s)


def test_async_success_refund_passes_through_pending():
    loop, _, _ = setup({"refund": ASYNC_OK})
    out = loop.on_report(report(0.0))
    rec = out.actions[0]
    assert not rec.provisional_success and [s for _, s in rec.transitions] == ["pending", "succeeded"]
    assert rec.final == "succeeded" and out.status == "undone"


def test_horizon_override_decides_what_counts_as_final():
    # too short a horizon (Lemma F (iii)): the later failure is never seen and the refund counts as undone
    short = R.HopPlan(1, REFUND, REVERSAL, horizon_s=100.0, observers=None)
    out = setup({"refund": ASYNC_FAIL, "transfer_reversal": REVERSED}, plan=short)[0].on_report(report(0.0))
    assert out.status == "undone" and not out.fallback_used
    # a pending refund that needs longer than the horizon is unresolved
    out = setup({"refund": ASYNC_OK}, plan=R.HopPlan(1, REFUND, None, horizon_s=60.0))[0].on_report(report(0.0))
    assert out.status == "unresolved"


def test_action_without_a_horizon_is_checked_once():
    plan = R.HopPlan(1, REVERSAL, None)
    loop, _, clock = setup({"transfer_reversal": REVERSED}, plan=plan)
    out = loop.on_report(report(0.0))
    assert out.status == "undone" and out.actions[0].final == "reversed" and clock.t == 0.0


def test_unknown_state_is_recorded_and_ends_unresolved_not_as_a_crash():
    loop, _, _ = setup({"refund": R.Script("requires_review")}, plan=R.HopPlan(1, REFUND, None, horizon_s=3.0))
    out = loop.on_report(report(0.0))
    assert out.status == "unresolved" and out.actions[0].transitions[0][1] == "requires_review"


# ------------------------------------------------------------------ signed outcome and decision log

def floats_in(x):
    if isinstance(x, float):
        return [x]
    if isinstance(x, dict):
        return [f for v in x.values() for f in floats_in(v)]
    if isinstance(x, (list, tuple)):
        return [f for v in x for f in floats_in(v)]
    return []


def finished(log=None):
    loop, _, _ = setup({"refund": ASYNC_FAIL, "transfer_reversal": REVERSED}, log=log)
    loop.on_report(report(1.25))
    return loop


def test_outcome_is_signed_over_a_canonical_float_free_body():
    loop = finished()
    signed = loop.signed[1]
    body = signed["body"]
    assert floats_in(body) == [] and body["first_report"]["ms"] == 1250
    assert body["payment_id"] == PAY and body["hop"] == 1 and body["status"] == "undone" and body["fallback_used"]
    assert [a["action"] for a in body["actions"]] == ["refund", "transfer_reversal"]
    assert body["actions"][0]["provisional"] == "succeeded" and body["actions"][0]["final"] == "failed"
    assert all(isinstance(t[0], int) for a in body["actions"] for t in a["transitions"])
    assert R.verify_outcome(signed, loop.key.public)
    json.dumps(signed)


@pytest.mark.parametrize("tamper", [
    lambda s: s["body"].update(status="not_undone"),
    lambda s: s["body"]["actions"][0].update(final="succeeded"),
    lambda s: s["body"]["actions"][0]["transitions"].pop(),
    lambda s: s["body"].update(balance_ok=False),
    lambda s: s["body"].update(extra=1),
    lambda s: s.update(sig=s["sig"][:-2] + ("AA" if not s["sig"].endswith("AA") else "BB")),
    lambda s: s.update(signer="k_other"),
    lambda s: s.pop("sig"),
])
def test_tampering_is_detected(tamper):
    loop = finished()
    signed = json.loads(json.dumps(loop.signed[1]))
    assert R.verify_outcome(signed, loop.key.public)
    tamper(signed)
    assert not R.verify_outcome(signed, loop.key.public)


def test_wrong_key_and_other_algorithms():
    loop = finished()
    assert not R.verify_outcome(loop.signed[1], KeyPair.from_seed(b"someone else").public)
    k = KeyPair.from_seed(b"es", ES256)
    outcome = loop.outcomes[1]
    signed = R.sign_outcome(outcome, k)
    assert R.verify_outcome(signed, k.public) and signed["alg"] == ES256
    assert not R.verify_outcome(signed, loop.key.public)


def test_outcome_is_appended_to_the_decision_log(tmp_path):
    path = tmp_path / "decisions.jsonl"
    log = DecisionLog(str(path))
    loop = finished(log)
    assert len(log.entries) == 1 and log.verify()
    assert log.entries[0]["record"] == loop.signed[1] and log.entries[0]["record"]["type"] == "undo_outcome"
    lines = path.read_text().splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["record"]["body"]["payment_id"] == PAY
    log.entries[0]["record"]["body"]["status"] = "not_undone"
    assert not log.verify()
    # a duplicate report does not write a second record
    loop2 = finished(DecisionLog())
    loop2.on_report(report(500.0))
    assert len(loop2.log.entries) == 1


# ------------------------------------------------------------------ validation

def test_inputs_are_validated():
    for kw in ({"hop": -1}, {"decision_delay_s": -1.0}, {"decision_delay_s": float("nan")}, {"track_every_s": 0.0},
               {"horizon_s": -5.0}):
        with pytest.raises(ValueError):
            R.HopPlan(**{"hop": 1, "action": REFUND, **kw})
    with pytest.raises(ValueError):
        R.HopPlan(1, REFUND, REFUND)
    clock = Clock()
    adapter = R.SimulatedAdapter(clock, {})
    key = KeyPair.from_seed(b"v")
    with pytest.raises(ValueError):
        R.UndoLoop("", [], adapter, key=key)
    with pytest.raises(ValueError):
        R.UndoLoop(PAY, [R.HopPlan(1, REFUND), R.HopPlan(1, REVERSAL)], adapter, key=key)


def test_simulated_adapter_scripts_follow_the_clock():
    clock = Clock()
    s = R.Script("succeeded", ((130.0, "failed"), (60.0, "x")), returned=("succeeded",))
    assert [s.at(t) for t in (0, 59.9, 60, 129.9, 130)] == ["succeeded", "succeeded", "x", "x", "failed"]
    a = R.SimulatedAdapter(clock, {"refund": s})
    res = a.act("refund", PAY, 1, "k")
    assert a.balance_ok(PAY, 1)
    clock.t = 130.0
    assert a.state(res.ref) == "failed" and not a.balance_ok(PAY, 1)
