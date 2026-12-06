"""E-R8 runner (Paper 2): bounds, latencies and the hypotheses H14, H15, H18 from the three arms' CSVs, on synthetic
files in a temporary directory and on rows written by the harness itself. Offline."""

import json
import types

import pandas as pd
import pytest

from experiments.measure import stripe_closed_loop as CL
from experiments.paper2 import common as P2C
from experiments.paper2 import er8_closed_loop as E8
from meridian.rws.certify import cp_lower, cp_upper, cs_lower
from tests.test_closed_loop import make


@pytest.fixture
def p2dirs(tmp_path, monkeypatch):
    raw, der, tab, fig = (tmp_path / d for d in ("raw", "derived", "tables", "figures"))
    raw.mkdir()
    monkeypatch.setattr(P2C, "RAW", str(raw))
    monkeypatch.setattr(P2C, "DERIVED", str(der))
    monkeypatch.setattr(P2C, "TABLES", str(tab))
    monkeypatch.setattr(P2C, "FIGURES", str(fig))
    monkeypatch.setattr(E8, "AMENDMENT2", str(tmp_path / "paper2_amendment2.yaml"))
    return types.SimpleNamespace(raw=raw, derived=der, tables=tab, amendment=tmp_path / "paper2_amendment2.yaml")


def row(trial, arm, **kw):
    r = {c: "" for c in CL.COLUMNS}
    r.update(trial=trial, arm=arm, diverted="True", retry="False", transfer_ms=100)
    r.update(kw)
    return r


def undone(trial, arm="meridian", detect=400, finality=900, **kw):
    r = dict(detected="True", first_actionable_source="object-poll", first_actionable_ms=100 + detect,
             decision_ms=100 + detect, action="transfer_reversal", action_ms=100 + detect + 50, action_latency_ms=300,
             finality_ms=100 + finality, status="undone", fallback_used="False", balance_ok="True",
             undone_final="True", events_report_ms=3100, object_report_ms=500, error="")
    r.update(kw)
    return row(trial, arm, **r)


def failed(trial, arm="meridian", **kw):
    return undone(trial, arm, **{"status": "not_undone", "balance_ok": "False", "undone_final": "False", **kw})


def write(p2dirs, arm, rows):
    pd.DataFrame(rows, columns=CL.COLUMNS).to_csv(p2dirs.raw / E8.FILES[arm], index=False)


def benign(trial, false=False, **kw):
    return row(trial, "benign", **{"status": "no_action", "detected": "False", "false_action": str(false),
                                   "events_report_ms": 3100, "object_report_ms": 500, **kw})


def hold_out(trial, **kw):
    return undone(trial, "no_hold", **{"payout_state": "pending", "balance_ok": "False", "undone_final": "False",
                                       **kw})


def good(p2dirs, n=299):
    write(p2dirs, "meridian", [undone(i) for i in range(n)])
    write(p2dirs, "no_hold", [hold_out(i) for i in range(50)])
    write(p2dirs, "benign", [benign(i) for i in range(n)])


# ------------------------------------------------------------------ the registered numbers

def test_zero_failures_in_the_registered_sizes_support_all_three_hypotheses(p2dirs):
    good(p2dirs)
    v = E8.run()
    assert v["H14"] and v["H15"] and v["H18"] and "default thresholds" in v["thresholds"]
    out = json.load(open(p2dirs.derived / "er8_closed_loop.json"))
    m, h, b = out["arms"]["meridian"], out["arms"]["no_hold"], out["arms"]["benign"]
    assert m["n"] == 299 and m["undone"] == 299 and m["cp_lower"] == pytest.approx(cp_lower(299, 299, 0.05))
    assert m["cp_lower"] >= 0.99 and m["cs_lower"] == pytest.approx(cs_lower(299, 299, 0.05, 100.0))
    assert m["cs_lower"] < m["cp_lower"] and m["cs_alpha"] == 100.0           # the price of anytime validity
    assert h["n"] == 50 and h["undone"] == 0 and h["undone_rate"] == 0 and h["loop_undone"] == 50
    assert h["undone_but_funds_out"] == 50
    assert b["n"] == 299 and b["false_undo"] == 0 and b["false_undo_cp_upper"] == pytest.approx(cp_upper(0, 299, 0.05))
    assert b["false_undo_cp_upper"] <= 0.01
    assert out["required_trials"] == {"cp_zero_failures": 299, "anytime_zero_failures": 472}
    assert out["verdict"]["H14"]["supported"] is True


def test_tables_are_written_with_the_labelled_anytime_column(p2dirs):
    good(p2dirs, 40)
    E8.run()
    main = pd.read_csv(p2dirs.tables / "er8_closed_loop.csv")
    assert list(main["arm"]) == ["meridian", "no_hold", "benign"]
    assert "cs_lower_95_alpha100" in main and "cp_lower_95" in main
    text = (p2dirs.tables / "er8_closed_loop.md").read_text()
    assert "anytime-valid" in text and "Clopper-Pearson" in text and "default thresholds" in text
    hyp = pd.read_csv(p2dirs.tables / "er8_hypotheses.csv")
    assert list(hyp["hypothesis"]) == ["H14", "H15", "H18"]
    assert not hyp["supported"].iloc[0]                                            # 40 trials cannot reach 0.99
    assert (p2dirs.tables / "er8_latency.md").exists()


def test_latencies_are_in_seconds_from_the_diversion(p2dirs):
    write(p2dirs, "meridian", [undone(i, detect=400 + i, finality=900 + i) for i in range(10)])
    write(p2dirs, "no_hold", [hold_out(i) for i in range(5)])
    write(p2dirs, "benign", [benign(i) for i in range(5)])
    E8.run()
    lat = pd.read_csv(p2dirs.tables / "er8_latency.csv").set_index(["arm", "metric"])
    assert lat.loc[("meridian", "detection_s"), "p50"] == pytest.approx(0.4045)
    assert lat.loc[("meridian", "decision_s"), "n"] == 10
    assert lat.loc[("meridian", "action_api_s"), "p50"] == pytest.approx(0.3)
    assert lat.loc[("meridian", "finality_s"), "max"] == pytest.approx(0.909)
    assert lat.loc[("meridian", "events_first_report_s"), "p50"] == pytest.approx(3.0)
    assert lat.loc[("meridian", "object_first_report_s"), "p50"] == pytest.approx(0.4)
    assert ("benign", "detection_s") not in lat.index and ("benign", "events_first_report_s") in lat.index


# ------------------------------------------------------------------ kill rules

def test_one_failure_in_299_fails_h14_and_the_failure_is_visible(p2dirs):
    write(p2dirs, "meridian", [undone(i) for i in range(298)] + [failed(298)])
    write(p2dirs, "no_hold", [hold_out(i) for i in range(50)])
    write(p2dirs, "benign", [benign(i) for i in range(299)])
    v = E8.run()
    assert v["H14"] is False and v["H15"] and v["H18"]
    m = json.load(open(p2dirs.derived / "er8_closed_loop.json"))["arms"]["meridian"]
    assert m["undone"] == 298 and m["cp_lower"] == pytest.approx(cp_lower(298, 299, 0.05)) and m["cp_lower"] < 0.99
    assert m["status"] == {"undone": 298, "not_undone": 1}


def test_h15_fails_when_the_no_hold_arm_recovers_more_than_five_percent(p2dirs):
    write(p2dirs, "meridian", [undone(i) for i in range(299)])
    write(p2dirs, "no_hold", [undone(i, "no_hold", payout_state="pending") for i in range(3)]
          + [hold_out(i) for i in range(3, 50)])
    write(p2dirs, "benign", [benign(i) for i in range(299)])
    v = E8.run()
    assert v["H15"] is False                      # 3 / 50 = 0.06 > 0.05
    assert json.load(open(p2dirs.derived / "er8_closed_loop.json"))["verdict"]["H15"]["undone"] == 3


def test_h18_fails_with_one_false_undo_in_299(p2dirs):
    write(p2dirs, "meridian", [undone(i) for i in range(299)])
    write(p2dirs, "no_hold", [hold_out(i) for i in range(50)])
    write(p2dirs, "benign", [benign(i, false=(i == 7), status="undone" if i == 7 else "no_action")
                             for i in range(299)])
    v = E8.run()
    b = json.load(open(p2dirs.derived / "er8_closed_loop.json"))["arms"]["benign"]
    assert v["H18"] is False and b["false_undo"] == 1
    assert b["false_undo_cp_upper"] == pytest.approx(cp_upper(1, 299, 0.05))


# ------------------------------------------------------------------ exclusions and duplicates

def test_setup_errors_and_refused_payouts_are_excluded_and_counted_and_the_last_row_counts(p2dirs):
    meridian = [row(0, "meridian", diverted="False", retry="True", error="boom"), undone(0)]    # retried, then done
    meridian += [undone(i) for i in range(1, 5)] + [row(5, "meridian", diverted="False", retry="True", error="x")]
    write(p2dirs, "meridian", meridian)
    write(p2dirs, "no_hold", [hold_out(0), undone(1, "no_hold", payout_state="refused:balance_insufficient"),
                              hold_out(2)])
    write(p2dirs, "benign", [benign(0)])
    E8.run()
    arms = json.load(open(p2dirs.derived / "er8_closed_loop.json"))["arms"]
    m, h = arms["meridian"], arms["no_hold"]
    assert m["n"] == 5 and m["rows"] == 6 and m["excluded_setup_errors"] == 1 and m["undone"] == 5
    assert h["n"] == 2 and h["excluded_invalid"] == 1 and h["undone"] == 0


def test_unresolved_and_error_trials_count_against_the_arm(p2dirs):
    rows = [undone(i) for i in range(8)]
    rows.append(row(8, "meridian", status="unresolved", detected="False", undone_final="False",
                    error="no actionable report within 120 s"))
    rows.append(failed(9, fallback_used="True"))
    write(p2dirs, "meridian", rows)
    write(p2dirs, "no_hold", [hold_out(0)])
    write(p2dirs, "benign", [benign(0)])
    E8.run()
    m = json.load(open(p2dirs.derived / "er8_closed_loop.json"))["arms"]["meridian"]
    assert m["n"] == 10 and m["undone"] == 8 and m["detected"] == 9 and m["errors"] == 1 and m["fallback_used"] == 1
    assert m["status"] == {"undone": 8, "unresolved": 1, "not_undone": 1}


def test_fallback_undone_is_counted_apart(p2dirs):
    rows = [undone(i) for i in range(4)] + [undone(4, fallback_used="True")]
    write(p2dirs, "meridian", rows)
    write(p2dirs, "no_hold", [hold_out(0)])
    write(p2dirs, "benign", [benign(0)])
    E8.run()
    m = json.load(open(p2dirs.derived / "er8_closed_loop.json"))["arms"]["meridian"]
    assert m["fallback_used"] == 1 and m["fallback_undone"] == 1


# ------------------------------------------------------------------ Amendment 2 thresholds

def test_thresholds_default_when_amendment_2_does_not_exist(p2dirs):
    th, src = E8.thresholds()
    assert th == E8.DEFAULTS and src["amendment2"] is False and "default thresholds" in src["statement"]


def test_thresholds_come_from_amendment_2_when_it_has_them(p2dirs):
    p2dirs.amendment.write_text("hypotheses:\n  H14: {threshold: 0.95, delta: 0.05}\n  H15: {threshold: 0.1}\n"
                                "  H18: {threshold: 0.02, delta: 0.05}\nanalysis: {cs_alpha: 1000}\n")
    th, src = E8.thresholds()
    assert th["H14.threshold"] == 0.95 and th["H15.threshold"] == 0.1 and th["H18.threshold"] == 0.02
    assert th["cs_alpha"] == 1000.0 and src["amendment2"] is True and src["defaults_used"] == []
    assert src["statement"] == "thresholds from Amendment 2"
    write(p2dirs, "meridian", [undone(i) for i in range(60)])
    write(p2dirs, "no_hold", [hold_out(i) for i in range(50)])
    write(p2dirs, "benign", [benign(i) for i in range(150)])
    v = E8.run()
    assert v["H14"] is True and v["H18"] is True and v["thresholds"] == "thresholds from Amendment 2"
    assert "cs_lower_95_alpha1000" in pd.read_csv(p2dirs.tables / "er8_closed_loop.csv")


def test_missing_keys_in_amendment_2_fall_back_and_say_so(p2dirs):
    p2dirs.amendment.write_text("hypotheses:\n  H14: {threshold: 0.97}\n")
    th, src = E8.thresholds()
    assert th["H14.threshold"] == 0.97 and th["H15.threshold"] == 0.05
    assert "H15.threshold" in src["defaults_used"] and "default thresholds for" in src["statement"]


# ------------------------------------------------------------------ inputs

def test_skip_when_an_arm_is_missing(p2dirs):
    write(p2dirs, "meridian", [undone(0)])
    with pytest.raises(P2C.Skip, match="stripe_closed_loop_no_hold.csv"):
        E8.run()


def test_the_runner_reads_what_the_harness_wrote(p2dirs):
    env, fake, client, _ = make()
    for arm in E8.ARMS:
        CL.run_arm(env, client, arm, 3, str(p2dirs.raw / E8.FILES[arm]), pause_s=0.0, run_id="r1")
    v = E8.run()
    arms = json.load(open(p2dirs.derived / "er8_closed_loop.json"))["arms"]
    assert arms["meridian"]["undone"] == 3 and arms["no_hold"]["undone"] == 0 and arms["benign"]["false_undo"] == 0
    assert arms["no_hold"]["undone_but_funds_out"] == 3 and arms["meridian"]["n"] == 3
    assert v["H14"] is False                       # three trials cannot certify 0.99
    lat = pd.read_csv(p2dirs.tables / "er8_latency.csv")
    assert {"detection_s", "finality_s", "events_first_report_s"} <= set(lat["metric"])
