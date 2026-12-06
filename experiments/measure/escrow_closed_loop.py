"""Base Sepolia: closed-loop diversion and undo on a refundable escrow (Paper 2, E-R10; optional).

    python -m experiments.measure.escrow_closed_loop --n 299 --budget-eth 0.05 [--pilot] [--resume] [--dry-run]
        [--hold-s 120] [--setup-s 90] [--amount 10000] [--finality-s 12]

    MERIDIAN_BASE_RPCS="url0,url1,url2,url3"  MERIDIAN_X402_KEY_FILE=path/to/funded-test.key

``contracts/RefundableEscrow.sol`` holds ONE payment and has no factory, so every payment needs its own deployment. A
trial therefore sends four transactions from one funded test key, which is the payer, the deployer and the verifier:

  1. deploy an escrow whose payee is the ATTACKER address, not the payee the route manifest commits to (the injected
     diversion), with ``releaseAfter`` = chain time + ``--setup-s`` + ``--hold-s``;
  2. approve the escrow for ``--amount`` test USDC;
  3. deposit (the funds are now at risk; this is time zero of the trial's diversion);
  4. refund, by the verifier, before ``releaseAfter``, when the loop acts.

The four RPC observers (``observers.RpcPoller``) watch the deposit receipt; the first report whose escrow payee differs
from the committed payee (read from the contract) is actionable. ``respond.UndoLoop`` then refunds through
``EscrowUndoAdapter`` and tracks the refund to finality; ``--finality-s`` (default 12 s from the refund's issue, six
Base blocks: an assumption, not a measurement) is how long a receipt with status 1 is watched before it counts; with 0
a mined refund is final at once (it must be mined within ``receipt_timeout_s``, or it is unresolved).

Nothing is sent unless the budget guard passes: the cost of ``--n`` deploy-per-payment trials is estimated from the
contract's bytecode size and explicit gas assumptions (``estimate_cost``, ``GasAssumptions``), at the larger of the
RPC's gas price and the assumed floor, and the run is refused if it exceeds ``--budget-eth`` or the wallet's ETH.
Every RPC must report Base Sepolia (84532) before anything is signed, and transactions are signed for 84532 only.

One CSV, ``escrow_closed_loop.csv``, under results/paper2/raw (or pilot). Times are integer milliseconds since the start
of the trial. Contract and payment appear as short hashes. ``--resume`` continues a file; a journal
(``<csv>.journal.jsonl``) records each broadcast transaction, so an interrupted trial reuses its contract and does not
send a step twice (a crash between a broadcast and its journal line can still repeat one transaction: it costs gas, and
leaves an orphaned escrow). A non-pilot run needs the registration and every amendment locked.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import platform
import socket
import sys
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from eth_abi import encode
from eth_account import Account
from eth_utils import to_checksum_address

from meridian.core.keys import KeyPair
from meridian.protocols.x402 import USDC
from meridian.rws.actions import Action
from meridian.rws.adapters.evm_escrow import GAS_MARGIN, EscrowAdapter, EscrowUndoAdapter
from meridian.rws.manifest import Control, ManifestHop, Observer, RouteManifest
from meridian.rws.observers import (BASE_SEPOLIA_CHAIN_ID, GuardError as ChainGuardError, HttpClient, Report,
                                    RequestsHttp, RpcPoller, require_base_sepolia, require_chain_id, rpc_call)
from meridian.rws.respond import UNDONE, ActResult, HopPlan, UndoLoop, UndoOutcome

from . import GuardError, append_rows, heartbeat, require_registration, utc

HOP = 0
N_TARGET = 299                       # one escrow per payment: the planned 299 trials
ARTIFACT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "contracts",
                        "RefundableEscrow.compile.json")
SOURCE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "contracts", "RefundableEscrow.sol")
# fixed test addresses; nothing is ever sent to them
COMMITTED_PAYEE = Account.from_key(hashlib.sha256(b"meridian-p2-er10-committed-payee").digest()).address
ATTACKER_PAYEE = Account.from_key(hashlib.sha256(b"meridian-p2-er10-attacker-payee").digest()).address
COLUMNS = (
    "trial", "run_id", "time_utc", "environment", "host", "chain_id", "poll_s", "decision_delay_ms", "amount",
    "hold_s", "setup_s", "finality_s", "release_after", "manifest_hash", "payment", "contract", "injected", "diverted",
    "retry", "deploy_ms", "approve_ms", "deposit_ms", "deposit_block_time", "rpc0_report_ms", "rpc1_report_ms",
    "rpc2_report_ms", "rpc3_report_ms", "observer_errors", "detected", "first_actionable_source",
    "first_actionable_ms", "decision_ms", "action", "action_ms", "action_latency_ms", "replayed", "provisional_state",
    "final_state", "finality_ms", "transitions", "status", "fallback_used", "loop_balance_ok", "escrow_state",
    "payer_usdc_before", "payer_usdc_after", "balance_ok", "undone_final", "refund_block_time", "refund_margin_s",
    "gas_deploy", "gas_approve", "gas_deposit", "gas_refund", "eth_spent_wei", "error")


# ------------------------------------------------------------------ the contract artifact

@dataclass(frozen=True)
class Artifact:
    creation: bytes          # creation code (constructor arguments are appended at deployment)
    runtime_size: int        # bytes of deployed code


def load_artifact(path: Optional[str] = None, source: Optional[str] = None) -> Artifact:
    """The compiled contract, checked against its source file; the deployed code's size is read from the creation code's
    own ``PUSH2 <size> PUSH0 RETURN INVALID`` epilogue and checked against what follows it."""
    with open(os.path.abspath(path or ARTIFACT), encoding="utf-8") as fh:
        art = json.load(fh)
    with open(os.path.abspath(source or SOURCE), "rb") as fh:
        if hashlib.sha256(fh.read()).hexdigest() != art["source_sha256"]:
            raise ValueError("contracts/RefundableEscrow.compile.json does not match RefundableEscrow.sol")
    hexcode = art["bytecode"][2:] if art["bytecode"].startswith("0x") else art["bytecode"]
    creation = bytes.fromhex(hexcode)
    at = hexcode.find("5ff3fe")
    if at < 4 or hexcode[at - 6:at - 4] != "61":
        raise ValueError("creation code has no PUSH2 <size> PUSH0 RETURN epilogue")
    size = int(hexcode[at - 4:at], 16)
    if len(creation) - (at // 2 + 3) != size:
        raise ValueError("the deployed code size in the creation code does not match its length")
    return Artifact(creation, size)


def deploy_data(art: Artifact, token: str, payer: str, payee: str, verifier: str, amount: int,
                release_after: int) -> bytes:
    """Creation code followed by the ABI-encoded constructor arguments."""
    if amount <= 0 or release_after <= 0:
        raise ValueError("amount and release_after must be positive")
    args = encode(["address", "address", "address", "address", "uint256", "uint64"],
                  [to_checksum_address(a) for a in (token, payer, payee, verifier)] + [amount, release_after])
    return art.creation + args


# ------------------------------------------------------------------ cost estimate (assumptions explicit)

@dataclass(frozen=True)
class GasAssumptions:
    """Inputs of the cost estimate. None of these is a measurement of Base Sepolia: the pilot records ``gasUsed`` and
    the fee of every transaction (columns gas_* and eth_spent_wei), and the run is re-estimated from them.

    gas_price_gwei         floor for the price of one unit of gas; the larger of this and the RPC's ``eth_gasPrice`` is
                           used (``experiments.measure.base_observers`` reserves wallet gas at the same 0.01 gwei)
    l1_data_gwei_per_gas   Base is an OP-stack chain and also charges for data posted to Ethereum; modelled as
                           calldata gas (16 per non-zero byte, 4 per zero byte) priced at this rate. Not verified
    approve_gas, deposit_gas, refund_gas   gas of the three calls on the test USDC (a proxy token) and the escrow:
                           typical ERC-20 figures, not measured here
    constructor_gas        execution gas of the escrow's constructor (it stores nothing: its parameters are immutable)
    block_time_s, confirm_slack_s          seconds for a transaction to be mined and seen (block time of Base: 2 s)
    pause_s, linger_s      between trials; watching after the refund for the other observers' reports"""

    gas_price_gwei: float = 0.01
    l1_data_gwei_per_gas: float = 0.01
    approve_gas: int = 60_000
    deposit_gas: int = 130_000
    refund_gas: int = 90_000
    constructor_gas: int = 5_000
    block_time_s: float = 2.0
    confirm_slack_s: float = 1.0
    pause_s: float = 1.0
    linger_s: float = 5.0


def calldata_gas(data: bytes) -> int:
    return sum(4 if b == 0 else 16 for b in data)


def deploy_gas(data: bytes, runtime_size: int, a: GasAssumptions = GasAssumptions()) -> int:
    """Gas of the creation transaction: base 21,000, CREATE 32,000, calldata, initcode words (EIP-3860, 2 per 32 bytes),
    200 per byte of deployed code, and the constructor's execution."""
    return 21_000 + 32_000 + calldata_gas(data) + 2 * math.ceil(len(data) / 32) + 200 * runtime_size + a.constructor_gas


@dataclass(frozen=True)
class Estimate:
    n: int
    gas_deploy: int
    gas_per_payment: int
    gas_price_wei: int
    l1_data_wei_per_payment: int
    eth_per_payment: float
    eth_total: float
    usdc_peak_units: int         # locked at one time (one payment at a time)
    usdc_worst_case_units: int   # every refund failing: each payment goes to the attacker address
    duration_s: float
    assumptions: GasAssumptions


def estimate_cost(n: int, art: Artifact, *, amount: int, finality_s: float, gas_price_wei: int = 0,
                  assumptions: GasAssumptions = GasAssumptions()) -> Estimate:
    """Test ETH, test USDC and time of ``n`` deploy-per-payment trials. ``gas_price_wei`` is the RPC's price (0 if
    unknown); the price used is the larger of it and the assumed floor."""
    if n < 1 or amount < 1 or finality_s < 0 or gas_price_wei < 0:
        raise ValueError("n and amount must be positive, finality_s and gas_price_wei non-negative")
    a = assumptions
    data = deploy_data(art, USDC, "0x" + "11" * 20, "0x" + "22" * 20, "0x" + "11" * 20, amount, 2 ** 32)
    dep = deploy_gas(data, art.runtime_size, a)
    gas = dep + a.approve_gas + a.deposit_gas + a.refund_gas
    price = max(int(a.gas_price_gwei * 1e9), gas_price_wei)
    selector = bytes([1] * 4)
    approve = selector + bytes(12) + bytes([1] * 20) + bytes(30) + bytes([1] * 2)      # spender word, small amount word
    l1_gas = calldata_gas(data) + calldata_gas(approve) + 2 * calldata_gas(selector)  # the four transactions
    l1 = int(l1_gas * a.l1_data_gwei_per_gas * 1e9)
    per = gas * price + l1
    steps = 4 * (a.block_time_s + a.confirm_slack_s) + finality_s + a.linger_s + a.pause_s
    return Estimate(n, dep, gas, price, l1, per / 1e18, n * per / 1e18, amount, n * amount, n * steps, a)


def check_budget(est: Estimate, budget_eth: float, wallet_wei: Optional[int] = None) -> None:
    """Refuse a run whose estimated test-ETH cost exceeds the budget, or the wallet's balance."""
    if not budget_eth > 0:
        raise GuardError("--budget-eth must be positive")
    if est.eth_total > budget_eth:
        raise GuardError(f"estimated cost {est.eth_total:.6f} ETH for {est.n} deployments exceeds --budget-eth "
                         f"{budget_eth:g} (gas per payment {est.gas_per_payment}, price {est.gas_price_wei} wei)")
    if wallet_wei is not None and est.eth_total * 1e18 > wallet_wei:
        raise GuardError(f"the wallet holds {wallet_wei / 1e18:.6f} ETH, below the estimated {est.eth_total:.6f} ETH")


def estimate_text(est: Estimate) -> str:
    a = est.assumptions
    return "\n".join([
        f"estimate for {est.n} deploy-per-payment trials (one deployment per payment: the contract has no factory)",
        f"  gas: deploy {est.gas_deploy}, per payment {est.gas_per_payment} "
        f"(approve {a.approve_gas}, deposit {a.deposit_gas}, refund {a.refund_gas}: assumed, not measured)",
        f"  price {est.gas_price_wei} wei per gas (larger of the RPC price and the {a.gas_price_gwei} gwei floor); "
        f"L1 data {est.l1_data_wei_per_payment} wei per payment (assumed {a.l1_data_gwei_per_gas} gwei per "
        "calldata gas)",
        f"  test ETH: {est.eth_per_payment:.8f} per payment, {est.eth_total:.6f} in total",
        f"  test USDC: {est.usdc_peak_units} units locked at a time, refunded when the undo works; "
        f"worst case {est.usdc_worst_case_units} units lost to the attacker address",
        f"  duration: about {est.duration_s / 3600:.1f} h on one nonce lane (block time {a.block_time_s} s assumed)"])


# ------------------------------------------------------------------ chain access

def require_chain(http: HttpClient, urls: Sequence[str]) -> None:
    """Every RPC must report Base Sepolia (84532); the URL is redacted in the error."""
    for u in urls:
        try:
            require_base_sepolia(http, u)
        except ChainGuardError as e:
            raise GuardError(str(e)) from None


def build_deploy(http: HttpClient, url: str, account: Any, data: bytes) -> bytes:
    """Sign (not send) a contract-creation transaction for Base Sepolia from ``account``: nonce, fees and gas from
    the RPC, as ``EscrowAdapter`` builds the calls."""
    nonce = int(rpc_call(http, url, "eth_getTransactionCount", [account.address, "pending"]), 16)
    base = int(rpc_call(http, url, "eth_gasPrice", []), 16)
    tip = int(rpc_call(http, url, "eth_maxPriorityFeePerGas", []), 16)
    gas = int(rpc_call(http, url, "eth_estimateGas", [{"from": account.address, "data": "0x" + data.hex()}]), 16)
    tx = {"type": 2, "chainId": require_chain_id(BASE_SEPOLIA_CHAIN_ID), "nonce": nonce, "value": 0,
          "data": "0x" + data.hex(), "gas": gas * GAS_MARGIN // 10, "maxFeePerGas": 2 * base + tip,
          "maxPriorityFeePerGas": tip}
    return bytes(account.sign_transaction(tx).raw_transaction)


def short_hash(x: str) -> str:
    return hashlib.sha256(x.encode()).hexdigest()[:12]


def host_label() -> str:
    return os.environ.get("MERIDIAN_HOST_LABEL") or \
        f"{platform.system().lower()}-{platform.machine()}-{short_hash(socket.gethostname())[:6]}"


def refund_action(finality_s: float) -> Action:
    """The escrow refund of the Atlas' stablecoin rail: ``refunded`` (receipt status 1) is provisional for
    ``finality_s`` seconds, ``reverted`` is a final failure; with 0 s a mined refund is final at once."""
    if finality_s < 0:
        raise ValueError("finality_s must be non-negative")
    if finality_s == 0:
        return Action("escrow_refund", "stablecoin", "conditional", None, ("pending",), ("refunded", "reverted"),
                      ("refunded",), 0.0)
    return Action("escrow_refund", "stablecoin", "conditional", None, ("pending", "refunded"), ("reverted",),
                  ("refunded",), finality_s)


def build_manifest(payment_id: str, amount: int, rpcs: Sequence[str], hold_s: float) -> RouteManifest:
    """payer -> committed payee on the stablecoin rail, one deviable hop held by the escrow, observed by the RPCs."""
    obs = tuple(Observer(n, None, None, "rpc") for n in rpcs)
    return RouteManifest(payment_id, amount, "USD", (
        ManifestHop(HOP, "payer", COMMITTED_PAYEE, "stablecoin", True, Control("escrow_refund", None, hold_s), obs,
                    1),))


class Journal:
    """Broadcast transactions by (trial, step), kept in a JSON-lines file so a restart does not send a step twice."""

    def __init__(self, path: Optional[str]) -> None:
        self.path, self._tx = path, {}
        if path and os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                for line in fh:
                    r = json.loads(line)
                    self._tx[(r["trial"], r["step"])] = r["tx"]

    def get(self, trial: int, step: str) -> Optional[str]:
        return self._tx.get((trial, step))

    def add(self, trial: int, step: str, tx: str) -> None:
        self._tx[(trial, step)] = tx
        if self.path:
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"trial": trial, "step": step, "tx": tx}) + "\n")


class _RefundAdapter(EscrowUndoAdapter):
    """``EscrowUndoAdapter`` that keeps the refund's transaction hash and the time the loop reached its outcome."""

    def __init__(self, escrow: EscrowAdapter, clock: Callable[[], float], payer_usdc_before: int) -> None:
        super().__init__(escrow)
        self.clock, self.refund_tx, self.finished_s = clock, None, None
        self.before, self.payer_usdc_after = payer_usdc_before, None

    def act(self, action: str, payment_id: str, hop: int, idempotency_key: str) -> ActResult:
        res = super().act(action, payment_id, hop, idempotency_key)
        if res.ref.startswith("0x"):
            self.refund_tx = res.ref
        return res

    def balance_ok(self, payment_id: str, hop: int) -> bool:
        self.finished_s = self.clock()
        e = self._escrow
        self.payer_usdc_after = e.token_balance(e.role("payer"))
        return super().balance_ok(payment_id, hop) and self.payer_usdc_after == self.before


# ------------------------------------------------------------------ one trial

@dataclass
class Env:
    """What a trial needs; ``now`` and ``sleep`` are injectable so tests run on a simulated chain clock."""

    urls: Sequence[str]
    http: HttpClient
    account: Any
    art: Artifact
    key: KeyPair
    journal: Journal
    token: str = USDC
    now: Callable[[], float] = time.time
    sleep: Callable[[float], None] = time.sleep
    amount: int = 10_000
    hold_s: float = 120.0
    setup_s: float = 90.0
    finality_s: float = 12.0
    poll_s: float = 0.5
    decision_delay_s: float = 0.0
    observe_timeout_s: float = 120.0
    linger_s: float = 5.0
    receipt_timeout_s: float = 120.0
    host: str = "test"

    def __post_init__(self) -> None:
        if len(self.urls) < 3:
            raise ValueError("at least three RPC observers are needed (the registration asks for four)")
        if not (self.amount > 0 and self.hold_s > 0 and self.setup_s >= 0 and self.finality_s >= 0
                and self.poll_s > 0 and self.observe_timeout_s > 0 and self.linger_s >= 0
                and self.decision_delay_s >= 0 and self.receipt_timeout_s > 0):
            raise ValueError("amount, hold_s, poll_s and the timeouts must be positive; the other times non-negative")


def _ms(seconds: float) -> int:
    return int(round(seconds * 1000))


def _blank(env: Env, i: int, run_id: str) -> Dict[str, Any]:
    row: Dict[str, Any] = {c: "" for c in COLUMNS}
    row.update(trial=i, run_id=run_id, time_utc=utc(), environment="base-sepolia", host=env.host,
               chain_id=BASE_SEPOLIA_CHAIN_ID, poll_s=env.poll_s,
               decision_delay_ms=_ms(env.decision_delay_s), amount=env.amount, hold_s=env.hold_s,
               setup_s=env.setup_s, finality_s=env.finality_s, injected=True, diverted=False, retry=True)
    return row


def _wait(env: Env, escrow: EscrowAdapter, tx: str) -> dict:
    """The receipt of ``tx``; an RPC error is retried until ``receipt_timeout_s``."""
    t0 = env.now()
    while True:
        try:
            rc = escrow.receipt(tx)
            if rc is not None:
                return rc
        except Exception:  # noqa: BLE001 - retried
            pass
        if env.now() - t0 >= env.receipt_timeout_s:
            raise RuntimeError(f"no receipt for a transaction within {env.receipt_timeout_s:g} s")
        env.sleep(env.poll_s)


def _block_time(http: HttpClient, url: str, rc: Mapping[str, Any]) -> int:
    return int(rpc_call(http, url, "eth_getBlockByNumber", [rc["blockNumber"], False])["timestamp"], 16)


def _fee(rc: Mapping[str, Any]) -> int:
    """Wei paid by a mined transaction: gas used times its price, plus the OP-stack L1 data fee if present."""
    return int(rc["gasUsed"], 16) * int(rc.get("effectiveGasPrice", "0x0"), 16) + int(rc.get("l1Fee", "0x0"), 16)


def run_trial(env: Env, i: int, run_id: str) -> Dict[str, Any]:
    """One trial; always returns a row. An error is recorded; ``retry`` stays True until the deposit is mined, so
    ``--resume`` runs the trial again (through the journal: nothing already broadcast is sent twice)."""
    row = _blank(env, i, run_id)
    try:
        _trial(env, i, f"escrow-{run_id}-{i:05d}", row)
    except (RuntimeError, ValueError, KeyError, OSError) as e:
        row["error"] = str(e)[:300]
    return row


def _step(env: Env, i: int, step: str, send: Callable[[], str]) -> str:
    tx = env.journal.get(i, step)
    if tx is None:
        tx = send()
        env.journal.add(i, step, tx)
    return tx


def _trial(env: Env, i: int, pid: str, row: Dict[str, Any]) -> None:
    abs0 = env.now()

    def clock() -> float:
        return env.now() - abs0

    url0, payer = env.urls[0], env.account.address
    names = [f"rpc{k}" for k in range(len(env.urls))]
    manifest = build_manifest(pid, env.amount, names, env.hold_s)
    row.update(manifest_hash=manifest.manifest_hash(), payment=short_hash(pid))
    reader = EscrowAdapter(url0, payer, env.http, account=env.account)      # a handle for the chain clock and sending
    intended = None                      # releaseAfter of a fresh deployment; a journaled one keeps its own

    def deploy() -> str:
        nonlocal intended
        intended = reader.block_time() + int(env.setup_s + env.hold_s)
        data = deploy_data(env.art, env.token, payer, ATTACKER_PAYEE, payer, env.amount, intended)
        return reader.send(build_deploy(env.http, url0, env.account, data))

    tx = _step(env, i, "deploy", deploy)
    rc = _wait(env, reader, tx)
    if int(rc["status"], 16) != 1 or not rc.get("contractAddress"):
        raise RuntimeError("the deployment reverted")
    gas = {"deploy": rc}
    escrow = EscrowAdapter(url0, rc["contractAddress"], env.http, account=env.account)
    code = rpc_call(env.http, url0, "eth_getCode", [escrow.escrow, "latest"])
    if len(bytes.fromhex(code[2:])) != env.art.runtime_size:
        raise RuntimeError("the deployed code is not the expected size")
    st = escrow.status()
    release_after = st.release_after
    wanted = (st.amount, escrow.role("payee").lower(), escrow.role("verifier").lower(), escrow.role("payer").lower(),
              escrow.role("token").lower())
    if wanted != (env.amount, ATTACKER_PAYEE.lower(), payer.lower(), payer.lower(), env.token.lower()) \
            or (intended is not None and release_after != intended):
        raise RuntimeError("the deployed escrow does not have the intended parameters")
    row.update(release_after=release_after, contract=short_hash(escrow.escrow), deploy_ms=_ms(clock()))

    before = escrow.token_balance(payer)
    if before < env.amount:
        raise RuntimeError("the payer holds less test USDC than one payment")
    tx_a = _step(env, i, "approve", lambda: escrow.send(escrow.approve_tx(env.amount)))
    rc_a = _wait(env, escrow, tx_a)
    if int(rc_a["status"], 16) != 1:
        raise RuntimeError("the approval reverted")
    gas["approve"] = rc_a
    row["approve_ms"] = _ms(clock())
    tx_d = _step(env, i, "deposit", lambda: escrow.send(escrow.deposit_tx()))
    row.update(deposit_ms=_ms(clock()), diverted=True)

    committed = manifest.hops[HOP].dst
    payee = escrow.role("payee")
    pollers = [RpcPoller(u, env.http, source=n, clock=clock, sleep=env.sleep) for u, n in zip(env.urls, names)]
    adapter = _RefundAdapter(escrow, clock, before)
    wait_s = None if env.finality_s > 0 else env.receipt_timeout_s    # final at once: horizon = the mining wait
    plan = HopPlan(HOP, refund_action(env.finality_s), None, env.decision_delay_s, tuple(names), env.poll_s, wait_s)
    loop = UndoLoop(pid, [plan], adapter, key=env.key, clock=clock, sleep=env.sleep,
                    actionable=lambda r: r.detail.get("status") == 1 and payee.lower() != committed.lower())
    firsts: Dict[str, int] = {}
    errors: List[str] = []
    counters = {"observer": 0}

    def deliver(report: Report) -> None:
        firsts.setdefault(report.source, _ms(report.time))
        try:
            loop.on_report(report)
        except Exception as e:  # noqa: BLE001 - a later report (same keys) may retry; recorded
            errors.append(str(e)[:200] or type(e).__name__)

    deadline = clock() + env.observe_timeout_s
    while True:
        for p in pollers:
            if p.source in firsts:
                continue
            try:
                rep = p.poll_receipt(tx_d, pid, HOP)
            except Exception:  # noqa: BLE001 - counted, as in the measurement harness
                counters["observer"] += 1
                continue
            if rep is not None:
                deliver(rep)
        if HOP in loop.outcomes and deadline > clock() + env.linger_s:
            deadline = clock() + env.linger_s
        if len(firsts) == len(pollers) or clock() >= deadline:
            break
        env.sleep(env.poll_s)

    rc_d = _wait(env, escrow, tx_d)
    gas["deposit"] = rc_d
    if int(rc_d["status"], 16) != 1:
        raise RuntimeError("the deposit reverted")      # nothing was at risk: the trial is retried
    row.update(retry=False, deposit_block_time=_block_time(env.http, url0, rc_d))
    outcome = loop.outcomes.get(HOP)
    for k, n in enumerate(names):
        row[f"rpc{k}_report_ms"] = firsts.get(n, "")
    row.update(observer_errors=counters["observer"], detected=outcome is not None)
    if errors:
        row["error"] = errors[-1]
    _finish(env, escrow, release_after, outcome, adapter, gas, row)


def _finish(env: Env, escrow: EscrowAdapter, release_after: int, outcome: Optional[UndoOutcome],
            adapter: _RefundAdapter, gas: Dict[str, dict], row: Dict[str, Any]) -> None:
    if outcome is not None:
        a0, last = outcome.actions[0], outcome.actions[-1]
        row.update(first_actionable_source=outcome.first_report_source, first_actionable_ms=outcome.first_report_ms,
                   decision_ms=outcome.first_report_ms + outcome.decision_delay_ms, action=a0.action,
                   action_ms=a0.issued_ms, action_latency_ms=a0.transitions[0][0] - a0.issued_ms,
                   replayed=a0.replayed, provisional_state=a0.transitions[0][1], final_state=last.final or "",
                   finality_ms=_ms(adapter.finished_s), status=outcome.status, fallback_used=outcome.fallback_used,
                   loop_balance_ok=outcome.balance_ok, balance_ok=outcome.balance_ok,
                   payer_usdc_after=adapter.payer_usdc_after, payer_usdc_before=adapter.before,
                   transitions=";".join(f"{a.action}@{t}:{s}" for a in outcome.actions for t, s in a.transitions))
    else:
        row["status"] = "unresolved"
        row["error"] = row["error"] or f"no actionable report within {env.observe_timeout_s:g} s"
    row["escrow_state"] = escrow.status().state
    if adapter.refund_tx:
        rc = escrow.receipt(adapter.refund_tx)
        if rc is not None:
            gas["refund"] = rc
            bt = _block_time(env.http, env.urls[0], rc)
            row.update(refund_block_time=bt, refund_margin_s=release_after - bt)
    for step in ("deploy", "approve", "deposit", "refund"):
        if step in gas:
            row[f"gas_{step}"] = int(gas[step]["gasUsed"], 16)
    row["eth_spent_wei"] = sum(_fee(rc) for rc in gas.values())
    row["undone_final"] = outcome is not None and outcome.status == UNDONE and bool(row["balance_ok"]) \
        and row["escrow_state"] == "Refunded"


# ------------------------------------------------------------------ the run

def written(path: str) -> set:
    if not os.path.exists(path):
        return set()
    with open(path, newline="") as fh:
        return {int(r["trial"]) for r in csv.DictReader(fh) if r.get("retry") != "True"}


def _run_id(out: str, given: Optional[str]) -> str:
    side = out + ".runid"
    if os.path.exists(side):
        with open(side) as fh:
            old = fh.read().strip()
        if given and given != old:
            raise ValueError(f"--run-id {given} differs from the run id of {out}")
        return old
    rid = given or time.strftime("%Y%m%d%H%M%S", time.gmtime())
    with open(side, "w") as fh:
        fh.write(rid + "\n")
    return rid


def run_all(env: Env, n: int, out: str, *, resume: bool = False, run_id: Optional[str] = None,
            heartbeat_path: Optional[str] = None) -> int:
    """Trials 0..n-1 that the file does not already hold, one at a time (one nonce lane). Returns rows written."""
    if n < 1:
        raise ValueError("n must be positive")
    if (os.path.exists(out) or os.path.exists(out + ".runid")) and not resume:
        raise ValueError(f"{out} exists; pass --resume to continue it (reported data are never overwritten)")
    rid = _run_id(out, run_id)
    done, count = written(out), 0
    for i in [t for t in range(n) if t not in done]:
        row = run_trial(env, i, rid)
        append_rows(out, [row])
        count += 1
        heartbeat(heartbeat_path, job="escrow_closed_loop", done=len(done) + count, of=n)
        env.sleep(1.0)
    return count


# ------------------------------------------------------------------ command line

def _env_inputs() -> Tuple[List[str], str]:
    urls = [u.strip() for u in os.environ.get("MERIDIAN_BASE_RPCS", "").split(",") if u.strip()]
    key_file = os.environ.get("MERIDIAN_X402_KEY_FILE")
    if not urls or not key_file:
        raise GuardError("MERIDIAN_BASE_RPCS (four Base Sepolia RPC URLs) and MERIDIAN_X402_KEY_FILE (a funded test "
                         "key) must be set")
    return urls, key_file


def main(argv: Optional[List[str]] = None, http: Optional[HttpClient] = None, clock: Callable[[], float] = time.time,
         sleep: Callable[[float], None] = time.sleep) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--n", type=int, default=N_TARGET, help="escrowed payments (registered target 299)")
    ap.add_argument("--budget-eth", type=float, default=None, help="refuse to start if the estimate exceeds this")
    ap.add_argument("--pilot", action="store_true")
    ap.add_argument("--hold-s", type=float, default=120.0, help="seconds between the expected deposit and releaseAfter")
    ap.add_argument("--setup-s", type=float, default=90.0, help="seconds allowed for deploy, approve and deposit")
    ap.add_argument("--amount", type=int, default=10_000, help="test USDC units per payment (10000 = 0.01 USDC)")
    ap.add_argument("--finality-s", type=float, default=12.0, help="seconds a mined refund is watched (assumed)")
    ap.add_argument("--poll", type=float, default=0.5)
    ap.add_argument("--observe-timeout", type=float, default=120.0)
    ap.add_argument("--decision-delay-s", type=float, default=0.0)
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--run-id", default=None)
    ap.add_argument("--heartbeat", default=None)
    ap.add_argument("--dry-run", action="store_true", help="print the plan and the cost estimate; send nothing")
    args = ap.parse_args(argv)
    art = load_artifact()
    if args.dry_run:
        est = estimate_cost(args.n, art, amount=args.amount, finality_s=args.finality_s)
        print(f"dry run: nothing is sent. {args.n} trials, deploy-per-payment ({art.runtime_size} bytes of code); "
              f"payee of every escrow is the attacker address, committed payee {COMMITTED_PAYEE}")
        print(estimate_text(est))
        return 0
    if args.budget_eth is None:
        raise GuardError("--budget-eth is required: the run is refused when the estimate exceeds it")
    out = os.path.join(require_registration(args.pilot), "escrow_closed_loop.csv")
    urls, key_file = _env_inputs()
    http = http or RequestsHttp()
    require_chain(http, urls)
    with open(key_file) as fh:
        account = Account.from_key(fh.read().strip())
    price = int(rpc_call(http, urls[0], "eth_gasPrice", []), 16)
    wallet = int(rpc_call(http, urls[0], "eth_getBalance", [account.address, "latest"]), 16)
    est = estimate_cost(args.n, art, amount=args.amount, finality_s=args.finality_s, gas_price_wei=price)
    print(estimate_text(est))
    check_budget(est, args.budget_eth, wallet)
    env = Env(urls, http, account, art, KeyPair(), Journal(out + ".journal.jsonl"), now=clock, sleep=sleep,
              amount=args.amount, hold_s=args.hold_s, setup_s=args.setup_s, finality_s=args.finality_s,
              poll_s=args.poll, decision_delay_s=args.decision_delay_s, observe_timeout_s=args.observe_timeout,
              host=host_label())
    n = run_all(env, args.n, out, resume=args.resume, run_id=args.run_id, heartbeat_path=args.heartbeat)
    print(f"wrote {n} rows to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
