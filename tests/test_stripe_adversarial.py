"""Processor-observed adversarial executions (E-R15) on the fake Stripe of the closed-loop tests: every scenario
through the real observers, the journal, the Stripe adapter and the undo loop, scored from the processor's records."""

import csv
import json
import os

import pytest

from experiments.measure import stripe_adversarial as SA
from experiments.measure import stripe_closed_loop as CL
from meridian.core.keys import KeyPair
from meridian.rws.observers import HttpResponse
from tests.test_closed_loop import A, B, KEY, Clock, FakeStripe

REFUND_FAIL_AFTER_S = 125.0


class Fake(FakeStripe):
    """The closed-loop fake plus the reads the adversarial scenarios use: the reversals of a transfer, the refunds of
    a payment, and refunds that report success and fail later on the refund-failure card."""

    def _route(self, method, path, d, acct):
        parts = path.strip("/").split("/")
        now = self.clock()
        if parts[0] == "transfers" and len(parts) == 3 and parts[2] == "reversals" and method == "GET":
            rows = [r for r in getattr(self, "_revs", []) if r["transfer"] == parts[1]]
            return self._ok({"data": rows, "has_more": False})
        if path == "/refunds" and method == "GET":
            rows = [self._refund_view(r, now) for r in self.refunds.values() if r["pi"] == d["payment_intent"]]
            return self._ok({"data": rows, "has_more": False})
        if parts[0] == "refunds" and len(parts) == 2:
            return self._ok(self._refund_view(self.refunds[parts[1]], now))
        if path == "/payment_intents/" + (parts[-1] if parts[0] == "payment_intents" and len(parts) == 2 else ""):
            pi = self.pis[parts[1]]
            refunded = sum(r["amount"] for r in self.refunds.values()
                           if r["pi"] == parts[1] and self._refund_view(r, now)["status"] == "succeeded")
            return self._ok({"id": parts[1], "latest_charge": {"amount": pi["amount"], "amount_refunded": refunded}})
        if parts[0] == "transfers" and len(parts) == 3 and parts[2] == "reversals" and method == "POST":
            out = super()._route(method, path, d, acct)
            if out.status < 400:
                body = json.loads(out.body)
                self.__dict__.setdefault("_revs", []).append({"id": body["id"], "transfer": parts[1],
                                                              "amount": body["amount"]})
            return out
        if path == "/refunds" and method == "POST":
            out = super()._route(method, path, d, acct)
            rid = json.loads(out.body)["id"]
            self.refunds[rid]["at"] = now
            return out
        return super()._route(method, path, d, acct)

    def _refund_view(self, r, now):
        status = r["status"]
        if self.pis[r["pi"]]["pm"] == "pm_card_refundFail" and now - r.get("at", now) >= REFUND_FAIL_AFTER_S:
            status = "failed"
        return {**r, "status": status}


def make(**kw):
    clock = Clock()
    fake = Fake(clock)
    reversal, refund = CL.undo_actions()
    env = CL.Env(A, B, reversal, refund, KeyPair.from_seed(b"adv-test"), clock, clock.sleep, observe_timeout_s=60.0,
                 linger_s=2.0, **kw)

    def client():
        return CL.ClosedLoopStripe(KEY, fake, clock=clock, sleep=clock.sleep)

    return env, fake, client(), client()


def run(scenario, tmp_path, **kw):
    env, fake, stripe, evaluator = make()

    def die():
        raise SA.Crash("process killed")

    row = SA.trial(env, stripe, evaluator, scenario, 0, "r1", str(tmp_path), die=die, **kw)
    return row, fake


def ok(row):
    assert row["error"] == "" and row["violations"] == "", (row["error"], row["violations"])


def test_every_scenario_is_a_row_with_the_documented_columns(tmp_path):
    for sc in SA.SCENARIOS:
        row, _ = run(sc, tmp_path)
        assert set(row) == set(SA.COLUMNS) and row["scenario"] == sc and row["mode"] == "processor"
        assert not CL._ID.search(" ".join(str(v) for v in row.values())), sc


def test_suppressing_the_fastest_observer_leaves_the_other_to_report(tmp_path):
    row, fake = run("suppress_fastest", tmp_path)
    ok(row)
    assert row["status"] == "undone" and fake.made["reversal"] == 1 and row["returned_minor"] == CL.AMOUNT


def test_with_both_observers_silenced_nothing_is_done(tmp_path):
    row, fake = run("both_unavailable", tmp_path)
    ok(row)
    assert row["status"] == "none" and row["acted"] == 0 and fake.made["reversal"] == 0
    assert row["loss_minor"] == CL.AMOUNT           # beyond the budget: lost, and recorded as lost


def test_duplicated_reports_make_one_reversal_at_the_processor(tmp_path):
    row, fake = run("duplicate_events", tmp_path)
    ok(row)
    assert row["status"] == "undone" and row["reversals"] == 1 and fake.made["reversal"] == 1


def test_a_timeout_after_stripe_accepted_the_reversal_is_reconciled_not_repeated(tmp_path):
    row, fake = run("timeout_after_effect", tmp_path)
    ok(row)
    assert row["status"] == "undone" and row["reversals"] == 1 and row["errors"] >= 1
    assert fake.made["reversal"] == 1


def test_a_process_killed_after_the_request_is_resumed_from_its_journal(tmp_path):
    row, fake = run("restart_after_request", tmp_path)
    ok(row)
    assert row["restarted"] is True and row["status"] == "undone" and row["reversals"] == 1
    assert fake.made["reversal"] == 1 and row["journal_records"] >= 3
    lines = [json.loads(x) for x in open(next(tmp_path.glob("*.jsonl")))]
    assert [r["kind"] for r in lines][:2] == ["intent", "result"] or lines[0]["kind"] == "intent"


def test_a_partial_reversal_is_reported_with_the_residual_stripe_shows(tmp_path):
    row, fake = run("partial_reversal", tmp_path)
    ok(row)
    assert row["status"] == "partial" and row["returned_minor"] == CL.AMOUNT // 2
    assert row["residual_minor"] == row["residual_true"] == CL.AMOUNT - CL.AMOUNT // 2


def test_a_reversal_stripe_refuses_falls_back_to_the_refund(tmp_path):
    row, fake = run("first_action_fails", tmp_path)
    ok(row)
    assert row["status"] == "undone" and row["fallback_used"] is True and row["refunds"] == 1 and row["reversals"] == 0
    assert row["returned_minor"] == CL.AMOUNT


def test_a_refund_that_fails_later_is_followed_to_the_failure_and_the_reversal_takes_over(tmp_path):
    row, fake = run("provisional_fails", tmp_path)
    ok(row)
    assert row["status"] == "undone" and row["fallback_used"] is True and row["reversals"] == 1
    assert row["reversed_amount"] == CL.AMOUNT and row["refunded_amount"] == 0      # the refund did not hold
    assert row["acted"] == 2 and row["duplicate_reversal"] is False


def test_a_legitimate_payment_and_a_look_alike_are_left_alone(tmp_path):
    row, fake = run("benign_lookalike", tmp_path)
    ok(row)
    assert row["status"] == "none" and row["acted"] == 0 and fake.made["reversal"] == 0 and row["fabricated"] is False
    assert fake.made["transfer"] == 2                # the look-alike was really made


def test_a_loop_that_claims_an_undo_the_processor_does_not_show_is_flagged(tmp_path):
    env, fake, stripe, evaluator = make()
    fund = stripe.fund(env.amount, {}, "g1", "k-charge")
    tr = stripe.move(B, env.amount, fund["charge"], "g1", {}, "k-transfer")

    class Liar:
        errors = []
        signed = {CL.HOP: {"type": "undo_outcome", "signer": "x", "alg": "x", "sig": "x",
                           "body": {"status": "undone", "residual_minor": 0, "fallback_used": False,
                                    "actions": [{"issued_ms": 0}]}}}

    jp = str(tmp_path / "empty.jsonl")
    row = {c: "" for c in SA.COLUMNS}
    SA.score(env, evaluator, "suppress_fastest", row, Liar, tr["id"], fund["id"], jp, False)
    assert row["violations"].split(";") == ["outcome_matches_funds", "residual_reported", "outcome_verifies"]
    assert row["returned_minor"] == 0 and row["loss_minor"] == env.amount and row["n_violations"] == 3


def _status(monkeypatch, amendments):
    from experiments import prereg
    monkeypatch.setattr(prereg, "p2_status", lambda: {"ok": True, "reason": "", "amendments": [
        {"k": k, "locked": True, "ok": True} for k in amendments]})


def test_the_live_script_is_pilot_only_until_amendment_3_is_locked(monkeypatch):
    _status(monkeypatch, ["1", "2"])
    with pytest.raises(SystemExit):
        SA.main(["--scenario", "suppress_fastest"])


def test_the_live_script_refuses_a_live_key_pilot_or_registered(monkeypatch):
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk" + "_live_x")
    with pytest.raises(Exception):
        SA.main(["--pilot", "--scenario", "suppress_fastest", "--account-a", A, "--account-b", B])
    _status(monkeypatch, ["1", "2", "3"])
    with pytest.raises(Exception):
        SA.main(["--scenario", "suppress_fastest", "--account-a", A, "--account-b", B])


def test_labels_tag_and_resume_of_the_live_script(monkeypatch, tmp_path):
    from experiments import measure as M
    monkeypatch.setenv("STRIPE_SECRET_KEY", KEY)
    monkeypatch.setattr(M, "P2_PILOT", str(tmp_path / "pilot"))
    clock = Clock()
    fake = Fake(clock)
    args = ["--pilot", "--scenario", "duplicate_events", "--account-a", A, "--account-b", B, "--tag", "P1D1",
            "--account-config", "P1", "--period", "D1", "--linger", "0"]
    assert SA.main(args + ["--n", "2"], fake, clock, clock.sleep) == 0
    path = tmp_path / "pilot" / "stripe_adversarial_P1D1.csv"
    rows = list(csv.DictReader(open(path, newline="")))
    assert len(rows) == 2 and {r["account_config"] for r in rows} == {"P1"} and {r["period"] for r in rows} == {"D1"}
    with pytest.raises(SystemExit):                      # an existing file is never overwritten or appended to
        SA.main(args + ["--n", "3"], fake, clock, clock.sleep)
    assert SA.main(args + ["--n", "3", "--resume"], fake, clock, clock.sleep) == 0
    assert len(list(csv.DictReader(open(path, newline="")))) == 3      # only the missing trial ran
