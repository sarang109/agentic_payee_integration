"""Base Sepolia: receipt delays at several independent RPC observers (measurement plan 7.3, E-R3).

    MERIDIAN_BASE_RPCS="https://sepolia.base.org,https://...,https://...,https://..." \\
    MERIDIAN_X402_KEY_FILE=path/to/test.key \\
    python -m experiments.measure.base_observers --n 20 [--pilot]

Each trial submits one plain test-USDC transfer (0.01 USDC to a fixed test
address) through the first RPC and polls ``eth_getTransactionReceipt`` at
every RPC every 250 ms from the moment of submission. A row per trial records
the delay until each RPC first returned the receipt (empty = not seen before
the timeout), the block number and the block timestamp.

All RPCs depend on one sequencer, so their joint silence during sequencer
incidents is the common-cause event; the rows feed per-observer delay laws,
the log-delay correlation (copula) and the on-time statistics for the T2 LP.

Every RPC is checked to report the Base Sepolia chain id before anything is
sent; any other chain is refused. Test network and test USDC only.
"""

from __future__ import annotations

import argparse
import os
import random
import sys
import threading
import time
from typing import Dict, List, Optional

import requests
from eth_account import Account

from meridian.protocols.x402 import USDC

from . import (USER_AGENT, BASE_SEPOLIA_CHAIN_ID, append_rows, count_rows, heartbeat, require_registration,
               require_testnet_rpc, utc)

SINK = Account.from_key(bytes.fromhex("6d65726368616e74" * 4)).address
AMOUNT = 10_000
POLL = 0.25


def rpc(url: str, method: str, params: list, timeout: float = 10.0):
    r = requests.post(url, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
                      headers={"User-Agent": USER_AGENT}, timeout=timeout)
    r.raise_for_status()
    out = r.json()
    if "error" in out:
        raise RuntimeError(str(out["error"]))
    return out["result"]


def rpcs_from_env() -> List[str]:
    urls = [u.strip() for u in os.environ.get("MERIDIAN_BASE_RPCS", "https://sepolia.base.org").split(",") if u.strip()]
    return [require_testnet_rpc(u) for u in urls]


def build_transfer(acct, url: str) -> bytes:
    nonce = int(rpc(url, "eth_getTransactionCount", [acct.address, "pending"]), 16)
    base = int(rpc(url, "eth_gasPrice", []), 16)
    tip = int(rpc(url, "eth_maxPriorityFeePerGas", []), 16)
    data = "0xa9059cbb" + SINK[2:].lower().rjust(64, "0") + hex(AMOUNT)[2:].rjust(64, "0")
    tx = {"type": 2, "chainId": BASE_SEPOLIA_CHAIN_ID, "nonce": nonce, "to": USDC, "value": 0, "data": data,
          "gas": 100_000, "maxFeePerGas": 2 * base + tip, "maxPriorityFeePerGas": tip}
    return bytes(acct.sign_transaction(tx).raw_transaction)


def watch(urls: List[str], tx_hash: str, t0: float, timeout: float) -> Dict[str, Optional[float]]:
    seen: Dict[str, Optional[float]] = {u: None for u in urls}
    errors: Dict[str, int] = {u: 0 for u in urls}

    def loop(u: str) -> None:
        while time.time() - t0 < timeout:
            try:
                if rpc(u, "eth_getTransactionReceipt", [tx_hash]) is not None:
                    seen[u] = time.time() - t0
                    return
            except Exception:
                errors[u] += 1
            time.sleep(POLL)

    threads = [threading.Thread(target=loop, args=(u,), daemon=True) for u in urls]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    return {**seen, **{f"errors:{u}": errors[u] for u in urls}}


GAS_RESERVE_WEI = 100_000 * 10 ** 7  # 100k gas at 0.01 gwei: well above one transfer at Base Sepolia fees


def wait_for_gas(address: str, url: str, check_every: float = 600.0) -> None:
    """Hold before a transfer while the wallet cannot pay its gas, printing the
    address to top up, instead of failing mid-run."""
    while True:
        try:
            bal = int(rpc(url, "eth_getBalance", [address, "latest"]), 16)
        except Exception:  # noqa: BLE001 - retried
            bal = None
        if bal is None or bal >= GAS_RESERVE_WEI:
            return
        print(f"{utc()} waiting for test ETH: {address} holds {bal / 1e18:.9f} ETH", flush=True)
        time.sleep(check_every)


def block_info(urls: List[str], tx_hash: str, tries: int = 20, wait: float = 0.5) -> Dict:
    """Block number, timestamp and status of the transfer. A receipt can come
    from a preconfirmation (flashblock) before its block is sealed on every
    node, so each RPC is retried for a few seconds; the delay until the sealed
    block is visible is recorded as ``block_seen_s`` (after the receipt)."""
    t0 = time.time()
    last = "receipt or block not available"
    for _ in range(tries):
        for u in urls:
            try:
                rc = rpc(u, "eth_getTransactionReceipt", [tx_hash])
                blk = rpc(u, "eth_getBlockByNumber", [rc["blockNumber"], False]) if rc else None
                if rc and blk:
                    return {"block": int(rc["blockNumber"], 16), "block_time": int(blk["timestamp"], 16),
                            "status": int(rc["status"], 16), "block_seen_s": round(time.time() - t0, 3)}
            except Exception as e:  # noqa: BLE001 - recorded if every try fails
                last = str(e)
        time.sleep(wait)
    return {"error": last}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--n", type=int, default=5)
    ap.add_argument("--pilot", action="store_true")
    ap.add_argument("--timeout", type=float, default=120.0)
    ap.add_argument("--pause", type=float, default=30.0, help="seconds between transfers")
    ap.add_argument("--jitter", type=float, default=0.0, help="uniform +/- jitter on the pause, seconds")
    ap.add_argument("--resume", action="store_true", help="continue an existing file up to --n rows in total")
    ap.add_argument("--heartbeat", default=None, help="JSON file updated after every transfer")
    args = ap.parse_args(argv)
    key_file = os.environ.get("MERIDIAN_X402_KEY_FILE")
    if not key_file:
        print("MERIDIAN_X402_KEY_FILE (a funded Base Sepolia test key) is not set")
        return 2
    urls = rpcs_from_env()
    if len(urls) < 4:
        print(f"warning: {len(urls)} RPC observers; the registration asks for at least 4")
    out = os.path.join(require_registration(args.pilot), "base_observers.csv")
    with open(key_file) as fh:
        acct = Account.from_key(fh.read().strip())
    names = {u: f"rpc{i}" for i, u in enumerate(urls)}
    rng = random.Random()
    first = count_rows(out) if args.resume else 0
    if first >= args.n:
        print(f"{out} already holds {first} rows; nothing to do")
        return 0
    for i in range(first, args.n):
        wait_for_gas(acct.address, urls[0])
        raw = build_transfer(acct, urls[0])
        t0 = time.time()
        tx_hash = rpc(urls[0], "eth_sendRawTransaction", ["0x" + raw.hex()])
        seen = watch(urls, tx_hash, t0, args.timeout)
        row = {"trial": i, "time_utc": utc(), "tx": tx_hash, "environment": "testnet", "poll_s": POLL}
        for u in urls:
            row[f"{names[u]}_delay_s"] = seen[u]
            row[f"{names[u]}_errors"] = seen[f"errors:{u}"]
        row.update(block_info(urls, tx_hash))
        append_rows(out, [row])
        heartbeat(args.heartbeat, job="base", done=i + 1, of=args.n, tx=tx_hash)
        time.sleep(max(0.0, args.pause + rng.uniform(-args.jitter, args.jitter)))
    append_rows(os.path.join(os.path.dirname(out), "base_observers_rpcs.csv"),
                [{"name": names[u], "url": u, "time_utc": utc()} for u in urls])
    heartbeat(args.heartbeat, job="base", done=args.n, of=args.n, finished=True)
    print(f"wrote {args.n - first} rows to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
