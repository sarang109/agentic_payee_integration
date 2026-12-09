"""The confirmation campaign of the policy comparison (E-R14): freeze on development data, register the digest, collect new
observations, evaluate without retuning. Uses the registered E-R8 rows split into two disjoint files."""

import json

import pandas as pd
import pytest

from experiments.paper2 import er14_policy_comparison as E14
from experiments.paper2.common import raw_path
from meridian.rws import policies as P
from meridian.rws.certify import cp_lower

RAW = raw_path("stripe_closed_loop_meridian.csv")


@pytest.fixture()
def split(tmp_path):
    df = pd.read_csv(RAW)
    df = df[df["retry"].astype(str) != "True"].reset_index(drop=True)
    dev, conf = tmp_path / "dev.csv", tmp_path / "conf.csv"
    df.iloc[:200].to_csv(dev, index=False)
    df.iloc[200:].to_csv(conf, index=False)
    return str(dev), str(conf), tmp_path


def frozen_digest(dev, f=1):
    return E14.freeze_from(dev, f, 2000, 1).digest


def confirm(split, conf=None, **kw):
    dev, own_conf, tmp = split
    args = dict(frozen_digest=frozen_digest(dev), sampling_plan="plan-A", claims=[("fixed", "suppress-fastest")], f=1,
                n_mc=2000, seed=1, out_dir=str(tmp / "out"))
    args.update(kw)
    return E14.confirm_campaign(dev, conf or own_conf, **args)


def test_a_confirmation_certifies_only_the_registered_claims_and_reports_the_sample_size(split):
    doc = confirm(split, claims=[("fixed", "suppress-fastest"), ("empirical", "suppress-fastest")])
    df = pd.read_csv(f"{doc['output']}/confirmation.csv")
    reg = df[df.registered_claim]
    assert set(zip(reg.policy, reg.scenario)) == {("fixed", "suppress-fastest"), ("empirical", "suppress-fastest")}
    assert reg.certified_lower_bound.notna().all() and df[~df.registered_claim].certified_lower_bound.isna().all()
    r = reg.iloc[0]
    assert r.certified_lower_bound == pytest.approx(cp_lower(int(r.recovered), int(r.n_run), 0.05 / 2))
    assert r.confidence_level == pytest.approx(0.975) and doc["delta_per_claim"] == pytest.approx(0.025)
    assert doc["n_confirmation"] == int(df.n.iloc[0]) and doc["required_n_zero_failures"] > 299
    assert doc["sample_size_sufficient"] is False                      # ~100 trials cannot certify 0.99
    assert set(doc["verdicts"]) == {"fixed|suppress-fastest", "empirical|suppress-fastest"}
    assert doc["frozen_digest"] != doc["development_dataset"] != doc["confirmation_dataset"]
    assert (pd.read_csv(f"{doc['output']}/confirmation.csv").sampling_plan == "plan-A").all()


def test_a_confirmation_is_the_same_whenever_it_is_run_and_never_retunes(split):
    a, b = confirm(split), confirm(split)
    assert a["verdicts"] == b["verdicts"] and a["frozen_digest"] == b["frozen_digest"] == frozen_digest(split[0])


def test_a_digest_that_does_not_match_the_registration_refuses_the_confirmation(split):
    with pytest.raises(P.ConfirmationError, match="digest"):
        confirm(split, frozen_digest="0" * 64)
    with pytest.raises(P.ConfirmationError, match="digest"):
        confirm(split, frozen_digest=frozen_digest(split[0], f=0))            # frozen for another threat model


def test_a_confirmation_that_reuses_a_development_observation_is_refused(split, tmp_path):
    dev, conf, _ = split
    df = pd.concat([pd.read_csv(conf), pd.read_csv(dev).iloc[:1]])
    mixed = tmp_path / "mixed.csv"
    df.to_csv(mixed, index=False)
    with pytest.raises(P.ConfirmationError, match="development"):
        confirm(split, conf=str(mixed))


def test_an_unregistered_claim_and_a_missing_plan_are_refused(split):
    with pytest.raises(P.ConfirmationError):
        confirm(split, claims=[("meridian-r", "no-such-scenario")])
    with pytest.raises(P.ConfirmationError):
        confirm(split, sampling_plan="")


def test_the_command_line_freezes_then_confirms(split, capsys, monkeypatch):
    dev, conf, tmp = split
    monkeypatch.setattr(E14, "CONFIRMATION_DIR", str(tmp / "confirmation"))
    assert E14.main(["freeze", "--development", dev, "--f", "1", "--n-mc", "2000", "--seed", "1"]) == 0
    frozen = json.loads(capsys.readouterr().out)
    assert frozen["frozen_digest"] == frozen_digest(dev) and "meridian-r" in frozen["policies"]
    ok = ["confirm", "--development", dev, "--confirmation", conf, "--frozen-digest", frozen["frozen_digest"],
          "--sampling-plan", "plan-cli", "--claim", "fixed:suppress-fastest", "--f", "1", "--n-mc", "2000", "--seed", "1"]
    assert E14.main(ok) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["sampling_plan"] == "plan-cli" and "fixed|suppress-fastest" in out["verdicts"]
    bad = ok.copy()
    bad[bad.index("--frozen-digest") + 1] = "f" * 64
    assert E14.main(bad) == 2
    assert "refused" in capsys.readouterr().err


def test_a_cell_of_k_cells_confirms_at_its_own_error_budget(split):
    doc = confirm(split, delta=0.05 / 2)
    df = pd.read_csv(f"{doc['output']}/confirmation.csv")
    r = df[df.registered_claim].iloc[0]
    assert doc["delta"] == pytest.approx(0.025) and doc["delta_per_claim"] == pytest.approx(0.025)
    assert r.certified_lower_bound == pytest.approx(cp_lower(int(r.recovered), int(r.n_run), 0.025))
    assert doc["required_n_zero_failures"] == 368          # one claim at delta/2: the sample for a cell of the plan
