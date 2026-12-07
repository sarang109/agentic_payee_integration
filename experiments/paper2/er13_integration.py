"""E-R13: cost of carrying the reversibility certificate in AP2, x402 and ACP objects, and of the tools around it.

For routes of 1, 2 and 4 deviable hops (end-to-end Clopper-Pearson evidence, Ed25519) the runner builds a
``meridian-r/2`` certificate and puts it into an AP2 payment mandate, x402 PaymentRequirements and an ACP checkout
session, in two forms: the certificate embedded, and its hash plus an https URL (the receiver fetches it; here the
fetch is an in-memory lookup, so network time is not included). It reports

  * sizes, in bytes of the canonical JSON: the object without the extension, with it, and the difference
    (deterministic);
  * latencies, medians of repeated runs: issuing the certificate, building the binding, and the receiver's gate
    (credential-provider check for AP2 and ACP, agent-side decision for x402), which recomputes each statistical
    bound and
    checks a status snapshot (machine-dependent);
  * the tool round trip: the three MCP tools called in process, and, when the optional ``mcp`` package is importable,
    through a real stdio ``serve-mcp`` process (otherwise ``mcp: not available`` is recorded, nothing is estimated).

Evidence counts are synthetic: this measures the carrying cost, not a rail. No network is used.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import statistics
import sys
import tempfile
import time
from typing import Any, Callable, Dict, List, Optional

import pandas as pd

from meridian.core.canon import canonical
from meridian.core.decision import ALLOW, Payment
from meridian.core.decision_log import DecisionLog
from meridian.core.keys import KeyPair
from meridian.core.status import StatusList
from meridian.protocols import acp, ap2, x402
from meridian.rws import certificate as RC
from meridian.rws import certify as C
from meridian.rws import tools as T
from meridian.rws.manifest import RouteManifest
from meridian.rws.mcp_server import Toolbox
from meridian.rws.respond import ActionRecord, UndoOutcome, sign_outcome
from meridian.rws.routeplan import ADAPTIVE_WITHIN_HOP

from ..common import ROOT
from .common import QUICK, write_json, write_table

HOPS = (1, 2, 4)
JWT = "header.payload.signature"
URL = "https://cert.example/c/pay-er13"
LIST_URL = "https://status.example/lists/er13"
PAY = Payment("pay-er13", "proc:pspone/acct_1", "card", "USD", 25_000, "5661", "US", 1_000, "cart-digest", "n1")
KEY = KeyPair.from_seed(b"er13-certifier")
STATUS_KEY = KeyPair.from_seed(b"er13-status")
ISSUERS = {KEY.kid: KEY.public, STATUS_KEY.kid: STATUS_KEY.public}
MANIFEST_HASH = "ab" * 32
POLICY = RC.ReversibilityPolicy(min_route_value=0.99)
ISSUED_AT, NOW = 1_000, 1_500
EXAMPLE = os.path.join(ROOT, "docs", "spec", "route-manifest.md")
COUNTS = {"void": {"successes": 735, "n": 735}, "payout_hold": {"successes": 785, "n": 785, "latency_s": 1.1}}


def _median_ms(fn: Callable[[], Any], reps: int) -> float:
    t = []
    for _ in range(reps):
        t0 = time.perf_counter()
        fn()
        t.append(time.perf_counter() - t0)
    return round(1e3 * statistics.median(t), 4)


def _certificate(n_hops: int, checkout: str) -> RC.ReversibilityCertificate:
    ev = RC.evidence_block(C.certify_end_to_end(1_000, 0, 0.05 / n_hops), dataset="00" * 32)
    hops = [RC.HopClaimV2(j, f"h{j}", f"h{j + 1}", "payout_hold", 86_400.0,
                          [(f"o{j}_{k}", f"d{k}") for k in range(2)], 0, True, ev, fallback=None,
                          finality_horizon_s=150.0, hold_s=142.3) for j in range(n_hops)]
    sl = StatusList(LIST_URL, STATUS_KEY)
    return RC.issue_v2(KEY, payment_id=PAY.payment_id, checkout_digest=checkout, manifest_hash=MANIFEST_HASH,
                       hops=hops, adversary=ADAPTIVE_WITHIN_HOP, correlation_model="robust",
                       environment="test-mode", atlas_version="2026.12.0", datasets={"d": "00" * 32}, mode="PLAN",
                       hold_s=142.3, issued_at=ISSUED_AT, status=sl.allocate())


def _snapshot():
    sl = StatusList(LIST_URL, STATUS_KEY)
    sl.allocate()
    return sl.snapshot(NOW - 100)


def _size(obj: Any) -> int:
    return len(canonical(obj))


def _protocol_rows(n_hops: int, reps: int) -> List[Dict[str, Any]]:
    checkout = ap2.checkout_hash(JWT)
    cert = _certificate(n_hops, checkout)
    snap = _snapshot()
    modes = {"embedded": lambda: RC.binding(cert, url=URL, embed=True),
             "hash+url": lambda: RC.binding(cert, url=URL, embed=False)}
    resolve = lambda url: cert.to_json()          # in-memory stand-in for fetching the URL
    base = {"ap2": ap2.to_json(ap2.build_mandate(JWT, PAY, "Merchant", None, "brand:merchant.example")),
            "x402": x402.payment_requirements("0x" + "11" * 20, 500, "https://m.example/x"),
            "acp": acp.checkout_session("cs_1", PAY, "Merchant", "pspone", None)}
    rows = []
    for mode, make in modes.items():
        b = make()
        objs = {
            "ap2": ap2.build_mandate(JWT, PAY, "Merchant", None, "brand:merchant.example", reversibility=b),
            "x402": x402.payment_requirements("0x" + "11" * 20, 500, "https://m.example/x", reversibility=b),
            "acp": acp.checkout_session("cs_1", PAY, "Merchant", "pspone", None, reversibility=b)}
        gates = {
            "ap2": lambda: ap2.reversibility_check(objs["ap2"], ISSUERS, MANIFEST_HASH, NOW, POLICY, snapshot=snap,
                                                   resolve=resolve),
            "x402": lambda: x402.reversibility_decision(objs["x402"], ISSUERS, MANIFEST_HASH, NOW, POLICY, 1_000,
                                                        snapshot=snap, resolve=resolve),
            "acp": lambda: acp.reversibility_check(objs["acp"], ISSUERS, MANIFEST_HASH, NOW, POLICY, snapshot=snap,
                                                   resolve=resolve)}
        for proto in ("ap2", "x402", "acp"):
            d = gates[proto]()
            assert d.verdict == ALLOW and not [r for r in d.reasons if not r.startswith("warning:")], d.reasons
            with_ext = ap2.to_json(objs["ap2"]) if proto == "ap2" else objs[proto]
            rows.append({"protocol": proto, "hops": n_hops, "form": mode, "certificate_bytes": cert.size(),
                         "object_bytes": _size(base[proto]), "object_with_extension_bytes": _size(with_ext),
                         "overhead_bytes": _size(with_ext) - _size(base[proto]),
                         "binding_ms_median": _median_ms(make, reps),
                         "gate_ms_median": _median_ms(gates[proto], reps)})
    return rows


def _issue_verify_rows(reps: int) -> List[Dict[str, Any]]:
    rows = []
    for n_hops in HOPS:
        cert = _certificate(n_hops, "cd" * 32)
        snap = _snapshot()
        rows.append({"hops": n_hops, "certificate_bytes": cert.size(),
                     "issue_ms_median": _median_ms(lambda: _certificate(n_hops, "cd" * 32), reps),
                     "verify_ms_median": _median_ms(
                         lambda: RC.verify(cert, ISSUERS, MANIFEST_HASH, NOW, snapshot=snap), reps)})
    return rows


# ------------------------------------------------------------------------------------------------- tool round trip

def _fixtures(folder: str) -> Dict[str, Any]:
    """A certificate for the spec's example route, an undo store with one signed outcome, and the issuer file."""
    with open(EXAMPLE, encoding="utf-8") as fh:
        route = fh.read().split("```yaml\n", 1)[1].split("```", 1)[0]
    cert = T.certify(RouteManifest.loads(route), COUNTS, T.SigningKey(KEY, "seeded benchmark key", False),
                     now=ISSUED_AT, ttl_s=10 ** 6)
    assert cert["issued"]
    rec = ActionRecord("transfer_reversal", "k", 1000, False, ((1000, "reversed"),), False, "reversed", "succeeded")
    out = UndoOutcome(PAY.payment_id, 0, 500, "psp_transfer_webhook", "webhook", 0, (rec,), False, "undone", True)
    store = os.path.join(folder, "undo.jsonl")
    DecisionLog(store).append(sign_outcome(out, KEY))
    issuer = os.path.join(folder, "issuer.json")
    with open(issuer, "w", encoding="utf-8") as fh:
        json.dump(cert["issuer"], fh)
    return {"route": route, "certificate": cert["certificate"], "store": store, "issuer": issuer}


def _in_process(fx: Dict[str, Any], reps: int) -> Dict[str, float]:
    pk = T.load_issuer(fx["issuer"])
    box = Toolbox({pk.kid: pk}, fx["store"])
    calls = {"plan_reversibility": lambda: box.plan_reversibility(fx["route"], COUNTS),
             "verify_certificate": lambda: box.verify_certificate(fx["certificate"], fx["route"], None, True),
             "undo_status": lambda: box.undo_status(PAY.payment_id)}
    return {k: _median_ms(fn, reps) for k, fn in calls.items()}


def _stdio(fx: Dict[str, Any], reps: int) -> Dict[str, float]:
    """The same three calls through a ``serve-mcp`` subprocess; ``startup`` is spawn plus initialize."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(
        command=sys.executable, args=["-m", "meridian.rws.cli", "serve-mcp", "--issuer", fx["issuer"], "--store",
                                      fx["store"]],
        env={**os.environ, "PYTHONPATH": ROOT, "PYTHONDONTWRITEBYTECODE": "1"}, cwd=os.path.dirname(fx["store"]))
    calls = {"plan_reversibility": {"route": fx["route"], "evidence": COUNTS},
             "verify_certificate": {"certificate": fx["certificate"], "route": fx["route"],
                                    "allow_status_unchecked": True},
             "undo_status": {"payment_id": PAY.payment_id}}

    async def session() -> Dict[str, float]:
        t0 = time.perf_counter()
        async with stdio_client(params) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                out = {"startup": 1e3 * (time.perf_counter() - t0)}
                for name, args in calls.items():
                    t = []
                    for _ in range(reps):
                        t1 = time.perf_counter()
                        res = await s.call_tool(name, args)
                        t.append(time.perf_counter() - t1)
                        if getattr(res, "isError", getattr(res, "is_error", False)):
                            raise RuntimeError(f"tool {name} failed over stdio: {res.content[0].text[:200]}")
                    out[name] = 1e3 * statistics.median(t)
                return out

    return asyncio.run(asyncio.wait_for(session(), 120))


def _tool_rows(reps: int) -> tuple:
    with tempfile.TemporaryDirectory() as folder:
        fx = _fixtures(folder)
        local = _in_process(fx, reps)
        available = importlib.util.find_spec("mcp") is not None
        stdio: Optional[Dict[str, float]] = _stdio(fx, reps) if available else None
    rows = [{"tool": k, "in_process_ms_median": v,
             "mcp_stdio_ms_median": round(stdio[k], 4) if stdio else "mcp: not available"} for k, v in local.items()]
    rows.append({"tool": "serve-mcp start + initialize", "in_process_ms_median": "-",
                 "mcp_stdio_ms_median": round(stdio["startup"], 4) if stdio else "mcp: not available"})
    return rows, available


def run() -> dict:
    reps = 3 if QUICK else 30
    proto = [r for n in HOPS for r in _protocol_rows(n, reps)]
    iv = _issue_verify_rows(reps)
    tools, mcp_available = _tool_rows(reps)
    note_t = (f"Median of {reps} runs; Ed25519; the gate recomputes each per-hop statistical bound and checks a "
              f"status snapshot. "
              "Timings are machine-dependent; sizes are deterministic. hash+url: the receiver's fetch is an in-memory "
              "lookup, so network time is not included.")
    sizes = pd.DataFrame([{k: r[k] for k in ("protocol", "hops", "form", "certificate_bytes", "object_bytes",
                                             "object_with_extension_bytes", "overhead_bytes")} for r in proto])
    lat = pd.DataFrame([{k: r[k] for k in ("protocol", "hops", "form", "binding_ms_median", "gate_ms_median")}
                        for r in proto])
    write_table("er13_sizes", sizes, "E-R13: certificate size inside AP2, x402 and ACP objects",
                note="Bytes of canonical JSON. embedded: the certificate is in the object; hash+url: hash and https "
                     "URL only. Evidence counts are synthetic (1,000 clean outcomes per hop).")
    write_table("er13_latency", lat, "E-R13: building and checking the extension", note=note_t)
    write_table("er13_issue_verify", pd.DataFrame(iv), "E-R13: certificate issue and verify time", note=note_t)
    write_table("er13_tools", pd.DataFrame(tools), "E-R13: tool round trip, in process and over MCP stdio",
                note=("MCP stdio: one server process, calls over its stdin and stdout; startup is process spawn plus "
                      "initialize. " if mcp_available else "mcp: not available in this environment, so the stdio "
                      "round trip was not measured. ") + f"Median of {reps} calls. Machine-dependent.")
    write_json("er13_integration", {"sizes": sizes.to_dict("records"), "protocol_timings": proto,
                                    "issue_verify": iv, "tools": tools, "mcp": "available" if mcp_available
                                    else "not available", "timings_reproducible": False})
    return {"rows": len(proto), "mcp": "available" if mcp_available else "not available"}
