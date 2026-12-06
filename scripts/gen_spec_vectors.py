"""Regenerate the certificate v2 test vectors in docs/spec/vectors/.

    python scripts/gen_spec_vectors.py [--out DIR]

Deterministic: keys come from ``KeyPair.from_seed`` (Ed25519 signatures are deterministic), times are fixed,
JSON is written with sorted keys and two-space indentation. The expected outcome of every vector is declared
here by hand, not computed by ``verify``, so tests/test_spec_vectors.py compares two independent statements.
The keys are test keys: the seed labels are published in the files and must never protect anything.
"""

from __future__ import annotations

import argparse
import base64
import copy
import json
import sys
from pathlib import Path
from typing import Callable, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from meridian.core.canon import b64u, canonical  # noqa: E402
from meridian.core.keys import KeyPair  # noqa: E402
from meridian.core.status import StatusList  # noqa: E402
from meridian.rws import certificate as RC  # noqa: E402
from meridian.rws import certify as C  # noqa: E402
from meridian.rws.routeplan import ADAPTIVE_WITHIN_HOP  # noqa: E402

OUT = ROOT / "docs" / "spec" / "vectors"
ISSUER_SEED = "meridian-r2-vectors/issuer"
STATUS_SEED = "meridian-r2-vectors/status"
ISSUER, STATUS = KeyPair.from_seed(ISSUER_SEED.encode()), KeyPair.from_seed(STATUS_SEED.encode())
LIST_URL = "https://status.example/lists/vectors-1"
MANIFEST = "ab" * 32
COMMITMENT = "cd" * 32
ISSUED = 1_800_000_000
NOW = ISSUED + 500
SNAPSHOT_AT = ISSUED + 400
TRIALS = b"trial,outcome\n" + b"".join(b"%d,1\n" % i for i in range(735))
SOURCE_A, SOURCE_B = b"source,a\n" + b"1\n" * 368, b"source,b\n" + b"1\n" * 367


def jwk(key: KeyPair) -> Dict:
    return {"alg": key.alg, "x": b64u(key.public.raw)}


def key_record(label: str, key: KeyPair, role: str) -> Dict:
    return {"role": role, "seed_label": label, "derivation": "KeyPair.from_seed(seed_label.encode())",
            "kid": key.kid, **jwk(key)}


def hop(index: int, evidence: Dict, **kw) -> RC.HopClaimV2:
    args = dict(index=index, src="payer", dst="proc:pspone/acct_1", action="transfer_reversal", window_s=7200.0,
                observers=[("platform_transfer_record", "platform"), ("psp_transfer_webhook", "psp")], f=0,
                controlled=True, evidence=evidence, fallback="refund", finality_horizon_s=150.0, hold_s=120.0)
    args.update(kw)
    return RC.HopClaimV2(**args)


def issue(evidence: Dict, datasets: Dict[str, str], commitment: Optional[str] = None) -> RC.ReversibilityCertificate:
    return RC.issue_v2(
        ISSUER, payment_id="pay_vector_1", checkout_digest="ef" * 32, manifest_hash=MANIFEST,
        commitment_hash=commitment, hops=[hop(0, evidence)], adversary=ADAPTIVE_WITHIN_HOP, correlation_model="robust",
        environment="test-mode",
        atlas_version="2026.12.0", datasets=datasets, mode="PLAN", hold_s=120.0, issued_at=ISSUED,
        status=status_list().allocate())


def status_list() -> StatusList:
    return StatusList(LIST_URL, STATUS)


def snapshot(revoked: bool = False, at: int = SNAPSHOT_AT) -> Dict:
    sl = status_list()
    ref = sl.allocate()
    if revoked:
        sl.revoke(ref.index, ISSUED + 300)
    return RC.snapshot_to_json(sl.snapshot(at))


def resign(cert: RC.ReversibilityCertificate, mutate: Callable[[Dict], None]) -> RC.ReversibilityCertificate:
    body = copy.deepcopy(cert.body)
    mutate(body)
    return RC.ReversibilityCertificate(body, b64u(ISSUER.sign(canonical(body))))


def vector(vid: str, description: str, cert: RC.ReversibilityCertificate, ok: bool, reasons: List[str],
           warnings: List[str], *, schema_valid: bool = True, spec: str = "meridian-r/2", route: str = MANIFEST,
           now: int = NOW, snap: Optional[Dict] = "default", data: Optional[Dict[str, bytes]] = None,
           commitment_hash: Optional[str] = None, allow_status_unchecked: bool = False,
           max_age: int = 3600) -> Dict:
    inp: Dict = {
        "certificate": cert.to_json(),
        "issuers": {ISSUER.kid: jwk(ISSUER), STATUS.kid: jwk(STATUS)},
        "route_hash": route,
        "now": now,
        "snapshot": snapshot() if snap == "default" else snap,
        "options": {"allow_status_unchecked": allow_status_unchecked, "max_snapshot_age_s": max_age,
                    "environments": None},
    }
    if commitment_hash is not None:
        inp["commitment_hash"] = commitment_hash
    if data is not None:
        inp["data"] = {k: base64.b64encode(v).decode() for k, v in data.items()}
    return {"id": vid, "description": description, "spec": spec, "schema_valid": schema_valid,
            "keys": {"issuer_seed_label": ISSUER_SEED, "status_seed_label": STATUS_SEED},
            "input": inp, "expected": {"ok": ok, "reasons": reasons, "warnings": warnings}}


def build_vectors() -> Dict[str, Dict]:
    trials_hash = RC.dataset_hash(TRIALS)
    cp_ev = RC.evidence_block(C.certify_end_to_end(735, 0, 0.025), dataset=trials_hash)
    cp = issue(cp_ev, {"trials": trials_hash}, commitment=COMMITMENT)
    anytime = issue(RC.evidence_block(RC.anytime_certified(735, 735, 0.05, 100.0), dataset=trials_hash),
                    {"trials": trials_hash})
    ha, hb = RC.dataset_hash(SOURCE_A), RC.dataset_hash(SOURCE_B)
    pool_ok = C.pool({"a": (368, 368), "b": (367, 367)})
    pooled_ev = RC.evidence_block(C.certify_end_to_end(pool_ok.n, pool_ok.n - pool_ok.successes, 0.025),
                                  pooled_from=[ha, hb], homogeneity=RC.homogeneity_block(pool_ok, 0.05))
    pooled = issue(pooled_ev, {"a": ha, "b": hb})
    het = C.pool({"a": (368, 368), "b": (330, 367)})
    assert not het.homogeneous
    het_ev = RC.evidence_block(C.certify_end_to_end(735, 0, 0.025), pooled_from=[ha, hb],
                               homogeneity=RC.homogeneity_block(het, 0.05))
    het_cert = resign(pooled, lambda b: b["hops"][0].update(evidence=het_ev))     # issue_v2 refuses to sign this
    unpooled_ev = RC.evidence_block(C.certify_end_to_end(368, 0, 0.025), pooled_from=[ha], pooled=False,
                                    homogeneity=RC.homogeneity_block(het, 0.05))
    unpooled = issue(unpooled_ev, {"a": ha, "b": hb})
    warn = ["environment:test-mode"]
    overclaim = resign(cp, lambda b: (b["hops"][0].update(value="0.999999"), b.update(route_value="0.999999")))
    tampered = copy.deepcopy(cp)
    tampered.body["hops"][0]["value"] = "0.999999"
    # the same signature bytes written with different unused trailing bits in the last base64url character
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    last = alphabet.index(cp.sig[-1])
    alt = next(c for i, c in enumerate(alphabet) if i != last and i >> 4 == last >> 4)
    noncanonical = RC.ReversibilityCertificate(copy.deepcopy(cp.body), cp.sig[:-1] + alt)
    assert RC.unb64u(noncanonical.sig) == RC.unb64u(cp.sig)
    v1_hop = RC.HopClaim(0, "payer", "proc:pspone/acct_1", "void", 7200.0, [("issuer_authorization_record", "card")], 0,
                         True, RC.evidence_block(C.certify_end_to_end(299, 0, 0.025)))
    v1 = RC.issue(ISSUER, payment_id="pay_vector_v1", checkout_digest="ef" * 32, route_hash=COMMITMENT, hops=[v1_hop],
                  adversary=ADAPTIVE_WITHIN_HOP, correlation_model="robust", environment="test-mode", datasets={},
                  mode="PLAN", hold_s=7200.0, issued_at=ISSUED)
    ok_cp = ["environment:test-mode"]
    vs = [
        vector("valid_cp_end_to_end", "Clopper-Pearson evidence over 735 clean outcomes, bound to the manifest and "
               "the Paper 1 commitment, datasets checked.", cp, True, [], ok_cp, commitment_hash=COMMITMENT,
               data={"trials": TRIALS}),
        vector("valid_cs_anytime", "T6 anytime-valid evidence: 735 of 735, delta 0.05, alpha 100 gives 0.993060.",
               anytime, True, [], warn),
        vector("valid_pooled", "Two sources pooled; the recorded homogeneity p-value is not below its alpha.",
               pooled, True, [], warn),
        vector("valid_pooled_false", "Homogeneity rejected for the two sources, so the counts are from one source "
               "and the certificate states pooled false.", unpooled, True, [], warn),
        vector("valid_v1", "A meridian-r/1 certificate still verifies; v2 options are ignored.", v1, True, [], [],
               schema_valid=False, spec="meridian-r/1", route=COMMITMENT, snap=None),
        vector("valid_status_unchecked_allowed", "No status snapshot; the caller allows an unchecked status.", anytime,
               True, [], ["environment:test-mode", "status-unchecked"], snap=None, allow_status_unchecked=True),
        vector("status_unchecked_denied", "No status snapshot; the caller does not allow an unchecked status.", anytime,
               False, ["status-unchecked"], warn, snap=None),
        vector("tampered_body", "A value in the signed body was changed after signing.", tampered, False,
               ["bad-signature"], []),
        vector("non_canonical_signature", "The signature bytes are valid but the text is not the canonical unpadded "
               "base64url encoding of them (different unused trailing bits).", noncanonical, False,
               ["bad-signature"], []),
        vector("wrong_route", "The verifier expects a different route manifest hash.", cp, False, ["route-mismatch"],
               warn, route="ef" * 32, commitment_hash=COMMITMENT),
        vector("commitment_mismatch", "The verifier expects a different Paper 1 commitment hash.", cp, False,
               ["commitment-mismatch"], warn, commitment_hash="ee" * 32),
        vector("expired", "Verification time is after exp.", cp, False, ["expired"], warn, now=ISSUED + 3601,
               snap=snapshot(at=ISSUED + 3600), commitment_hash=COMMITMENT),
        vector("revoked", "The signed status snapshot has the certificate's index set.", anytime, False, ["revoked"],
               warn, snap=snapshot(revoked=True)),
        vector("stale_snapshot", "The snapshot is 490 s old and max_snapshot_age_s is 60.", anytime, False,
               ["status-snapshot-stale"], warn, snap=snapshot(at=ISSUED + 10), max_age=60),
        vector("overclaimed_value", "Signed by the issuer, but the claimed value exceeds what the evidence supports.",
               overclaim, False, ["value-overstated:0", "route-value-overstated"], warn, commitment_hash=COMMITMENT),
        vector("pooled_heterogeneous", "Pooled evidence whose recorded homogeneity p-value is below its alpha.",
               het_cert, False, ["pooled-heterogeneous:0"], warn),
        vector("unknown_version", "Validly signed, but the version is not known.",
               resign(cp, lambda b: b.update(v="meridian-r/3")), False, ["version"], [], schema_valid=False),
        vector("unknown_method", "Validly signed, but the evidence method is not known.",
               resign(cp, lambda b: b["hops"][0]["evidence"].update(method="bayes_magic")), False,
               ["unknown-method:0"], [], schema_valid=False),
        vector("unknown_field", "Validly signed, but the body has a field outside the specification.",
               resign(cp, lambda b: b.update(rebate="0.5")), False, ["unknown-field:rebate"], [], schema_valid=False),
        vector("malformed_number", "Validly signed, but a probability is written in exponent form.",
               resign(cp, lambda b: b["hops"][0].update(value="9.9e-1")), False, ["malformed:hops.0.value"], [],
               schema_valid=False),
    ]
    out = {v["id"]: v for v in vs}
    assert len(out) == len(vs)
    return out


def render(obj: Dict) -> str:
    return json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def build() -> Dict[str, str]:
    """File name -> exact file text, for every file in the vectors directory."""
    files = {f"{vid}.json": render(v) for vid, v in build_vectors().items()}
    files["keys.json"] = render({
        "note": "Test keys only. The seed labels are public; never use them for anything that matters.",
        "issuer": key_record(ISSUER_SEED, ISSUER, "certificate signer"),
        "status": key_record(STATUS_SEED, STATUS, "status list signer"),
        "times": {"issued_at": ISSUED, "now": NOW, "snapshot_at": SNAPSHOT_AT},
    })
    return files


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    files = build()
    for stale in args.out.glob("*.json"):
        if stale.name not in files:
            stale.unlink()
    for name, text in files.items():
        (args.out / name).write_text(text, encoding="utf-8")
    print(f"wrote {len(files)} files to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
