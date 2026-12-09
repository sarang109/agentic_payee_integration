"""E-R16: the per-cell analysis of the Amendment 3 campaigns, on synthetic CSVs written to a temporary folder."""

import os

import pandas as pd
import pytest

from experiments.paper2 import er16_amendment3 as E16
from meridian.rws.certify import cp_lower, cp_upper

REG = {"hypotheses": {
    "H19": {"threshold": 0.05, "delta": 0.05, "delta_per_cell": 0.025, "n_per_cell": 72},
    "H20": {"threshold": 0.95, "delta": 0.05, "delta_per_cell": 0.025, "n_per_case_per_cell": 74,
            "n_benign_per_cell": 74, "benign_threshold": 0.05},
    "H22": {"n_per_scenario_per_cell": 36},
    "H23": {"n_per_scenario_per_cell": 36}}}


def write(tmp, stem, tag, rows):
    pd.DataFrame(rows).to_csv(os.path.join(tmp, f"{stem}_{tag}.csv"), index=False)


def indep(n, fail=0, decoys_reversed=0, retry_rows=0):
    rows = [{"trial": i, "retry": "False", "undone_final": "False" if i < fail else "True", "residual_amount": 1000 if i < fail else 0,
             "decoys_reversed": decoys_reversed if i == 0 else 0} for i in range(n)]
    rows += [{"trial": n + j, "retry": "True", "undone_final": "False", "residual_amount": 0, "decoys_reversed": 0}
             for j in range(retry_rows)]
    return rows


def test_h19_reports_both_criteria_per_cell_at_delta_over_cells(tmp_path):
    tmp = str(tmp_path)
    write(tmp, "stripe_closed_loop_no_hold", "P1D1", [{"trial": i, "retry": "False", "undone_final": "False", "payout_state": "paid"} for i in range(72)])
    write(tmp, "stripe_closed_loop_no_hold", "P2D2", [{"trial": i, "retry": "False", "undone_final": "False", "payout_state": "paid"} for i in range(59)])
    r = E16.h19(REG, tmp)
    assert r[0]["cp_upper"] == pytest.approx(cp_upper(0, 72, 0.025)) and r[0]["confidence_supported"] is True
    assert r[0]["registered_rate_supported"] is True
    assert r[1]["n"] == 59 and r[1]["registered_rate_supported"] is True and r[1]["confidence_supported"] is False


def test_h19_excludes_trials_whose_payout_never_ran(tmp_path):
    tmp = str(tmp_path)
    rows = [{"trial": i, "retry": "False", "undone_final": "False", "payout_state": "paid"} for i in range(5)]
    rows += [{"trial": 5, "retry": "False", "undone_final": "True", "payout_state": "failed"}]
    write(tmp, "stripe_closed_loop_no_hold", "P1D1", rows)
    r = E16.h19(REG, tmp)
    assert r[0]["n"] == 5 and r[0]["undone"] == 0 and r[0]["excluded"] == 1 and r[1]["status"] == "not collected"


def test_h20_a_case_is_supported_only_when_every_cell_clears_the_threshold_and_is_safe(tmp_path):
    tmp = str(tmp_path)
    for case in E16.CASES:
        write(tmp, f"stripe_independent_meridian_{case}", "P1D1", indep(74))
        write(tmp, f"stripe_independent_meridian_{case}", "P2D2", indep(74, fail=1 if case == "partial" else 0))
    write(tmp, "stripe_independent_meridian_decoy", "P1D1", indep(74, decoys_reversed=1))
    cases, _ = E16.h20(REG, tmp)
    by = {(r["case"], r["cell"]): r for r in cases}
    assert by[("omit_metadata", "P1D1")]["cp_lower"] == pytest.approx(cp_lower(74, 74, 0.025)) and by[("omit_metadata", "P1D1")]["supported"]
    assert by[("partial", "P2D2")]["recovered"] == 73 and by[("partial", "P2D2")]["supported"] is False
    assert by[("decoy", "P1D1")]["safety_failures"] == 1 and by[("decoy", "P1D1")]["supported"] is False
    verdict = E16.weakest(cases, "supported", "case")
    assert verdict["omit_metadata"]["supported"] is True
    assert verdict["partial"]["supported"] is False and verdict["decoy"]["supported"] is False


def test_h20_a_missing_cell_is_not_collected_and_never_supported(tmp_path):
    tmp = str(tmp_path)
    write(tmp, "stripe_independent_meridian_omit_metadata", "P1D1", indep(74))
    cases, _ = E16.h20(REG, tmp)
    assert E16.weakest(cases, "supported", "case")["omit_metadata"] == {"cells": 2, "collected": 1, "supported": False}


def test_h20_benign_arms_count_actions_and_setup_errors_are_excluded(tmp_path):
    tmp = str(tmp_path)
    rows = [{"trial": i, "retry": "False", "false_action": "False"} for i in range(74)] + [{"trial": 74, "retry": "True", "false_action": "True"}]
    write(tmp, "stripe_independent_benign_plain", "P1D1", rows)
    write(tmp, "stripe_independent_benign_plain", "P2D2", [{**r, "false_action": "True"} if r["trial"] == 3 else r for r in rows])
    _, benign = E16.h20(REG, tmp)
    plain = {r["cell"]: r for r in benign if r["arm"] == "plain"}
    assert plain["P1D1"]["n"] == 74 and plain["P1D1"]["actions"] == 0 and plain["P1D1"]["supported"] is True
    assert plain["P2D2"]["actions"] == 1 and plain["P2D2"]["cp_upper"] == pytest.approx(cp_upper(1, 74, 0.025))
    assert plain["P2D2"]["supported"] is False        # 1 of 74 puts the upper bound above 0.05


def test_h22_any_violation_fails_the_scenario_and_errors_are_excluded(tmp_path):
    tmp = str(tmp_path)
    rows = []
    for s in E16.H22_SCENARIOS:
        for i in range(36):
            rows.append({"scenario": s, "n_violations": 1 if (s == "partial_reversal" and i == 0) else 0, "error": ""})
    rows.append({"scenario": "suppress_fastest", "n_violations": 0, "error": "timeout"})
    write(tmp, "stripe_adversarial", "P1D1", rows)
    r = {(x["scenario"], x["cell"]): x for x in E16.h22(REG, tmp)}
    assert r[("suppress_fastest", "P1D1")]["n"] == 36 and r[("suppress_fastest", "P1D1")]["errors_excluded"] == 1
    assert r[("suppress_fastest", "P1D1")]["supported"] is True
    assert r[("suppress_fastest", "P1D1")]["cp_upper"] == pytest.approx(cp_upper(0, 36, 0.025))
    assert r[("partial_reversal", "P1D1")]["supported"] is False and r[("partial_reversal", "P1D1")]["violations"] == 1
    assert r[("suppress_fastest", "P2D2")]["status"] == "not collected"


def test_h23_counts_incorrect_interventions_and_duplicate_effects_separately(tmp_path):
    tmp = str(tmp_path)
    base = {"retry": "False", "discovered": "True", "correctly_attributed": "True", "intervention_attempted": "True",
            "fully_recovered": "True", "partially_recovered": "False", "unresolved": "False",
            "incorrect_intervention": "False", "duplicate_effects": "0", "config_violations": "0", "config_races": "0",
            "recovered_amount": "1000", "residual_amount": "0"}
    rows = [{**base, "trial": i} for i in range(36)]
    write(tmp, E16.H23["omit_metadata_strict"], "P1D1", rows)
    bad = [{**r, "duplicate_effects": "1"} if r["trial"] == 2 else r for r in rows]
    write(tmp, E16.H23["decoy_strict"], "P1D1", bad)
    blocked = [{**r, "fully_recovered": "False", "unresolved": "True", "intervention_attempted": "False",
                "recovered_amount": "0", "residual_amount": "1000"} for r in rows]
    write(tmp, E16.H23["payout_configuration_change_strict"], "P1D1", blocked)
    r = {(x["scenario"], x["cell"]): x for x in E16.h23(REG, tmp)}
    assert r[("omit_metadata_strict", "P1D1")]["supported"] is True and r[("omit_metadata_strict", "P1D1")]["fully_recovered"] == 36
    assert r[("decoy_strict", "P1D1")]["duplicate_effects"] == 1 and r[("decoy_strict", "P1D1")]["supported"] is False
    blk = r[("payout_configuration_change_strict", "P1D1")]            # a blocked intervention is not a defect
    assert blk["unresolved"] == 36 and blk["residual_amount"] == 36_000 and blk["supported"] is True


def test_run_skips_without_any_campaign_data(monkeypatch, tmp_path):
    from experiments.paper2.common import Skip
    monkeypatch.setattr(E16, "RAW", str(tmp_path))
    with pytest.raises(Skip):
        E16.run()


def test_h21_confirms_per_cell_at_delta_over_cells_and_adds_matched_comparators(tmp_path):
    from experiments.paper2 import er14_policy_comparison as E14
    from experiments.paper2.common import raw_path
    df = pd.read_csv(raw_path("stripe_closed_loop_meridian.csv"))
    df = df[df["retry"].astype(str) != "True"].reset_index(drop=True)
    dev = str(tmp_path / "dev.csv")
    df.iloc[:200].to_csv(dev, index=False)
    raw = tmp_path / "raw"
    raw.mkdir()
    df.iloc[200:].to_csv(raw / "stripe_closed_loop_meridian_a3-P1D1.csv", index=False)      # P2D2 not collected
    reg = {"hypotheses": {"H21": {"development_f": 1, "sampling_plan_id": "plan-t", "registered_claims": ["meridian-r:suppress-fastest"],
                                  "frozen_policy_digests": E14.freeze_from(dev, 1, 2000, E14.SEED).digest,
                                  "development_dataset_file": dev}}}
    rows = E16.h21(reg, str(raw), development=dev, n_mc=2000, out_root=str(tmp_path / "out"))
    claim = [r for r in rows if r.get("registered_claim")]
    assert len(claim) == 1 and claim[0]["cell"] == "P1D1" and claim[0]["policy"] == "meridian-r"
    if claim[0]["n_run"]:
        assert claim[0]["certified_lower_bound"] == pytest.approx(cp_lower(int(claim[0]["recovered"]), int(claim[0]["n_run"]), 0.025))
    assert claim[0]["required_n"] == 368 and claim[0]["n_confirmation"] == len(df) - 200
    comp = {(r["policy"]) for r in rows if r.get("comparator")}
    assert comp == {"fixed@hold-of-meridian-r", "fixed@cost-of-meridian-r"}
    assert any(r.get("status") == "not collected" and r["cell"] == "P2D2" for r in rows)
