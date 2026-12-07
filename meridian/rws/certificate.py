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
recomputes each per-hop statistical bound from its evidence (Clopper-Pearson
counts or the confidence-box LP); a claimed value above the recomputed one
fails. It does not check that the evidence is real, that the control the
certificate declares (hold, payout schedule, observers) is available, or the
operational assumptions the bound rests on: those are declared, not verified.

Version 2 (``meridian-r/2``, specified in docs/spec/reversibility-certificate-v2.md)
adds, per hop, the action and its fallback, the finality horizon, the hold and
the evidence method (``cs_anytime`` is the T6 anytime-valid bound); the route
manifest hash with Paper 1's commitment hash optional; pooling provenance and a
homogeneity record; a status-list reference so a revocation is checkable
offline from a signed snapshot (``core.status``); the atlas version. ``verify``
accepts both versions and fails closed on anything it cannot interpret: unknown
version, method or field, malformed number. A missing status snapshot is the
explicit ``status-unchecked`` outcome, a reason unless the caller allows it
(then a warning).

``binding`` and ``check_binding`` carry a v2 certificate inside AP2, x402 and
ACP objects (docs/spec/bindings.md).

Version 3 (``meridian-r/3``, proposed: docs/spec/reversibility-certificate-v3-proposed.md) binds each hop's evidence to
the configuration it was collected under. A hop carries its ``context`` (``context.EvidenceContext``: environment,
rail and adapter version, action and fallback, payout mode, hold and finality horizon, observers and suppression
budget, amount and currency conditions, sampling plan, dataset hashes) and the evidence carries the context's hash.
``verify`` recomputes the hash, refuses a hop whose fields disagree with its context, and, when the caller gives the
execution policy of a payment, refuses one the context does not cover (``context.check_execution``). v1 and v2
verify as before.
"""

from __future__ import annotations

import hashlib
import re
import zlib
from dataclasses import dataclass, field
from decimal import ROUND_FLOOR, Decimal
from math import isfinite
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from ..core.canon import b64u, canonical, unb64u
from ..core.edges import StatusRef
from ..core.keys import KeyPair, PublicKey
from ..core.status import StatusSnapshot, snapshot_age_ok
from . import certify
from . import context as ctxmod
from .routeplan import ADAPTIVE_HOP, ADAPTIVE_WITHIN_HOP

VERSION = "meridian-r/1"
VERSION_V2 = "meridian-r/2"
VERSION_V3 = "meridian-r/3"
CORRELATION_MODELS = ("independent", "domain", "copula", "robust")
ENVIRONMENTS = ("test-mode", "testnet", "production")
RECOMPUTABLE = ("cp_end_to_end", "cp_two_factor", "lp_box")
METHODS_V2 = RECOMPUTABLE + ("cs_anytime",)


def prob_str(x: float) -> str:
    """Six-place decimal string, rounded down (a certificate never rounds up)."""
    if not isfinite(x):
        raise ValueError("probability must be finite")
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
    if m == "cs_anytime":
        delta = float(Decimal(ev["delta"]))
        return certify.cs_lower(ev["successes"], ev["n"], delta, float(Decimal(ev["alpha"]))), delta
    raise ValueError(f"evidence method {m!r} cannot be recomputed")


def anytime_certified(successes: int, n: int, delta: float, alpha: float) -> certify.Certified:
    """T6 evidence for ``evidence_block``: the anytime-valid lower bound
    l_n = cs_lower(successes, n, delta, alpha) with the registered prior
    parameter alpha."""
    return certify.Certified(certify.cs_lower(successes, n, delta, alpha), 1.0 - delta, "cs_anytime",
                             {"successes": successes, "n": n, "delta": delta, "alpha": alpha})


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
        """Parse the envelope ``{"body": {...}, "sig": "..."}``. Anything else (a missing or mistyped member, an
        unsigned extra member) raises ValueError, never KeyError or TypeError."""
        if not isinstance(obj, Mapping) or not isinstance(obj.get("body"), Mapping) \
                or not isinstance(obj.get("sig"), str) or set(obj) - {"body", "sig"}:
            raise ValueError('a certificate is a JSON object {"body": {...}, "sig": "..."} with no other member')
        return cls(dict(obj["body"]), obj["sig"])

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
    """``ok`` is True exactly when ``reasons`` is empty. ``warnings`` name
    conditions the caller chose to accept (``status-unchecked`` with
    ``allow_status_unchecked``) or should know about; they never change ``ok``."""
    ok: bool
    reasons: List[str]
    warnings: List[str] = field(default_factory=list)


def verify(cert: ReversibilityCertificate, issuers: Mapping[str, PublicKey], route_hash: str, now: int,
           data: Optional[Mapping[str, bytes]] = None, *, commitment_hash: Optional[str] = None,
           snapshot: Optional[StatusSnapshot] = None, allow_status_unchecked: bool = False,
           max_snapshot_age_s: Optional[int] = 3600,
           environments: Optional[Sequence[str]] = None,
           execution: Optional[Mapping[int, ctxmod.ExecutionPolicy]] = None) -> Verification:
    """Verify a v1, v2 or v3 certificate; ``route_hash`` is the route commitment hash (v1) or the route
    manifest hash (v2) the verifier expects. The keyword arguments apply to v2 only: ``commitment_hash``
    (Paper 1) is checked when given, ``snapshot`` is a signed status snapshot (its issuer must be in
    ``issuers``), ``max_snapshot_age_s`` bounds its age (None disables the check), ``environments``
    restricts the accepted measurement environments. ``execution`` (v3) maps a hop index to the
    ``ExecutionPolicy`` the payment will run under; a hop whose context does not cover it is a reason
    (``context-incompatible:<i>:<why>``). A v1 or v2 certificate carries no context, so with ``execution``
    given it fails closed (``context-missing``)."""
    b = cert.body
    if not isinstance(b, dict) or not isinstance(cert.sig, str):
        return Verification(False, ["malformed"])
    signer = b.get("signer")
    pk = issuers.get(signer) if isinstance(signer, str) else None
    if pk is None:
        return Verification(False, ["unknown-signer"])
    try:
        sig = unb64u(cert.sig)
        signed = canonical(b)
        canonical_sig = b64u(sig) == cert.sig      # one text per signature: the hash of the envelope depends on it
    except Exception:
        return Verification(False, ["bad-signature"])
    if not canonical_sig or not pk.verify(sig, signed):
        return Verification(False, ["bad-signature"])
    version = b.get("v")
    if version == VERSION:
        v = _verify_v1(b, route_hash, now, data)
    elif version in (VERSION_V2, VERSION_V3):
        v = _verify_v2(b, issuers, route_hash, now, data, commitment_hash, snapshot, allow_status_unchecked,
                       max_snapshot_age_s, environments, version, execution)
    else:
        return Verification(False, ["version"])
    if execution is not None and version != VERSION_V3:
        return Verification(False, v.reasons + ["context-missing"], v.warnings)
    return v


def _verify_v1(b: Mapping, route_hash: str, now: int, data: Optional[Mapping[str, bytes]]) -> Verification:
    reasons: List[str] = []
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


# ------------------------------------------------------------------ version 2

MAX_COUNT = 10 ** 12           # bound on trial counts, so recomputation stays exact and fast
MAX_OBSERVERS = 16             # lp_box has C(N, 2) pair counts
MAX_SNAPSHOT_BYTES = 1 << 20   # decompressed status list bound

_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_DECIMAL = re.compile(r"^(0|[1-9][0-9]{0,29})(\.[0-9]{1,30})?$")
_PROB6 = re.compile(r"^[01]\.[0-9]{6}$")
_PAIR = re.compile(r"^(0|[1-9][0-9]*),(0|[1-9][0-9]*)$")

_BODY_V2 = ("v", "pid", "checkout", "route", "hops", "route_value", "adversary", "correlation", "confidence",
            "environment", "atlas_version", "datasets", "mode", "hold_ms", "iat", "exp", "signer", "status")
_HOP_V2 = ("i", "src", "dst", "action", "fallback", "window_ms", "finality_horizon_ms", "hold_ms", "observers", "f",
           "controlled", "value", "evidence")
_BODY_V3 = _BODY_V2 + ("sampling_plan",)
_HOP_V3 = _HOP_V2 + ("context",)
_EVIDENCE_COMMON = ("dataset", "pooled_from", "homogeneity", "pooled")
_EVIDENCE_V2 = {   # method -> (required, optional) besides "method" and the common fields
    "cp_end_to_end": (("n", "failures", "delta"), ()),
    "cp_two_factor": (("n", "k_T", "m", "k_S", "delta1", "delta2"), ()),
    "lp_box": (("n", "f", "delta", "single", "pairs"), ("m", "k_S", "delta_s")),
    "cs_anytime": (("successes", "n", "delta", "alpha"), ()),
}


class _Reject(Exception):
    """A structural failure; the message is the reason string."""


def _reject(kind: str, path: str) -> None:
    raise _Reject(f"{kind}:{path}")


def _is_int(x) -> bool:
    return isinstance(x, int) and not isinstance(x, bool)


def _fields(obj, required: Sequence[str], optional: Sequence[str], path: str) -> None:
    if not isinstance(obj, dict):
        _reject("malformed", path)
    for k in obj:
        if k not in required and k not in optional:
            _reject("unknown-field", f"{path}.{k}" if path else str(k))
    for k in required:
        if k not in obj:
            _reject("malformed", f"{path}.{k}" if path else k)


def _text(x, path: str, allow_empty: bool = False) -> str:
    if not isinstance(x, str) or (not x and not allow_empty):
        _reject("malformed", path)
    return x


def _hex(x, path: str) -> str:
    if not isinstance(x, str) or not _HEX64.match(x):
        _reject("malformed", path)
    return x


def _int(x, path: str, lo: int = 0, hi: Optional[int] = None) -> int:
    if not _is_int(x) or x < lo or (hi is not None and x > hi):
        _reject("malformed", path)
    return x


def _dec(x, path: str, lo: Optional[str] = None, hi: Optional[str] = None, open_lo: bool = False,
         open_hi: bool = False) -> Decimal:
    """Strict decimal string: digits, optional fraction, no sign, exponent, space or NaN."""
    if not isinstance(x, str) or not _DECIMAL.match(x):
        _reject("malformed", path)
    d = Decimal(x)
    if lo is not None and (d < Decimal(lo) or (open_lo and d == Decimal(lo))):
        _reject("malformed", path)
    if hi is not None and (d > Decimal(hi) or (open_hi and d == Decimal(hi))):
        _reject("malformed", path)
    return d


def _delta(x, path: str) -> Decimal:
    return _dec(x, path, "0", "1", open_lo=True, open_hi=True)


def _prob6(x, path: str) -> Decimal:
    if not isinstance(x, str) or not _PROB6.match(x) or Decimal(x) > 1:
        _reject("malformed", path)
    return Decimal(x)


def _plain(x, path: str) -> None:
    """JSON value without floats."""
    if isinstance(x, dict):
        for k, v in x.items():
            _plain(v, f"{path}.{k}")
    elif isinstance(x, list):
        for j, v in enumerate(x):
            _plain(v, f"{path}.{j}")
    elif not (x is None or isinstance(x, (str, int))):
        _reject("malformed", path)


def _effective(hop: Mapping) -> bool:
    """A hop contributes a value only when controlled and observed by at least f+1 observers."""
    return bool(hop["controlled"]) and len(hop["observers"]) >= hop["f"] + 1


def _check_evidence(ev, hop: Mapping, path: str, v3: bool = False) -> None:
    i = hop["i"]
    if ev == {} and not _effective(hop):
        return
    if not isinstance(ev, dict):
        _reject("malformed", path)
    method = ev.get("method")
    if not isinstance(method, str):
        _reject("malformed", f"{path}.method")
    if method not in METHODS_V2:
        _reject("unknown-method", str(i))
    required, optional = _EVIDENCE_V2[method]
    _fields(ev, ("method",) + required, optional + _EVIDENCE_COMMON + (("context_hash",) if v3 else ()), path)
    if v3:
        _hex(ev.get("context_hash"), f"{path}.context_hash")     # a v3 hop with evidence is always bound
    n = _int(ev["n"], f"{path}.n", 1, MAX_COUNT)
    if method == "cp_end_to_end":
        _int(ev["failures"], f"{path}.failures", 0, n)
        _delta(ev["delta"], f"{path}.delta")
    elif method == "cp_two_factor":
        _int(ev["k_T"], f"{path}.k_T", 0, n)
        m = _int(ev["m"], f"{path}.m", 1, MAX_COUNT)
        _int(ev["k_S"], f"{path}.k_S", 0, m)
        _delta(ev["delta1"], f"{path}.delta1")
        _delta(ev["delta2"], f"{path}.delta2")
    elif method == "cs_anytime":
        _int(ev["successes"], f"{path}.successes", 0, n)
        _delta(ev["delta"], f"{path}.delta")
        _dec(ev["alpha"], f"{path}.alpha", "0", open_lo=True)
    else:
        _delta(ev["delta"], f"{path}.delta")
        single = ev["single"]
        if not isinstance(single, list) or not 1 <= len(single) <= MAX_OBSERVERS:
            _reject("malformed", f"{path}.single")
        for j, c in enumerate(single):
            _int(c, f"{path}.single.{j}", 0, n)
        N = len(single)
        if _int(ev["f"], f"{path}.f", 0, N - 1) != hop["f"]:
            _reject("evidence-f-mismatch", str(i))
        pairs = ev["pairs"]
        if not isinstance(pairs, dict) or len(pairs) != N * (N - 1) // 2:
            _reject("malformed", f"{path}.pairs")
        for k, c in pairs.items():
            mt = _PAIR.match(k)
            if not mt or not int(mt.group(1)) < int(mt.group(2)) < N:
                _reject("malformed", f"{path}.pairs.{k}")
            _int(c, f"{path}.pairs.{k}", 0, n)
        extra = [k for k in ("m", "k_S", "delta_s") if k in ev]
        if extra and len(extra) != 3:
            _reject("malformed", f"{path}.m")
        if extra:
            _int(ev["k_S"], f"{path}.k_S", 0, _int(ev["m"], f"{path}.m", 1, MAX_COUNT))
            _delta(ev["delta_s"], f"{path}.delta_s")
    if "dataset" in ev:
        _hex(ev["dataset"], f"{path}.dataset")
    if "pooled" in ev and not isinstance(ev["pooled"], bool):
        _reject("malformed", f"{path}.pooled")
    sources = ev.get("pooled_from")
    if sources is not None:
        if not isinstance(sources, list) or not sources or len(set(map(str, sources))) != len(sources):
            _reject("malformed", f"{path}.pooled_from")
        for j, h in enumerate(sources):
            _hex(h, f"{path}.pooled_from.{j}")
    if "homogeneity" in ev:
        if sources is None:
            _reject("malformed", f"{path}.homogeneity")
        h = ev["homogeneity"]
        _fields(h, ("test", "p", "alpha"), (), f"{path}.homogeneity")
        _text(h["test"], f"{path}.homogeneity.test")
        _dec(h["p"], f"{path}.homogeneity.p", "0", "1")
        _dec(h["alpha"], f"{path}.homogeneity.alpha", "0", "1", open_lo=True, open_hi=True)
    elif "pooled" in ev and sources is None:
        _reject("malformed", f"{path}.pooled")


def _check_structure_v2(b: Mapping) -> None:
    """Raise ``_Reject`` for anything the v2 schema does not allow. Unknown fields are rejected, not
    ignored: a field the verifier does not know could change what a value means. Extensions go under
    ``ext``, which a verifier ignores."""
    _check_structure(b, VERSION_V2)


def _check_structure(b: Mapping, version: str) -> None:
    v3 = version == VERSION_V3
    _fields(b, _BODY_V3 if v3 else _BODY_V2, ("ext",), "")
    if b["v"] != version:
        _reject("malformed", "v")
    if v3:
        _text(b["sampling_plan"], "sampling_plan")
    for k in ("pid", "checkout", "atlas_version", "signer", "mode"):
        _text(b[k], k)
    route = b["route"]
    _fields(route, ("manifest_hash",), ("commitment_hash",), "route")
    for k in route:
        _hex(route[k], f"route.{k}")
    if b["correlation"] not in CORRELATION_MODELS or not isinstance(b["correlation"], str):
        _reject("malformed", "correlation")
    if b["environment"] not in ENVIRONMENTS or not isinstance(b["environment"], str):
        _reject("malformed", "environment")
    _text(b["adversary"], "adversary")
    _prob6(b["route_value"], "route_value")
    _prob6(b["confidence"], "confidence")
    datasets = b["datasets"]
    if not isinstance(datasets, dict):
        _reject("malformed", "datasets")
    for name, h in datasets.items():
        _hex(h, f"datasets.{name}")
    if b["hold_ms"] is not None:
        _int(b["hold_ms"], "hold_ms")
    _int(b["iat"], "iat")
    _int(b["exp"], "exp")
    status = b["status"]
    _fields(status, ("list", "idx"), (), "status")
    _text(status["list"], "status.list")
    _int(status["idx"], "status.idx")
    if "ext" in b:
        if not isinstance(b["ext"], dict):
            _reject("malformed", "ext")
        _plain(b["ext"], "ext")
    if not isinstance(b["hops"], list):
        _reject("malformed", "hops")
    for pos, hop in enumerate(b["hops"]):
        path = f"hops.{pos}"
        _fields(hop, _HOP_V3 if v3 else _HOP_V2, (), path)
        if hop["i"] != pos or not _is_int(hop["i"]):
            _reject("malformed", f"{path}.i")
        for k in ("src", "dst", "action"):
            _text(hop[k], f"{path}.{k}")
        if hop["fallback"] is not None:
            _text(hop["fallback"], f"{path}.fallback")
        for k in ("window_ms", "finality_horizon_ms", "hold_ms"):
            if hop[k] is not None:
                _int(hop[k], f"{path}.{k}")
        if not isinstance(hop["controlled"], bool):
            _reject("malformed", f"{path}.controlled")
        _int(hop["f"], f"{path}.f", 0, MAX_OBSERVERS)
        _prob6(hop["value"], f"{path}.value")
        if not isinstance(hop["observers"], list):
            _reject("malformed", f"{path}.observers")
        for j, o in enumerate(hop["observers"]):
            _fields(o, ("name", "domain"), (), f"{path}.observers.{j}")
            _text(o["name"], f"{path}.observers.{j}.name")
            _text(o["domain"], f"{path}.observers.{j}.domain")
        _check_evidence(hop["evidence"], hop, f"{path}.evidence", v3)
        if v3:
            if not _effective(hop):
                if hop["context"] is not None:
                    _reject("malformed", f"{path}.context")
            else:
                try:
                    ctxmod.EvidenceContext.from_body(hop["context"])
                except ValueError:
                    _reject("malformed", f"{path}.context")


def _pooling_reason(i: int, ev: Mapping, dataset_hashes: Sequence[str]) -> Optional[str]:
    """Pooled evidence needs a recorded homogeneity check that did not reject; ``pooled: false``
    states that the counts come from a single source and removes the requirement."""
    sources = ev.get("pooled_from", [])
    if any(h not in dataset_hashes for h in sources):
        return f"pooled-from-unlisted:{i}"
    if ev.get("pooled", True) is False:
        return f"pooled-flag-inconsistent:{i}" if len(sources) > 1 else None
    if len(sources) < 2:
        return None
    h = ev.get("homogeneity")
    if h is None:
        return f"homogeneity-missing:{i}"
    return f"pooled-heterogeneous:{i}" if Decimal(h["p"]) < Decimal(h["alpha"]) else None


def homogeneity_block(p: certify.Pooled, alpha: float) -> Dict:
    """Signable ``evidence.homogeneity`` from ``certify.pool``: the p-value is rounded down, which
    can only make a pooled certificate easier to reject."""
    return {"test": p.test, "p": prob_str(p.homogeneity_p), "alpha": format(Decimal(repr(alpha)), "f")}


@dataclass
class HopClaimV2(HopClaim):
    fallback: Optional[str] = None
    finality_horizon_s: Optional[float] = None
    hold_s: Optional[float] = None

    def body(self, value: float) -> Dict:
        out = super().body(value)
        out.update({"fallback": self.fallback, "finality_horizon_ms": ms(self.finality_horizon_s),
                    "hold_ms": ms(self.hold_s)})
        return out


def issue_v2(key: KeyPair, *, payment_id: str, checkout_digest: str, manifest_hash: str,
             hops: Sequence[HopClaimV2], adversary: str, correlation_model: str, environment: str,
             atlas_version: str, datasets: Mapping[str, str], mode: str, hold_s: Optional[float],
             issued_at: int, status: StatusRef, commitment_hash: Optional[str] = None, ttl_s: int = 3600,
             ext: Optional[Mapping] = None) -> ReversibilityCertificate:
    """Compute every per-hop value from its evidence, the route value and the joint confidence (union
    bound over hops), and sign a ``meridian-r/2`` certificate. Refuses what ``verify`` would reject
    for a structural or pooling reason."""
    if not all(isinstance(h, HopClaimV2) for h in hops):
        raise ValueError("hops must be HopClaimV2")
    try:
        vals = [hop_value(h) for h in hops]
        route_value = _route_value([v for v, _ in vals], adversary)
    except (KeyError, TypeError, ValueError, ArithmeticError) as e:
        raise ValueError(f"evidence cannot be recomputed: {e!r}") from e
    route = {"manifest_hash": manifest_hash}
    if commitment_hash is not None:
        route["commitment_hash"] = commitment_hash
    body = {
        "v": VERSION_V2,
        "pid": payment_id,
        "checkout": checkout_digest,
        "route": route,
        "hops": [h.body(v) for h, (v, _) in zip(hops, vals)],
        "route_value": prob_str(route_value),
        "adversary": adversary,
        "correlation": correlation_model,
        "confidence": prob_str(1.0 - sum(d for _, d in vals)),
        "environment": environment,
        "atlas_version": atlas_version,
        "datasets": dict(sorted(datasets.items())),
        "mode": mode,
        "hold_ms": ms(hold_s),
        "iat": issued_at,
        "exp": issued_at + ttl_s,
        "signer": key.kid,
        "status": status.to_json(),
    }
    if ext is not None:
        body["ext"] = dict(ext)
    try:
        _check_structure_v2(body)
    except _Reject as e:
        raise ValueError(f"certificate body not valid: {e}") from e
    for hop in body["hops"]:
        why = _pooling_reason(hop["i"], hop["evidence"], list(body["datasets"].values()))
        if why:
            raise ValueError(f"certificate body not valid: {why}")
    return ReversibilityCertificate(body, b64u(key.sign(canonical(body))))


@dataclass
class HopClaimV3(HopClaimV2):
    """A v2 hop claim bound to the context its evidence was collected under (None for a hop with no effective
    control, which has no evidence to bind)."""

    context: Optional[ctxmod.EvidenceContext] = None

    def body(self, value: float) -> Dict:
        out = super().body(value)
        if self.context is not None:
            out["context"] = self.context.body()
            out["evidence"] = {**self.evidence, "context_hash": self.context.hash()}
        else:
            out["context"] = None
        return out


def issue_v3(key: KeyPair, *, payment_id: str, checkout_digest: str, manifest_hash: str,
             hops: Sequence[HopClaimV3], adversary: str, correlation_model: str, environment: str,
             atlas_version: str, datasets: Mapping[str, str], mode: str, hold_s: Optional[float],
             issued_at: int, status: StatusRef, sampling_plan: str, commitment_hash: Optional[str] = None,
             ttl_s: int = 3600, ext: Optional[Mapping] = None) -> ReversibilityCertificate:
    """Sign a ``meridian-r/3`` certificate: ``issue_v2`` with each hop's evidence bound to its context and the
    sampling plan named. Refuses what ``verify`` would reject for a structural, pooling or context reason, so a
    certificate whose hop disagrees with its context is never signed."""
    if not all(isinstance(h, HopClaimV3) for h in hops):
        raise ValueError("hops must be HopClaimV3")
    try:
        vals = [hop_value(h) for h in hops]
        route_value = _route_value([v for v, _ in vals], adversary)
    except (KeyError, TypeError, ValueError, ArithmeticError) as e:
        raise ValueError(f"evidence cannot be recomputed: {e!r}") from e
    route = {"manifest_hash": manifest_hash}
    if commitment_hash is not None:
        route["commitment_hash"] = commitment_hash
    body = {
        "v": VERSION_V3,
        "pid": payment_id,
        "checkout": checkout_digest,
        "route": route,
        "hops": [h.body(v) for h, (v, _) in zip(hops, vals)],
        "route_value": prob_str(route_value),
        "adversary": adversary,
        "correlation": correlation_model,
        "confidence": prob_str(1.0 - sum(d for _, d in vals)),
        "environment": environment,
        "atlas_version": atlas_version,
        "datasets": dict(sorted(datasets.items())),
        "mode": mode,
        "hold_ms": ms(hold_s),
        "iat": issued_at,
        "exp": issued_at + ttl_s,
        "signer": key.kid,
        "status": status.to_json(),
        "sampling_plan": sampling_plan,
    }
    if ext is not None:
        body["ext"] = dict(ext)
    try:
        _check_structure(body, VERSION_V3)
    except _Reject as e:
        raise ValueError(f"certificate body not valid: {e}") from e
    for hop in body["hops"]:
        why = _pooling_reason(hop["i"], hop["evidence"], list(body["datasets"].values()))
        if why:
            raise ValueError(f"certificate body not valid: {why}")
    bad = _context_reasons(body)
    if bad:
        raise ValueError(f"certificate body not valid: {bad[0]}")
    return ReversibilityCertificate(body, b64u(key.sign(canonical(body))))


def _context_reasons(b: Mapping) -> List[str]:
    """Reasons a v3 body's hops are not bound to their contexts: the recomputed hash differs from the evidence's, or a
    hop field disagrees with its context."""
    out: List[str] = []
    for hop in b["hops"]:
        if hop["context"] is None:
            continue
        ctx = ctxmod.EvidenceContext.from_body(hop["context"])
        if hop["evidence"].get("context_hash") != ctx.hash():
            out.append(f"context-hash-mismatch:{hop['i']}")
        out += [f"context-field-conflict:{hop['i']}:{k}" for k in ctxmod.conflicts(ctx, hop, b)]
    return out


def _execution_reasons(b: Mapping, execution: Mapping[int, ctxmod.ExecutionPolicy]) -> List[str]:
    out: List[str] = []
    for hop in b["hops"]:
        if hop["context"] is None:
            continue
        pol = execution.get(hop["i"])
        if pol is None:
            out.append(f"execution-unspecified:{hop['i']}")
            continue
        ctx = ctxmod.EvidenceContext.from_body(hop["context"])
        out += [f"context-incompatible:{hop['i']}:{r}" for r in ctxmod.check_execution(ctx, pol)]
    return out


def _check_status(status: Mapping, snapshot: Optional[StatusSnapshot], issuers: Mapping[str, PublicKey], now: int,
                  allow_unchecked: bool, max_age_s: Optional[int], reasons: List[str], warnings: List[str]) -> None:
    if snapshot is None:
        (warnings if allow_unchecked else reasons).append("status-unchecked")
        return
    if snapshot.list_id != status["list"]:
        reasons.append("status-snapshot-mismatch")
        return
    pk = issuers.get(snapshot.issuer_kid)
    if pk is None:
        reasons.append("status-snapshot-untrusted")
        return
    if not snapshot.verify(pk):
        reasons.append("status-snapshot-bad-signature")
        return
    if snapshot.revoked(status["idx"]):
        reasons.append("revoked")      # revoked stays revoked however old the snapshot is
    if snapshot.issued_at > now:
        reasons.append("status-snapshot-future")
    elif max_age_s is not None and not snapshot_age_ok(snapshot, now, max_age_s):
        reasons.append("status-snapshot-stale")


def _verify_v2(b: Mapping, issuers: Mapping[str, PublicKey], route_hash: str, now: int,
               data: Optional[Mapping[str, bytes]], commitment_hash: Optional[str],
               snapshot: Optional[StatusSnapshot], allow_status_unchecked: bool, max_snapshot_age_s: Optional[int],
               environments: Optional[Sequence[str]], version: str = VERSION_V2,
               execution: Optional[Mapping[int, ctxmod.ExecutionPolicy]] = None) -> Verification:
    try:
        _check_structure(b, version)
    except _Reject as e:
        return Verification(False, [str(e)])
    reasons: List[str] = []
    warnings: List[str] = []
    route = b["route"]
    if route["manifest_hash"] != route_hash:
        reasons.append("route-mismatch")
    if commitment_hash is not None:
        if route.get("commitment_hash") != commitment_hash:
            reasons.append("commitment-mismatch")
    elif "commitment_hash" in route:
        warnings.append("commitment-unchecked")
    if not (b["iat"] <= now <= b["exp"]):
        reasons.append("expired")
    if environments is not None and b["environment"] not in environments:
        reasons.append("environment-not-accepted")
    if b["environment"] != "production":
        warnings.append(f"environment:{b['environment']}")
    if data is not None:
        for name, h in b["datasets"].items():
            if name not in data:
                reasons.append(f"dataset-missing:{name}")
            elif dataset_hash(data[name]) != h:
                reasons.append(f"dataset-hash:{name}")
    vals, deltas = [], []
    dataset_hashes = list(b["datasets"].values())
    for hop in b["hops"]:
        i = hop["i"]
        v, d = 0.0, 0.0
        if _effective(hop):
            try:
                v, d = evidence_value(hop["evidence"])
                if not (isfinite(v) and isfinite(d)):
                    raise ValueError("non-finite evidence value")
            except Exception:
                reasons.append(f"evidence-error:{i}")
                continue
        why = _pooling_reason(i, hop["evidence"], dataset_hashes)
        if why:
            reasons.append(why)
        if Decimal(hop["value"]) > Decimal(prob_str(v)):
            reasons.append(f"value-overstated:{i}")
        vals.append(v)
        deltas.append(d)
    try:
        if Decimal(b["route_value"]) > Decimal(prob_str(_route_value(vals, b["adversary"]))):
            reasons.append("route-value-overstated")
    except ValueError:
        reasons.append("adversary")
    if Decimal(b["confidence"]) > Decimal(prob_str(1.0 - sum(deltas))):
        reasons.append("confidence-overstated")
    if version == VERSION_V3:
        reasons += _context_reasons(b)
        if execution is not None:
            reasons += _execution_reasons(b, execution)
    _check_status(b["status"], snapshot, issuers, now, allow_status_unchecked, max_snapshot_age_s, reasons, warnings)
    return Verification(not reasons, reasons, warnings)


def snapshot_to_json(snap: StatusSnapshot) -> Dict:
    """Wire form of a signed status snapshot: ``StatusSnapshot.body()`` plus the base64url signature."""
    return {**snap.body(), "sig": b64u(snap.sig)}


def snapshot_from_json(obj: Mapping) -> StatusSnapshot:
    """Inverse of ``snapshot_to_json``; raises ValueError on a malformed or oversized snapshot. The
    signature is not checked here (``verify`` does)."""
    try:
        d = zlib.decompressobj()
        bits = d.decompress(unb64u(obj["bits"]), MAX_SNAPSHOT_BYTES)
        if d.unconsumed_tail or not d.eof:
            raise ValueError("status list too large or truncated")
        if not _is_int(obj["iat"]) or not isinstance(obj["list"], str) or not isinstance(obj["iss"], str):
            raise ValueError("bad field type")
        return StatusSnapshot(obj["list"], obj["iat"], bits, obj["iss"], unb64u(obj["sig"]))
    except (KeyError, TypeError, zlib.error) as e:
        raise ValueError(f"malformed status snapshot: {e!r}") from e


# ------------------------------------------------------- protocol bindings (AP2, x402, ACP)

@dataclass(frozen=True)
class ReversibilityPolicy:
    """What a payer, credential provider or agent requires of a v2 certificate: the lowest acceptable
    route value, how stale a status snapshot may be, whether an unchecked status is tolerated, and the
    accepted measurement environments (None: any, with a warning for non-production)."""
    min_route_value: float = 0.99
    allow_status_unchecked: bool = False
    max_snapshot_age_s: Optional[int] = 3600
    environments: Optional[Tuple[str, ...]] = None

    def __post_init__(self) -> None:
        if not (isinstance(self.min_route_value, (int, float)) and 0.0 <= self.min_route_value <= 1.0):
            raise ValueError("min_route_value must be in [0, 1]")


def certificate_hash(cert: ReversibilityCertificate) -> str:
    """SHA-256 (hex) of the canonical envelope ``{"body", "sig"}``."""
    return hashlib.sha256(canonical(cert.to_json())).hexdigest()


def binding(cert: ReversibilityCertificate, url: Optional[str] = None, embed: bool = True) -> Dict:
    """The object carried in a protocol field: the certificate hash always, the certificate itself when
    ``embed``, and the URL it can be fetched from when given (required when not embedded)."""
    if cert.body.get("v") != VERSION_V2:
        raise ValueError("only meridian-r/2 certificates are carried in protocol bindings")
    if url is not None and not (isinstance(url, str) and url.startswith("https://")):
        raise ValueError("url must be an https URL")
    if not embed and url is None:
        raise ValueError("a certificate that is not embedded needs a url")
    out: Dict = {"version": VERSION_V2, "certificate_hash": certificate_hash(cert)}
    if url is not None:
        out["url"] = url
    if embed:
        out["certificate"] = cert.to_json()
    return out


def check_binding(obj, issuers: Mapping[str, PublicKey], route_hash: str, now: int, policy: ReversibilityPolicy, *,
                  commitment_hash: Optional[str] = None, checkout_digest: Optional[str] = None,
                  snapshot: Optional[StatusSnapshot] = None, resolve: Optional[Callable[[str], Mapping]] = None,
                  data: Optional[Mapping[str, bytes]] = None) -> Verification:
    """Verify a carried certificate against ``policy``. The certificate is the embedded one, else
    ``resolve(url)`` (the library never fetches; the caller supplies the fetcher). ``checkout_digest``
    binds the certificate to the protocol's checkout object when the protocol has a digest for it.
    Reasons beyond ``verify``'s: ``binding-malformed``, ``certificate-unavailable``,
    ``certificate-hash-mismatch``, ``checkout-mismatch``, ``route-value-below-policy``."""
    try:
        if not isinstance(obj, dict) or set(obj) - {"version", "certificate", "certificate_hash", "url"}:
            raise ValueError("fields")
        if obj.get("version") != VERSION_V2 or ("certificate" not in obj and "certificate_hash" not in obj):
            raise ValueError("version or content")
        if "certificate_hash" in obj and not _HEX64.match(str(obj["certificate_hash"])):
            raise ValueError("hash")
        raw = obj.get("certificate")
        if raw is None and "url" in obj and resolve is not None:
            raw = resolve(obj["url"])
        if raw is None:
            return Verification(False, ["certificate-unavailable"])
        cert = ReversibilityCertificate.from_json(raw)
    except (ValueError, KeyError, TypeError):
        return Verification(False, ["binding-malformed"])
    if "certificate_hash" in obj and certificate_hash(cert) != obj["certificate_hash"]:
        return Verification(False, ["certificate-hash-mismatch"])
    v = verify(cert, issuers, route_hash, now, data, commitment_hash=commitment_hash, snapshot=snapshot,
               allow_status_unchecked=policy.allow_status_unchecked, max_snapshot_age_s=policy.max_snapshot_age_s,
               environments=policy.environments)
    reasons = list(v.reasons)
    if "bad-signature" in reasons or "unknown-signer" in reasons or v.reasons[:1] == ["version"]:
        return Verification(False, reasons, v.warnings)
    if checkout_digest is not None and cert.body.get("checkout") != checkout_digest:
        reasons.append("checkout-mismatch")
    try:
        low = Decimal(cert.body["route_value"]) < Decimal(repr(float(policy.min_route_value)))
    except (KeyError, ArithmeticError, TypeError, ValueError):
        low = True
    if low:
        reasons.append("route-value-below-policy")
    return Verification(not reasons, reasons, v.warnings)
