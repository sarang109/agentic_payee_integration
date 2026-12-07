"""E-R7: cost of the reversibility certificate.

Issue and verify time (median of repeated runs, Ed25519) and canonical size
for routes of 1 to 4 deviable hops, with end-to-end Clopper-Pearson evidence
or confidence-box LP evidence (N = 3 or 4 observers). Evidence counts are
synthetic: this measures the certificate, not a rail. Timings depend on the
machine and are not expected to match across runs; sizes are deterministic.
"""

from __future__ import annotations

import time

import numpy as np
import pandas as pd

from meridian.core.keys import KeyPair
from meridian.rws import certificate as RC
from meridian.rws import certify as C
from meridian.rws.routeplan import ADAPTIVE_WITHIN_HOP

from .common import QUICK, SEED, write_json, write_table


def _hops(n_hops: int, evidence: str, rng) -> list:
    hops = []
    for j in range(n_hops):
        if evidence == "cp_end_to_end":
            ev = RC.evidence_block(C.certify_end_to_end(735, 0, 0.05 / n_hops), dataset="00" * 32)
            obs = [(f"o{j}_{k}", f"d{k}") for k in range(2)]
        else:
            N = int(evidence[-1])
            ind = rng.random((735, N)) < 0.995
            n, single, pairs = C.counts_from_indicators(ind)
            ev = RC.evidence_block(C.certify_quorum_from_pairs(n, single, pairs, 0, 0.05 / n_hops), dataset="00" * 32)
            obs = [(f"o{j}_{k}", f"d{k}") for k in range(N)]
        hops.append(RC.HopClaim(j, f"h{j}", f"h{j + 1}", "payout_hold", 86_400.0, obs, 0, True, ev))
    return hops


def run() -> dict:
    key = KeyPair.from_seed(b"er7-certifier")
    issuers = {key.kid: key.public}
    reps = 5 if QUICK else 30
    rng = np.random.default_rng(SEED)
    rows = []
    for evidence in ("cp_end_to_end", "lp_box_N3", "lp_box_N4"):
        for n_hops in (1, 2, 3, 4):
            hops = _hops(n_hops, evidence, rng)
            t_issue, t_verify = [], []
            for _ in range(reps):
                t0 = time.perf_counter()
                cert = RC.issue(key, payment_id="pay", checkout_digest="cd" * 32, route_hash="ab" * 32, hops=hops,
                                adversary=ADAPTIVE_WITHIN_HOP, correlation_model="robust", environment="test-mode",
                                datasets={"d": "00" * 32}, mode="PLAN", hold_s=86_400.0, issued_at=1000)
                t1 = time.perf_counter()
                v = RC.verify(cert, issuers, "ab" * 32, now=1500)
                t2 = time.perf_counter()
                assert v.ok, v.reasons
                t_issue.append(t1 - t0)
                t_verify.append(t2 - t1)
            rows.append({"evidence": evidence, "hops": n_hops, "issue_ms_median": 1e3 * float(np.median(t_issue)),
                         "verify_ms_median": 1e3 * float(np.median(t_verify)), "size_bytes": cert.size()})
    t = pd.DataFrame(rows)
    write_table("er7_certificate", t, "E-R7: reversibility certificate cost",
                note=f"Median of {reps} runs; Ed25519; verification recomputes each per-hop statistical bound. "
                     f"Timings are "
                     "machine-dependent; sizes are deterministic.")
    write_json("er7_certificate", {"rows": rows, "timings_reproducible": False})
    return {"rows": len(rows)}
