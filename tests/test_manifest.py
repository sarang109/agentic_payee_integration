"""Protocol-neutral route manifest: round trip, hash stability, validation, Paper 1 binding."""

import dataclasses
import json

import pytest

from meridian.core.canon import digest
from meridian.rws import routeplan as R
from meridian.rws.manifest import Control, ManifestHop, Observer, RouteManifest
from tests.test_commitment_and_nonce import routed
from tests.test_core_s1 import build, payment

OBS = (Observer("psp_webhook", "stripe", "stripe-us", "webhook"), Observer("rpc0", "base", None, "rpc"))


def hop(i, src, dst, **kw):
    d = dict(rail="card", deviable=True, control=Control("void", "refund", 7200.0), observers=OBS, f=1)
    d.update(kw)
    return ManifestHop(i, src, dst, **d)


def manifest(**kw):
    d = dict(payment_id="pay-1", amount=25_000, currency="USD",
             hops=(hop(0, "payer", "merchant"),
                   hop(1, "merchant", "acct", rail="a2a_instant", control=Control("payout_hold", None, 142.3), f=0)),
             commitment_hash=None)
    d.update(kw)
    return RouteManifest(**d)


def test_yaml_and_json_round_trip():
    m = manifest(commitment_hash="ab" * 32)
    assert RouteManifest.loads(m.dumps_yaml()) == m
    assert RouteManifest.loads(m.dumps_json()) == m
    assert RouteManifest.loads(m.dumps_yaml()).manifest_hash() == m.manifest_hash()


def test_files_round_trip_by_extension(tmp_path):
    m = manifest()
    for name in ("route.yaml", "route.json"):
        m.dump(str(tmp_path / name))
        assert RouteManifest.load(str(tmp_path / name)) == m
    assert json.loads((tmp_path / "route.json").read_text())["payment_id"] == "pay-1"


def test_hash_ignores_key_order_whitespace_and_observer_order():
    m = manifest()
    d = m.to_dict()
    shuffled = json.dumps({k: d[k] for k in reversed(list(d))}, indent=7, sort_keys=False)
    assert RouteManifest.loads(shuffled).manifest_hash() == m.manifest_hash()
    reordered = manifest(hops=(hop(0, "payer", "merchant", observers=OBS[::-1]), m.hops[1]))
    assert reordered.manifest_hash() == m.manifest_hash()
    assert RouteManifest.loads(m.dumps_yaml().replace("hold_s: 142.3", "hold_s: 142.300")).manifest_hash() == \
        m.manifest_hash()


def test_hash_is_the_canonical_digest_of_the_body():
    m = manifest()
    assert m.manifest_hash() == digest(m.body())
    assert m.body()["hops"][1]["control"]["hold_ms"] == 142_300   # no floats in the hashed body
    assert len(m.manifest_hash()) == 64


def changed():
    m = manifest()
    h0, h1 = m.hops
    yield "payment_id", dataclasses.replace(m, payment_id="pay-2")
    yield "amount", dataclasses.replace(m, amount=m.amount + 1)
    yield "currency", dataclasses.replace(m, currency="EUR")
    yield "commitment", dataclasses.replace(m, commitment_hash="00" * 32)
    yield "dst", dataclasses.replace(m, hops=(dataclasses.replace(h0, dst="other"),
                                              dataclasses.replace(h1, src="other")))
    yield "rail", dataclasses.replace(m, hops=(dataclasses.replace(h0, rail="wallet"), h1))
    yield "deviable", dataclasses.replace(m, hops=(dataclasses.replace(h0, deviable=False), h1))
    yield "f", dataclasses.replace(m, hops=(dataclasses.replace(h0, f=2), h1))
    yield "control action", dataclasses.replace(m, hops=(dataclasses.replace(h0, control=Control("refund")), h1))
    yield "control fallback", dataclasses.replace(
        m, hops=(dataclasses.replace(h0, control=Control("void", "transfer_reversal", 7200.0)), h1))
    yield "hold", dataclasses.replace(m, hops=(dataclasses.replace(h0, control=Control("void", "refund", 7200.5)), h1))
    yield "no control", dataclasses.replace(m, hops=(dataclasses.replace(h0, control=None), h1))
    yield "observer name", dataclasses.replace(
        m, hops=(dataclasses.replace(h0, observers=(Observer("other", "stripe", "stripe-us", "webhook"), OBS[1])), h1))
    yield "observer domain", dataclasses.replace(
        m, hops=(dataclasses.replace(h0, observers=(Observer("psp_webhook", "stripe", "aws", "webhook"), OBS[1])), h1))
    yield "observer kind", dataclasses.replace(
        m, hops=(dataclasses.replace(h0, observers=(Observer("psp_webhook", "stripe", "stripe-us", "record"),
                                                    OBS[1])), h1))
    yield "observer dropped", dataclasses.replace(m, hops=(dataclasses.replace(h0, observers=OBS[:1]), h1))


def test_hash_changes_with_every_field():
    base = manifest().manifest_hash()
    hashes = {name: m.manifest_hash() for name, m in changed()}
    assert all(h != base for h in hashes.values()), [n for n, h in hashes.items() if h == base]
    assert len(set(hashes.values())) == len(hashes)


def bad(mutate):
    d = manifest().to_dict()
    mutate(d)
    return d


@pytest.mark.parametrize("mutate, message", [
    (lambda d: d["hops"][0].update(rail="telegraph"), "unknown rail 'telegraph'"),
    (lambda d: d.update(hops=[]), "at least one hop"),
    (lambda d: d["hops"][1].update(index=3), "indices must run 0..1"),
    (lambda d: d["hops"][1].update(src="elsewhere"), "hop 1 starts at 'elsewhere'"),
    (lambda d: d.update(amount=0), "positive integer"),
    (lambda d: d.update(amount=12.5), "positive integer"),
    (lambda d: d.update(amount=True), "positive integer"),
    (lambda d: d.update(currency="usd"), "three upper-case letters"),
    (lambda d: d.update(payment_id=" "), "payment_id"),
    (lambda d: d.update(version="meridian-route/9"), "unsupported version"),
    (lambda d: d.update(commitment_hash="xyz"), "commitment_hash"),
    (lambda d: d.update(surprise=1), "unknown field(s) surprise"),
    (lambda d: d["hops"][0].update(deviable="yes"), "deviable must be true or false"),
    (lambda d: d["hops"][0].update(f=-1), "f must be a non-negative integer"),
    (lambda d: d["hops"][0]["control"].update(action="teleport"), "control action 'teleport'"),
    (lambda d: d["hops"][0]["control"].update(fallback="void"), "must differ from the action"),
    (lambda d: d["hops"][0]["control"].update(hold_s=-1), "hold_s"),
    (lambda d: d["hops"][0]["control"].update(hold_s=0.0004), "whole number of milliseconds"),
    (lambda d: d["hops"][0]["observers"][0].update(kind="carrier pigeon"), "kind 'carrier pigeon'"),
    (lambda d: d["hops"][0]["observers"].append(dict(d["hops"][0]["observers"][0])), "duplicate observer names"),
    (lambda d: d["hops"][0].pop("observers"), "missing field(s) observers"),
    (lambda d: d.update(hops="nope"), "hops must be a list"),
    (lambda d: d.pop("currency"), "missing field(s) currency"),
])
def test_validation_failures(mutate, message):
    with pytest.raises(ValueError, match="route manifest") as e:
        RouteManifest.from_dict(bad(mutate))
    assert message in str(e.value)


def test_invalid_text_is_a_value_error():
    with pytest.raises(ValueError, match="not valid YAML"):
        RouteManifest.loads("hops: [unclosed")
    with pytest.raises(ValueError, match="manifest must be a mapping"):
        RouteManifest.loads("- just\n- a list\n")


def test_uncontrolled_deviable_hop_is_allowed_but_flagged():
    m = manifest(hops=(hop(0, "payer", "merchant"), hop(1, "merchant", "acct", control=None),
                       hop(2, "acct", "bank", control=None, deviable=False)))
    assert m.uncontrolled_deviable() == (1,)
    assert manifest().uncontrolled_deviable() == ()
    assert RouteManifest.loads(m.dumps_yaml()).uncontrolled_deviable() == (1,)


def test_to_hop_specs_feeds_the_route_planner():
    m = manifest(hops=(hop(0, "payer", "merchant"), hop(1, "merchant", "acct", control=None)))
    specs = m.to_hop_specs(lambda h: 0.99)
    assert [s.hop for s in specs] == [R.RouteHop(0, "payer", "merchant"), R.RouteHop(1, "merchant", "acct")]
    assert specs[0].controlled and specs[0].action == "void" and specs[0].window_s == 7200.0
    assert specs[0].observers == ["psp_webhook", "rpc0"] and specs[0].f == 1 and specs[0].L == 0.99
    assert not specs[1].controlled and specs[1].action == "none" and specs[1].window_s is None
    v = R.route_value(specs)
    assert v.upper == 0.0 and v.uncontrolled == (1,)
    ok = manifest().to_hop_specs(lambda h: 0.97 if h.index else 0.99)
    assert R.route_value(ok).upper == 0.97


def spec(hop_, controlled=True):
    return R.HopSpec(hop_, True, controlled, "void" if controlled else "none", ["o1", "o2"], 1, 0.99, 3600.0)


def test_paper1_binding_equals_route_commitment_hash():
    w = build()
    pay = payment(w)
    bundle = routed(w, pay)
    m = RouteManifest.from_paper1(bundle, pay, lambda h: spec(h, controlled=h.index == 0))
    assert m.commitment_hash == R.route_commitment_hash(bundle, pay)
    assert (m.payment_id, m.amount, m.currency) == (pay.payment_id, pay.amount, pay.currency)
    hops = R.hops_from_bundle(bundle, pay)
    assert [(h.index, h.src, h.dst) for h in m.hops] == [(h.index, h.src, h.dst) for h in hops]
    assert m.hops[0].rail == pay.rail and m.hops[0].f == 1 and m.hops[0].control == Control("void", None, 3600.0)
    assert [o.name for o in m.hops[0].observers] == ["o1", "o2"]
    assert m.uncontrolled_deviable() == (1,)
    assert RouteManifest.loads(m.dumps_yaml()) == m
    # plan_route on the same bundle gives the same route hash
    h, _, v = R.plan_route(bundle, pay, lambda hop_: spec(hop_, controlled=hop_.index == 0))
    assert h == m.commitment_hash and v.uncontrolled == m.uncontrolled_deviable()


def test_paper1_binding_follows_the_route():
    w = build()
    pay = payment(w)
    a = RouteManifest.from_paper1(routed(w, pay), pay, spec)
    other = dataclasses.replace(pay, payment_id=pay.payment_id + "x")
    b = RouteManifest.from_paper1(routed(w, other), other, spec)
    assert a.commitment_hash != b.commitment_hash and a.manifest_hash() != b.manifest_hash()
    smaller = routed(w, pay, amount=pay.amount - 1)
    assert RouteManifest.from_paper1(smaller, pay, spec).commitment_hash != a.commitment_hash


def test_paper1_rails_per_hop():
    w = build()
    pay = payment(w)
    m = RouteManifest.from_paper1(routed(w, pay), pay, spec,
                                  rail_for=lambda h: "card" if h.index == 0 else "a2a_instant")
    assert [h.rail for h in m.hops] == ["card", "a2a_instant"]
    with pytest.raises(ValueError, match="unknown rail"):
        RouteManifest.from_paper1(routed(w, pay), pay, spec, rail_for=lambda h: "bitcoin")


def test_example_in_the_spec_parses_and_is_fully_controlled():
    import os
    path = os.path.join(os.path.dirname(__file__), "..", "docs", "spec", "route-manifest.md")
    text = open(path, encoding="utf-8").read()
    block = text.split("```yaml\n", 1)[1].split("```", 1)[0]
    m = RouteManifest.loads(block)
    assert m.amount == 25_000 and [h.rail for h in m.hops] == ["card", "card"] and m.uncontrolled_deviable() == ()
    assert m.hops[1].control == Control("payout_hold", None, 142.3)
    assert RouteManifest.loads(m.dumps_yaml()).manifest_hash() == m.manifest_hash()
