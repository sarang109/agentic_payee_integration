"""E-R9 analysis (card-rail observers measured jointly): clock correction and its refusals, a known injected delay
structure and a known injected common cause recovered from synthetic harness files, the H16 verdict where independence
holds and where it does not, the settings read from Amendment 2, and the tables. Offline; temporary directories."""

import json
import os
import types

import numpy as np
import pandas as pd
import pytest

from experiments.paper2 import common as P2C
from experiments.paper2 import er3_correlation, profiles
from experiments.paper2 import er9_card_observers as E9

T0 = 1_700_000_000 * 10 ** 9
SKEW = {"vm": 3.2, "laptop": -1.1}            # host clock minus true time, seconds
CLOCK_UNC = 0.01


@pytest.fixture
def p2dirs(tmp_path, monkeypatch):
    raw, der, tab, fig = (tmp_path / d for d in ("raw", "derived", "tables", "figures"))
    raw.mkdir()
    for mod in (P2C, profiles, er3_correlation, E9):
        monkeypatch.setattr(mod, "RAW", str(raw), raising=False)
    monkeypatch.setattr(P2C, "DERIVED", str(der))
    monkeypatch.setattr(P2C, "TABLES", str(tab))
    monkeypatch.setattr(P2C, "FIGURES", str(fig))
    monkeypatch.setattr(P2C, "QUICK", True)
    monkeypatch.setattr(E9, "QUICK", True)
    monkeypatch.setattr(E9, "AMENDMENT2", str(tmp_path / "paper2_amendment2.yaml"))
    return types.SimpleNamespace(raw=raw, derived=der, tables=tab, tmp=tmp_path)


def write_clock(raw, host, skew=None, unc=CLOCK_UNC, offsets=None):
    """A clock record: offset_s is true time minus the host clock, as the harness writes it."""
    offs = offsets if offsets is not None else [-(SKEW[host] if skew is None else skew)]
    pd.DataFrame([{"host": host, "time_utc": "x", "server": "n", "samples_asked": 8, "samples_ok": 8, "offset_s": o,
                   "uncertainty_s": unc, "rtt_median_s": 2 * unc, "rtt_min_s": unc, "spread_s": 0.0}
                  for o in offs]).to_csv(os.path.join(raw, f"er9_clock_{host}.csv"), index=False)


def write_run(raw, delays, roles=("events", "objects"), hosts=("vm", "laptop"), run="run-a", producer_host="vm",
              clocks=True, step_s=2.0, status=None):
    """Synthetic harness files for payments created every ``step_s`` s: producer rows and one observer file per
    role. ``delays`` is an (n, len(roles)) array of true delays in seconds, inf = never seen. Each host stamps true
    time plus its skew."""
    delays = np.asarray(delays, dtype=float)
    n = len(delays)
    base = T0 + np.arange(n, dtype=np.int64) * round(step_s * 1e9)
    sk = lambda h: round(SKEW[h] * 1e9)           # noqa: E731
    pd.DataFrame({"run": run, "seq": np.arange(n), "pid_hash": [f"h{i:010d}" for i in range(n)],
                  "created_ns": base + sk(producer_host), "confirmed_ns": base + sk(producer_host) + 300_000_000,
                  "status": status if status is not None else "succeeded", "replayed": 0, "host": producer_host,
                  "time_utc": "x", "environment": "test-mode", "workers": 1, "pause_s": 0.0}
                 ).to_csv(os.path.join(raw, "er9_producer.csv"), index=False)
    for k, (role, host) in enumerate(zip(roles, hosts)):
        seen = np.isfinite(delays[:, k])
        pd.DataFrame({"run": run, "seq": np.arange(n)[seen], "role": role,
                      "pid_hash": [f"h{i:010d}" for i in np.arange(n)[seen]], "kind": "x",
                      "first_seen_ns": base[seen] + np.round(delays[seen, k] * 1e9).astype(np.int64) + sk(host),
                      "poll_interval_s": 0.5, "host": host, "since_unix": 0, "time_utc": "x",
                      "environment": "test-mode"}).to_csv(os.path.join(raw, f"er9_obs_{role}.csv"), index=False)
    if clocks:
        for h in set(hosts) | {producer_host}:
            write_clock(raw, h)


def independent_delays(rng, n, p_late=(0.1, 0.1), fast=(0.3, 0.5), late=5.0):
    """Each observer is late (delay 5 s) with its own probability, independently of the others."""
    d = np.stack([rng.uniform(*fast, n) for _ in p_late], axis=1)
    return np.where(rng.random(d.shape) < np.asarray(p_late), late, d)


# ------------------------------------------------------------------ clock correction and refusals

def test_known_delays_are_recovered_through_different_host_clocks(p2dirs):
    d = np.column_stack([np.full(50, 0.8), np.full(50, 0.3)])
    write_run(p2dirs.raw, d)
    dl = E9.load_delays(str(p2dirs.raw))
    assert dl.observers == ["events", "objects"] and dl.hosts == {"events": "vm", "objects": "laptop"}
    assert np.allclose(dl.d[:, 0], 0.8, atol=1e-6) and np.allclose(dl.d[:, 1], 0.3, atol=1e-6)
    assert dl.clock_uncertainty_s == pytest.approx(2 * CLOCK_UNC)       # observer host plus producer host
    assert dl.clocks["laptop"].offset_s == pytest.approx(1.1)


def test_without_the_correction_the_delays_would_be_wrong(p2dirs):
    """The synthetic skews are large: with the laptop's offset recorded as zero its delay is off by its skew."""
    write_run(p2dirs.raw, np.column_stack([np.full(10, 0.8), np.full(10, 0.3)]))
    write_clock(p2dirs.raw, "laptop", skew=0.0)
    dl = E9.load_delays(str(p2dirs.raw))
    assert dl.d[0, 0] == pytest.approx(0.8, abs=1e-6)
    assert dl.d[0, 1] == pytest.approx(0.3 + SKEW["laptop"], abs=1e-6)


def test_silences_are_infinite_delays_and_counted(p2dirs):
    rng = np.random.default_rng(1)
    d = independent_delays(rng, 200)
    d[::10, 0] = np.inf
    write_run(p2dirs.raw, d)
    a = E9.analyse(str(p2dirs.raw), card_rail=False)
    row = a["delays"].set_index("observer")
    assert row.loc["events", "silent"] == 20 and row.loc["objects", "silent"] == 0
    assert row.loc["events", "payments"] == 200
    assert row.loc["objects", "p50"] == pytest.approx(np.median(d[:, 1]), abs=1e-6)


def test_a_host_without_a_clock_record_is_refused(p2dirs):
    write_run(p2dirs.raw, np.full((20, 2), 0.5))
    os.remove(p2dirs.raw / "er9_clock_laptop.csv")
    with pytest.raises(E9.ClockRefused, match="laptop"):
        E9.load_delays(str(p2dirs.raw))
    assert issubclass(E9.ClockRefused, P2C.Skip)
    with pytest.raises(P2C.Skip):
        E9.run()


def test_the_producers_host_needs_a_clock_record_too(p2dirs):
    write_run(p2dirs.raw, np.full((20, 2), 0.5))
    os.remove(p2dirs.raw / "er9_clock_vm.csv")
    with pytest.raises(E9.ClockRefused, match="vm"):
        E9.load_delays(str(p2dirs.raw))


def test_a_too_uncertain_offset_is_refused(p2dirs):
    write_run(p2dirs.raw, np.full((20, 2), 0.5))
    write_clock(p2dirs.raw, "laptop", unc=0.2)
    with pytest.raises(E9.ClockRefused, match="uncertain"):
        E9.load_delays(str(p2dirs.raw))
    assert E9.load_delays(str(p2dirs.raw), max_clock_uncertainty_s=0.25).clocks["laptop"].uncertainty_s == 0.2


def test_clock_drift_between_records_widens_the_uncertainty(p2dirs):
    write_run(p2dirs.raw, np.full((20, 2), 0.5))
    write_clock(p2dirs.raw, "laptop", offsets=[1.10, 1.12, 1.14])
    c = E9.load_delays(str(p2dirs.raw)).clocks["laptop"]
    assert c.offset_s == pytest.approx(1.12) and c.records == 3
    assert c.uncertainty_s == pytest.approx(0.02)                 # half the spread beats the 0.01 record uncertainty
    write_clock(p2dirs.raw, "laptop", offsets=[1.0, 1.2])
    with pytest.raises(E9.ClockRefused):
        E9.load_delays(str(p2dirs.raw))


def test_missing_inputs_are_a_skip(p2dirs):
    with pytest.raises(P2C.Skip, match="er9_producer"):
        E9.run()
    write_run(p2dirs.raw, np.full((20, 2), 0.5))
    os.remove(p2dirs.raw / "er9_obs_objects.csv")
    with pytest.raises(P2C.Skip, match="two observer files"):
        E9.run()


def test_failed_and_replayed_payments_are_dropped_and_hash_mismatches_refused(p2dirs):
    write_run(p2dirs.raw, np.full((10, 2), 0.5))
    prod = pd.read_csv(p2dirs.raw / "er9_producer.csv")
    prod.loc[0, "status"], prod.loc[1, "replayed"] = "error:card_declined", 1
    prod.to_csv(p2dirs.raw / "er9_producer.csv", index=False)
    dl = E9.load_delays(str(p2dirs.raw))
    assert dl.d.shape[0] == 8 and 0 not in dl.seq and 1 not in dl.seq
    assert dl.counts["dropped_failed"] == 1 and dl.counts["dropped_replayed"] == 1
    obs = pd.read_csv(p2dirs.raw / "er9_obs_events.csv")
    obs.loc[3, "pid_hash"] = "wrong"
    obs.to_csv(p2dirs.raw / "er9_obs_events.csv", index=False)
    with pytest.raises(ValueError, match="hash"):
        E9.load_delays(str(p2dirs.raw))


def test_several_runs_need_a_choice(p2dirs):
    write_run(p2dirs.raw, np.full((5, 2), 0.5))
    prod = pd.read_csv(p2dirs.raw / "er9_producer.csv")
    pd.concat([prod, prod.assign(run="run-b")]).to_csv(p2dirs.raw / "er9_producer.csv", index=False)
    with pytest.raises(ValueError, match="run_id"):
        E9.load_delays(str(p2dirs.raw))
    assert E9.load_delays(str(p2dirs.raw), run_id="run-a").run == "run-a"


def test_the_request_time_is_the_default_origin(p2dirs):
    write_run(p2dirs.raw, np.full((5, 2), 0.5))
    created = E9.load_delays(str(p2dirs.raw)).d
    confirmed = E9.load_delays(str(p2dirs.raw), origin="confirmed").d
    assert np.allclose(created - confirmed, 0.3, atol=1e-6)
    with pytest.raises(ValueError):
        E9.load_delays(str(p2dirs.raw), origin="sent")


# ------------------------------------------------------------------ H16

def test_h16_is_rejected_when_the_observers_are_independent():
    d = independent_delays(np.random.default_rng(3), 2000)
    h = E9.h16_test(d, 1.0, "exact", 500)
    assert h["verdict"] == "rejected" and not h["supported"]
    assert h["ci_exact_low"] <= h["independence"] <= h["ci_exact_high"]
    assert h["independence"] == pytest.approx(0.01, abs=0.004)
    assert E9.h16_test(d, 1.0, "bootstrap", 500)["verdict"] == "rejected"


def test_h16_is_supported_when_a_common_cause_silences_both_observers():
    rng = np.random.default_rng(4)
    d = independent_delays(rng, 2000, p_late=(0.05, 0.05))
    d[rng.random(2000) < 0.05] = 30.0                                # the common cause: both late together
    h = E9.h16_test(d, 1.0, "exact", 500)
    assert h["verdict"] == "supported" and h["supported"]
    assert h["ci_exact_low"] > h["independence"] and h["observed"] > 4 * h["independence"]
    assert E9.h16_test(d, 1.0, "bootstrap", 500)["verdict"] == "supported"


def test_h16_is_not_supported_when_the_observers_cover_for_each_other():
    n = 2000
    d = np.full((n, 2), 0.4)
    d[0::10, 0] = 9.0                                                 # one late, the other on time: never both late
    d[5::10, 1] = 9.0
    h = E9.h16_test(d, 1.0, "exact", 500)
    assert h["silent_joint"] == 0 and h["verdict"].startswith("not supported")


def test_h16_with_no_silence_and_no_independent_silence_is_rejected_not_supported():
    h = E9.h16_test(np.full((300, 3), 0.2), 1.0, "exact", 200)
    assert h["observed"] == 0.0 and h["independence"] == 0.0 and h["verdict"] == "rejected"


def test_h16_validates_its_inputs():
    with pytest.raises(ValueError):
        E9.h16_test(np.ones((5, 2)), 1.0, "wilson")
    with pytest.raises(ValueError):
        E9.h16_test(np.ones((0, 2)), 1.0)


def test_h16_through_the_harness_files_and_the_clock_correction(p2dirs):
    rng = np.random.default_rng(5)
    d = independent_delays(rng, 1500, p_late=(0.05, 0.05))
    d[rng.random(1500) < 0.05] = 30.0
    write_run(p2dirs.raw, d)
    a = E9.analyse(str(p2dirs.raw), cfg_t(), card_rail=False)
    assert a["h16"]["verdict"] == "supported" and a["h16"]["t_s"] == 1.0
    assert a["quorum"].loc[0, "observed_quorum"] < a["quorum"].loc[0, "independent"]
    assert a["quorum"].loc[0, "robust_LP_pairwise"] <= a["quorum"].loc[0, "observed_quorum"] + 1e-9
    assert a["on_time"]["joint_silence"] == pytest.approx(a["h16"]["observed"])

    ind = independent_delays(np.random.default_rng(6), 1500)
    write_run(p2dirs.raw, ind)
    assert E9.analyse(str(p2dirs.raw), cfg_t(), card_rail=False)["h16"]["verdict"] == "rejected"


def cfg_t(t=1.0, ci="exact", unc=0.05):
    return {"t_s": t, "ci": ci, "resamples": 300, "max_clock_uncertainty_s": unc, "amendment_found": False,
            "t_s_source": "test", "ci_source": "test"}


def test_h16_stability_under_clock_uncertainty_is_reported(p2dirs):
    """A common cause that lands at 1.005 s sits just past the threshold: a shift of the clock uncertainty moves it
    across, and the verdict with it."""
    rng = np.random.default_rng(14)
    d = independent_delays(rng, 2000, p_late=(0.05, 0.05))
    d[rng.random(2000) < 0.05] = 1.005
    write_run(p2dirs.raw, d)
    a = E9.analyse(str(p2dirs.raw), cfg_t(), card_rail=False)
    assert a["h16_stable_under_clock_uncertainty"] is False
    sens = a["h16_clock_sensitivity"]
    assert list(sens["t_s"]) == pytest.approx([1.0 - 0.02, 1.0, 1.0 + 0.02])
    assert list(sens["verdict"]) == ["supported", "supported", "rejected"]


# ------------------------------------------------------------------ settings from Amendment 2

def amendment(path, **params):
    import yaml

    with open(path, "w") as fh:
        yaml.safe_dump({"amendment": 2, "hypotheses": {"H16": {"parameters": params}}}, fh)


def test_defaults_are_used_and_labelled_when_the_amendment_is_absent(p2dirs):
    s = E9.settings()
    assert s["t_s"] == E9.DEFAULT_T_S and not s["amendment_found"]
    assert s["t_s_source"].startswith("default") and s["ci"] == "exact"


def test_the_amendment_sets_the_threshold_and_rule(p2dirs):
    amendment(E9.AMENDMENT2, t_s=2.5, ci="bootstrap", resamples=2000, max_clock_uncertainty_s=0.02)
    s = E9.settings()
    assert (s["t_s"], s["ci"], s["resamples"], s["max_clock_uncertainty_s"]) == (2.5, "bootstrap", 2000, 0.02)
    assert s["amendment_found"] and s["t_s_source"] == "amendment 2" and s["ci_source"] == "amendment 2"


def test_values_still_marked_confirm_fall_back_to_the_default(p2dirs):
    amendment(E9.AMENDMENT2, t_s="confirm", ci="exact")
    s = E9.settings()
    assert s["t_s"] == E9.DEFAULT_T_S and s["t_s_source"].startswith("default") and s["ci_source"] == "amendment 2"


def test_an_unknown_interval_rule_is_refused(p2dirs):
    amendment(E9.AMENDMENT2, ci="wald")
    with pytest.raises(ValueError):
        E9.settings()


# ------------------------------------------------------------------ log-delay correlation (exploratory)

def test_an_injected_log_delay_correlation_is_recovered_with_its_interval(p2dirs):
    rng = np.random.default_rng(7)
    rho = 0.7
    z = rng.multivariate_normal([0, 0], [[1, rho], [rho, 1]], size=1500)
    write_run(p2dirs.raw, np.exp(np.log(0.5) + 0.4 * z))
    a = E9.analyse(str(p2dirs.raw), cfg_t(t=5.0), card_rail=False)
    row = a["log_delay"].iloc[0]
    assert row["pearson_log_delay"] == pytest.approx(rho, abs=0.05)
    assert row["ci95_low"] < rho < row["ci95_high"] and row["ci95_low"] > 0.6
    assert row["status"] == E9.EXPLORATORY and row["n_both"] == 1500


def test_independent_delays_show_no_log_delay_correlation(p2dirs):
    rng = np.random.default_rng(8)
    write_run(p2dirs.raw, np.exp(np.log(0.5) + 0.4 * rng.standard_normal((1500, 2))))
    row = E9.analyse(str(p2dirs.raw), cfg_t(t=5.0), card_rail=False)["log_delay"].iloc[0]
    assert row["ci95_low"] < 0 < row["ci95_high"]


def test_a_third_observer_is_handled_and_k_is_reported(p2dirs):
    rng = np.random.default_rng(9)
    d = independent_delays(rng, 400, p_late=(0.1, 0.1, 0.1))
    write_run(p2dirs.raw, d, roles=("events", "objects", "webhook"), hosts=("vm", "laptop", "vm"))
    a = E9.analyse(str(p2dirs.raw), cfg_t(), card_rail=False)
    assert a["k"] == 3 and a["observers"] == ["events", "objects", "webhook"]
    assert list(a["quorum"]["f"]) == [0, 1, 2] and len(a["log_delay"]) == 3
    assert a["h16"]["independence"] == pytest.approx(np.prod(1 - np.array(a["h16"]["p_on_time"])))


# ------------------------------------------------------------------ the E-R4 view and the tables

def test_card_rail_rows_compare_assumed_and_measured_observers(p2dirs):
    rng = np.random.default_rng(10)
    d = independent_delays(rng, 300, p_late=(0.05, 0.05))
    d[::25] = np.inf                                                  # 12 payments neither observer ever saw
    d[3::25, 0] = np.inf                                              # and 12 that only the first missed
    write_run(p2dirs.raw, d)
    rows = E9.analyse(str(p2dirs.raw), cfg_t())["card_rail"]
    assert set(rows["observers"]) == {"assumed (config/rails.yaml)", "measured (E-R9)"}
    assert list(rows["f"]) == [0, 1, 0, 1]
    meas = rows[rows["observers"].str.startswith("measured")].set_index("f")
    assumed = rows[rows["observers"].str.startswith("assumed")]
    assert assumed[["copula", "robust", "empirical"]].isna().all().all()     # independence only, as in E-R4
    vals = meas[["independent", "copula", "robust", "empirical"]]
    assert ((vals >= 0) & (vals <= 1)).all().all()
    assert (meas["N"] == 2).all()
    # 4% of payments are never seen by either observer, so f = 0 cannot exceed 0.96 times the response success
    assert meas.loc[0, "empirical"] < 0.97 and meas.loc[1, "empirical"] < meas.loc[0, "empirical"] - 0.03
    assert (meas["robust"] <= meas["empirical"] + 1e-9).all()         # the LP is the least value the data allow
    assert meas.loc[1, "robust"] == pytest.approx(meas.loc[1, "empirical"])      # f = 1 with two observers: p_12


def test_run_writes_the_tables_and_json_with_the_default_flagged(p2dirs):
    rng = np.random.default_rng(11)
    d = independent_delays(rng, 300)
    write_run(p2dirs.raw, d)
    out = E9.run()
    assert out["H16"] in ("rejected", "supported") and out["observers"] == ["events", "objects"]
    assert out["t_source"].startswith("default")
    for name in ("er9_delays", "er9_quorum", "er9_h16", "er9_logdelay_pairs", "er9_card_rail"):
        assert (p2dirs.tmp / "tables" / f"{name}.md").exists() and (p2dirs.tmp / "tables" / f"{name}.csv").exists()
    for name in ("er9_threshold_sweep", "er9_h16_clock_sensitivity", "er9_clock"):
        assert (p2dirs.tmp / "tables" / "supplement" / f"{name}.csv").exists()
    h16 = (p2dirs.tmp / "tables" / "er9_h16.md").read_text()
    assert "default" in h16 and "k = 2" in h16 and "one Stripe account in test mode" in h16
    assert "SNTP" in h16 and "quantised" in h16
    js = json.loads((p2dirs.derived / "er9_card_observers.json").read_text())
    assert js["h16"]["verdict"] == out["H16"] and js["t_source"].startswith("default") and js["k"] == 2
    assert js["clock_uncertainty_s"] == pytest.approx(2 * CLOCK_UNC)


def test_run_reads_t_and_the_rule_from_the_amendment(p2dirs):
    rng = np.random.default_rng(12)
    write_run(p2dirs.raw, independent_delays(rng, 300))
    amendment(E9.AMENDMENT2, t_s=2.0, ci="bootstrap", resamples=200)
    out = E9.run()
    assert out["t_s"] == 2.0 and out["t_source"] == "amendment 2"
    assert "bootstrap" in (p2dirs.tmp / "tables" / "er9_h16.md").read_text()
    sweep = pd.read_csv(p2dirs.tmp / "tables" / "supplement" / "er9_threshold_sweep.csv")
    assert 2.0 in set(sweep["t_s"]) and 0.5 in set(sweep["t_s"])


def test_analyse_writes_nothing(p2dirs):
    write_run(p2dirs.raw, independent_delays(np.random.default_rng(13), 100))
    E9.analyse(str(p2dirs.raw), cfg_t(), card_rail=False)
    assert not (p2dirs.tmp / "tables").exists() and not p2dirs.derived.exists()
