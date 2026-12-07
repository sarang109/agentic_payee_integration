"""Statistics tightened (Paper 2, Priority 5): the confidence criterion next to the registered one, per-group reporting,
selection handled by independent confirmation data, and what pooling assumes."""

import json

import numpy as np
import pandas as pd
import pytest

from experiments.paper2 import er8_closed_loop as E8
from meridian.rws import certify as C
from tests.test_er8 import benign, good, hold_out, p2dirs, undone, write  # noqa: F401 - fixtures and row builders


# ------------------------------------------------------------------ the confidence criterion for H15

def test_zero_of_fifty_meets_the_registered_h15_but_not_the_confidence_criterion(p2dirs):  # noqa: F811
    good(p2dirs)
    v = E8.run()
    assert v["H15"] is True and v["confidence_H15"] is False                  # registered result stands, both reported
    out = json.load(open(p2dirs.derived / "er8_confidence.json"))
    h = out["confidence"]["H15"]
    assert h["registered_supported"] is True and h["confidence_supported"] is False
    assert h["cp_upper"] == pytest.approx(C.cp_upper(0, 50, 0.05)) and h["cp_upper"] > 0.05
    assert h["required_trials_for_confidence"] == 59
    assert C.cp_upper(0, 59, 0.05) <= 0.05 < C.cp_upper(0, 58, 0.05)
    reg = json.load(open(p2dirs.derived / "er8_closed_loop.json"))
    assert reg["verdict"]["H15"]["supported"] is True and "confidence_supported" not in reg["verdict"]["H15"]


def test_sixty_zero_failure_trials_meet_both_criteria(p2dirs):  # noqa: F811
    write(p2dirs, "meridian", [undone(i) for i in range(299)])
    write(p2dirs, "no_hold", [hold_out(i) for i in range(60)])
    write(p2dirs, "benign", [benign(i) for i in range(299)])
    v = E8.run()
    assert v["H15"] is True and v["confidence_H15"] is True
    assert C.cp_upper(0, 60, 0.05) < 0.05


def test_one_recovery_in_fifty_fails_both(p2dirs):  # noqa: F811
    write(p2dirs, "meridian", [undone(i) for i in range(299)])
    write(p2dirs, "no_hold", [undone(0, "no_hold", payout_state="pending")] + [hold_out(i) for i in range(1, 50)])
    write(p2dirs, "benign", [benign(i) for i in range(299)])
    v = E8.run()
    assert v["H15"] is True and v["confidence_H15"] is False                  # 1/50 = 2%: below 5%, bound far above


def test_the_registered_numbers_and_files_are_unchanged_by_the_new_outputs(p2dirs):  # noqa: F811
    good(p2dirs)
    E8.run()
    names = {p.name for p in p2dirs.derived.iterdir()}
    assert {"er8_closed_loop.json", "er8_confidence.json"} <= names
    assert (p2dirs.tables / "er8_confidence.md").exists() and (p2dirs.tables / "supplement" / "er8_groups.md").exists()


def test_groups_are_reported_separately_with_a_conservative_combination(p2dirs):  # noqa: F811
    rows = [undone(i, account_config="cfg1", period="day1") for i in range(150)] + \
           [undone(150 + i, account_config="cfg2", period="day2") for i in range(149)]
    write(p2dirs, "meridian", rows)
    write(p2dirs, "no_hold", [hold_out(i) for i in range(50)])
    write(p2dirs, "benign", [benign(i) for i in range(299)])
    E8.run()
    g = pd.read_csv(p2dirs.tables / "supplement" / "er8_groups.csv")
    m = g[g.arm == "meridian"].set_index("group")
    assert set(m.index) == {"cfg1 / day1", "cfg2 / day2"} and m["n"].to_dict() == {"cfg1 / day1": 150,
                                                                                    "cfg2 / day2": 149}
    assert m["delta_each"].eq(0.025).all()
    out = json.load(open(p2dirs.derived / "er8_confidence.json"))["groups"]["meridian"]
    assert out["min_lower"] == pytest.approx(min(C.cp_lower(150, 150, 0.025), C.cp_lower(149, 149, 0.025)))
    assert out["min_lower"] < C.cp_lower(299, 299, 0.05)                      # splitting costs: stated, not hidden
    assert out["heterogeneity_p"] is not None


# ------------------------------------------------------------------ group bounds

def test_group_bounds_bonferroni_and_the_heterogeneity_diagnostic():
    one = C.group_bounds({"g": (299, 299)}, 0.05)
    assert one["delta_each"] == 0.05 and one["heterogeneity_p"] is None
    two = C.group_bounds({"a": (299, 299), "b": (290, 299)}, 0.05)
    assert two["delta_each"] == 0.025 and two["min_lower"] == two["groups"]["b"]["lower"]
    assert two["heterogeneity_p"] < 0.05 and "fisher" in two["heterogeneity_test"]
    with pytest.raises(ValueError):
        C.group_bounds({}, 0.05)
    with pytest.raises(ValueError):
        C.group_bounds({"a": (5, 3)}, 0.05)


# ------------------------------------------------------------------ selection and confirmation

DEV = {"fixed": (280, 299), "empirical": (292, 299), "meridian-r": (297, 299)}
CONF = {"fixed": (283, 299), "empirical": (290, 299), "meridian-r": (296, 299)}


def test_the_candidate_is_chosen_on_development_data_and_bounded_on_confirmation_data():
    c = C.confirm_selected(DEV, CONF, 0.05)
    assert c.selected == "meridian-r" and c.n_candidates == 3
    assert c.lower == pytest.approx(C.cp_lower(296, 299, 0.05)) and c.dev_rate == pytest.approx(297 / 299)
    assert c.simultaneous_lower == pytest.approx(C.cp_lower(296, 299, 0.05 / 3)) and c.simultaneous_lower < c.lower
    assert c.lower < C.cp_lower(297, 299, 0.05)               # the development number would have overstated it


def test_a_pre_declared_selection_is_honoured_and_checked():
    assert C.confirm_selected(DEV, CONF, 0.05, selected="fixed").selected == "fixed"
    with pytest.raises(ValueError, match="not among"):
        C.confirm_selected(DEV, CONF, 0.05, selected="oracle")
    with pytest.raises(ValueError, match="same candidates"):
        C.confirm_selected(DEV, {"fixed": (1, 2)}, 0.05)
    with pytest.raises(ValueError):
        C.confirm_selected(DEV, {**CONF, "fixed": (300, 299)}, 0.05, selected="fixed")
    assert C.select_on_dev({"b": (299, 299), "a": (299, 299)}) == "a"             # ties by name


def test_a_sampling_plan_names_its_candidates_data_and_is_checked_against_the_analysis():
    plan = C.SamplingPlan(tuple(DEV), "highest development CP lower bound", "d" * 64, "c" * 64, 0.05,
                          (("cfg1", "day1"), ("cfg2", "day2")))
    assert plan.plan_id == C.SamplingPlan(tuple(DEV), "highest development CP lower bound", "d" * 64, "c" * 64, 0.05,
                                          (("cfg2", "day2"), ("cfg1", "day1"))).plan_id          # order does not matter
    assert plan.plan_id != C.SamplingPlan(tuple(DEV), "other rule", "d" * 64, "c" * 64, 0.05).plan_id
    assert C.confirm_selected(DEV, CONF, 0.05, plan=plan).selected == "meridian-r"
    with pytest.raises(ValueError):
        C.confirm_selected(DEV, CONF, 0.01, plan=plan)
    with pytest.raises(ValueError, match="different dataset"):
        C.SamplingPlan(("a",), "rule", "x" * 64, "x" * 64, 0.05)
    with pytest.raises(ValueError):
        C.SamplingPlan(("a", "a"), "rule", "x" * 64, "y" * 64, 0.05)
    with pytest.raises(ValueError):
        C.SamplingPlan(("a",), " ", "x" * 64, "y" * 64, 0.05)
    with pytest.raises(ValueError):
        C.SamplingPlan(("a",), "rule", "x" * 64, "y" * 64, 1.5)


def test_selecting_on_development_data_inflates_its_bound_and_confirmation_data_do_not():
    """Ten equally good candidates, the best by development data is picked: its development bound is too high more
    than delta of the time; the bound from independent confirmation data is not."""
    rng = np.random.default_rng(20261207)
    p, m, n, delta, reps = 0.97, 10, 150, 0.05, 1500
    naive_miss = conf_miss = sim_miss = 0
    for _ in range(reps):
        dev = {f"c{i}": (int(rng.binomial(n, p)), n) for i in range(m)}
        conf = {f"c{i}": (int(rng.binomial(n, p)), n) for i in range(m)}
        pick = C.select_on_dev(dev, delta)
        naive_miss += C.cp_lower(*dev[pick], delta) > p
        got = C.confirm_selected(dev, conf, delta)
        conf_miss += got.lower > p
        sim_miss += got.simultaneous_lower > p
    assert naive_miss / reps > 2 * delta                       # the selection effect is real
    assert conf_miss / reps <= delta + 0.02 and sim_miss / reps <= delta / m + 0.01


# ------------------------------------------------------------------ pooling states what it assumes

def test_pooling_lists_its_assumptions_and_calls_the_tests_diagnostics():
    pooled = C.pool({"a": (368, 368), "b": (367, 367)})
    assert pooled.assumptions == C.POOLING_ASSUMPTIONS and len(pooled.assumptions) == 4
    text = " ".join(pooled.assumptions)
    assert "identical" in text and "independen" in text and "outcomes" in text and "diagnostic" in text
    assert pooled.successes == 735 and pooled.n == 735 and pooled.homogeneous
    het = C.pool({"a": (368, 368), "b": (330, 367)})
    assert not het.homogeneous and het.assumptions == C.POOLING_ASSUMPTIONS


def test_the_issuing_path_for_pooled_evidence_is_unchanged():
    from meridian.rws import certificate as RC
    pooled = C.pool({"a": (368, 368), "b": (367, 367)})
    block = RC.homogeneity_block(pooled, 0.05)
    assert set(block) == {"test", "p", "alpha"}


# ------------------------------------------------------------------ review regressions

def test_group_rows_skips_an_arm_with_no_rows():
    th = {"H14.delta": 0.05, "H18.delta": 0.05}
    frames = {"no_hold": pd.DataFrame({"undone_final": [], "account_config": [], "period": []}),
              "meridian": pd.DataFrame({"undone_final": ["False"] * 3, "account_config": ["a"] * 3,
                                        "period": ["d1"] * 3})}
    rows, combined = E8.group_rows(frames, th)
    assert "no_hold" not in combined and {r["arm"] for r in rows} == {"meridian"}


@pytest.mark.parametrize("dev", [{"a": (0, 0)}, {"a": (5, 3)}, {"a": (-1, 10)}, {"a": (1.5, 10)}])
def test_confirm_selected_refuses_impossible_development_counts(dev):
    with pytest.raises(ValueError, match="development counts"):
        C.confirm_selected(dev, {"a": (10, 10)}, 0.05, selected="a")
