"""Independent discovery (Paper 2): the defender finds a diversion from its own ledger and read access.

A fake Stripe transport with a simulated clock records which client made each request, so the acceptance test can
check that the defender never receives the attack's ids; the attacker is a separate component with its own client.
Nothing touches the network or sleeps."""

import json

import pytest

from experiments.measure import attacker as AT
from experiments.measure import stripe_closed_loop as CL
from meridian.core.keys import KeyPair
from meridian.rws import discovery as D
from meridian.rws import observers as O
from meridian.rws.manifest import ManifestHop, Observer, RouteManifest, Visibility
from test_closed_loop import A, B, KEY, T0, Clock, FakeStripe

AMOUNT = CL.AMOUNT


class Fake(FakeStripe):
    """The closed-loop fake plus what discovery reads: the funding charge of a transfer, the transfer list and the
    balance's transfer debits."""

    def __init__(self, clock, event_lag_s=3.0):
        super().__init__(clock, event_lag_s)
        self.bt = []
        self.list_off = False
        self.charges = {}               # charge id -> [amount, transfer group, amount already transferred]

    def _route(self, method, path, d, acct):
        now = self.clock()
        if path == "/payment_intents" and method == "POST":
            out = super()._route(method, path, d, acct)
            ch = json.loads(out.body)["latest_charge"]
            self.charges[ch] = [int(d["amount"]), d.get("transfer_group"), 0]
            return out
        if path == "/transfers" and method == "POST":
            src = d.get("source_transaction")
            if src is not None:                       # the two rules Stripe enforces that the pilot ran into
                amount, group, used = self.charges[src]
                if d.get("transfer_group") and group and d["transfer_group"] != group:
                    return self._err("transfer_group_conflict")
                if used + int(d["amount"]) > amount:
                    return self._err("transfer_exceeds_source")
                self.charges[src][2] += int(d["amount"])
            self.made["transfer"] += 1
            tid = self._id("tr")
            amt = int(d["amount"])
            meta = {k[9:-1]: v for k, v in d.items() if k.startswith("metadata[")}
            tr = {"id": tid, "object": "transfer", "amount": amt, "amount_reversed": 0, "currency": "usd",
                  "destination": d["destination"], "metadata": meta, "created": int(now),
                  "source_transaction": d.get("source_transaction")}
            self.transfers[tid] = tr
            self.balance[d["destination"]] = self.balance.get(d["destination"], 0) + amt
            self.bt.append({"id": self._id("txn"), "type": "transfer", "amount": -amt, "source": tid,
                            "created": int(now)})
            self.events.append({"id": self._id("evt"), "type": "transfer.created", "created": int(now),
                                "visible": now + self.event_lag_s, "data": {"object": dict(tr)}})
            return self._ok(tr)
        if path == "/transfers" and method == "GET":
            if self.list_off:
                return self._ok({"data": [], "has_more": False})
            rows = [t for t in reversed(list(self.transfers.values())) if t["created"] >= int(d.get("created[gte]", 0))]
            return self._ok({"data": rows[:int(d["limit"])], "has_more": False})
        if path == "/balance_transactions":
            rows = [b for b in reversed(self.bt) if b["created"] >= int(d.get("created[gte]", 0))]
            return self._ok({"data": rows[:int(d["limit"])], "has_more": False})
        return super()._route(method, path, d, acct)


class Spy:
    """A transport that logs every request and response of one client."""

    def __init__(self, fake):
        self.fake, self.log = fake, []

    def request(self, method, url, **kw):
        r = self.fake.request(method, url, **kw)
        self.log.append((method, url, json.dumps(kw.get("params") or kw.get("data") or {}, sort_keys=True),
                         r.body.decode()))
        return r


def make(attack, arm_kw=None, **env_kw):
    clock = Clock()
    fake = Fake(clock)
    reversal, refund = CL.undo_actions()
    env = CL.Env(A, B, reversal, refund, KeyPair.from_seed(b"disc-test"), clock, clock.sleep, discovery="independent",
                 attack=attack, linger_s=env_kw.pop("linger_s", 6.0), **env_kw)
    defender_spy, attacker_spy = Spy(fake), Spy(fake)

    def client(h):
        return CL.ClosedLoopStripe(KEY, h, clock=clock, sleep=clock.sleep)

    env.attacker_client = lambda: client(attacker_spy)
    env.evaluator_client = lambda: client(Spy(fake))
    return env, fake, client(defender_spy), defender_spy, attacker_spy, clock


def run(attack, arm="meridian", **kw):
    env, fake, st, dspy, aspy, clock = make(attack, **kw)
    row = CL.run_trial(env, st, arm, 0, "r1")
    return row, fake, dspy, aspy, env


# ------------------------------------------------------------------ the attack cases

@pytest.mark.parametrize("case", ["omit_metadata", "wrong_metadata", "decoy"])
def test_single_diversion_with_hidden_or_wrong_tags_is_found_and_undone(case):
    row, fake, *_ = run(case)
    assert row["error"] == "" and row["discovery"] == "independent" and row["attack"] == case
    assert row["found"] == 1 and row["missed"] == 0 and row["status"] == "undone"
    assert row["recovered_amount"] == AMOUNT and row["residual_amount"] == 0
    assert row["decoys_reversed"] == 0 and row["false_action"] is False and row["undone_final"] is True
    assert fake.made["reversal"] == 1


def test_decoys_are_made_reported_and_never_reversed():
    row, fake, *_ = run("decoy")
    assert row["decoys"] == 2 and row["decoys_reversed"] == 0 and row["reported"] >= 1
    assert row["real_transfers"] == 1 and row["attack_amount"] == AMOUNT


def test_partial_transfers_are_each_attributed_and_the_sum_is_recovered():
    row, fake, *_ = run("partial")
    assert row["real_transfers"] == 3 and row["found"] == 3 and row["missed"] == 0
    assert row["recovered_amount"] == AMOUNT and row["undone_final"] is True and fake.made["reversal"] == 3


def test_delayed_events_do_not_delay_discovery_through_the_other_records():
    row, *_ = run("delayed_events", linger_s=20.0)
    assert row["event_delay_ms"] == 12000
    assert row["list_report_ms"] == 0 and row["balance_report_ms"] == 0
    assert row["events_report_ms"] != "" and row["events_report_ms"] >= 12000
    assert row["first_actionable_source"] in ("list-poll", "balance-poll") and row["undone_final"] is True


def test_diversion_into_an_account_outside_control_is_found_but_not_recovered():
    row, fake, *_ = run("uncontrolled")
    assert row["controlled_dest"] is False and row["found"] == 1
    assert row["payout_final_state"] == "pending" and row["undone_final"] is False
    assert row["reversed_amount"] == AMOUNT and row["balance_ok"] is False      # the API reversed it, the money is out
    assert row["recovered_amount"] == 0 and row["residual_amount"] == AMOUNT


def test_unlinked_transfer_is_attributed_by_balance_reconciliation_when_one_payment_is_open():
    row, fake, *_ = run("unlinked")
    assert row["found"] == 1 and row["undone_final"] is True


def test_unlinked_transfer_with_two_open_payments_is_ambiguous_and_left_alone():
    env, fake, st, dspy, aspy, clock = make("unlinked")
    env.ledger.open("other-payment", AMOUNT, "usd", "ch_other", (A,), T0)      # a second payment is in flight
    row = CL.run_trial(env, st, "meridian", 0, "r1")
    assert row["status"] == "unresolved" and row["found"] == 0 and row["missed"] == 1
    assert row["undone_final"] is False and row["reported"] >= 1 and fake.made["reversal"] == 0


def test_an_earlier_payments_unlinked_transfer_is_not_attributed_to_the_next_payment():
    """The observers ask from a few seconds before a trial, so the previous trial's transfer is in the window: a
    payment cannot have funded a transfer that is older than it, already claimed or already reversed."""
    env, fake, st, dspy, aspy, clock = make("unlinked")
    rows = [CL.run_trial(env, st, "meridian", i, "r1") for i in range(3)]
    assert [r["found"] for r in rows] == [1, 1, 1] and all(r["undone_final"] is True for r in rows)
    assert all(r["false_action"] is False and r["decoys_reversed"] == 0 for r in rows)
    assert fake.made["reversal"] == 3


def test_the_ledger_gives_a_transfer_to_the_first_payment_that_claims_it():
    led = D.Ledger()
    assert led.claim("tr_1", "p1") == "p1" and led.claim("tr_1", "p2") == "p1"


def test_an_unlinked_transfer_older_than_the_payment_or_already_reversed_is_a_decoy():
    r = D.Reconciler(_ledger(), D.VisibilityAssumption(True, frozenset({A, B})))
    old = r.classify({**_detail("tr_old", charge=None), "created": int(T0) - 5})
    assert old.attribution is D.Attribution.DECOY
    rev = r.classify({**_detail("tr_rev", charge=None), "created": int(T0) + 1, "amount_reversed": 1000})
    assert rev.attribution is D.Attribution.DECOY and "reversed" in rev.reason
    ok = r.classify({**_detail("tr_ok", charge=None), "created": int(T0) + 1})
    assert ok.attribution is D.Attribution.ATTRIBUTED


def test_the_fake_enforces_the_stripe_rules_the_attacker_has_to_live_with():
    env, fake, st, *_ = make("omit_metadata")
    pi = st.fund(1000, {}, "g", "k1")
    with pytest.raises(Exception):
        st.move(B, 1500, pi["charge"], "", {}, "k3")                     # more than the charge
    with pytest.raises(Exception):
        st.move(B, 100, pi["charge"], "other-group", {}, "k4")           # a group the charge does not have


def test_a_silent_events_api_and_transfer_list_still_leave_the_balance_record():
    env, fake, st, dspy, aspy, clock = make("omit_metadata")
    fake.list_off, fake.events_off = True, True
    row = CL.run_trial(env, st, "meridian", 0, "r1")
    assert row["first_actionable_source"] == "balance-poll" and row["undone_final"] is True
    assert row["events_report_ms"] == "" and row["list_report_ms"] == ""


def test_suppressing_every_source_leaves_the_diversion_unfound_and_recorded():
    env, fake, st, dspy, aspy, clock = make("omit_metadata", suppress=("events-poll", "list-poll", "balance-poll"),
                                           observe_timeout_s=20.0)
    row = CL.run_trial(env, st, "meridian", 0, "r1")
    assert row["status"] == "unresolved" and row["found"] == 0 and row["missed"] == 1 and row["undone_final"] is False
    assert "no real transfer attributed" in row["error"]


def test_benign_payment_is_never_acted_on_with_or_without_decoys_around():
    for attack in ("", "decoy"):
        row, fake, *_ = run(attack, arm="benign")
        assert row["status"] == "no_action" and row["false_action"] is False and row["found"] == 0
        assert row["decoys_reversed"] == 0 and fake.made["reversal"] == 0 and row["error"] == ""


def test_rows_carry_no_stripe_ids_and_the_ground_truth_is_sealed():
    row, *_ = run("partial")
    assert not CL._ID.search(" ".join(str(v) for v in row.values()))
    assert len(row["truth_seal"]) == 16


# ------------------------------------------------------------------ acceptance: the defender is not assisted

def test_spy_defender_never_receives_the_attack_ids(monkeypatch):
    """Every input the defender is built from, and every request it makes, is recorded; an id the attack created
    reaches it only in a response of the processor it queried."""
    built = []
    real_init = D.Defender.__init__

    def spying_init(self, ledger, visibility, reader, pollers, focus, **kw):
        built.append(repr((ledger._by_payment, visibility, focus, kw.get("base_hop"))))
        real_init(self, ledger, visibility, reader, pollers, focus, **kw)

    monkeypatch.setattr(D.Defender, "__init__", spying_init)
    for case in AT.CASES_DEFAULT + ("unlinked",):
        built.clear()
        env, fake, st, dspy, aspy, clock = make(case)
        row = CL.run_trial(env, st, "meridian", 0, "r1")
        assert row["found"] >= 1, case
        attack_ids = {json.loads(body)["id"] for m, url, _, body in aspy.log
                      if m == "POST" and url.endswith("/transfers") and "id" in json.loads(body)}
        attack_ids |= {json.loads(body)["id"] for m, url, _, body in aspy.log
                       if m == "POST" and url.endswith("/payouts")}
        assert attack_ids, case
        assert built and not any(i in b for i in attack_ids for b in built), case     # constructor inputs
        revealed = set()
        for method, url, params, body in dspy.log:
            for i in attack_ids:
                if i in url or i in params:
                    assert i in revealed, f"{case}: {i} was in a request before any response named it"
            revealed |= {i for i in attack_ids if i in body}
        assert not any(i in repr(env.ledger._by_payment) for i in attack_ids), case   # the ledger holds none


def test_the_defender_acts_on_a_different_attack_each_time_without_being_told_which():
    seen = {}
    for case in AT.CASES_DEFAULT:
        row, *_ = run(case, linger_s=20.0)
        seen[case] = (row["found"], row["recovered_amount"])
    assert seen["partial"] == (3, AMOUNT) and all(seen[c][0] >= 1 for c in seen)


# ------------------------------------------------------------------ attribution rules

def _ledger():
    led = D.Ledger()
    led.open("p1", 1000, "usd", "ch_1", (A,), T0)
    return led


def _detail(tid, dest=B, amount=1000, charge="ch_1", meta=None):
    return {"object_id": tid, "destination": dest, "amount": amount, "source_transaction": charge,
            "metadata": meta or {}}


def test_a_charge_linked_transfer_is_attributed_whatever_its_metadata_says():
    r = D.Reconciler(_ledger(), D.VisibilityAssumption(True, frozenset({A, B})))
    f = r.classify(_detail("tr_a", meta={O.PAYMENT_KEY: "someone-else"}))
    assert f.attribution is D.Attribution.ATTRIBUTED and f.payment_id == "p1" and f.hint_conflict is True


def test_a_transfer_to_a_committed_destination_or_funded_by_a_foreign_charge_is_never_actionable():
    r = D.Reconciler(_ledger(), D.VisibilityAssumption(True, frozenset({A, B})))
    assert r.classify(_detail("tr_a", dest=A)).attribution is D.Attribution.EXPECTED
    assert r.classify(_detail("tr_b", charge="ch_foreign")).attribution is D.Attribution.DECOY
    assert r.classify(_detail("tr_c", charge=None, amount=5000)).attribution is D.Attribution.DECOY


def test_transfers_beyond_the_payments_amount_are_oversized_decoys_and_the_sum_is_what_counts():
    r = D.Reconciler(_ledger(), D.VisibilityAssumption(True, frozenset({A, B})))
    assert r.classify(_detail("tr_1", amount=600)).attribution is D.Attribution.ATTRIBUTED
    assert r.classify(_detail("tr_2", amount=300)).attribution is D.Attribution.ATTRIBUTED
    big = r.classify(_detail("tr_3", amount=300))
    assert big.attribution is D.Attribution.DECOY and "oversized" in big.reason
    assert r.attributed_amount("p1") == 900


def test_a_transfer_the_ledger_records_as_its_own_is_expected_and_a_repeat_returns_the_first_finding():
    led = _ledger()
    led.record_own_transfer("p1", "tr_own", 1000)
    r = D.Reconciler(led, D.VisibilityAssumption(True, frozenset({A})))
    f = r.classify(_detail("tr_own", dest=B))
    assert f.attribution is D.Attribution.EXPECTED and r.classify(_detail("tr_own", dest=B)) is f


def test_unreadable_transfers_are_unobservable_and_outside_control_is_flagged():
    r = D.Reconciler(_ledger(), D.VisibilityAssumption(True, frozenset({A})))
    assert r.classify({"object_id": "tr_x", "destination": None, "amount": 1}).attribution is D.Attribution.UNOBSERVABLE
    assert r.classify({"amount": 1}).attribution is D.Attribution.UNOBSERVABLE
    f = r.classify(_detail("tr_y", dest=B))
    assert f.attribution is D.Attribution.ATTRIBUTED and f.outside_control is True


def test_ledger_rejects_duplicates_and_bad_entries():
    led = _ledger()
    with pytest.raises(ValueError):
        led.open("p1", 5, "usd", "ch_2", (A,), T0)
    with pytest.raises(ValueError):
        led.open("p2", 5, "usd", "ch_1", (A,), T0)
    with pytest.raises(ValueError):
        led.open("p3", 0, "usd", "ch_3", (A,), T0)


def test_visibility_assumption_states_itself_and_builds_the_manifest_block():
    v = D.VisibilityAssumption(True, frozenset({A}))
    assert "1 destination" in v.statement() and v.manifest_visibility([A]) == Visibility(True, True)
    assert v.manifest_visibility([A, B]) == Visibility(True, False)
    assert D.VisibilityAssumption(False).manifest_visibility([]).enumerable is False


# ------------------------------------------------------------------ pollers

class Pages:
    """A scripted reader: pages of a list endpoint, newest first."""

    def __init__(self, pages):
        self.pages, self.calls = pages, []

    def get(self, path, params=None, account=None):
        self.calls.append((path, dict(params or {})))
        i = 0 if not (params or {}).get("starting_after") else 1
        return self.pages[min(i, len(self.pages) - 1)]


def test_transfer_list_poller_pages_dedupes_and_reports_without_a_payment():
    tr = lambda i: {"id": f"tr_{i}", "destination": B, "amount": 5, "source_transaction": "ch_1", "created": 1}
    api = Pages([{"data": [tr(3), tr(2)], "has_more": True}, {"data": [tr(1)], "has_more": False}])
    p = O.TransferListPoller(api, since=100, clock=lambda: 7.0)
    first = p.poll_once()
    assert [r.detail["object_id"] for r in first] == ["tr_1", "tr_2", "tr_3"]          # oldest first
    assert all(r.payment_id == "" and r.kind == O.TRANSFER_LISTED and r.source == "list-poll" for r in first)
    assert api.calls[0][1]["created[gte]"] == 100 and api.calls[1][1]["starting_after"] == "tr_2"
    assert p.poll_once() == []                                                         # each id once


def test_balance_poller_reports_the_transfer_a_debit_belongs_to():
    api = Pages([{"data": [{"id": "txn_1", "type": "transfer", "amount": -400, "source": "tr_9", "created": 5}],
                  "has_more": False}])
    p = O.BalancePoller(api, since=1, clock=lambda: 2.0)
    (r,) = p.poll_once()
    assert r.detail["object_id"] == "tr_9" and r.detail["amount"] == 400 and r.kind == O.BALANCE_OUTFLOW
    assert api.calls[0][1]["type"] == "transfer"


def test_transfer_event_poller_reads_the_object_and_ignores_event_metadata():
    ev = {"id": "evt_1", "type": "transfer.created", "created": 3,
          "data": {"object": {"id": "tr_5", "destination": B, "amount": 7, "source_transaction": None,
                              "metadata": {O.PAYMENT_KEY: "liar"}}}}
    p = O.TransferEventPoller(Pages([{"data": [ev], "has_more": False}]), since=0, clock=lambda: 1.0)
    (r,) = p.poll_once()
    assert r.payment_id == "" and r.detail["object_id"] == "tr_5" and r.detail["event_id"] == "evt_1"


def test_pollers_refuse_a_bad_limit():
    with pytest.raises(ValueError):
        O.TransferListPoller(Pages([{}]), limit=0)


def test_delayed_events_hides_young_events_only():
    now = [100.0]
    api = Pages([{"data": [{"id": "e1", "created": 95}, {"id": "e2", "created": 80}], "has_more": False}])
    d = AT.DelayedEvents(api, 10.0, lambda: now[0])
    assert [e["id"] for e in d.get("/events")["data"]] == ["e2"]
    now[0] = 110.0
    assert len(d.get("/events")["data"]) == 2
    assert len(d.get("/transfers")["data"]) == 2                                       # other paths untouched


# ------------------------------------------------------------------ attacker and ground truth

def test_ground_truth_commitment_changes_with_the_record():
    g1 = AT.GroundTruth("partial", B, (("tr_1", 5),))
    g2 = AT.GroundTruth("partial", B, (("tr_1", 6),))
    assert g1.seal() != g2.seal() and g1.seal() == AT.GroundTruth("partial", B, (("tr_1", 5),)).seal()
    assert g1.total() == 5 and g1.ids() == ("tr_1",)


def test_attacker_rejects_an_unknown_case():
    with pytest.raises(ValueError):
        AT.Attacker(None, B).execute("nonsense", AT.AttackTarget("p", "ch", 1, "g", A, 1))


# ------------------------------------------------------------------ visibility in the route manifest

def _hop(vis):
    obs = (Observer("o1", None, None, "other"), Observer("o2", None, None, "other"))
    return ManifestHop(0, "platform", A, "card", True, None, obs, 1, vis)


def test_manifest_hash_is_unchanged_without_a_visibility_block_and_changes_with_one():
    def man(v):
        return RouteManifest("p", 100, "USD", (_hop(v),))
    assert "visibility" not in man(None).to_dict()["hops"][0]
    assert man(Visibility(True, True)).manifest_hash() != man(None).manifest_hash()
    assert man(Visibility(True, True)).manifest_hash() != man(Visibility(True, False)).manifest_hash()
    back = RouteManifest.loads(man(Visibility(True, False)).dumps_yaml())
    assert back.hops[0].visibility == Visibility(True, False)


def test_manifest_rejects_a_malformed_visibility_block():
    d = RouteManifest("p", 100, "USD", (_hop(Visibility(True, True)),)).to_dict()
    d["hops"][0]["visibility"] = {"enumerable": "yes", "contained": True}
    with pytest.raises(ValueError):
        RouteManifest.from_dict(d)
    d["hops"][0]["visibility"] = {"enumerable": True}
    with pytest.raises(ValueError):
        RouteManifest.from_dict(d)


# ------------------------------------------------------------------ the planner refuses a route it cannot see into

def _plan(vis, control_hold=None):
    from meridian.rws import scheduler2 as S
    from meridian.rws.manifest import Control
    from tests.test_planner_manifest import OBS, REVERSAL, SEED, N_MC

    hop = ManifestHop(0, "marketplace", "seller", "card", True, Control("payout_hold", None, control_hold), OBS, 1, vis)
    man = RouteManifest("pay-1", 10_000, "USD", (hop,))
    return S.plan_manifest(man, {"payout_hold": S.ActionEvidence(785, 785)}, 0.99,
                           timing=lambda h: S.rail_timing(h, REVERSAL, n=N_MC, seed=SEED + h.f))


def test_a_route_with_full_visibility_or_no_visibility_block_is_planned_as_before():
    assert _plan(None).mode == "PLAN"
    assert _plan(Visibility(True, True)).mode == "PLAN"
    assert _plan(None).route_value == _plan(Visibility(True, True)).route_value


def test_a_hop_that_cannot_be_enumerated_is_rejected_as_visibility_limited():
    p = _plan(Visibility(False, True))
    assert p.mode == "REJECT" and p.reason == "visibility-limited" and p.hops[0].reason == "visibility-limited"
    assert "enumerate" in p.hops[0].detail and p.route_value == 0.0


def test_a_hop_that_can_pay_into_an_uncontrolled_account_is_rejected_as_visibility_limited():
    p = _plan(Visibility(True, False))
    assert p.mode == "REJECT" and p.reason == "visibility-limited"
    assert "outside the verifier's control" in p.hops[0].detail
