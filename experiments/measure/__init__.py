"""Paper 2 measurement harnesses.

Test keys and test networks only, no live money; public endpoints are
measured passively or at a low rate. Every harness refuses to collect data
for the paper until preregistration/paper2.yaml is locked
(``python -m experiments.prereg lock-p2``); ``--pilot`` runs write to a
separate pilot directory and are never used for reported results.
"""

from __future__ import annotations

import csv
import os
import time
from typing import Dict, Iterable, List, Optional

import requests

from ..common import RESULTS

P2_RAW = os.path.join(RESULTS, "paper2", "raw")
P2_PILOT = os.path.join(RESULTS, "paper2", "pilot")
BASE_SEPOLIA_CHAIN_ID = 84532
REPO = "https://github.com/sarang109/agentic_payee_integration"
USER_AGENT = f"meridian-measurement/2.0 (+{REPO}; low-rate research probe)"


class GuardError(RuntimeError):
    pass


def require_stripe_test_key(key: Optional[str]) -> str:
    key = key or ""
    if not key.startswith("sk_test_"):
        raise GuardError("a Stripe test-mode secret key (sk_test_...) is required; live and restricted keys are refused")
    return key


def rpc_chain_id(url: str, timeout: float = 15.0) -> int:
    r = requests.post(url, json={"jsonrpc": "2.0", "id": 1, "method": "eth_chainId", "params": []},
                      headers={"User-Agent": USER_AGENT}, timeout=timeout)
    r.raise_for_status()
    return int(r.json()["result"], 16)


def require_testnet_rpc(url: str, chain_id_fn=rpc_chain_id) -> str:
    """Refuse any RPC endpoint that is not Base Sepolia."""
    cid = chain_id_fn(url)
    if cid != BASE_SEPOLIA_CHAIN_ID:
        raise GuardError(f"{url} reports chain id {cid}; only Base Sepolia ({BASE_SEPOLIA_CHAIN_ID}) is allowed")
    return url


def require_registration(pilot: bool) -> str:
    """Output directory: the pilot directory, or the raw directory once the
    Paper 2 registration is locked and unchanged."""
    if pilot:
        os.makedirs(P2_PILOT, exist_ok=True)
        return P2_PILOT
    from ..prereg import p2_status

    s = p2_status()
    if not s["ok"]:
        raise GuardError(f"Paper 2 registration not usable: {s['reason']}")
    os.makedirs(P2_RAW, exist_ok=True)
    return P2_RAW


def require_amendment(k: int) -> None:
    """Refuse unless Amendment ``k`` to the Paper 2 registration is present, locked and unchanged (and so is the
    registration it amends). Campaigns that an amendment introduces run as registered data only after this holds."""
    from ..prereg import p2_status

    s = p2_status()
    if not s["ok"]:
        raise GuardError(f"Paper 2 registration not usable: {s['reason']}")
    if not any(a["k"] == str(k) and a["locked"] and a["ok"] for a in s.get("amendments", [])):
        raise GuardError(f"Amendment {k} to the Paper 2 registration is not present and locked: this campaign is "
                         "pilot-only until it is (--pilot)")


def append_rows(path: str, rows: Iterable[Dict]) -> int:
    rows = list(rows)
    if not rows:
        return 0
    fields: List[str] = []
    for r in rows:
        fields += [k for k in r if k not in fields]
    new = not os.path.exists(path)
    if not new:
        with open(path, newline="") as fh:
            head = next(csv.reader(fh), [])
        fields = head  # the header is fixed by the first write
    with open(path, "a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        if new:
            w.writeheader()
        w.writerows(rows)
    return len(rows)


def utc() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def count_rows(path: str) -> int:
    """Data rows already in a CSV (0 if it does not exist): the resume point."""
    if not os.path.exists(path):
        return 0
    with open(path, newline="") as fh:
        return max(0, sum(1 for _ in csv.reader(fh)) - 1)


def heartbeat(path: Optional[str], **state) -> None:
    """Overwrite a small JSON file with the time and state of the last step."""
    if not path:
        return
    import json

    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump({"time_utc": utc(), **state}, fh)
    os.replace(tmp, path)
