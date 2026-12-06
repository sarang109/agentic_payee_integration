"""E-R10 (Paper 2): the escrow closed loop on a fake Base Sepolia (EscrowModel behind a JSON-RPC fake with
deployments and per-RPC visibility), the cost estimate and budget guard, the chain guards, and the runner. Nothing is
sent anywhere."""

import copy
import json
import threading
import types

import pandas as pd
import pytest
from eth_account import Account
from eth_account.typed_transactions import TypedTransaction
from eth_utils import keccak, to_checksum_address
from hexbytes import HexBytes

from experiments import measure as M
from experiments import prereg
from experiments.measure import escrow_closed_loop as X
from experiments.paper2 import common as P2C
from experiments.paper2 import er10_escrow as E10
from meridian.core.keys import KeyPair
from meridian.rws import observers as O
from meridian.rws.adapters import evm_escrow as E
from meridian.rws.certify import cp_lower, cs_lower

PAYER = Account.from_key(bytes([7]) * 32)
URLS = [f"https://rpc{k}.example/v2/SECRETKEY{k}" for k in range(4)]
TOKEN = X.USDC
T0 = 1_800_000_000.0
AMOUNT = 10_000


class Clock:
    def __init__(self, t=T0):
        self.t, self._lock = t, threading.Lock()

    def __call__(self):
        return self.t

    def sleep(self, dt):
        with self._lock:
            self.t += dt


class Crash(BaseException):
    pass


class FakeBase:
    """A Base-Sepolia-like node: contract creations deploy ``EscrowModel``s that share one test-USDC ledger, every
    transaction is mined ``latency`` seconds after it is sent (in order, in its own block), and each RPC url shows a
    receipt ``lag[url]`` seconds after it was mined (None: never). A refund the contract would reject fails
    ``eth_estimateGas`` as on a real node."""

    def __init__(self, clock, latency=2.0, lag=None, chain_id=84532):
        self.clock, self.latency, self.chain_id = clock, latency, chain_id
        self.lag = {u: 0.0 for u in URLS}
        self.lag.update(lag or {})
        self.balances, self.allowances = {PAYER.address.lower(): 1_000_000}, {}
        self.models, self.queue, self.receipts, self.block_times = {}, [], {}, {}
        self.nonces, self.sent, self.kinds, self.calls, self.hook = {}, 0, [], [], None
        self.art = X.load_artifact()

    def _model(self, addr):
        return self.models[addr.lower()]

    def _apply(self, models, balances, allowances, sender, to, data, now, nonce=None):
        if not to:
            args = data[len(self.art.creation):]
            w = [args[i * 32:(i + 1) * 32] for i in range(6)]
            addr = to_checksum_address(keccak(bytes.fromhex(sender[2:]) + nonce.to_bytes(8, "big"))[12:])
            token, payer, payee, verifier = (to_checksum_address(x[12:]) for x in w[:4])
            m = E.EscrowModel(payer, payee, verifier, int.from_bytes(w[4], "big"), int.from_bytes(w[5], "big"),
                              int(now), address=addr, balances=balances, allowances=allowances)
            models[addr.lower()] = m
            return addr
        sel = data[:4]
        if to.lower() == TOKEN.lower() and sel == E.SEL["approve"]:
            spender = "0x" + data[16:36].hex()
            allowances[(sender.lower(), spender.lower())] = int.from_bytes(data[36:68], "big")
            return None
        m = models[to.lower()]
        if sel == E.SEL["deposit"]:
            m.deposit(sender)
        elif sel == E.SEL["refund"]:
            m.refund(sender, int(now))
        elif sel == E.SEL["release"]:
            m.release(sender, int(now))
        else:
            raise AssertionError(sel.hex())
        return None

    def _mine(self):
        while self.queue and self.queue[0]["at"] <= self.clock():
            tx = self.queue.pop(0)
            number = 1000 + len(self.receipts)
            self.block_times[number] = int(tx["at"])
            try:
                addr = self._apply(self.models, self.balances, self.allowances, tx["sender"], tx["to"], tx["data"],
                                   tx["at"], tx["nonce"])
                ok = 1
            except E.Revert:
                addr, ok = None, 0
            rc = {"status": hex(ok), "blockNumber": hex(number), "gasUsed": hex(tx["gas"]),
                  "effectiveGasPrice": hex(10_000_000), "l1Fee": hex(1_000)}
            if addr:
                rc["contractAddress"] = addr
            self.receipts[tx["hash"]] = (tx["at"], rc)

    def request(self, method, url, *, json=None, **kw):
        self.calls.append((url, json["method"]))
        if self.hook:
            self.hook(url, json["method"])
        self._mine()
        out = self._rpc(url, json["method"], json["params"])
        body = {"error": {"code": 3, "message": f"execution reverted: {out}"}} if isinstance(out, Exception) \
            else {"result": out}
        return O.HttpResponse(200, __import__("json").dumps(body).encode())

    def _rpc(self, url, method, p):
        if method == "eth_chainId":
            return hex(self.chain_id)
        if method == "eth_getBlockByNumber":
            n = p[0]
            return {"timestamp": hex(int(self.clock()) if n == "latest" else self.block_times[int(n, 16)])}
        if method == "eth_gasPrice":
            return hex(10_000_000)
        if method == "eth_maxPriorityFeePerGas":
            return hex(1_000)
        if method == "eth_getBalance":
            return hex(10 ** 17)
        if method == "eth_getTransactionCount":
            return hex(self.nonces.get(p[0].lower(), 0))
        if method == "eth_getCode":
            return "0x" + "60" * self.art.runtime_size if p[0].lower() in self.models else "0x"
        if method == "eth_estimateGas":
            call = p[0]
            data = bytes.fromhex(call["data"][2:])
            if "to" not in call:
                return hex(700_000)
            try:
                m = copy.deepcopy(self.models)
                self._apply(m, copy.deepcopy(self.balances), copy.deepcopy(self.allowances), call["from"], call["to"],
                            data, self.clock())
            except E.Revert as e:
                return RuntimeError(e.name)
            return hex(80_000)
        if method == "eth_sendRawTransaction":
            raw = bytes.fromhex(p[0][2:])
            tx = TypedTransaction.from_bytes(HexBytes(raw)).transaction.dictionary
            assert tx["chainId"] == 84532
            sender = Account.recover_transaction(raw)
            to = bytes(tx.get("to") or b"")
            kind = "deploy" if not to else "approve" if bytes(tx["data"])[:4] == E.SEL["approve"] \
                else {E.SEL["deposit"]: "deposit", E.SEL["refund"]: "refund"}[bytes(tx["data"])[:4]]
            self.kinds.append(kind)
            h = "0x" + keccak(raw).hex()
            nonce = self.nonces.get(sender.lower(), 0)
            self.nonces[sender.lower()] = nonce + 1
            self.sent += 1
            self.queue.append({"at": self.clock() + self.latency, "sender": sender, "nonce": nonce,
                               "to": "0x" + to.hex() if to else "", "data": bytes(tx["data"]), "hash": h,
                               "gas": 100_000})
            return h
        if method == "eth_getTransactionReceipt":
            got = self.receipts.get(p[0])
            lag = self.lag[url]
            if got is None or self.clock() < got[0] + lag:
                return None
            return got[1]
        if method == "eth_call":
            to, data = p[0]["to"].lower(), bytes.fromhex(p[0]["data"][2:])
            word = lambda v: "0x" + int(v).to_bytes(32, "big").hex()  # noqa: E731
            addr = lambda a: "0x" + bytes.fromhex(a[2:]).rjust(32, b"\0").hex()  # noqa: E731
            if to == TOKEN.lower() and data[:4] == E.SEL["balance_of"]:
                return word(self.balances.get("0x" + data[16:36].hex(), 0))
            m = self.models[to]
            table = {E.SEL["state"]: word(E.STATES.index(m.state)), E.SEL["amount"]: word(m.amount),
                     E.SEL["release_after"]: word(m.release_after), E.SEL["payer"]: addr(m.payer),
                     E.SEL["payee"]: addr(m.payee), E.SEL["verifier"]: addr(m.verifier), E.SEL["token"]: addr(TOKEN)}
            return table[data[:4]]
        raise AssertionError(method)


def make(tmp_path=None, latency=2.0, lag=None, journal=True, **kw):
    clock = Clock()
    chain = FakeBase(clock, latency, lag)
    j = X.Journal(str(tmp_path / "journal.jsonl") if tmp_path and journal else None)
    env = X.Env(URLS, chain, PAYER, chain.art, KeyPair.from_seed(b"er10"), j, now=clock, sleep=clock.sleep, **kw)
    return env, chain, clock


def trial(**kw):
    env, chain, clock = make(**kw)
    return X.run_trial(env, 0, "r1"), chain, clock


# ------------------------------------------------------------------ the contract and the estimate

def test_artifact_matches_the_source_and_its_deployed_size_is_read_from_its_own_code():
    art = X.load_artifact()
    assert len(art.creation) == 3573 and art.runtime_size == 2897
    data = X.deploy_data(art, TOKEN, PAYER.address, X.ATTACKER_PAYEE, PAYER.address, AMOUNT, 2 ** 33)
    assert len(data) == 3573 + 6 * 32 and data[:3573] == art.creation


def test_artifact_checks_refuse_a_changed_source_or_a_malformed_epilogue(tmp_path):
    src = tmp_path / "x.sol"
    src.write_text("// changed")
    with pytest.raises(ValueError, match="does not match"):
        X.load_artifact(source=str(src))
    art = json.load(open(X.ARTIFACT))
    art["bytecode"] = "6080" * 10
    bad = tmp_path / "x.json"
    bad.write_text(json.dumps(art))
    with pytest.raises(ValueError, match="epilogue"):
        X.load_artifact(path=str(bad))


def test_deploy_gas_follows_the_bytecode_size():
    art = X.load_artifact()
    data = X.deploy_data(art, TOKEN, PAYER.address, X.ATTACKER_PAYEE, PAYER.address, AMOUNT, 2 ** 33)
    a = X.GasAssumptions()
    g = X.deploy_gas(data, art.runtime_size, a)
    assert g == 21_000 + 32_000 + X.calldata_gas(data) + 2 * (-(-len(data) // 32)) + 200 * 2897 + a.constructor_gas
    assert 650_000 < g < 800_000                                   # code deposit (594,000) dominates
    assert X.deploy_gas(data + bytes(32), art.runtime_size, a) == g + 4 * 32 + 2


def test_estimate_scales_with_n_and_with_the_price_and_states_its_assumptions():
    art = X.load_artifact()
    e1 = X.estimate_cost(1, art, amount=AMOUNT, finality_s=12)
    e299 = X.estimate_cost(299, art, amount=AMOUNT, finality_s=12)
    assert e299.eth_total == pytest.approx(299 * e1.eth_per_payment) and e299.gas_per_payment == e1.gas_per_payment
    assert e299.gas_per_payment == e299.gas_deploy + 60_000 + 130_000 + 90_000
    assert e299.gas_price_wei == 10_000_000                          # the assumed floor, as the RPC price is unknown
    hi = X.estimate_cost(299, art, amount=AMOUNT, finality_s=12, gas_price_wei=100_000_000)
    assert hi.gas_price_wei == 100_000_000 and hi.eth_total > 9 * e299.eth_total
    low = X.estimate_cost(299, art, amount=AMOUNT, finality_s=12, gas_price_wei=1_000)
    assert low.gas_price_wei == 10_000_000                           # the floor holds when the RPC reports less
    assert e299.usdc_peak_units == AMOUNT and e299.usdc_worst_case_units == 299 * AMOUNT
    assert e299.duration_s == pytest.approx(299 * (4 * 3.0 + 12 + 5 + 1))
    assert "assumed" in X.estimate_text(e299) and "no factory" in X.estimate_text(e299)
    custom = X.estimate_cost(1, art, amount=AMOUNT, finality_s=0, assumptions=X.GasAssumptions(approve_gas=1))
    assert custom.gas_per_payment == e1.gas_per_payment - 59_999
    for bad in (dict(n=0), dict(amount=0), dict(finality_s=-1), dict(gas_price_wei=-1)):
        with pytest.raises(ValueError):
            X.estimate_cost(**{"n": 1, "art": art, "amount": 1, "finality_s": 0, **bad})


def test_budget_guard_refuses_what_the_estimate_says_it_cannot_afford():
    est = X.estimate_cost(299, X.load_artifact(), amount=AMOUNT, finality_s=12)
    X.check_budget(est, est.eth_total * 1.01, int(est.eth_total * 2e18))
    with pytest.raises(M.GuardError, match="exceeds --budget-eth"):
        X.check_budget(est, est.eth_total * 0.99)
    with pytest.raises(M.GuardError, match="wallet"):
        X.check_budget(est, 1.0, int(est.eth_total * 0.5e18))
    with pytest.raises(M.GuardError):
        X.check_budget(est, 0)


# ------------------------------------------------------------------ chain guards

@pytest.mark.parametrize("chain", [8453, 1, 10, 11155111, 84531])
def test_every_chain_but_base_sepolia_is_refused_without_leaking_the_url(chain):
    node = FakeBase(Clock(), chain_id=chain)
    with pytest.raises(M.GuardError) as e:
        X.require_chain(node, URLS)
    assert "SECRETKEY" not in str(e.value)
    assert node.sent == 0


def test_deployment_is_signed_for_base_sepolia_only_and_not_sent_by_building_it():
    env, chain, _ = make()
    data = X.deploy_data(chain.art, TOKEN, PAYER.address, X.ATTACKER_PAYEE, PAYER.address, AMOUNT, 2 ** 33)
    raw = X.build_deploy(chain, URLS[0], PAYER, data)
    tx = TypedTransaction.from_bytes(HexBytes(raw)).transaction.dictionary
    assert tx["chainId"] == 84532 and not tx.get("to") and bytes(tx["data"]) == data
    assert Account.recover_transaction(raw) == PAYER.address and chain.sent == 0
    assert tx["gas"] == 700_000 * 12 // 10


# ------------------------------------------------------------------ one trial

def test_trial_deploys_deposits_detects_and_refunds_before_the_release_time():
    row, chain, clock = trial()
    assert row["error"] == "" and row["diverted"] is True and row["retry"] is False
    assert row["status"] == "undone" and row["undone_final"] is True and row["escrow_state"] == "Refunded"
    assert chain.kinds == ["deploy", "approve", "deposit", "refund"] and chain.sent == 4
    assert row["payer_usdc_before"] == row["payer_usdc_after"] == 1_000_000
    assert row["refund_margin_s"] > 0 and row["refund_block_time"] < row["release_after"]
    assert row["release_after"] == int(T0) + 90 + 120
    assert row["first_actionable_source"] in ("rpc0", "rpc1", "rpc2", "rpc3") and row["detected"] is True
    assert all(isinstance(row[f"rpc{k}_report_ms"], int) for k in range(4))
    assert row["deploy_ms"] <= row["approve_ms"] <= row["deposit_ms"] <= row["first_actionable_ms"]
    assert row["finality_ms"] - row["action_ms"] >= 12_000                      # a mined refund is watched for 12 s
    assert row["gas_deploy"] == row["gas_approve"] == row["gas_deposit"] == row["gas_refund"] == 100_000
    assert row["eth_spent_wei"] == 4 * (100_000 * 10_000_000 + 1_000)
    assert "0x" not in " ".join(str(v) for v in row.values()) and len(row["contract"]) == 12
    assert row["transitions"].startswith("escrow_refund@") and ":pending" in row["transitions"]


def test_the_escrow_is_deployed_with_the_attacker_as_payee_and_the_verifier_as_its_refunder():
    row, chain, _ = trial()
    (model,) = chain.models.values()
    assert model.payee == X.ATTACKER_PAYEE and model.payer == PAYER.address and model.verifier == PAYER.address
    assert model.amount == AMOUNT and X.ATTACKER_PAYEE != X.COMMITTED_PAYEE


def test_the_first_rpc_to_see_the_receipt_triggers_the_refund_and_a_silent_rpc_does_not_stop_it():
    lag = {URLS[0]: 1.5, URLS[1]: 0.0, URLS[2]: 60.0, URLS[3]: 0.5}
    row, chain, _ = trial(lag=lag)
    assert row["first_actionable_source"] == "rpc1" and row["status"] == "undone"
    assert row["rpc2_report_ms"] == "" and row["rpc0_report_ms"] != ""


def test_three_silent_rpcs_leave_one_to_detect_and_four_silent_leave_the_diversion_unhandled():
    lag = {URLS[0]: 0.0, URLS[1]: 60.0, URLS[2]: 60.0, URLS[3]: 60.0}
    row, chain, _ = trial(lag=lag)
    assert row["first_actionable_source"] == "rpc0" and row["undone_final"] is True
    row, chain, _ = trial(lag={u: 60.0 for u in URLS}, observe_timeout_s=20.0)      # nobody reports within 20 s
    assert row["status"] == "unresolved" and row["detected"] is False and row["undone_final"] is False
    assert "no actionable report within 20 s" in row["error"]
    assert row["escrow_state"] == "Funded" and chain.kinds[-1] == "deposit"          # no refund was sent
    assert row["retry"] is False


def test_a_hold_too_short_for_the_chain_means_the_refund_is_too_late_and_is_recorded():
    row, chain, _ = trial(setup_s=0.0, hold_s=3.0)
    assert row["status"] == "not_undone" and row["final_state"] == "reverted" and row["undone_final"] is False
    assert row["escrow_state"] == "Funded" and "refund" not in chain.kinds and row["balance_ok"] is False
    assert row["payer_usdc_after"] == 1_000_000 - AMOUNT                               # the payee can now release


def test_finality_zero_counts_a_mined_refund_at_once():
    row, _, _ = trial(finality_s=0.0)
    assert row["status"] == "undone" and row["finality_ms"] - row["action_ms"] < 10_000


def test_a_payer_without_test_usdc_stops_before_approving():
    env, chain, _ = make()
    chain.balances[PAYER.address.lower()] = AMOUNT - 1
    row = X.run_trial(env, 0, "r1")
    assert "less test USDC" in row["error"] and chain.kinds == ["deploy"] and row["retry"] is True


def test_a_reverted_deployment_is_an_error_and_a_retry():
    env, chain, _ = make(amount=AMOUNT)
    env.hold_s = 1.0
    chain.latency = 100.0                       # mined after releaseAfter: the constructor reverts
    row = X.run_trial(env, 0, "r1")
    assert row["retry"] is True and "reverted" in row["error"] and chain.kinds == ["deploy"]


def test_env_validates_its_inputs():
    env, chain, _ = make()
    with pytest.raises(ValueError, match="three"):
        X.Env(URLS[:2], chain, PAYER, chain.art, KeyPair.from_seed(b"k"), X.Journal(None))
    with pytest.raises(ValueError, match="positive"):
        X.Env(URLS, chain, PAYER, chain.art, KeyPair.from_seed(b"k"), X.Journal(None), hold_s=0)


# ------------------------------------------------------------------ the run, resume, the journal

def read(path):
    import csv
    with open(path, newline="") as fh:
        return list(csv.DictReader(fh))


def test_run_writes_one_row_per_payment_with_one_deployment_each(tmp_path):
    env, chain, _ = make(tmp_path)
    out = str(tmp_path / "e.csv")
    assert X.run_all(env, 3, out, run_id="r1") == 3
    rows = read(out)
    assert list(rows[0]) == list(X.COLUMNS) and [int(r["trial"]) for r in rows] == [0, 1, 2]
    assert chain.kinds.count("deploy") == 3 and len(chain.models) == 3          # no factory: a deployment per payment
    assert len({r["contract"] for r in rows}) == 3 and all(r["undone_final"] == "True" for r in rows)
    with pytest.raises(ValueError, match="--resume"):
        X.run_all(env, 3, out)
    n = chain.sent
    assert X.run_all(env, 3, out, resume=True) == 0 and chain.sent == n


def test_an_interrupted_trial_reuses_its_contract_and_sends_nothing_twice(tmp_path):
    env, chain, _ = make(tmp_path)
    out = str(tmp_path / "e.csv")
    state = {"crashed": False}

    def hook(url, method):
        if method == "eth_getTransactionReceipt" and chain.sent == 3 and not state["crashed"] and \
                chain.kinds[-1] == "deposit":
            state["crashed"] = True
            raise Crash()

    chain.hook = hook
    with pytest.raises(Crash):
        X.run_all(env, 1, out, run_id="r5")
    assert chain.kinds == ["deploy", "approve", "deposit"]
    chain.hook = None
    env2 = X.Env(URLS, chain, PAYER, chain.art, KeyPair.from_seed(b"er10"), X.Journal(str(tmp_path / "journal.jsonl")),
                 now=env.now, sleep=env.sleep)
    assert X.run_all(env2, 1, out, resume=True) == 1
    assert chain.kinds == ["deploy", "approve", "deposit", "refund"] and len(chain.models) == 1
    (r,) = read(out)
    assert r["undone_final"] == "True" and r["run_id"] == "r5"


# ------------------------------------------------------------------ command line

def setup_env(monkeypatch, tmp_path):
    key = tmp_path / "test.key"
    key.write_text(PAYER.key.hex())
    monkeypatch.setenv("MERIDIAN_BASE_RPCS", ",".join(URLS))
    monkeypatch.setenv("MERIDIAN_X402_KEY_FILE", str(key))
    monkeypatch.setattr(M, "P2_PILOT", str(tmp_path / "pilot"))


def test_main_runs_a_pilot_when_the_estimate_is_within_the_budget(monkeypatch, tmp_path, capsys):
    setup_env(monkeypatch, tmp_path)
    clock = Clock()
    chain = FakeBase(clock)
    assert X.main(["--n", "2", "--pilot", "--budget-eth", "0.5"], chain, clock, clock.sleep) == 0
    rows = read(str(tmp_path / "pilot" / "escrow_closed_loop.csv"))
    assert len(rows) == 2 and all(r["undone_final"] == "True" for r in rows)
    assert "test ETH" in capsys.readouterr().out and chain.kinds.count("deploy") == 2


def test_main_refuses_to_start_when_the_estimate_exceeds_the_budget(monkeypatch, tmp_path):
    setup_env(monkeypatch, tmp_path)
    clock = Clock()
    chain = FakeBase(clock)
    with pytest.raises(M.GuardError, match="exceeds --budget-eth"):
        X.main(["--n", "299", "--pilot", "--budget-eth", "0.0001"], chain, clock, clock.sleep)
    assert chain.sent == 0
    with pytest.raises(M.GuardError, match="--budget-eth is required"):
        X.main(["--n", "2", "--pilot"], chain, clock, clock.sleep)
    assert chain.sent == 0 and not (tmp_path / "pilot" / "escrow_closed_loop.csv").exists()


def test_main_refuses_a_non_sepolia_rpc_before_signing_anything(monkeypatch, tmp_path):
    setup_env(monkeypatch, tmp_path)
    clock = Clock()
    chain = FakeBase(clock, chain_id=8453)
    with pytest.raises(M.GuardError, match="84532"):
        X.main(["--n", "2", "--pilot", "--budget-eth", "1"], chain, clock, clock.sleep)
    assert chain.sent == 0 and all(m == "eth_chainId" for _, m in chain.calls)


def test_main_refuses_unlocked_registration_for_reported_data(monkeypatch, tmp_path):
    setup_env(monkeypatch, tmp_path)
    monkeypatch.setattr(prereg, "P2_LOCK", str(tmp_path / "LOCK_P2"))
    monkeypatch.setattr(M, "P2_RAW", str(tmp_path / "raw"))
    clock = Clock()
    chain = FakeBase(clock)
    with pytest.raises(M.GuardError, match="registration"):
        X.main(["--n", "2", "--budget-eth", "1"], chain, clock, clock.sleep)
    assert chain.calls == [] and not (tmp_path / "raw").exists()


def test_main_needs_rpcs_and_a_key(monkeypatch, tmp_path):
    monkeypatch.delenv("MERIDIAN_BASE_RPCS", raising=False)
    monkeypatch.delenv("MERIDIAN_X402_KEY_FILE", raising=False)
    monkeypatch.setattr(M, "P2_PILOT", str(tmp_path / "pilot"))
    with pytest.raises(M.GuardError, match="MERIDIAN_BASE_RPCS"):
        X.main(["--n", "2", "--pilot", "--budget-eth", "1"])


def test_dry_run_prints_the_estimate_and_sends_nothing(monkeypatch, capsys):
    monkeypatch.delenv("MERIDIAN_BASE_RPCS", raising=False)
    assert X.main(["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "nothing is sent" in out and "299 trials" in out and "2897 bytes of code" in out and "test ETH" in out


# ------------------------------------------------------------------ the runner

@pytest.fixture
def p2dirs(tmp_path, monkeypatch):
    raw, der, tab, fig = (tmp_path / d for d in ("raw", "derived", "tables", "figures"))
    raw.mkdir()
    monkeypatch.setattr(P2C, "RAW", str(raw))
    monkeypatch.setattr(P2C, "DERIVED", str(der))
    monkeypatch.setattr(P2C, "TABLES", str(tab))
    monkeypatch.setattr(P2C, "FIGURES", str(fig))
    monkeypatch.setattr(E10, "AMENDMENT2", str(tmp_path / "paper2_amendment2.yaml"))
    return types.SimpleNamespace(raw=raw, derived=der, tables=tab, amendment=tmp_path / "paper2_amendment2.yaml")


def synth(i, ok=True, **kw):
    r = {c: "" for c in X.COLUMNS}
    r.update(trial=i, retry="False", diverted="True", deposit_ms=1000, rpc0_report_ms=1500, rpc1_report_ms=1700,
             rpc2_report_ms=1600, rpc3_report_ms=1800, detected="True", first_actionable_source="rpc0",
             first_actionable_ms=1500, decision_ms=1500, action_latency_ms=400, finality_ms=14000, refund_margin_s=100,
             status="undone" if ok else "not_undone", undone_final=str(ok), eth_spent_wei=10 ** 13, error="")
    r.update(kw)
    return r


def write(p2dirs, rows):
    pd.DataFrame(rows, columns=X.COLUMNS).to_csv(p2dirs.raw / E10.FILE, index=False)


def test_runner_certifies_299_clean_refunds_and_reports_the_margin_and_cost(p2dirs):
    write(p2dirs, [synth(i) for i in range(299)])
    v = E10.run()
    assert v["target_supported"] is True and v["undone"] == 299 and "default thresholds" in v["thresholds"]
    out = json.load(open(p2dirs.derived / "er10_escrow.json"))
    s = out["summary"]
    assert s["cp_lower"] == pytest.approx(cp_lower(299, 299, 0.05)) and s["cs_lower"] == pytest.approx(
        cs_lower(299, 299, 0.05, 100.0))
    assert s["min_refund_margin_s"] == 100 and s["refunded_after_release_time"] == 0
    assert s["eth_spent"] == pytest.approx(299 * 1e-5) and out["required_trials"]["anytime_zero_failures"] == 472
    assert out["thresholds_source"]["registered_hypothesis"] is False
    lat = pd.read_csv(p2dirs.tables / "er10_latency.csv").set_index("metric")
    assert lat.loc["detection_s", "p50"] == pytest.approx(0.5) and lat.loc["finality_s", "p50"] == pytest.approx(13.0)
    assert lat.loc["rpc1_first_report_s", "p50"] == pytest.approx(0.7)
    assert lat.loc["refund_margin_before_release_s", "n"] == 299
    main = pd.read_csv(p2dirs.tables / "er10_escrow.csv")
    assert "cs_lower_95_alpha100" in main and main["n"].iloc[0] == 299


def test_runner_reports_a_failure_and_excludes_retries(p2dirs):
    rows = [synth(i) for i in range(298)] + [synth(298, ok=False, refund_margin_s=-3, status="not_undone")]
    rows += [synth(299, retry="True", diverted="False", undone_final="", status="")]
    write(p2dirs, rows)
    v = E10.run()
    s = json.load(open(p2dirs.derived / "er10_escrow.json"))["summary"]
    assert v["target_supported"] is False and s["n"] == 299 and s["undone"] == 298
    assert s["excluded_setup_errors"] == 1 and s["refunded_after_release_time"] == 1 and s["min_refund_margin_s"] == -3


def test_runner_takes_its_threshold_from_amendment_2_and_skips_without_data(p2dirs):
    with pytest.raises(P2C.Skip, match="escrow_closed_loop.csv"):
        E10.run()
    p2dirs.amendment.write_text("er10: {threshold: 0.9, delta: 0.05}\n")
    write(p2dirs, [synth(i) for i in range(60)])
    v = E10.run()
    assert v["target_supported"] is True and "Amendment 2 where it gives" in v["thresholds"]
    assert json.load(open(p2dirs.derived / "er10_escrow.json"))["thresholds_source"]["registered_hypothesis"] is True


def test_runner_reads_what_the_harness_wrote(p2dirs, tmp_path):
    env, chain, _ = make(tmp_path)
    X.run_all(env, 3, str(p2dirs.raw / E10.FILE), run_id="r1")
    v = E10.run()
    assert v["n"] == 3 and v["undone"] == 3 and v["target_supported"] is False        # three cannot certify 0.99
    s = json.load(open(p2dirs.derived / "er10_escrow.json"))["summary"]
    assert s["min_refund_margin_s"] > 0 and s["eth_spent"] > 0 and s["gas_per_trial"]["gas_deploy"] == 100_000
