"""config/domains.yaml: documented facts only, and the keys the Paper 2 data use."""

import datetime
import os

import pytest
import yaml

from meridian.rws.domains import FACTS, domain_assignment, load_domains

ROOT = os.path.join(os.path.dirname(__file__), "..")
CONFIG = os.path.join(ROOT, "config", "domains.yaml")
RPCS = [f"base_rpc{i}" for i in range(4)]
STRIPE = ("platform_transfer_record", "psp_transfer_webhook", "psp_charge_webhook")


def _raw():
    with open(CONFIG, encoding="utf-8") as fh:
        return yaml.safe_load(fh)["observers"]


def test_every_value_has_a_fetched_source_and_a_read_date():
    for name, spec in _raw().items():
        for fact in FACTS:
            v = spec[fact]
            if v["value"] is None:
                assert v["source"] is None, f"{name}.{fact}: a source without a value"
                continue
            assert str(v["source"]).startswith("https://"), f"{name}.{fact}: value without a source URL"
            read = v["read"]
            assert isinstance(read, datetime.date) and datetime.date(2026, 12, 1) <= read <= datetime.date.today()
            assert v["evidence"], f"{name}.{fact}: no documented wording"


def test_domain_is_derived_only_from_documented_facts():
    for name, spec in _raw().items():
        dom = spec["domain"]
        if dom["value"] is None:
            continue
        derived = dom["derived_from"]
        assert derived and set(derived) <= set(FACTS), name
        assert all(spec[f]["value"] is not None and spec[f]["source"] for f in derived), name


def test_base_sepolia_rpcs_share_the_sequencer_domain():
    doms = load_domains()
    assert set(RPCS) <= set(doms)
    assert domain_assignment(RPCS, doms) == [0, 0, 0, 0]
    assert [doms[r].facts["operator"] for r in RPCS] == ["Base", "Allnodes Inc. (PublicNode)", "dRPC", "Tenderly"]
    assert all(doms[r].documented("operator") and doms[r].documented("upstream") for r in RPCS)
    assert not any(doms[r].documented("hosting") for r in RPCS)  # no hosting provider is documented


def test_observer_names_are_the_ones_the_data_use():
    from experiments.paper2 import profiles

    cols = ["rpc0_delay_s", "rpc1_delay_s", "rpc2_delay_s", "rpc3_delay_s"]
    names = [f"base_{c[: -len('_delay_s')]}" for c in cols]  # as profiles.load names the observers
    assert names == RPCS and "base_{c}" in open(profiles.__file__).read()
    with open(os.path.join(ROOT, "preregistration", "paper2.yaml"), encoding="utf-8") as fh:
        urls = yaml.safe_load(fh)["protocol"]["base_sepolia"]["rpc_observers"]["urls"]
    assert [u.split("//")[1] for u in urls] == ["sepolia.base.org", "base-sepolia-rpc.publicnode.com",
                                                "base-sepolia.drpc.org", "base-sepolia.gateway.tenderly.co"]


def test_stripe_observers_share_a_domain_and_unknowns_are_refused():
    doms = load_domains()
    assert len(set(domain_assignment(list(STRIPE), doms))) == 1
    assert all(doms[o].facts["operator"] == "Stripe" and doms[o].documented("operator") for o in STRIPE)
    with pytest.raises(KeyError):
        domain_assignment(["chain_receipt"], doms)  # not documented: refused, never silently placed
    mixed = ["base_rpc0", "chain_receipt", "psp_charge_webhook", "base_rpc3"]
    assert domain_assignment(mixed, doms, unknown="own") == [0, 1, 2, 0]


def test_undocumented_observers_stay_unknown():
    doms = load_domains()
    for o in ("issuer_authorization_record", "network_token_service_record", "bank_credit_confirmation",
              "wallet_merchant_record", "lender_funding_record", "beneficiary_bank_credit", "chain_receipt",
              "facilitator_settlement_record"):
        assert doms[o].domain is None and not any(doms[o].documented(f) for f in FACTS)
