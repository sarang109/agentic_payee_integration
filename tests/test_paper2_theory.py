"""The statements of the Paper 2 manuscript that can be checked numerically: the evidence floor, the weakest-cell rule,
the failure of resubstitution, and the invariants of ledger attribution (Theorem: Attribution)."""

import math
import random

import pytest

from meridian.rws.certify import cp_lower, cp_upper
from meridian.rws.discovery import Attribution, Ledger, Reconciler, VisibilityAssumption
from meridian.rws.policies import required_confirmation_n


def n0(theta, delta):
    return math.ceil(math.log(delta) / math.log(theta))


# ----------------------------------------------------------------------------- evidence is necessary
@pytest.mark.parametrize("theta,delta", [(0.99, 0.05), (0.99, 0.025), (0.95, 0.025), (0.9, 0.1), (0.999, 0.05)])
def test_the_zero_failure_floor_is_ln_delta_over_ln_theta_and_cp_attains_it(theta, delta):
    n = n0(theta, delta)
    assert required_confirmation_n(theta, delta) == n
    assert cp_lower(n, n, delta) >= theta > cp_lower(n - 1, n - 1, delta)       # attained, and one fewer is not enough
    # no valid procedure can certify at n - 1: the all-success record already has probability above delta for p < theta
    assert theta ** (n - 1) > delta >= theta ** n


def test_the_numbers_quoted_in_the_paper():
    assert [n0(0.99, 0.05 / k) for k in (1, 2, 4)] == [299, 368, 437]
    assert required_confirmation_n(0.99, 0.05, claims=2) == 368 and required_confirmation_n(0.99, 0.05, claims=4) == 437
    assert [required_confirmation_n(0.99, 0.05, failures=k) for k in (0, 1, 2)] == [299, 473, 628]
    assert math.ceil(math.log(0.05) / math.log(0.95)) == 59 and n0(0.95, 0.025) == 72
    assert cp_upper(0, 59, 0.05) == pytest.approx(1 - 0.05 ** (1 / 59)) and cp_upper(0, 59, 0.05) < 0.05
    assert cp_upper(0, 36, 0.025) == pytest.approx(0.0974, abs=5e-5)
    assert cp_lower(74, 74, 0.025) == pytest.approx(0.9514, abs=5e-5) and cp_upper(0, 72, 0.025) < 0.05


def test_the_upper_bound_dual_matches_one_minus_delta_to_the_one_over_n():
    for n in (10, 36, 74, 299):
        assert cp_upper(0, n, 0.05) == pytest.approx(1 - 0.05 ** (1 / n))


# ----------------------------------------------------------------------------- weakest cell
def test_all_cells_cover_together_and_the_weakest_bounds_every_mixture():
    rng = random.Random(7)
    ps, n, delta, trials = (0.99, 0.995), 368, 0.05, 3000
    covered, mixture_ok = 0, 0
    for _ in range(trials):
        ls = []
        for p in ps:
            k = sum(rng.random() < p for _ in range(n))
            ls.append(cp_lower(k, n, delta / len(ps)))
        if all(l <= p for l, p in zip(ls, ps)):
            covered += 1
            mixture_ok += all(min(ls) <= w * ps[0] + (1 - w) * ps[1] for w in (0.0, 0.3, 0.5, 1.0))
    assert covered / trials >= 1 - delta                      # simultaneous coverage at delta
    assert mixture_ok == covered                              # on that event the weakest bound bounds every mixture


# ----------------------------------------------------------------------------- selection
def test_resubstitution_certifies_a_poor_candidate_with_the_stated_probability():
    rng = random.Random(11)
    theta_p, n, m, sims = 0.98, 60, 200, 400
    hit = 0
    for _ in range(sims):
        hit += any(all(rng.random() < theta_p for _ in range(n)) for _ in range(m))
    predicted = 1 - (1 - theta_p ** n) ** m
    assert abs(hit / sims - predicted) < 0.08
    assert predicted > 0.95                                   # the selected candidate looks clean almost surely


# ----------------------------------------------------------------------------- attribution invariants
def _ledger(payments):
    led = Ledger()
    for i, (amount, committed) in enumerate(payments):
        led.open(f"p{i}", amount, "usd", f"ch_{i}", committed, 100.0 + i)
    return led


def _detail(tid, dest, amount, charge=None, created=500, metadata=None, reversed_=0):
    return {"object_id": tid, "destination": dest, "amount": amount, "source_transaction": charge, "created": created,
            "metadata": metadata or {}, "amount_reversed": reversed_}


def test_attribution_never_exceeds_the_payment_and_decides_each_transfer_once():
    rng = random.Random(3)
    led = _ledger([(1000, ("acct_ok",))])
    rec = Reconciler(led, VisibilityAssumption(True, frozenset({"acct_ok", "acct_b"})))
    findings = [rec.classify(_detail(f"tr_{i}", "acct_b", rng.choice((100, 300, 450)), "ch_0")) for i in range(30)]
    attributed = sum(f.amount for f in findings if f.attribution is Attribution.ATTRIBUTED)
    assert attributed <= 1000 and rec.attributed_amount("p0") == attributed
    assert all(f.attribution in (Attribution.ATTRIBUTED, Attribution.DECOY) for f in findings)
    assert rec.classify(_detail("tr_0", "acct_b", 999999, "ch_0")) is findings[0]          # decided once


def test_legitimate_movements_recorded_in_the_ledger_are_never_attributed():
    led = _ledger([(1000, ("acct_ok",)), (800, ("acct_ok",))])
    led.record_own_transfer("p0", "tr_own", 1000)
    rec = Reconciler(led, VisibilityAssumption(True, frozenset({"acct_ok"})))
    assert rec.classify(_detail("tr_own", "acct_elsewhere", 1000, None)).attribution is Attribution.EXPECTED
    assert rec.classify(_detail("tr_c", "acct_ok", 800, "ch_1")).attribution is Attribution.EXPECTED


def test_metadata_never_changes_the_finding():
    for meta in ({}, {"payment_id": "p0"}, {"payment_id": "p_other"}, {"payment_id": "x", "junk": "y"}):
        led = _ledger([(1000, ("acct_ok",))])
        rec = Reconciler(led, VisibilityAssumption(True, frozenset({"acct_ok", "acct_b"})))
        f = rec.classify(_detail("tr_1", "acct_b", 1000, "ch_0", metadata=meta))
        assert f.attribution is Attribution.ATTRIBUTED and f.payment_id == "p0"


def test_two_open_payments_that_could_both_have_funded_an_unfunded_transfer_are_ambiguous_and_never_attributed():
    led = _ledger([(1000, ("acct_ok",)), (1000, ("acct_ok",))])
    rec = Reconciler(led, VisibilityAssumption(True, frozenset({"acct_ok", "acct_b"})))
    f = rec.classify(_detail("tr_x", "acct_b", 500, None, created=900))
    assert f.attribution is Attribution.AMBIGUOUS and rec.attributed_amount("p0") == rec.attributed_amount("p1") == 0
    # with only one candidate the same transfer is attributed (completeness condition (d))
    led1 = _ledger([(1000, ("acct_ok",))])
    rec1 = Reconciler(led1, VisibilityAssumption(True, frozenset({"acct_ok", "acct_b"})))
    assert rec1.classify(_detail("tr_x", "acct_b", 500, None, created=900)).attribution is Attribution.ATTRIBUTED


def test_a_transfer_funded_by_an_unknown_charge_is_a_decoy_and_not_acted_on():
    led = _ledger([(1000, ("acct_ok",))])
    rec = Reconciler(led, VisibilityAssumption(True, frozenset({"acct_ok", "acct_b"})))
    assert rec.classify(_detail("tr_d", "acct_b", 500, "ch_unknown")).attribution is Attribution.DECOY
    assert rec.attributed_amount("p0") == 0
