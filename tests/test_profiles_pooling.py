"""Exploratory (Amendment 2) reversal evidence in experiments.paper2.profiles and the certified custodian hold in
er2_route.certified_rows, on synthetic CSVs in temporary directories. The registered fields must keep meaning the
route-only evidence."""

import numpy as np
import pandas as pd
import pytest

from experiments.paper2 import er2_route, profiles
from meridian.rws.certify import cp_lower

DELTA = 0.05


def _route(n, lat, fail=0):
    ok = ["ok"] * (n - fail) + ["refused"] * fail
    return pd.DataFrame({"arm": "manual_hold", "reversal": ok, "reversal_latency_s": lat[:n]})


def _transfer(n, lat, fail=0):
    return pd.DataFrame({"ok": [True] * (n - fail) + [False] * fail, "latency_s": lat[:n]})


def _lat(n, scale, seed):
    return np.random.default_rng(seed).lognormal(np.log(scale), 0.2, n)


@pytest.fixture
def load(tmp_path, monkeypatch):
    raw = tmp_path / "raw"
    raw.mkdir()
    monkeypatch.setattr(profiles, "RAW", str(raw))

    def _load(route=None, transfer=None):
        for name, df in (("stripe_route.csv", route), ("stripe_transfer_reversal.csv", transfer)):
            (raw / name).unlink(missing_ok=True)
            if df is not None:
                df.to_csv(raw / name, index=False)
        return profiles.load(write=False)

    return _load


def test_both_sources_loaded_and_recorded(load):
    prof = load(_route(50, _lat(50, 0.9, 1)), _transfer(300, _lat(300, 0.9, 2), fail=3))
    ev = prof.reversal_evidence
    assert set(ev) == {profiles.ROUTE_ONLY, profiles.TRANSFER_ONLY, profiles.POOLED}
    assert (ev["route-only"].successes, ev["route-only"].n) == (50, 50)
    assert (ev["transfer-reversal-only"].successes, ev["transfer-reversal-only"].n) == (297, 300)
    assert (ev["pooled"].successes, ev["pooled"].n) == (347, 350)
    for name, fn in (("route-only", "stripe_route.csv"), ("transfer-reversal-only", "stripe_transfer_reversal.csv")):
        p = prof.provenance[f"reversal_evidence.{name}"]
        assert p["source"].endswith(fn) and len(p["sha256"]) == 64 and p["label"] == profiles.EXPLORATORY
        assert p["n"] == ev[name].n and p["successes"] == ev[name].successes
    pooled = prof.provenance["reversal_evidence.pooled"]
    assert len(pooled["source"]) == 2 and len(pooled["sha256"]) == 2 and pooled["cp_lower"] == ev["pooled"].cp_lower
    assert all(e.label == profiles.EXPLORATORY for e in ev.values())


def test_registered_fields_equal_route_only_file(load):
    route = _route(50, _lat(50, 0.9, 1))
    alone = load(route)
    both = load(route, _transfer(735, _lat(735, 1.4, 2)))
    assert both.reversal_success == alone.reversal_success == 1.0
    for key in ("reversal", "reversal_success"):
        assert both.provenance[key] == alone.provenance[key]
    assert both.provenance["reversal_success"]["n"] == 50
    assert both.provenance["reversal_success"]["source"].endswith("stripe_route.csv")
    draws = [p.reversal(np.random.default_rng(7), 100) for p in (alone, both)]
    assert np.array_equal(*draws)
    assert set(alone.provenance) <= set(both.provenance)
    assert {k for k in both.provenance if k.startswith("reversal_evidence.")} == {
        f"reversal_evidence.{n}" for n in ("route-only", "transfer-reversal-only", "pooled")}


def test_transfer_file_is_the_registered_input_only_when_the_route_file_is_absent(load):
    prof = load(None, _transfer(100, _lat(100, 1.0, 3), fail=2))
    assert prof.provenance["reversal"]["source"].endswith("stripe_transfer_reversal.csv")
    assert prof.reversal_success == 0.98
    assert set(prof.reversal_evidence) == {profiles.TRANSFER_ONLY}  # nothing to pool with


def test_pooled_bound_and_pooling_flag_when_homogeneous(load):
    lat = _lat(400, 1.0, 4)
    prof = load(_route(50, lat[:50]), _transfer(300, lat[100:400]))
    pooled = prof.reversal_evidence["pooled"]
    assert pooled.cp_lower == pytest.approx(cp_lower(350, 350, DELTA))
    assert pooled.cp_lower > prof.reversal_evidence["route-only"].cp_lower
    assert pooled.homogeneity.homogeneous and pooled.homogeneity.homogeneity_p >= profiles.HOMOGENEITY_ALPHA
    assert "fisher_exact_two_sided" in pooled.homogeneity.test and "ks_2samp" in pooled.homogeneity.test
    assert (pooled.pooling, pooled.certificate_used) == ("pooled", "pooled")
    assert prof.provenance["reversal_evidence.pooled"]["certificate_used"] == "pooled"


def test_heterogeneous_latencies_are_flagged_and_not_pooled(load):
    prof = load(_route(50, _lat(50, 0.9, 1)), _transfer(735, _lat(735, 2.0, 2)))
    pooled = prof.reversal_evidence["pooled"]
    assert not pooled.homogeneity.homogeneous
    assert pooled.pooling == profiles.NOT_POOLED == "not pooled: heterogeneous"
    assert pooled.certificate_used == "unpooled"
    assert pooled.cp_lower == pytest.approx(cp_lower(785, 785, DELTA))  # still reported
    assert prof.provenance["reversal_evidence.pooled"]["pooling"] == profiles.NOT_POOLED
    assert prof.provenance["reversal_evidence.pooled"]["homogeneous"] is False


def test_heterogeneous_counts_are_flagged_and_not_pooled(load):
    lat = _lat(400, 1.0, 5)
    prof = load(_route(50, lat[:50]), _transfer(300, lat[50:350], fail=60))
    pooled = prof.reversal_evidence["pooled"]
    assert pooled.homogeneity.homogeneity_p < profiles.HOMOGENEITY_ALPHA
    assert pooled.pooling == profiles.NOT_POOLED and pooled.certificate_used == "unpooled"


def test_samplers_resample_each_source(load):
    prof = load(_route(50, _lat(50, 0.5, 1)), _transfer(300, _lat(300, 5.0, 2)))
    med = {k: float(np.median(e.latency(np.random.default_rng(1), 4_000))) for k, e in prof.reversal_evidence.items()}
    assert med["route-only"] < med["pooled"] < med["transfer-reversal-only"]
    assert med["route-only"] == pytest.approx(0.5, rel=0.15)
    assert med["transfer-reversal-only"] == pytest.approx(5.0, rel=0.15)


def _certified(prof, n=4_000):
    return er2_route.certified_rows(prof, n).set_index(["evidence", "f"])


def test_tiny_sample_is_rejected_as_evidence_limited(load):
    t = _certified(load(_route(20, _lat(20, 1.0, 1)), None))
    for f in (0, 1):
        r = t.loc[("route-only", f)]
        assert r["plan"] == "REJECT" and r["reason"] == "evidence-limited" and np.isnan(r["hold_s"])
        assert r["cp_lower"] == pytest.approx(cp_lower(20, 20, DELTA))
        assert r["cp_lower"] < er2_route.TARGET


def test_large_sample_gets_a_plan_and_the_planning_row_is_labelled(load):
    lat = _lat(800, 1.0, 6)
    t = _certified(load(_route(50, lat[:50]), _transfer(750, lat[50:])))
    assert set(t.index.get_level_values("evidence")) == {"route-only", "transfer-reversal-only", "pooled",
                                                         "hypothetical 299"}
    for f in (0, 1):
        r = t.loc[("transfer-reversal-only", f)]
        assert r["plan"] == "PLAN" and r["reason"] == "" and 0 < r["hold_s"] < er2_route.W_MAX
        assert r["residual_loss"] <= 1 - er2_route.TARGET + 1e-9
        assert r["hold_s_seed_min"] <= r["hold_s_seed_max"]
        assert t.loc[("route-only", f), "plan"] == "REJECT"
        h = t.loc[("hypothetical 299", f)]
        assert h["kind"] == "planning row (not data)" and (h["successes"], h["n"]) == (299, 299)
        assert h["cp_lower"] == pytest.approx(0.99, abs=1e-4)
        assert h["hold_s"] >= r["hold_s"]  # a thinner bound needs a longer hold
    assert t.loc[("transfer-reversal-only", 1), "hold_s"] > t.loc[("transfer-reversal-only", 0), "hold_s"]
    assert (t["label"] == profiles.EXPLORATORY).all()


def test_pooled_row_records_pooling_and_certificate_used(load):
    t = _certified(load(_route(50, _lat(50, 0.9, 1)), _transfer(735, _lat(735, 2.0, 2))))
    assert t.loc[("pooled", 0), "pooling"] == profiles.NOT_POOLED
    assert t.loc[("pooled", 0), "certificate_used"] == "unpooled"
    assert t.loc[("route-only", 0), "pooling"] == "none"


def test_enough_evidence_but_no_hold_helps_is_control_limited(load):
    slow = np.full(800, 3e6)  # reversals that take longer than the 7-day cap
    t = _certified(load(None, _transfer(800, slow)), n=1_000)
    r = t.loc[("transfer-reversal-only", 0)]
    assert r["cp_lower"] >= er2_route.TARGET
    assert r["plan"] == "REJECT" and r["reason"] == "control-limited"
