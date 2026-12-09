"""Action catalogue and state machines (Lemma F): reported versus final outcome."""

import pytest

from meridian.rws.actions import ACTION_NAMES, Action, load_catalogue, unilateral_label


@pytest.fixture(scope="module")
def cat():
    return load_catalogue()


def test_catalogue_covers_the_atlas_cells(cat):
    assert {a for _, a in cat} <= set(ACTION_NAMES)
    assert ("card", "refund") in cat and ("x402", "refund") in cat
    assert ("wallet", "refund") not in cat   # unknown cell: no unilateral value yet
    assert cat[("card", "void")].unilateral is True
    assert cat[("card", "transfer_reversal")].unilateral == "conditional"
    assert cat[("stablecoin", "recall_request")].unilateral is False


def test_refund_succeeded_then_failed_is_failed(cat):
    refund = cat[("card", "refund")]
    assert refund.final_outcome(["succeeded", "failed"]) == "failed"
    assert refund.final_outcome(["pending", "succeeded", "failed"]) == "failed"
    assert refund.final_outcome(["pending", "succeeded"]) == "succeeded"
    assert refund.final_outcome(["succeeded"]) == "succeeded"
    assert refund.final_outcome(["pending"]) == "pending"
    assert refund.final_outcome(["pending", "requires_action"]) == "pending"
    assert refund.final_outcome(["pending", "canceled"]) == "failed"


def test_refund_overstatement_is_the_first_report_that_does_not_hold(cat):
    refund = cat[("card", "refund")]
    runs = [["succeeded", "failed"]] * 50                       # the asynchronous-failure card of E-R1
    assert refund.provisional_success_overstatement(runs) == 1.0
    assert refund.provisional_success_overstatement([["pending", "succeeded"]] * 50) == 0.0
    assert refund.provisional_success_overstatement(runs + [["succeeded"]] * 50) == 0.5
    with pytest.raises(ValueError, match="no runs"):
        refund.provisional_success_overstatement([])


def test_refund_finality_horizon_covers_the_measured_async_refunds(cat):
    h = cat[("card", "refund")].finality_horizon_s
    assert h is not None and 130 <= h < 200       # E-R1: async refunds settle by about 131 s
    assert cat[("card", "refund")].fallback == "transfer_reversal"


def test_void_state_machine(cat):
    void = cat[("card", "void")]
    assert void.final_outcome(["requires_capture", "canceled"]) == "succeeded"
    assert void.final_outcome(["canceled"]) == "succeeded"
    assert void.final_outcome(["requires_capture", "cancel-refused"]) == "failed"
    assert void.final_outcome(["requires_capture"]) == "pending"
    with pytest.raises(ValueError, match="after final state"):
        void.final_outcome(["canceled", "requires_capture"])
    assert void.window_s == 7 * 86400 and void.fallback == "refund"


def test_transfer_reversal_and_payout_cancel_state_machines(cat):
    rev = cat[("psp_token", "transfer_reversal")]
    assert rev.final_outcome(["reversed"]) == "succeeded" and rev.final_outcome(["refused"]) == "failed"
    cancel = cat[("card", "payout_cancel")]
    assert cancel.final_outcome(["pending", "cancel-refused"]) == "failed"
    assert cancel.final_outcome(["pending", "canceled"]) == "succeeded"
    assert cancel.unilateral == "conditional"


def test_unknown_state_and_missing_machine_are_errors(cat):
    with pytest.raises(ValueError, match="unknown state 'settled'"):
        cat[("card", "refund")].final_outcome(["settled"])
    with pytest.raises(ValueError, match="no states reported"):
        cat[("card", "refund")].final_outcome([])
    with pytest.raises(ValueError, match="no state machine"):
        cat[("x402", "refund")].final_outcome(["succeeded"])


def test_action_validation():
    with pytest.raises(ValueError, match="unknown action"):
        Action("teleport", "card", True)
    with pytest.raises(ValueError, match="unilateral"):
        Action("void", "card", "yes")
    with pytest.raises(ValueError, match="both provisional and final"):
        Action("void", "card", True, provisional_states=("a",), final_states=("a",))
    with pytest.raises(ValueError, match="success states"):
        Action("void", "card", True, provisional_states=("a",), final_states=("b",), success_states=("c",))
    with pytest.raises(ValueError, match="fallback"):
        Action("void", "card", True, fallback="void")
    with pytest.raises(ValueError, match="non-negative"):
        Action("void", "card", True, window_s=-1.0)


def test_unilateral_label():
    assert [unilateral_label(u) for u in (True, False, "conditional")] == ["yes", "no", "conditional"]


def test_report_gap_is_lemma_1_i_difference_of_both_terms(cat):
    refund = cat[("card", "refund")]
    # first term only: success reported, final failure
    runs = [["succeeded", "failed"]] * 50
    assert refund.provisional_report_gap(runs) == 1.0
    # second term only: pending reported, final success (first reports understate success)
    assert refund.provisional_report_gap([["pending", "succeeded"]] * 50) == -1.0
    # both terms: 25 overstated, 25 understated -> gap 0 though the first term alone is 0.5
    mixed = [["succeeded", "failed"]] * 25 + [["pending", "succeeded"]] * 25
    assert refund.provisional_success_overstatement(mixed) == 0.5
    assert refund.provisional_report_gap(mixed) == 0.0
    with pytest.raises(ValueError, match="no runs"):
        refund.provisional_report_gap([])
