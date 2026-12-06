"""Python side of ``contracts/RefundableEscrow.sol`` (Paper 2, E-R10): build and sign its transactions, read its
state, and an offline reference model of its semantics.

``EscrowAdapter`` talks to one deployed escrow through an injectable ``HttpClient`` (JSON-RPC). It builds and signs
type-2 transactions with eth-account (deposit, release, refund, and the token approval a deposit needs) but sends
only when ``send`` is called. It refuses any chain id other than Base Sepolia (84532), and any RPC whose
``eth_chainId`` differs, at construction; the guard is the one of ``experiments.measure`` (copied, with the URL
redacted from errors because RPC URLs often embed a key). The signing key is passed in by the caller; this module
never reads a key file or the environment.

``EscrowUndoAdapter`` is the ``respond.Adapter`` for a refund by the designated verifier: its states are ``pending``
(sent, no receipt), ``refunded`` (receipt status 1) and ``reverted`` (receipt status 0, or the escrow could not be
refunded: released already, never funded, or past ``releaseAfter``). Declare ``refunded`` as provisional with a
horizon in the ``Action`` if a reorganization must be waited out; the loop then counts it only at the horizon.

``EscrowModel`` states the contract's semantics in Python (same state machine, same reverts, same events) so the
adapter and the undo loop can be tested without a chain. It is a model of the Solidity source, not a test of it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from eth_abi import decode, encode
from eth_utils import keccak, to_checksum_address

from ..observers import HttpClient, RequestsHttp, require_base_sepolia, require_chain_id, rpc_call
from ..respond import ActResult

STATES = ("Created", "Funded", "Released", "Refunded")   # the contract's State enum, in order
GAS_MARGIN = 12      # estimated gas times 12 / 10
_ADDRESS = re.compile(r"^0x[0-9a-fA-F]{40}$")


def selector(signature: str) -> bytes:
    return keccak(text=signature)[:4]


SEL = {name: selector(sig) for name, sig in {
    "deposit": "deposit()", "release": "release()", "refund": "refund()", "state": "state()",
    "amount": "amount()", "release_after": "releaseAfter()", "payer": "payer()", "payee": "payee()",
    "verifier": "verifier()", "token": "token()", "approve": "approve(address,uint256)",
    "balance_of": "balanceOf(address)"}.items()}


def _check_address(a: str) -> str:
    if not isinstance(a, str) or not _ADDRESS.match(a):
        raise ValueError(f"not an address: {a!r}")
    return to_checksum_address(a)


@dataclass(frozen=True)
class EscrowStatus:
    state: str
    amount: int
    release_after: int


class EscrowAdapter:
    """One deployed ``RefundableEscrow`` on Base Sepolia. ``account`` is an eth-account ``LocalAccount`` (the payer,
    the payee or the verifier, whoever signs); without one, only reads work."""

    def __init__(self, rpc_url: str, escrow: str, http: Optional[HttpClient] = None, *, account: Any = None,
                 chain_id: int = 84532) -> None:
        self._http = http or RequestsHttp()
        self.chain_id = require_chain_id(chain_id)
        self._url = require_base_sepolia(self._http, rpc_url)
        self.escrow = _check_address(escrow)
        self._account = account

    def __repr__(self) -> str:
        return f"EscrowAdapter(escrow={self.escrow!r})"

    def _call(self, to: str, data: bytes) -> bytes:
        out = rpc_call(self._http, self._url, "eth_call", [{"to": to, "data": "0x" + data.hex()}, "latest"])
        return bytes.fromhex(out[2:])

    def _uint(self, name: str) -> int:
        return decode(["uint256"], self._call(self.escrow, SEL[name]))[0]

    def _address(self, name: str) -> str:
        return decode(["address"], self._call(self.escrow, SEL[name]))[0]

    def status(self) -> EscrowStatus:
        return EscrowStatus(STATES[self._uint("state")], self._uint("amount"), self._uint("release_after"))

    def role(self, name: str) -> str:
        """Address of ``payer``, ``payee``, ``verifier`` or ``token``, read from the contract."""
        if name not in ("payer", "payee", "verifier", "token"):
            raise ValueError("role must be payer, payee, verifier or token")
        return self._address(name)

    def block_time(self) -> int:
        """Timestamp of the latest block: the clock the contract compares ``releaseAfter`` with."""
        return int(rpc_call(self._http, self._url, "eth_getBlockByNumber", ["latest", False])["timestamp"], 16)

    def token_balance(self, holder: str) -> int:
        data = SEL["balance_of"] + encode(["address"], [_check_address(holder)])
        return decode(["uint256"], self._call(self.role("token"), data))[0]

    def _signer(self) -> str:
        if self._account is None:
            raise ValueError("this adapter has no signing account")
        return self._account.address

    def _build(self, to: str, data: bytes) -> bytes:
        """Sign a type-2 transaction from the account: nonce, fees and gas come from the RPC."""
        sender = self._signer()
        nonce = int(rpc_call(self._http, self._url, "eth_getTransactionCount", [sender, "pending"]), 16)
        base = int(rpc_call(self._http, self._url, "eth_gasPrice", []), 16)
        tip = int(rpc_call(self._http, self._url, "eth_maxPriorityFeePerGas", []), 16)
        gas = int(rpc_call(self._http, self._url, "eth_estimateGas",
                           [{"from": sender, "to": to, "data": "0x" + data.hex()}]), 16)
        tx = {"type": 2, "chainId": self.chain_id, "nonce": nonce, "to": to_checksum_address(to), "value": 0,
              "data": "0x" + data.hex(), "gas": gas * GAS_MARGIN // 10, "maxFeePerGas": 2 * base + tip,
              "maxPriorityFeePerGas": tip}
        return bytes(self._account.sign_transaction(tx).raw_transaction)

    def _require_role(self, role: str) -> None:
        if self._address(role).lower() != self._signer().lower():
            raise ValueError(f"the signing account is not the escrow's {role}")

    def approve_tx(self, amount: int) -> bytes:
        """The payer's token approval for the escrow (needed before ``deposit``)."""
        if amount <= 0:
            raise ValueError("amount must be positive")
        self._require_role("payer")
        return self._build(self.role("token"), SEL["approve"] + encode(["address", "uint256"], [self.escrow, amount]))

    def deposit_tx(self) -> bytes:
        self._require_role("payer")
        return self._build(self.escrow, SEL["deposit"])

    def release_tx(self) -> bytes:
        """Any account may send it once the release time has come; the funds go to the payee."""
        return self._build(self.escrow, SEL["release"])

    def refund_tx(self) -> bytes:
        self._require_role("verifier")
        return self._build(self.escrow, SEL["refund"])

    def send(self, raw: bytes) -> str:
        """Broadcast a signed transaction; returns its hash."""
        return rpc_call(self._http, self._url, "eth_sendRawTransaction", ["0x" + raw.hex()])

    def receipt(self, tx_hash: str) -> Optional[dict]:
        return rpc_call(self._http, self._url, "eth_getTransactionReceipt", [tx_hash])


class EscrowUndoAdapter:
    """``respond.Adapter`` that undoes a payment by refunding its escrow as the verifier. The only action is
    ``escrow_refund``. A second call for the same payment and hop (same idempotency key, or a restarted process)
    finds the escrow already refunded, or the first transaction already sent, and does not send another."""

    def __init__(self, escrow: EscrowAdapter) -> None:
        self._escrow = escrow
        self._sent: Dict[str, str] = {}

    def act(self, action: str, payment_id: str, hop: int, idempotency_key: str) -> ActResult:
        if action != "escrow_refund":
            raise ValueError(f"escrow adapter can only take escrow_refund, not {action!r}")
        if idempotency_key in self._sent:
            return ActResult(self._sent[idempotency_key], self.state(self._sent[idempotency_key]), True)
        st = self._escrow.status()
        if st.state == "Refunded":
            return ActResult("refunded", "refunded", True)
        if st.state != "Funded" or self._escrow.block_time() >= st.release_after:
            return ActResult("not-refundable", "reverted", False)     # released, unfunded, or too late
        tx_hash = self._escrow.send(self._escrow.refund_tx())
        self._sent[idempotency_key] = tx_hash
        return ActResult(tx_hash, "pending", False)

    def state(self, ref: str) -> str:
        if ref == "refunded":
            return "refunded"
        if ref == "not-refundable":
            return "reverted"
        rc = self._escrow.receipt(ref)
        if rc is None:
            return "pending"
        return "refunded" if int(rc["status"], 16) == 1 else "reverted"

    def balance_ok(self, payment_id: str, hop: int) -> bool:
        return (self._escrow.status().state == "Refunded"
                and self._escrow.token_balance(self._escrow.escrow) == 0)


# ------------------------------------------------------------------ reference model

class Revert(Exception):
    """A call the contract rejects; ``name`` is the Solidity custom error."""

    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.name = name


@dataclass
class EscrowModel:
    """The semantics of ``RefundableEscrow`` plus a minimal ERC-20 (balances, allowances) it pulls from and pays to.
    Times are block timestamps in seconds, passed as ``now``; ``address`` is the escrow's own address. A call that
    the contract would revert raises ``Revert`` and changes nothing."""

    payer: str
    payee: str
    verifier: str
    amount: int
    release_after: int
    now: int                                   # deployment time
    address: str = "0x" + "e5" * 20
    balances: Dict[str, int] = field(default_factory=dict)
    allowances: Dict[Tuple[str, str], int] = field(default_factory=dict)
    state: str = "Created"
    events: List[Dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        parties = [a.lower() for a in (self.payer, self.payee, self.verifier)]
        if (min(self.amount, self.release_after) <= 0 or self.release_after <= self.now
                or self.payee.lower() == self.verifier.lower() or self.payer.lower() == self.payee.lower()
                or any(a == "0x" + "0" * 40 for a in parties)):
            raise Revert("InvalidParameters")

    def _bal(self, a: str) -> int:
        return self.balances.get(a.lower(), 0)

    def mint(self, to: str, value: int) -> None:
        self.balances[to.lower()] = self._bal(to) + value

    def approve(self, owner: str, value: int) -> None:
        self.allowances[(owner.lower(), self.address.lower())] = value

    def _move(self, src: str, dst: str, value: int) -> None:
        if self._bal(src) < value:
            raise Revert("TokenTransferFailed")
        self.balances[src.lower()] = self._bal(src) - value
        self.balances[dst.lower()] = self._bal(dst) + value

    def deposit(self, sender: str) -> None:
        if sender.lower() != self.payer.lower():
            raise Revert("NotPayer")
        if self.state != "Created":
            raise Revert("WrongState")
        if self.allowances.get((self.payer.lower(), self.address.lower()), 0) < self.amount:
            raise Revert("TokenTransferFailed")
        self._move(self.payer, self.address, self.amount)
        self.allowances[(self.payer.lower(), self.address.lower())] -= self.amount
        self.state = "Funded"
        self.events.append({"event": "Deposited", "payer": self.payer, "amount": self.amount})

    def release(self, sender: str, now: int) -> None:
        """Anyone may trigger the release once ``release_after`` has come; the funds go to the payee."""
        if self.state != "Funded":
            raise Revert("WrongState")
        if now < self.release_after:
            raise Revert("TooEarly")
        self.state = "Released"
        self.events.append({"event": "Released", "payee": self.payee, "amount": self.amount})
        self._move(self.address, self.payee, self.amount)

    def refund(self, sender: str, now: int) -> None:
        if sender.lower() != self.verifier.lower():
            raise Revert("NotVerifier")
        if self.state != "Funded":
            raise Revert("WrongState")
        if now >= self.release_after:
            raise Revert("TooLate")
        self.state = "Refunded"
        self.events.append({"event": "Refunded", "payer": self.payer, "verifier": self.verifier,
                            "amount": self.amount})
        self._move(self.address, self.payer, self.amount)
