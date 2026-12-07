"""The ten adversarial execution scenarios (E-R15) on deterministic fault injection: determinism, the properties the
full configuration must keep on every seed, and the effect each ablation is supposed to have."""

import collections

import pytest

from experiments.measure import faults as F

SEEDS = range(25)


@pytest.fixture(scope="module")
def clean():
    return F.run_matrix(seeds=SEEDS)


@pytest.fixture(scope="module")
def drifted():
    return F.run_matrix(seeds=SEEDS, drift=True)


def pick(rows, scenario, config):
    return [r for r in rows if r.scenario == scenario and r.config == config]


def test_there_are_ten_scenarios_and_four_ablations():
    assert len(F.SCENARIOS) == 10 and len(set(F.SCENARIOS)) == 10
    assert [c.name for c in F.CONFIGS] == ["full", "no_finality_tracking", "no_fallback", "one_observer",
                                           "no_compat_checks"]
    with pytest.raises(ValueError):
        F.build_case("rumour", 0)


def test_a_scenario_is_a_function_of_its_seed():
    a = F.run_matrix(("provisional_fails", "hold_boundary"), seeds=range(5))
    b = F.run_matrix(("provisional_fails", "hold_boundary"), seeds=range(5))
    assert [r.row() for r in a] == [r.row() for r in b]
    assert F.build_case("hold_boundary", 3) == F.build_case("hold_boundary", 3)
    assert F.build_case("hold_boundary", 3) != F.build_case("hold_boundary", 4)


def test_the_full_configuration_keeps_every_property_on_every_seed_with_and_without_drift(clean, drifted):
    for rows in (clean, drifted):
        bad = [(r.scenario, r.seed, r.violations) for r in rows if r.config == "full" and r.violations]
        assert bad == []


def test_no_ablation_but_finality_tracking_breaks_a_property(clean):
    broken = collections.Counter((r.config, v) for r in clean for v in r.violations)
    assert set(broken) == {("no_finality_tracking", "outcome_matches_funds"),
                           ("no_finality_tracking", "residual_reported")}
    assert broken[("no_finality_tracking", "outcome_matches_funds")] == len(SEEDS)    # every provisional failure


# ------------------------------------------------------------------ the scenarios, one by one

def test_a_suppressed_fastest_observer_is_covered_by_the_second_and_not_by_a_single_one(clean):
    assert all(r.status == "undone" and r.acted == 1 for r in pick(clean, "suppress_fastest", "full"))
    one = pick(clean, "suppress_fastest", "one_observer")
    assert all(r.status == "none" and r.acted == 0 and r.loss_minor == F.AMOUNT for r in one)


def test_with_every_observer_silenced_nothing_is_fabricated(clean):
    for cfg in F.CONFIGS:
        rows = pick(clean, "both_unavailable", cfg.name)
        assert all(r.acted == 0 and r.status == "none" and not r.violations for r in rows)
        assert all(r.loss_minor == F.AMOUNT for r in rows)            # beyond the budget: lost, and said so


def test_duplicates_and_reordering_produce_exactly_one_action(clean):
    assert all(r.acted == 1 and r.status == "undone" for r in pick(clean, "duplicate_out_of_order", "full"))


def test_a_timeout_after_the_processor_acted_never_doubles_the_reversal(clean):
    for r in pick(clean, "timeout_after_effect", "full"):
        assert r.acted == 1 and r.returned_minor == F.AMOUNT and r.status == "undone"


def test_a_crash_after_the_request_resumes_without_a_second_action(clean):
    for r in pick(clean, "restart_after_request", "full"):
        assert r.acted == 1 and r.returned_minor == F.AMOUNT and r.status == "undone"


def test_a_partial_reversal_reports_the_residual_exactly(clean):
    for r in pick(clean, "partial_reversal", "full"):
        assert r.status == "partial" and 0 < r.returned_minor < F.AMOUNT
        assert r.residual_minor == F.AMOUNT - r.returned_minor == r.loss_minor


def test_the_fallback_recovers_a_refused_first_action_and_its_removal_loses_the_funds(clean):
    assert all(r.status == "undone" and r.acted == 2 for r in pick(clean, "first_action_fails", "full"))
    assert all(r.status == "not_undone" and r.loss_minor == F.AMOUNT for r in pick(clean, "first_action_fails",
                                                                                   "no_fallback"))


def test_finality_tracking_catches_the_provisional_success_that_fails(clean):
    assert all(r.status == "undone" and r.returned_minor == F.AMOUNT for r in pick(clean, "provisional_fails", "full"))
    naive = pick(clean, "provisional_fails", "no_finality_tracking")
    assert all(r.status == "undone" and r.returned_minor == 0 and "outcome_matches_funds" in r.violations
               for r in naive)                                        # the overstated claim the paper is about


def test_at_the_hold_boundary_the_undo_wins_exactly_when_it_lands_before_the_release(clean):
    rows = pick(clean, "hold_boundary", "full")
    for r in rows:
        case = F.build_case("hold_boundary", r.seed)
        first_report = min(t for t, o, _k, _e in case.reports)
        assert (r.status == "undone") == (first_report < case.fault.release_at), (r.seed, r.status)
        assert (r.loss_minor == 0) == (r.status == "undone")
    assert {r.status for r in rows} == {"undone", "not_undone"}       # the seeds do straddle the boundary


def test_a_benign_look_alike_is_never_acted_on(clean):
    for cfg in F.CONFIGS:
        assert all(r.acted == 0 and not r.unnecessary and r.loss_minor == 0
                   for r in pick(clean, "benign_lookalike", cfg.name))


# ------------------------------------------------------------------ the compatibility check

def test_the_release_gate_refuses_a_payment_the_certificate_does_not_cover(drifted):
    for r in (r for r in drifted if r.config == "full"):
        assert r.blocked_at_release and not r.uncovered_execution and r.acted == 0 and r.loss_minor == 0


def test_without_the_check_the_payment_runs_uncovered_and_every_diversion_is_lost(drifted):
    rows = [r for r in drifted if r.config == "no_compat_checks"]
    assert all(r.uncovered_execution and not r.blocked_at_release for r in rows)
    lost = [r for r in rows if r.scenario != "benign_lookalike"]
    assert all(r.loss_minor == F.AMOUNT for r in lost)


def test_the_ablations_other_than_the_check_are_blocked_too_under_drift(drifted):
    assert all(r.blocked_at_release for r in drifted if r.config != "no_compat_checks")


def test_a_row_is_flat_and_carries_its_cost_accounting(clean):
    row = clean[0].row()
    assert row["held_value_s"] == F.AMOUNT * F.HOLD_S and isinstance(row["violations"], str)
    assert {"scenario", "config", "seed", "status", "loss_minor", "n_violations"} <= set(row)
