"""Signed reversibility certificate (Paper 2, MERIDIAN-R).

A canonical JSON object signed by the issuer, bound to the route commitment
hash of Paper 1. It states, before funds move, what can still be undone on
each deviable hop and at what confidence:

    payment id, checkout digest, route commitment hash;
    per deviable hop: control action, window or hold, observers with failure
        domains, f, the certified per-hop value and the evidence it rests on;
    route value, adversary class, correlation model, confidence 1 - delta,
        measurement environment and dataset hashes;
    chosen mode and hold, issue time, expiry and signer.

Signed values are strings and integers only (``canon`` never signs floats):
probabilities are decimal strings rounded down to six places, durations are
integer milliseconds.

Verification checks the signature, that the route hash matches the
commitment, the expiry, the dataset hashes when the data are supplied, and
recomputes every per-hop value from its evidence (Clopper-Pearson counts or
the confidence-box LP); a claimed value above the recomputed one fails.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from decimal import ROUND_FLOOR, Decimal
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from ..core.canon import b64u, canonical, unb64u
from ..core.keys import KeyPair, PublicKey
from . import certify
from .routeplan import ADAPTIVE_HOP, ADAPTIVE_WITHIN_HOP

VERSION = "meridian-r/1"
CORRELATION_MODELS = ("independent", "domain", "copula", "robust")
ENVIRONMENTS = ("test-mode", "testnet", "production")
RECOMPUTABLE = ("cp_end_to_end", "cp_two_factor", "lp_box")


def prob_str(x: float) -> str:
    """Six-place decimal string, rounded down (a certificate never rounds up)."""
    return str(Decimal(repr(max(0.0, min(1.0, float(x))))).quantize(Decimal("0.000001"), rounding=ROUND_FLOOR))


def ms(seconds: Optional[float]) -> Optional[int]:
    return None if seconds is None else int(round(seconds * 1000))


def dataset_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def evidence_value(ev: Mapping) -> Tuple[float, float]:
    """(value, delta) recomputed from a hop's evidence block."""
    m = ev["method"]
    if m == "cp_end_to_end":
        delta = float(Decimal(ev["delta"]))
        return certify.cp_lower(ev["n"] - ev["failures"], ev["n"], delta), delta
    if m == "cp_two_factor":
        d1, d2 = float(Decimal(ev["delta1"])), float(Decimal(ev["delta2"]))
        v = certify.cp_lower(ev["n"] - ev["k_T"], ev["n"], d1) * certify.cp_lower(ev["m"] - ev["k_S"], ev["m"], d2)
        return v, d1 + d2
    if m == "lp_box":
        delta = float(Decimal(ev["delta"]))
        pairs = {tuple(int(x) for x in k.split(",")): v for k, v in ev["pairs"].items()}
        r = certify.certify_quorum_from_pairs(ev["n"], ev["single"], pairs, ev["f"], delta)
        s_lo = certify.cp_lower(ev["m"] - ev["k_S"], ev["m"], float(Decimal(ev["delta_s"]))) if "m" in ev else 1.0
        return r.value * s_lo, delta + (float(Decimal(ev["delta_s"])) if "m" in ev else 0.0)
    raise ValueError(f"evidence method {m!r} cannot be recomputed")


def evidence_block(c: certify.Certified, dataset: Optional[str] = None, **extra) -> Dict:
    """Signable evidence from a ``certify.Certified`` result."""
    out: Dict = {"method": c.method}
    for k, v in c.detail.items():
        out[k] = format(Decimal(repr(v)), "f") if isinstance(v, float) else v
    if dataset is not None:
        out["dataset"] = dataset
    out.update(extra)
    return out


@dataclass
class HopClaim:
    index: int
    src: str
    dst: str
    action: str
    window_s: Optional[float]
    observers: List[Tuple[str, str]]   # (observer, failure domain)
    f: int
    controlled: bool
    evidence: Dict = field(default_factory=dict)  # empty for an uncontrolled hop

    def body(self, value: float) -> Dict:
        return {"i": self.index, "src": self.src, "dst": self.dst, "action": self.action,
                "window_ms": ms(self.window_s), "observers": [{"name": n, "domain": d} for n, d in self.observers],
                "f": self.f, "controlled": self.controlled, "value": prob_str(value), "evidence": self.evidence}


def _route_value(values: Sequence[float], adversary: str) -> float:
    if not values:
        return 1.0
    if adversary == ADAPTIVE_WITHIN_HOP:
        return min(values)
    if adversary == ADAPTIVE_HOP:
        return max(0.0, 1.0 - sum(1.0 - v for v in values))
    raise ValueError(f"unknown adversary class {adversary}")


def hop_value(h: HopClaim) -> Tuple[float, float]:
    if not h.controlled or len(h.observers) < h.f + 1:
        return 0.0, 0.0
    return evidence_value(h.evidence)


@dataclass
class ReversibilityCertificate:
    body: Dict
    sig: str

    def to_json(self) -> Dict:
        return {"body": self.body, "sig": self.sig}

    @classmethod
    def from_json(cls, obj: Mapping) -> "ReversibilityCertificate":
        return cls(dict(obj["body"]), str(obj["sig"]))

    def size(self) -> int:
        return len(canonical(self.to_json()))


def issue(key: KeyPair, *, payment_id: str, checkout_digest: str, route_hash: str, hops: Sequence[HopClaim],
          adversary: str, correlation_model: str, environment: str, datasets: Mapping[str, str],
          mode: str, hold_s: Optional[float], issued_at: int, ttl_s: int = 3600) -> ReversibilityCertificate:
    """Compute every per-hop value from its evidence, the route value and the
    joint confidence (union bound over hops), and sign."""
    if correlation_model not in CORRELATION_MODELS:
        raise ValueError(f"correlation model must be one of {CORRELATION_MODELS}")
    if environment not in ENVIRONMENTS:
        raise ValueError(f"environment must be one of {ENVIRONMENTS}")
    vals = [hop_value(h) for h in hops]
    body = {
        "v": VERSION,
        "pid": payment_id,
        "checkout": checkout_digest,
        "route": route_hash,
        "hops": [h.body(v) for h, (v, _) in zip(hops, vals)],
        "route_value": prob_str(_route_value([v for v, _ in vals], adversary)),
        "adversary": adversary,
        "correlation": correlation_model,
        "confidence": prob_str(1.0 - sum(d for _, d in vals)),
        "environment": environment,
        "datasets": dict(sorted(datasets.items())),
        "mode": mode,
        "hold_ms": ms(hold_s),
        "iat": issued_at,
        "exp": issued_at + ttl_s,
        "signer": key.kid,
    }
    return ReversibilityCertificate(body, b64u(key.sign(canonical(body))))


@dataclass
class Verification:
    ok: bool
    reasons: List[str]


def verify(cert: ReversibilityCertificate, issuers: Mapping[str, PublicKey], route_hash: str, now: int,
           data: Optional[Mapping[str, bytes]] = None) -> Verification:
    b, reasons = cert.body, []
    pk = issuers.get(b.get("signer", ""))
    if pk is None:
        return Verification(False, ["unknown-signer"])
    try:
        sig = unb64u(cert.sig)
    except Exception:
        return Verification(False, ["bad-signature"])
    if not pk.verify(sig, canonical(b)):
        return Verification(False, ["bad-signature"])
    if b.get("v") != VERSION:
        reasons.append("version")
    if b.get("route") != route_hash:
        reasons.append("route-mismatch")
    if not (b.get("iat", 0) <= now <= b.get("exp", -1)):
        reasons.append("expired")
    if data is not None:
        for name, h in b.get("datasets", {}).items():
            if name not in data:
                reasons.append(f"dataset-missing:{name}")
            elif dataset_hash(data[name]) != h:
                reasons.append(f"dataset-hash:{name}")
    vals, deltas = [], []
    for hop in b.get("hops", []):
        if not hop["controlled"] or len(hop["observers"]) < hop["f"] + 1:
            v, d = 0.0, 0.0
        elif hop["evidence"].get("method") not in RECOMPUTABLE:
            reasons.append(f"not-recomputable:{hop['i']}")
            continue
        else:
            v, d = evidence_value(hop["evidence"])
        if Decimal(hop["value"]) > Decimal(prob_str(v)):
            reasons.append(f"value-overstated:{hop['i']}")
        vals.append(v)
        deltas.append(d)
    try:
        if Decimal(b["route_value"]) > Decimal(prob_str(_route_value(vals, b["adversary"]))):
            reasons.append("route-value-overstated")
    except ValueError:
        reasons.append("adversary")
    if Decimal(b["confidence"]) > Decimal(prob_str(1.0 - sum(deltas))):
        reasons.append("confidence-overstated")
    return Verification(not reasons, reasons)
