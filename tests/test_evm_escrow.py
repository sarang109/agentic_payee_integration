"""Escrow adapter and reference model (Paper 2, E-R10) offline: the model states the contract's semantics, a JSON-RPC
fake backed by the model lets the adapter build, sign and read for real, and the undo loop refunds an escrow on it.
Nothing is sent anywhere."""

import copy
import hashlib
import json
import os

import pytest
from eth_account import Account
from eth_account.typed_transactions import TypedTransaction
from eth_utils import keccak
from hexbytes import HexBytes

from meridian.core.keys import KeyPair
from meridian.rws import observers as O
from meridian.rws import respond as R
from meridian.rws.actions import Action
from meridian.rws.adapters import evm_escrow as E

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAYER, PAYEE, VERIFIER, STRANGER = (Account.from_key(bytes([i]) * 32) for i in (1, 2, 3, 4))
ESCROW, TOKEN = "0x" + "e5" * 20, "0x" + "70" * 20
T0, RELEASE_AFTER, AMOUNT = 1_000, 1_600, 250_000


class Clock:
    def __init__(self, t=float(T0)):
        self.t = t

    def __call__(self):
        return self.t

    def sleep(self, dt):
        self.t += dt


def model(**kw):
    m = E.EscrowModel(PAYER.address, PAYEE.address, VERIFIER.address, AMOUNT, RELEASE_AFTER, T0, address=ESCROW, **kw)
    m.mint(PAYER.address, AMOUNT * 2)
    return m


def funded():
    m = model()
    m.approve(PAYER.address, AMOUNT)
    m.deposit(PAYER.address)
    return m


# ------------------------------------------------------------------ the artifacts agree

def test_selectors_match_the_compiled_abi_and_the_artifact_matches_the_source():
    with open(os.path.join(ROOT, "contracts", "RefundableEscrow.compile.json")) as fh:
        art = json.load(fh)
    with open(os.path.join(ROOT, "contracts", "RefundableEscrow.sol"), "rb") as fh:
        assert hashlib.sha256(fh.read()).hexdigest() == art["source_sha256"]
    assert art["compiler"].startswith("0.8.")
    fns = {e["name"]: e for e in art["abi"] if e["type"] == "function"}
    for key, name in (("deposit", "deposit"), ("release", "release"), ("refund", "refund"), ("state", "state"),
                      ("amount", "amount"), ("release_after", "releaseAfter"), ("payer", "payer"),
                      ("payee", "payee"), ("verifier", "verifier"), ("token", "token")):
        sig = f"{name}({','.join(i['type'] for i in fns[name]['inputs'])})"
        assert E.SEL[key] == keccak(text=sig)[:4], name
    assert set(fns) == {"deposit", "release", "refund", "state", "amount", "releaseAfter", "payer", "payee",
                        "verifier", "token"}                       # no other way to move or reconfigure funds
    events = {e["name"] for e in art["abi"] if e["type"] == "event"}
    assert events == {"Deposited", "Released", "Refunded"}


# ------------------------------------------------------------------ the model

def reverts(fn, name):
    with pytest.raises(E.Revert) as e:
        fn()
    assert e.value.name == name


def test_model_constructor_rejects_bad_parameters():
    base = dict(payer=PAYER.address, payee=PAYEE.address, verifier=VERIFIER.address, amount=1, release_after=2, now=1)
    E.EscrowModel(**base)
    for bad in ({"amount": 0}, {"release_after": 1}, {"verifier": PAYEE.address}, {"payee": PAYER.address},
                {"payer": "0x" + "0" * 40}):
        reverts(lambda: E.EscrowModel(**{**base, **bad}), "InvalidParameters")


def test_deposit_release_and_refund_paths_and_events():
    m = funded()
    assert m.state == "Funded" and m.balances[ESCROW.lower()] == AMOUNT
    m.refund(VERIFIER.address, RELEASE_AFTER - 1)
    assert m.state == "Refunded" and m.balances[PAYER.address.lower()] == AMOUNT * 2 and m.balances[ESCROW.lower()] == 0
    assert [e["event"] for e in m.events] == ["Deposited", "Refunded"]
    m = funded()
    m.release(PAYEE.address, RELEASE_AFTER)
    assert m.state == "Released" and m.balances[PAYEE.address.lower()] == AMOUNT
    assert [e["event"] for e in m.events] == ["Deposited", "Released"]


def test_only_the_payer_deposits_once_and_with_an_allowance():
    m = model()
    reverts(lambda: m.deposit(STRANGER.address), "NotPayer")
    reverts(lambda: m.deposit(PAYER.address), "TokenTransferFailed")      # no approval
    m.approve(PAYER.address, AMOUNT)
    m.deposit(PAYER.address)
    m.approve(PAYER.address, AMOUNT)
    reverts(lambda: m.deposit(PAYER.address), "WrongState")
    poor = E.EscrowModel(PAYER.address, PAYEE.address, VERIFIER.address, AMOUNT, RELEASE_AFTER, T0, address=ESCROW)
    poor.approve(PAYER.address, AMOUNT)
    reverts(lambda: poor.deposit(PAYER.address), "TokenTransferFailed")   # no balance
    assert poor.state == "Created"


def test_release_needs_the_release_time_and_a_funded_escrow_but_not_the_payee():
    m = funded()
    for who in (PAYEE, PAYER, VERIFIER, STRANGER):
        reverts(lambda: m.release(who.address, RELEASE_AFTER - 1), "TooEarly")
    reverts(lambda: model().release(PAYEE.address, RELEASE_AFTER), "WrongState")
    assert m.state == "Funded"
    m.release(STRANGER.address, RELEASE_AFTER)          # anyone may trigger it; the funds still go to the payee
    assert m.state == "Released" and m.balances[PAYEE.address.lower()] == AMOUNT
    reverts(lambda: m.release(PAYEE.address, RELEASE_AFTER + 1), "WrongState")


def test_a_payee_that_never_acts_cannot_strand_the_funds():
    m = funded()
    reverts(lambda: m.refund(VERIFIER.address, RELEASE_AFTER), "TooLate")      # the verifier's window is over
    m.release(PAYER.address, RELEASE_AFTER + 86_400)             # the payer (or anyone) can still finish it
    assert m.state == "Released"


def test_refund_is_the_verifiers_alone_and_only_before_the_release_time():
    m = funded()
    for who in (PAYER, PAYEE, STRANGER):
        reverts(lambda: m.refund(who.address, T0), "NotVerifier")
    reverts(lambda: m.refund(VERIFIER.address, RELEASE_AFTER), "TooLate")
    reverts(lambda: m.refund(VERIFIER.address, RELEASE_AFTER + 1), "TooLate")
    reverts(lambda: model().refund(VERIFIER.address, T0), "WrongState")
    m.refund(VERIFIER.address, RELEASE_AFTER - 1)
    reverts(lambda: m.refund(VERIFIER.address, T0), "WrongState")         # once
    reverts(lambda: m.release(PAYEE.address, RELEASE_AFTER + 1), "WrongState")


def test_after_release_nobody_can_refund_and_exactly_one_exit_is_open_at_any_time():
    for now in range(RELEASE_AFTER - 3, RELEASE_AFTER + 4):
        open_exits = []
        for exit_name, call in (("release", lambda m: m.release(PAYEE.address, now)),
                                ("refund", lambda m: m.refund(VERIFIER.address, now))):
            m = funded()
            try:
                call(m)
                open_exits.append(exit_name)
            except E.Revert:
                pass
        assert open_exits == (["release"] if now >= RELEASE_AFTER else ["refund"]), now
    m = funded()
    m.release(PAYEE.address, RELEASE_AFTER)
    for who in (PAYER, PAYEE, VERIFIER, STRANGER):
        reverts(lambda: m.refund(who.address, RELEASE_AFTER), "WrongState" if who is VERIFIER else "NotVerifier")


def test_a_reverted_call_changes_nothing():
    m = funded()
    before = copy.deepcopy(m)
    reverts(lambda: m.release(PAYEE.address, T0), "TooEarly")
    assert (m.state, m.balances, m.events) == (before.state, before.balances, before.events)


# ------------------------------------------------------------------ JSON-RPC fake backed by the model

class ModelRpc:
    """A Base-Sepolia-like node around an EscrowModel: transactions are mined ``latency`` seconds after they are
    sent, in order; a call that would revert fails ``eth_estimateGas`` (as a real node does) and a mined one that
    reverts gets receipt status 0."""

    def __init__(self, m, clock, chain_id=84532, latency=2.0):
        self.m, self.clock, self.chain_id, self.latency = m, clock, chain_id, latency
        self.nonces, self.queue, self.receipts, self.sent, self.calls = {}, [], {}, 0, []

    def _apply(self, m, sender, to, data):
        sel, args = data[:4], data[4:]
        now = int(self.clock())
        if to.lower() == TOKEN.lower() and sel == E.SEL["approve"]:
            m.approve(sender, int.from_bytes(args[32:64], "big"))
        elif to.lower() == ESCROW.lower() and sel == E.SEL["deposit"]:
            m.deposit(sender)
        elif to.lower() == ESCROW.lower() and sel == E.SEL["release"]:
            m.release(sender, now)
        elif to.lower() == ESCROW.lower() and sel == E.SEL["refund"]:
            m.refund(sender, now)
        else:
            raise AssertionError((to, sel.hex()))

    def _mine(self):
        while self.queue and self.queue[0]["at"] <= self.clock():
            tx = self.queue.pop(0)
            saved = self.clock.t
            self.clock.t = tx["at"]
            try:
                self._apply(self.m, tx["sender"], tx["to"], tx["data"])
                ok = 1
            except E.Revert:
                ok = 0
            self.clock.t = saved
            self.receipts[tx["hash"]] = {"status": hex(ok), "blockNumber": hex(100 + len(self.receipts))}

    def request(self, method, url, *, json=None, **kw):
        self.calls.append(json["method"])
        self._mine()
        out = self._rpc(json["method"], json["params"])
        body = {"error": {"code": 3, "message": f"execution reverted: {out}"}} \
            if isinstance(out, Exception) else {"result": out}
        return O.HttpResponse(200, __import__("json").dumps(body).encode())

    def _rpc(self, method, p):
        m = self.m
        if method == "eth_chainId":
            return hex(self.chain_id)
        if method == "eth_getBlockByNumber":
            return {"timestamp": hex(int(self.clock()))}
        if method == "eth_gasPrice":
            return hex(1_000_000)
        if method == "eth_maxPriorityFeePerGas":
            return hex(1_000)
        if method == "eth_getTransactionCount":
            return hex(self.nonces.get(p[0].lower(), 0))
        if method == "eth_estimateGas":
            try:
                self._apply(copy.deepcopy(m), p[0]["from"], p[0]["to"], bytes.fromhex(p[0]["data"][2:]))
            except E.Revert as e:
                return RuntimeError(e.name)
            return hex(80_000)
        if method == "eth_sendRawTransaction":
            raw = bytes.fromhex(p[0][2:])
            tx = TypedTransaction.from_bytes(HexBytes(raw)).transaction.dictionary
            assert tx["chainId"] == 84532
            sender = Account.recover_transaction(raw)
            h = "0x" + keccak(raw).hex()
            self.nonces[sender.lower()] = self.nonces.get(sender.lower(), 0) + 1
            self.sent += 1
            self.queue.append({"at": self.clock() + self.latency, "sender": sender, "to": "0x" + bytes(tx["to"]).hex(),
                               "data": bytes(tx["data"]), "hash": h})
            return h
        if method == "eth_getTransactionReceipt":
            return self.receipts.get(p[0])
        if method == "eth_call":
            to, data = p[0]["to"].lower(), bytes.fromhex(p[0]["data"][2:])
            word = lambda v: "0x" + int(v).to_bytes(32, "big").hex()  # noqa: E731
            addr = lambda a: "0x" + bytes.fromhex(a[2:]).rjust(32, b"\0").hex()  # noqa: E731
            if to == TOKEN.lower() and data[:4] == E.SEL["balance_of"]:
                return word(m.balances.get("0x" + data[16:36].hex(), 0))
            table = {E.SEL["state"]: word(E.STATES.index(m.state)), E.SEL["amount"]: word(m.amount),
                     E.SEL["release_after"]: word(m.release_after), E.SEL["payer"]: addr(m.payer),
                     E.SEL["payee"]: addr(m.payee), E.SEL["verifier"]: addr(m.verifier), E.SEL["token"]: addr(TOKEN)}
            return table[data[:4]]
        raise AssertionError(method)


def rig(account=None, m=None, **kw):
    clock = Clock()
    rpc = ModelRpc(m or model(), clock, **kw)
    return E.EscrowAdapter("https://sepolia.example/v2/APIKEY", ESCROW, rpc, account=account), rpc, clock


# ------------------------------------------------------------------ the adapter

@pytest.mark.parametrize("chain", [8453, 1, 10, 11155111, 84531, 0])
def test_adapter_refuses_every_chain_but_base_sepolia(chain):
    with pytest.raises(O.GuardError):
        E.EscrowAdapter("https://sepolia.example", ESCROW, ModelRpc(model(), Clock()), chain_id=chain)
    with pytest.raises(O.GuardError) as e:                                  # a mainnet RPC behind a sepolia setting
        E.EscrowAdapter("https://rpc.example/v2/APIKEY", ESCROW, ModelRpc(model(), Clock(), chain_id=chain))
    assert "APIKEY" not in str(e.value)


def test_adapter_checks_the_escrow_address_and_needs_an_account_to_sign():
    for bad in ("0x12", "e5" * 20, ""):
        with pytest.raises(ValueError):
            E.EscrowAdapter("https://x", bad, ModelRpc(model(), Clock()))
    a, rpc, _ = rig()
    assert a.status() == E.EscrowStatus("Created", AMOUNT, RELEASE_AFTER)
    with pytest.raises(ValueError, match="no signing account"):
        a.deposit_tx()
    assert rpc.sent == 0 and "APIKEY" not in repr(a)


def test_transactions_are_signed_for_base_sepolia_and_not_sent_until_send_is_called():
    a, rpc, clock = rig(PAYER)
    raw = a.approve_tx(AMOUNT)
    tx = TypedTransaction.from_bytes(HexBytes(raw)).transaction.dictionary
    assert Account.recover_transaction(raw) == PAYER.address and tx["chainId"] == 84532
    assert bytes(tx["to"]).hex() == TOKEN[2:] and bytes(tx["data"])[:4] == E.SEL["approve"]
    assert tx["gas"] == 80_000 * 12 // 10 and tx["maxFeePerGas"] == 2 * 1_000_000 + 1_000 and tx["nonce"] == 0
    assert rpc.sent == 0
    a.send(raw)
    clock.sleep(3)
    a.send(a.deposit_tx())
    clock.sleep(3)
    assert rpc.sent == 2 and a.status().state == "Funded" and a.token_balance(ESCROW) == AMOUNT
    assert a.receipt(list(rpc.receipts)[0])["status"] == "0x1"
    with pytest.raises(ValueError):
        a.approve_tx(0)


def test_deposit_without_approval_fails_at_gas_estimation_and_nothing_is_sent():
    a, rpc, _ = rig(PAYER)
    with pytest.raises(RuntimeError, match="reverted"):
        a.deposit_tx()
    assert rpc.sent == 0


def test_each_transaction_is_built_only_for_the_role_that_may_send_it():
    for acct, fn, role in ((PAYEE, "deposit_tx", "payer"),
                           (PAYER, "refund_tx", "verifier"), (PAYEE, "refund_tx", "verifier")):
        a, rpc, _ = rig(acct, m=funded())
        with pytest.raises(ValueError, match=role):
            getattr(a, fn)()
    assert a.role("verifier").lower() == VERIFIER.address.lower()
    with pytest.raises(ValueError):
        a.role("owner")


def test_release_after_the_time_and_a_refund_estimate_fails_once_it_has_passed():
    m = funded()
    a_payee, rpc, clock = rig(PAYEE, m=m)
    with pytest.raises(RuntimeError, match="TooEarly"):
        a_payee.release_tx()
    clock.t = RELEASE_AFTER
    a_payee.send(a_payee.release_tx())
    clock.sleep(3)
    assert a_payee.status().state == "Released" and a_payee.token_balance(PAYEE.address) == AMOUNT
    a_ver = E.EscrowAdapter("https://x", ESCROW, rpc, account=VERIFIER)
    with pytest.raises(RuntimeError):
        a_ver.refund_tx()
    assert a_ver.block_time() == RELEASE_AFTER + 3


# ------------------------------------------------------------------ the undo loop on the escrow

ESCROW_REFUND = Action("escrow_refund", "stablecoin", True, None, ("pending",), ("refunded", "reverted"),
                       ("refunded",), 30.0)


def escrow_loop(adapter_account=VERIFIER, m=None, **kw):
    a, rpc, clock = rig(adapter_account, m=m or funded(), **kw)
    undo = E.EscrowUndoAdapter(a)
    plan = R.HopPlan(0, ESCROW_REFUND, None, decision_delay_s=1.0, track_every_s=1.0)
    loop = R.UndoLoop("pay_e", [plan], undo, key=KeyPair.from_seed(b"v"), clock=clock, sleep=clock.sleep)
    return loop, undo, rpc, clock


def rep(clock, t=None):
    return O.Report(clock() if t is None else t, "rpc:sepolia.example", "pay_e", "receipt", {"hop": 0})


def test_undo_loop_refunds_the_escrow_before_release_time():
    loop, undo, rpc, clock = escrow_loop()
    out = loop.on_report(rep(clock))
    rec = out.actions[0]
    assert out.status == "undone" and out.balance_ok and rec.final == "refunded"
    assert [s for _, s in rec.transitions] == ["pending", "refunded"]
    assert rpc.m.state == "Refunded" and rpc.m.balances[PAYER.address.lower()] == AMOUNT * 2
    assert rpc.sent == 1


def test_a_restarted_loop_does_not_send_a_second_refund():
    loop, undo, rpc, clock = escrow_loop()
    loop.on_report(rep(clock))
    plan = R.HopPlan(0, ESCROW_REFUND, None, track_every_s=1.0)
    again = R.UndoLoop("pay_e", [plan], E.EscrowUndoAdapter(undo._escrow), key=KeyPair.from_seed(b"v"), clock=clock,
                       sleep=clock.sleep)
    out = again.on_report(rep(clock))
    assert out.status == "undone" and out.actions[0].replayed and rpc.sent == 1


def test_report_after_the_release_time_is_not_undone_and_sends_nothing():
    loop, undo, rpc, clock = escrow_loop()
    clock.t = RELEASE_AFTER + 5
    out = loop.on_report(rep(clock))
    assert out.status == "not_undone" and not out.balance_ok and rpc.sent == 0
    assert out.actions[0].final == "reverted"


def test_already_released_and_never_funded_escrows_are_not_refundable():
    released = funded()
    released.release(PAYEE.address, RELEASE_AFTER)
    for m in (released, model()):
        loop, _, rpc, clock = escrow_loop(m=m)
        out = loop.on_report(rep(clock))
        assert out.status == "not_undone" and rpc.sent == 0


def test_mined_but_reverted_refund_is_a_final_failure():
    # sent just before the release time, mined 100 s later: the contract reverts it and the receipt says so
    a, rpc, clock = rig(VERIFIER, m=funded(), latency=100.0)
    plan = R.HopPlan(0, ESCROW_REFUND, None, decision_delay_s=1.0, track_every_s=1.0, horizon_s=200.0)
    loop = R.UndoLoop("pay_e", [plan], E.EscrowUndoAdapter(a), key=KeyPair.from_seed(b"v"), clock=clock,
                      sleep=clock.sleep)
    clock.t = RELEASE_AFTER - 10
    out = loop.on_report(rep(clock))
    assert rpc.sent == 1 and out.status == "not_undone" and out.actions[0].final == "reverted"
    assert not out.balance_ok and rpc.m.state == "Funded"


def test_undo_adapter_refuses_other_actions():
    _, undo, _, _ = escrow_loop()
    with pytest.raises(ValueError):
        undo.act("refund", "pay_e", 0, "k")
