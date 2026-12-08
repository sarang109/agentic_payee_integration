"""The real hold game of the policy comparison (Paper 2, E-R14) on the fake Stripe transport: a release gate pays the
destination out after the policy's hold, the undo has to take the funds back first, and a delay on every observer puts
detection near the boundary. Also the E-R14 replay runner and the command line."""

import json

import pandas as pd
import pytest

from experiments.measure import stripe_closed_loop as CL
from experiments.measure import stripe_policy_compare as PC
from experiments.paper2 import er14_policy_comparison as E14
from test_discovery import B, make


def run(hold, delays=(), arm="meridian", attack="omit_metadata", i=0, **kw):
    env, fake, st, dspy, aspy, clock = make(attack if arm == "meridian" else "", **kw)
    env.policy, env.hold_s, env.delays = "fixed", hold, tuple(delays)
    return CL.run_trial(env, st, arm, i, "r1"), fake, clock


def test_a_hold_longer_than_the_detection_lets_the_undo_take_the_funds_back_first():
    row, fake, _ = run(hold=20.0)
    assert row["policy"] == "fixed" and row["hold_ms"] == 20_000 and row["release_state"] == "empty"
    assert row["funds_out"] is False and row["undone_final"] is True and row["recovered_amount"] == CL.AMOUNT
    assert row["release_ms"] >= 20_000 and fake.made["payout"] == 0


def test_a_delay_that_puts_detection_past_the_hold_loses_the_funds():
    row, fake, _ = run(hold=3.0, delays=(8.0,), observe_timeout_s=60.0, linger_s=12.0)
    assert row["delay_ms"] == 8000 and row["release_state"] == "paid" and row["funds_out"] is True
    assert row["undone_final"] is False and row["balance_ok"] is False
    assert row["reversed_amount"] == CL.AMOUNT and row["recovered_amount"] == 0       # reversed on paper, money is out
    assert fake.made["payout"] == 1


def test_delays_cycle_over_the_trials_and_a_hold_just_past_the_delay_still_recovers():
    rows = [run(hold=14.0, delays=(0.0, 8.0), i=i, linger_s=12.0)[0] for i in (0, 1, 2)]
    assert [r["delay_ms"] for r in rows] == [0, 8000, 0]
    assert all(r["undone_final"] is True and r["release_state"] == "empty" for r in rows)


def test_a_benign_payment_pays_out_when_the_hold_ends_and_is_not_touched():
    row, fake, _ = run(hold=7.0, arm="benign")
    assert row["release_state"] == "paid" and row["release_ms"] >= 7000 and row["false_action"] is False
    assert row["status"] == "no_action" and fake.made["reversal"] == 0


def test_no_hold_means_no_release_gate():
    row, fake, _ = run(hold=0.0)
    assert row["release_state"] == "" and row["funds_out"] == "" and row["undone_final"] is True


def test_policy_compare_resolves_the_frozen_hold_and_refuses_a_missing_one(tmp_path):
    p = tmp_path / "frozen.json"
    p.write_text(json.dumps({"holds": {"fixed": {"1000": 3.0}, "meridian-r": {"1000": None}}}))
    assert PC.hold_from_frozen(str(p), "fixed", 1000) == 3.0
    with pytest.raises(SystemExit):
        PC.hold_from_frozen(str(p), "meridian-r", 1000)
    with pytest.raises(SystemExit):
        PC.hold_from_frozen(str(p), "empirical", 1000)


def test_the_command_line_guards_the_hold_game(capsys):
    with pytest.raises(SystemExit):
        CL.main(["--arm", "meridian", "--n", "1", "--discovery", "independent", "--attack", "omit_metadata",
                 "--policy", "fixed", "--pilot", "--dry-run"])                       # a policy needs a hold
    with pytest.raises(SystemExit):
        CL.main(["--arm", "meridian", "--n", "1", "--hold-s", "3", "--dry-run"])    # only with independent discovery
    with pytest.raises(SystemExit):
        PC.main(["--policy", "fixed", "--hold-s", "3", "--attack", "omit_metadata", "--n", "1",
                 "--delays", "1,x", "--pilot", "--dry-run"])
    assert PC.main(["--policy", "fixed", "--hold-s", "3", "--attack", "omit_metadata", "--n", "1", "--pilot",
                    "--dry-run"]) == 0
    assert "stripe_policy_fixed_meridian_omit_metadata_enf-strict.csv" in capsys.readouterr().out
    assert PC.main(["--policy", "fixed", "--hold-s", "3", "--attack", "omit_metadata", "--n", "1", "--pilot",
                    "--without-enforcement", "--dry-run"]) == 0
    assert "stripe_policy_fixed_meridian_omit_metadata.csv" in capsys.readouterr().out


# ------------------------------------------------------------------ the replay runner

def test_er14_is_deterministic_and_labels_what_it_is(monkeypatch):
    monkeypatch.setattr(E14, "QUICK", True)
    a, b = E14.analyse(), E14.analyse()
    pd.testing.assert_frame_equal(a["comparison"], b["comparison"])
    assert a["digests"] == b["digests"] and set(a["comparison"]["eval_set"]) == {"held-out half", "resubstitution"}
    comp = a["comparison"]
    assert set(comp["development_f"]) == {0, 1}
    half = comp[(comp.eval_set == "held-out half") & (comp.policy == "meridian-r")]
    assert (half["refused"] == a["n"] - a["n"] // 2).all()                 # 149 development trials: it refuses
    res = comp[(comp.eval_set == "resubstitution") & (comp.scenario == "suppress-fastest")]
    res = res[res.development_f == 1].set_index("policy")
    assert res.loc["meridian-r", "recovered_value"] > res.loc["empirical-nominal", "recovered_value"]
    assert res.loc["empirical-nominal", "target_contradicted"]            # the nominal baseline's 0.99 does not survive
    assert not res.loc["empirical-nominal", "claim_made"] and not res.loc["empirical-nominal", "claim_not_established"]
    assert res.loc["meridian-r", "claim_made"] and res.loc["meridian-r", "claimed_recovery"] >= 0.99
    assert res.loc["empirical", "recovered_value"] > res.loc["empirical-nominal", "recovered_value"]
    assert a["false_actions"] == 0
    assert set(a["holds"]) == {"fixed", "empirical", "meridian-r", "fixed-nominal", "empirical-nominal"}
    # a resubstitution row scores each trial once: its bound counts the trials, not resampled draws
    assert (comp[comp.eval_set == "resubstitution"].n == a["n"]).all()
    assert (comp[comp.eval_set == "resubstitution"].n_independent == a["n"]).all()
    assert comp.certified_lower_bound.isna().all()                          # an exploratory replay certifies nothing
    # developed for the same adversary, the baselines do not lose under suppression: the contrast that remains is
    # what each policy claims and what it holds for, not that the baselines were built for a milder one
    assert res.loc["empirical", "recovered_value"] >= 0.99 and res.loc["fixed", "recovered_value"] >= 0.99


def test_er14_tradeoff_has_the_matched_baselines_on_the_same_grid(monkeypatch):
    monkeypatch.setattr(E14, "QUICK", True)
    a = E14.analyse()
    t = a["tradeoff"]
    sc = t[(t.scenario == "suppress-fastest") & (t.development_f == 1)].set_index("policy")
    assert {"fixed@hold-of-meridian-r", "fixed@cost-of-meridian-r", "grid-1s", "grid-86400s", "oracle"} <= set(sc.index)
    assert sc.loc["fixed@hold-of-meridian-r", "mean_hold_s"] == pytest.approx(sc.loc["meridian-r", "mean_hold_s"])
    assert sc.loc["fixed@cost-of-meridian-r", "holding_cost"] == pytest.approx(sc.loc["meridian-r", "holding_cost"])
    assert (a["amounts"].amount_mix.nunique() == len(E14.AMOUNT_MIXES)) and set(a["amounts"].amount_basis) == {"assigned"}


def test_the_hold_runs_from_the_diversion_not_from_the_start_of_the_trial():
    row, fake, _ = run(hold=9.0)
    assert row["release_ms"] - row["transfer_ms"] >= 9000
    assert row["release_ms"] - row["transfer_ms"] < 9000 + 2000          # released at the first poll after the hold


def test_a_negative_account_b_is_topped_up_so_a_release_is_not_refused_for_the_wrong_reason():
    env, fake, st, dspy, aspy, clock = make("omit_metadata")
    env.policy, env.hold_s = "fixed", 1.0
    fake.balance[B] = -5000                       # left over from an earlier payout that was undone on paper
    row = CL.run_trial(env, st, "meridian", 0, "r1")
    assert row["b_balance_before"] >= 0 and row["error"] == ""
    # the release came after the undo, so there was nothing to pay out and the funds were recovered
    assert row["release_state"] == "empty" and row["undone_final"] is True


def test_a_release_that_fails_for_another_reason_is_not_read_as_a_recovery():
    env, fake, st, dspy, aspy, clock = make("omit_metadata")
    env.policy, env.hold_s = "fixed", 1.0
    real = fake._route

    def refusing(method, path, d, acct):
        return fake._err("account_closed") if path == "/payouts" and method == "POST" else real(method, path, d, acct)

    fake._route = refusing
    row = CL.run_trial(env, st, "meridian", 0, "r1")
    assert row["release_state"].startswith("error:") and "account_closed" in row["error"]


def test_er14_exporter_writes_tables_with_consistent_denominators_and_the_tradeoff_figure(monkeypatch, tmp_path):
    from experiments.paper2 import common as P2C

    for name, sub in (("DERIVED", "derived"), ("TABLES", "tables"), ("FIGURES", "figures")):
        monkeypatch.setattr(P2C, name, str(tmp_path / sub))
    monkeypatch.setattr(E14, "QUICK", True)
    res = E14.run()
    assert set(res) == {"n", "digests", "claims_not_established", "claims_contradicted"}
    comp = pd.read_csv(tmp_path / "tables" / "er14_comparison.csv")
    assert (comp.n_run + comp.refused == comp.n).all()
    assert (comp.recovered + comp.late + comp.unresolved + comp.action_failed == comp.n_run).all()
    ran = comp[comp.n_run > 0]
    assert ((ran.recovered / ran.n_run - ran.recovered_fraction).abs() < 1e-9).all()
    assert (comp.n_independent <= comp.n).all() and "certified_lower_bound" not in comp.columns
    note = (tmp_path / "tables" / "er14_comparison.md").read_text()
    assert "replay distribution" in note and "assigned" in note
    trade = pd.read_csv(tmp_path / "tables" / "supplement" / "er14_tradeoff.csv")
    assert {"policy", "equal-hold/cost", "grid"} <= set(trade.kind)
    assert (tmp_path / "figures" / "er14_tradeoff.png").stat().st_size > 1000
    doc = json.loads((tmp_path / "derived" / "er14_policies.json").read_text())
    assert doc["principal_development_f"] == 1 and set(doc["holds_by_f"]) == {"f0", "f1"}
    assert PC.hold_from_frozen(str(tmp_path / "derived" / "er14_policies.json"), "fixed", 1000) > 0
