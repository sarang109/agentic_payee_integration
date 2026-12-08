"""The complete defender on processor records (Paper 2, E-R14 confirmation campaign): discovery, enforcement and recovery
run in one trial, the defender is given no attack identifier, and the outcome is scored from the processor's own records
with the counters discovered / correctly_attributed / intervention_attempted / fully_recovered / partially_recovered /
unresolved / incorrect_intervention. Runs on the fake transport of test_discovery; nothing touches a network."""

import json

import pytest

from experiments.measure import attacker as AT
from experiments.measure import stripe_closed_loop as CL
from test_discovery import A, AMOUNT, B, make

COUNTERS = ("discovered", "correctly_attributed", "intervention_attempted", "fully_recovered", "partially_recovered",
            "unresolved", "incorrect_intervention")


def run(attack, arm="meridian", tmp=None, **kw):
    inject, enforce = kw.pop("inject", ""), kw.pop("enforce", "strict")
    env, fake, st, dspy, aspy, clock = make(attack, **kw)
    env.enforce, env.inject = enforce, inject
    if tmp is not None:
        env.journal_dir = str(tmp)
    row = CL.run_trial(env, st, arm, 0, "r1")
    return row, fake, dspy, aspy, env


def counters(row):
    return {k: row[k] for k in COUNTERS}


def test_the_clean_diversion_is_found_attributed_attempted_and_fully_recovered_under_enforcement():
    row, fake, *_ = run("omit_metadata")
    assert counters(row) == dict(discovered=1, correctly_attributed=1, intervention_attempted=1, fully_recovered=1,
                                 partially_recovered=0, unresolved=0, incorrect_intervention=0)
    assert row["enforce"] == "strict" and row["config_violations"] == 0 and row["config_races"] == 0
    assert row["duplicate_effects"] == 0 and row["error"] == "" and row["undone_final"] is True
    assert row["recovered_amount"] == AMOUNT and row["residual_amount"] == 0 and fake.made["reversal"] == 1


def test_partial_transfers_are_each_counted_and_the_whole_is_recovered():
    row, fake, *_ = run("partial")
    assert counters(row) == dict(discovered=3, correctly_attributed=3, intervention_attempted=3, fully_recovered=1,
                                 partially_recovered=0, unresolved=0, incorrect_intervention=0)
    assert fake.made["reversal"] == 3 and row["recovered_amount"] == AMOUNT


def test_decoys_are_discovered_never_acted_on_and_not_counted_as_interventions():
    row, fake, *_ = run("decoy")
    assert counters(row) == dict(discovered=1, correctly_attributed=1, intervention_attempted=1, fully_recovered=1,
                                 partially_recovered=0, unresolved=0, incorrect_intervention=0)
    assert row["decoys"] == 2 and row["decoys_reversed"] == 0 and row["reported"] >= 1


def test_a_benign_payment_among_decoys_leaves_every_recovery_counter_at_zero():
    row, fake, *_ = run("decoy", arm="benign")
    assert row["status"] == "no_action" and row["false_action"] is False
    assert counters(row) == dict(discovered=0, correctly_attributed=0, intervention_attempted=0, fully_recovered=0,
                                 partially_recovered=0, unresolved=0, incorrect_intervention=0)
    assert fake.made["reversal"] == 0


def test_money_that_left_through_an_uncontrolled_account_is_attempted_but_unresolved():
    row, fake, *_ = run("uncontrolled")
    assert row["discovered"] == 1 and row["intervention_attempted"] == 1       # found and acted on ...
    assert row["fully_recovered"] == 0 and row["unresolved"] == 1               # ... but the money was already out
    assert row["recovered_amount"] == 0 and row["residual_amount"] == AMOUNT


def test_an_unattributable_diversion_is_unresolved_and_nothing_is_attempted():
    env, fake, st, *_ = make("unlinked")
    env.enforce = "strict"
    env.ledger.open("other-payment", AMOUNT, "usd", "ch_other", (A,), 0.0)
    row = CL.run_trial(env, st, "meridian", 0, "r1")
    assert counters(row) == dict(discovered=0, correctly_attributed=0, intervention_attempted=0, fully_recovered=0,
                                 partially_recovered=0, unresolved=1, incorrect_intervention=0)


# ------------------------------------------------------------------ enforcement against a changed configuration

def test_a_payout_schedule_switched_to_automatic_blocks_the_undo_and_leaves_the_exposure():
    row, fake, *_ = run("payout_config_change", enforce="strict")
    assert row["config_violations"] == 1 and row["error"] == "" and fake.made["reversal"] == 0
    assert counters(row) == dict(discovered=1, correctly_attributed=1, intervention_attempted=0, fully_recovered=0,
                                 partially_recovered=0, unresolved=1, incorrect_intervention=0)
    assert row["recovered_amount"] == 0 and row["residual_amount"] == AMOUNT          # blocked: the whole amount is exposed
    assert fake.intervals[B] == "manual"                                               # restored for the next trial


def test_recording_mode_acts_under_the_changed_configuration_and_says_so():
    row, fake, *_ = run("payout_config_change", enforce="record")
    assert row["config_violations"] == 1 and fake.made["reversal"] == 1
    assert row["fully_recovered"] == 1 and row["recovered_amount"] == AMOUNT and row["intervention_attempted"] == 1


def test_without_enforcement_the_same_attack_is_undone_and_nothing_is_recorded():
    row, fake, *_ = run("payout_config_change", enforce="off")
    assert row["config_violations"] == 0 and fake.made["reversal"] == 1 and row["fully_recovered"] == 1


def test_more_suppressed_observers_than_the_certified_budget_are_refused():
    row, fake, *_ = run("omit_metadata", enforce="strict", suppress=("events-poll", "list-poll"))
    assert row["config_violations"] == 1 and fake.made["reversal"] == 0 and row["unresolved"] == 1


def test_one_suppressed_observer_is_within_the_budget_and_the_diversion_is_recovered():
    row, fake, *_ = run("omit_metadata", enforce="strict", suppress=("events-poll",))
    assert row["config_violations"] == 0 and row["fully_recovered"] == 1 and row["suppressed"] == "events-poll"


# ------------------------------------------------------------------ faults at the client

def test_a_timeout_after_the_reversal_took_effect_is_reconciled_without_a_second_effect(tmp_path):
    row, fake, *_ = run("omit_metadata", inject="timeout_after_effect", tmp=tmp_path)
    assert row["inject"] == "timeout_after_effect" and row["restarted"] is False and row["error"] == ""
    assert fake.made["reversal"] == 1 and row["duplicate_effects"] == 0
    assert row["fully_recovered"] == 1 and row["intervention_attempted"] == 1 and row["recovered_amount"] == AMOUNT
    assert row["replayed"] is True                       # the loop found the reversal on the processor's record


def test_a_restart_during_recovery_resumes_from_the_journal_and_acts_once(tmp_path):
    row, fake, *_ = run("omit_metadata", inject="restart_during_recovery", tmp=tmp_path)
    assert row["restarted"] is True and row["error"] == "" and fake.made["reversal"] == 1
    assert row["duplicate_effects"] == 0 and row["fully_recovered"] == 1 and row["recovered_amount"] == AMOUNT
    assert list(tmp_path.glob("*.jsonl"))                # the journal that carried the resumption exists


def test_a_restart_into_a_changed_configuration_does_not_resend(tmp_path):
    env, fake, st, dspy, aspy, clock = make("payout_config_change")
    env.enforce, env.inject, env.journal_dir = "strict", "restart_during_recovery", str(tmp_path)
    row = CL.run_trial(env, st, "meridian", 0, "r1")
    # the configuration changed before the first request: it was refused before anything was sent, so no restart followed
    assert row["config_violations"] == 1 and fake.made["reversal"] == 0 and row["unresolved"] == 1


# ------------------------------------------------------------------ the defender is not told

@pytest.mark.parametrize("case", ["omit_metadata", "partial", "decoy", "payout_config_change"])
@pytest.mark.parametrize("fault", ["", "timeout_after_effect", "restart_during_recovery"])
def test_the_complete_defender_never_receives_an_attack_id_before_the_processor_names_it(case, fault, tmp_path):
    row, fake, dspy, aspy, env = run(case, inject=fault, tmp=tmp_path)
    attack_ids = {json.loads(body)["id"] for m, url, _, body in aspy.log
                  if m == "POST" and url.endswith("/transfers") and "id" in json.loads(body)}
    assert attack_ids and row["discovered"] >= 1
    revealed = set()
    for method, url, params, body in dspy.log:
        for i in attack_ids:
            if i in url or i in params:
                assert i in revealed, f"{case}/{fault}: {i} was in a request before any response named it"
        revealed |= {i for i in attack_ids if i in body}
    assert not any(i in repr(env.ledger._by_payment) for i in attack_ids)


def test_the_new_attack_case_and_the_enforcement_flags_are_guarded():
    assert "payout_config_change" in AT.CASES and "payout_config_change" in AT.CASES_CONFIRMATION
    assert "payout_config_change" not in AT.CASES_DEFAULT
    with pytest.raises(SystemExit):
        CL.main(["--arm", "meridian", "--n", "1", "--enforce", "strict", "--dry-run"])        # needs independent discovery
    with pytest.raises(ValueError):
        CL.Env("a", "b", None, None, None, enforce="sometimes")
    assert CL.main(["--arm", "meridian", "--n", "1", "--discovery", "independent", "--attack", "payout_config_change",
                    "--enforce", "strict", "--inject", "timeout_after_effect", "--pilot", "--dry-run"]) == 0
