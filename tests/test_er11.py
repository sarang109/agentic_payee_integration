"""E-R11 runner (T6 anytime-valid certification) offline, in a temporary results tree."""

import types

import numpy as np
import pandas as pd
import pytest

from experiments.paper2 import common as P2C
from experiments.paper2 import er11_anytime as E11
from meridian.rws import certify as C


@pytest.fixture()
def dirs(tmp_path, monkeypatch):
    raw, der, tab, fig = (tmp_path / d for d in ("raw", "derived", "tables", "figures"))
    raw.mkdir()
    monkeypatch.setattr(P2C, "RAW", str(raw))
    monkeypatch.setattr(P2C, "DERIVED", str(der))
    monkeypatch.setattr(P2C, "TABLES", str(tab))
    monkeypatch.setattr(P2C, "FIGURES", str(fig))
    monkeypatch.setattr(E11, "QUICK", True)
    return types.SimpleNamespace(raw=raw, derived=der, tables=tab, figures=fig)


def _stream(path, ok):
    pd.DataFrame({"trial": range(len(ok)), "action": "void", "environment": "test-mode", "ok": ok}).to_csv(
        path, index=False)


def test_run_writes_tables_and_the_h17_rule(dirs):
    _stream(dirs.raw / "stripe_void.csv", [True] * 735)
    _stream(dirs.raw / "stripe_transfer_reversal.csv", [True] * 719 + [False, False] + [True] * 300)
    out = E11.run()
    for name in ("er11_revocation", "er11_coverage", "er11_trials", "er11_replay"):
        assert (dirs.tables / f"{name}.md").exists() and (dirs.tables / f"{name}.csv").exists()
    assert (dirs.derived / "er11_anytime.json").exists()
    assert out["max_cs_miscoverage"] <= E11.DELTA
    assert out["h17_margin"] in E11.MARGINS and out["h17_window"] in E11.WINDOWS
    assert out["h17_revoke_within"] is not None and 0 < out["h17_revoke_within"] < E11.POST_HORIZON

    cov = pd.read_csv(dirs.tables / "er11_coverage.csv")
    assert (cov["cs_miscoverage"] <= E11.DELTA).all()
    assert (cov["cp_reissued_miscoverage"] > cov["cs_miscoverage"]).all()

    trials = pd.read_csv(dirs.tables / "er11_trials.csv").set_index("alpha")
    assert trials.loc["1.0", "failures_0"] == 984 and trials.loc["100.0", "failures_0"] == 472
    assert trials.loc["fixed-n CP", "failures_0"] == 299

    rep = pd.read_csv(dirs.tables / "er11_replay.csv").set_index("stream")
    void, rev = rep.loc["stripe_void.csv"], rep.loc["stripe_transfer_reversal.csv"]
    assert void["cs_issue_n_margin0"] == 472 and void["cp_lower_at_fixed_n"] == pytest.approx(0.05 ** (1 / 299))
    assert void["revocations_after_issue"] == 0
    # issued with margin 1 at 717; two failures at 720 and 721 exceed what 721 outcomes allow: one revocation
    assert rev["cs_issue_n_margin1"] == 717 and rev["revocations_after_issue"] == 1

    tab = pd.read_csv(dirs.tables / "er11_revocation.csv")
    reg = tab[tab["registered"]]
    assert len(reg) == 1 and reg["stationary_false_revocation"].iloc[0] <= E11.DELTA


def test_missing_streams_skip(dirs):
    with pytest.raises(P2C.Skip):
        E11.run()


def test_vectorised_monitor_matches_anytime_monitor():
    rng = np.random.default_rng(1)
    fail = rng.random((6, 1500)) >= np.r_[np.full(700, 0.999), np.full(800, 0.97)]
    fm = E11.max_failures(1500)
    for window, margin in ((None, 0), (None, 1), (800, 1)):
        st = E11.standing(fail, fm, window, margin)
        for row, path in enumerate(fail):
            m = C.AnytimeMonitor(E11.TARGET, E11.DELTA, E11.ALPHA, window=window)
            up, states = False, []
            for x in path:
                m.update(int(not x))
                up = (up and not m.revoked()) or m.issuable(margin)
                states.append(up)
            assert np.array_equal(st[row], np.array(states))


def test_max_failures_is_the_certification_boundary():
    fm = E11.max_failures(1200)
    assert fm[471] == -1 and fm[472] == 0 and fm[717] == 1 and fm[716] == 0
    for n in (500, 900, 1200):
        f = fm[n]
        assert C.cs_lower(n - f, n, E11.DELTA, E11.ALPHA) >= E11.TARGET > C.cs_lower(n - f - 1, n, E11.DELTA, E11.ALPHA)


REGISTERED = {"value": 0.99, "alpha": 100, "margin": 1, "window": 2000, "n_post_drift": 636, "stationary_p": 0.999,
              "drifted_p": 0.98, "stationary_length": 10_000, "drift_point": 4_000, "paths": 2000, "seed_offset": 21}


def test_confirm_h17_uses_the_registered_numbers_on_a_fresh_seed():
    from experiments.paper2 import er11_anytime as E

    v = E.confirm_h17(REGISTERED, paths=300)
    assert v["seed"] == E.SEED + 21 and v["window"] == 2000 and v["margin"] == 1 and v["n_post_drift"] == 636
    assert 0 <= v["revoked_fraction"] <= 1 and v["standing_at_drop"] > 250
    assert v["revoked_ci95"][0] <= v["revoked_fraction"] <= v["revoked_ci95"][1]
    assert v["false_revocation_rate"] < 0.1 and isinstance(v["supported"], bool)


def test_confirm_h17_is_not_supported_when_revocation_is_too_slow():
    from experiments.paper2 import er11_anytime as E

    v = E.confirm_h17({**REGISTERED, "n_post_drift": 20}, paths=300)   # far too few outcomes to revoke
    assert v["revoked_ci95"][1] < 0.95 and not v["supported"]


def test_confirm_h17_requires_a_full_window_at_the_drop():
    import pytest

    from experiments.paper2 import er11_anytime as E

    with pytest.raises(ValueError):
        E.confirm_h17({**REGISTERED, "drift_point": 1000}, paths=10)


def test_registered_h17_reads_amendment_two(tmp_path):
    from experiments.paper2 import er11_anytime as E

    p = tmp_path / "paper2_amendment2.yaml"
    assert E.registered_h17(str(p)) is None
    p.write_text("hypotheses:\n  H17:\n    parameters: {alpha: 100, margin: 1, window: 2000}\n")
    assert E.registered_h17(str(p)) == {"alpha": 100, "margin": 1, "window": 2000}
    assert E.registered_h17()["n_post_drift"] == 636        # the locked amendment itself
