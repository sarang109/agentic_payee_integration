"""Operations behind the ``meridian-r`` command line and its MCP tools (Paper 2, MERIDIAN-R).

Pure functions: they take parsed objects, read the files they are pointed at, and return plain dicts that
``json.dumps`` accepts. They print nothing, open no network connection and import no optional dependency;
``cli.py`` and ``mcp_server.py`` only parse arguments and format what these return. Bad input raises ``ValueError``
with a message that says what to change.

    atlas_show      what can be undone on a rail, how and until when (the Atlas, ``config/atlas.yaml``)
    plan            per deviable hop: action, hold, certified value, or REJECT with a reason (Lemma F, T3, Prop. E)
    certify         the same plan, then a signed ``meridian-r/2`` certificate when it is a PLAN
    verify          recompute a certificate against a route manifest (``certificate.verify``)
    certify_from_logs  a certified lower bound from the operator's own CSV log, counting final states only
    budget          clean outcomes needed for a target (Prop. E)
    undo_status     what the signed undo outcomes of one payment say (``respond.py`` records)

Evidence enters as counts of clean outcomes at finality: a mapping ``{action: {"successes": k, "n": n}}``, a JSON file
holding one, or a directory of CSV files in the layout of ``results/paper2/raw`` (``stripe_<action>.csv``, or
``<action>.csv``; the payout hold is read from the ``manual_hold`` arm of ``stripe_route.csv``). A row counts as a
success when its *final* state is a success state of the action (the first report is never counted; Lemma F), or, for
files without a final-state column, when its ``ok`` column is true. Rows without a recognised final state count as
failures to be certified against, never as successes. Only evidence for the hop's control action is counted: a
declared fallback is recorded but its value is not added, because a certificate carries one evidence block per hop
(Lemma F (ii); count the action together with its fallback end to end if you want the fallback credited).

Test-mode evidence certifies the sandbox, not production rails; ``certify`` records the environment it is told.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import time
from datetime import datetime, timezone
from dataclasses import asdict, dataclass, replace
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

import numpy as np
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519

from ..core.canon import b64u, unb64u
from ..core.decision_log import DecisionLog
from ..core.edges import StatusRef
from ..core.keys import ED25519, KeyPair, PublicKey
from ..core.status import StatusSnapshot
from . import certificate as RC
from . import certify as C
from .actions import ACTION_NAMES, Action, load_catalogue
from .atlas import RAILS, Atlas, render_markdown, short, unilateral_label
from .escrow import mc_catch
from .manifest import CONTROL_ACTIONS, ManifestHop, RouteManifest
from .rails import load_profiles
from .respond import verify_outcome
from .routeplan import ADAPTIVE_WITHIN_HOP
from .scheduler2 import (ANYTIME, CLOPPER_PEARSON, CONTROL_LIMITED, EVIDENCE_LIMITED, HOLD_TOO_SHORT, UNSAFE_HOLD,
                         ActionEvidence, ManifestPlan, plan_manifest)
from .window import Sampler, constant, empirical

ANYTIME_ALPHA = 100.0                  # registered mixing parameter of the anytime-valid bound (E-R11)
TIMING_DRAWS, TIMING_SEED = 50_000, 20261012   # Monte Carlo timing: the E-R2 setting; seed + f per hop
STATUS_LIST_UNMANAGED = "urn:meridian-r:status:unmanaged"
ROUTE_FILE, HOLD_ARM = "stripe_route.csv", "manual_hold"

REASONS = {
    CONTROL_LIMITED: "the verifier has no unilateral control that works in time on a deviable hop (no control, too "
                     "few observers, an action the Atlas lists as not unilateral, or a timing cap no hold removes)",
    EVIDENCE_LIMITED: "a control exists but the certified success bound is below the target: more clean outcomes "
                      "are needed, not a longer hold",
    UNSAFE_HOLD: "the declared hold ends before the first action can be final, so funds would be released on a "
                 "provisional success",
    HOLD_TOO_SHORT: "the declared hold is safe but too short to reach the target; a longer hold does",
}

Evidence = Union[None, str, "os.PathLike[str]", Mapping[str, Any]]
ManifestLike = Union[RouteManifest, Mapping[str, Any], str]


def _json_safe(x: Any) -> Any:
    return json.loads(json.dumps(x, default=lambda o: o.item() if isinstance(o, np.generic) else str(o)))


def _count(x: Any, what: str) -> int:
    if isinstance(x, bool) or not isinstance(x, int) or x < 0:
        raise ValueError(f"{what} must be a non-negative integer, got {x!r}")
    return x


def _probability(x: Any, what: str) -> float:
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not 0.0 < x < 1.0:
        raise ValueError(f"{what} must be a number strictly between 0 and 1, got {x!r}")
    return float(x)


def as_manifest(m: ManifestLike) -> RouteManifest:
    """A manifest from a ``RouteManifest``, a mapping (parsed JSON) or YAML/JSON text. Never a file path."""
    if isinstance(m, RouteManifest):
        return m
    if isinstance(m, Mapping):
        return RouteManifest.from_dict(m)
    if isinstance(m, str):
        return RouteManifest.loads(m)
    raise ValueError("route must be a route manifest object or its YAML or JSON text")


# ------------------------------------------------------------------------------------------------- atlas

def _sources(cell: Mapping) -> List[str]:
    out = []
    for s in cell.get("source") or []:
        if s.get("url"):
            out.append(f"{s['url']} (read {s.get('read')})")
        elif s.get("derived"):
            out.append(str(s["derived"]))
        elif s.get("path"):
            out.append(str(s["path"]))
    return out


def atlas_show(rail: Optional[str] = None) -> Dict[str, Any]:
    """The Atlas for one rail, or the rail-by-action matrix of every rail when ``rail`` is None."""
    atlas = Atlas.load()
    known = [r for r in RAILS if r in atlas.cells]
    if rail is not None and rail not in known:
        raise ValueError(f"unknown rail {rail!r}; the Atlas has {', '.join(known)}")
    rails: Dict[str, Any] = {}
    for r in [rail] if rail else known:
        rails[r] = {a: {"unilateral": unilateral_label(c["unilateral"]) if c.get("unilateral") is not None else None,
                        "provenance": c.get("provenance"), "summary": short(c),
                        "window_s": c.get("window_s"), "latency": c.get("latency"), "success": c.get("success"),
                        "finality_horizon": c.get("finality_horizon"), "failure_modes": c.get("failure_modes"),
                        "fallback": c.get("fallback"), "sources": _sources(c)}
                    for a in ACTION_NAMES for c in [atlas.cell(r, a)] if c is not None}
    return _json_safe({"atlas_version": atlas.version, "cells_by_provenance": atlas.counts(), "rail": rail,
                       "rails": rails, "markdown": None if rail else render_markdown(atlas),
                       "legend": "unilateral: yes, no or conditional; provenance: measured, documented, assumed or "
                                 "unknown. Test-mode trials certify the sandbox, not production."})


# ------------------------------------------------------------------------------------------------- evidence

@dataclass(frozen=True)
class _Raw:
    """Counts of clean outcomes at finality of one action, with where they came from."""

    successes: int
    n: int
    latencies: Tuple[float, ...] = ()
    latency_s: Optional[float] = None
    horizon_s: Optional[float] = None
    file: Optional[str] = None
    sha256: Optional[str] = None
    unresolved: int = 0
    reported_success_not_final: int = 0
    unrecognised: Tuple[Tuple[str, int], ...] = ()

    def summary(self) -> Dict[str, Any]:
        return {"successes": self.successes, "n": self.n, "source": self.file or "counts", "sha256": self.sha256}


def _sha256_file(path: str) -> str:
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def _read_csv(path: str) -> Tuple[List[str], List[Dict[str, str]]]:
    try:
        with open(path, newline="", encoding="utf-8-sig") as fh:
            reader = csv.DictReader(fh)
            rows = list(reader)
            return list(reader.fieldnames or []), rows
    except (OSError, UnicodeDecodeError, csv.Error) as e:
        raise ValueError(f"cannot read {path}: {e}") from e


def _state_machine(name: str, catalogue: Mapping[Tuple[str, str], Action], rail: Optional[str] = None
                   ) -> Optional[Action]:
    """The action's state machine on ``rail`` if the Atlas has one there, else on any rail that has one."""
    a = catalogue.get((rail, name)) if rail else None
    if a is not None and a.success_states:
        return a
    return next((x for (_, n), x in catalogue.items() if n == name and x.success_states), None)


def _truthy(v: Optional[str]) -> bool:
    return (v or "").strip().lower() in ("true", "1")


def _float(v: Optional[str]) -> Optional[float]:
    try:
        x = float(v) if v not in (None, "") else None
    except ValueError:
        return None
    return x if x is not None and np.isfinite(x) else None


def _count_final(rows: Sequence[Mapping[str, str]], action: Action, final_col: str, first_col: Optional[str]
                 ) -> _Raw:
    """Success = the row's final state is a success state of ``action``. The first report is read only to count
    how often it said success while the final state did not."""
    ok = fail = unresolved = overstated = 0
    lat: List[float] = []
    odd: Dict[str, int] = {}
    known = set(action.provisional_states) | set(action.final_states)
    for r in rows:
        final = (r.get(final_col) or "").strip()
        first = (r.get(first_col) or "").strip() if first_col else ""
        if final in action.success_states:
            ok += 1
            x = _float(r.get("latency_s"))
            if x is not None:
                lat.append(x)
        elif final in action.final_states:
            fail += 1
        else:
            unresolved += 1
            if final not in known:
                odd[final or "(empty)"] = odd.get(final or "(empty)", 0) + 1
        if first in action.success_states and final not in action.success_states:
            overstated += 1
    return _Raw(ok, ok + fail + unresolved, tuple(lat), unresolved=unresolved, reported_success_not_final=overstated,
                unrecognised=tuple(sorted(odd.items())))


def _count_ok(rows: Sequence[Mapping[str, str]], ok_of, latency_col: str) -> _Raw:
    ok = [r for r in rows if ok_of(r)]
    lat = [x for x in (_float(r.get(latency_col)) for r in ok) if x is not None]
    return _Raw(len(ok), len(rows), tuple(lat))


def _file_evidence(path: str, action: str, rail: Optional[str], catalogue: Mapping[Tuple[str, str], Action]) -> _Raw:
    cols, rows = _read_csv(path)
    if not rows:
        raise ValueError(f"{path}: no rows")
    sm = _state_machine(action, catalogue, rail)
    if "final_state" in cols and sm is not None:
        raw = _count_final(rows, sm, "final_state", "first_state" if "first_state" in cols else None)
    elif "ok" in cols:
        raw = _count_ok(rows, lambda r: _truthy(r.get("ok")), "latency_s")
    else:
        raise ValueError(f"{path}: needs a final_state column (with a state machine for {action}) or an ok column")
    return replace(raw, file=os.path.basename(path), sha256=_sha256_file(path))


def _dir_evidence(path: str, actions: Sequence[str], catalogue: Mapping[Tuple[str, str], Action],
                  rails: Mapping[str, Optional[str]]) -> Dict[str, _Raw]:
    out: Dict[str, _Raw] = {}
    for a in actions:
        if a == "payout_hold" and os.path.exists(os.path.join(path, ROUTE_FILE)):
            f = os.path.join(path, ROUTE_FILE)
            cols, rows = _read_csv(f)
            if not {"arm", "reversal"} <= set(cols):
                raise ValueError(f"{f}: needs arm and reversal columns")
            rows = [r for r in rows if r.get("arm") == HOLD_ARM]
            if not rows:
                raise ValueError(f"{f}: no rows in the {HOLD_ARM} arm")
            out[a] = replace(_count_ok(rows, lambda r: (r.get("reversal") or "").strip() == "ok", "reversal_latency_s"),
                             file=ROUTE_FILE, sha256=_sha256_file(f))
            continue
        for name in (f"stripe_{a}.csv", f"{a}.csv"):
            f = os.path.join(path, name)
            if os.path.exists(f):
                out[a] = _file_evidence(f, a, rails.get(a), catalogue)
                break
    return out


def _counts_entry(action: str, v: Any) -> _Raw:
    if isinstance(v, (tuple, list)) and len(v) == 2:
        v = {"successes": v[0], "n": v[1]}
    if not isinstance(v, Mapping):
        raise ValueError(f"evidence for {action}: expected {{'successes': k, 'n': n}}, got {v!r}")
    extra = sorted(set(v) - {"successes", "n", "latency_s", "horizon_s"})
    if extra or "successes" not in v or "n" not in v:
        raise ValueError(f"evidence for {action}: fields are successes, n and optionally latency_s, horizon_s "
                         f"(got {', '.join(sorted(v))})")
    k, n = _count(v["successes"], f"{action} successes"), _count(v["n"], f"{action} n")
    if k > n:
        raise ValueError(f"evidence for {action}: successes {k} exceed n {n}")
    opt = {}
    for key in ("latency_s", "horizon_s"):
        if v.get(key) is not None:
            x = v[key]
            if isinstance(x, bool) or not isinstance(x, (int, float)) or not np.isfinite(x) or x < 0:
                raise ValueError(f"evidence for {action}: {key} must be a non-negative number")
            opt[key] = float(x)
    return _Raw(k, n, **opt)


def load_evidence(evidence: Evidence, manifest: RouteManifest,
                  catalogue: Optional[Mapping[Tuple[str, str], Action]] = None) -> Dict[str, _Raw]:
    """Evidence for the control action of every deviable hop of ``manifest``: from a mapping of counts, a JSON file
    of counts, or a directory of CSV files. An action without evidence is left out (the plan says so)."""
    cat = load_catalogue() if catalogue is None else catalogue
    hops = [h for h in manifest.hops if h.deviable and h.control is not None]
    needed = sorted({h.control.action for h in hops})
    rails = {h.control.action: h.rail for h in hops}
    if evidence is None:
        return {}
    if isinstance(evidence, (str, os.PathLike)):
        p = os.fspath(evidence)
        if os.path.isdir(p):
            return _dir_evidence(p, needed, cat, rails)
        if not os.path.isfile(p):
            raise ValueError(f"evidence {p!r} is neither a directory nor a file")
        try:
            with open(p, encoding="utf-8") as fh:
                evidence = json.load(fh)
        except (OSError, json.JSONDecodeError) as e:
            raise ValueError(f"evidence file {p!r} is not valid JSON: {e}") from e
    if not isinstance(evidence, Mapping):
        raise ValueError("evidence must be a directory, a JSON file of counts or a mapping of counts")
    for k in evidence:
        if k not in CONTROL_ACTIONS:
            raise ValueError(f"evidence key {k!r} is not an action ({', '.join(CONTROL_ACTIONS)})")
    return {a: _counts_entry(a, v) for a, v in evidence.items() if a in needed}


# ------------------------------------------------------------------------------------------------- planning

def _method(anytime: bool) -> str:
    return ANYTIME if anytime else CLOPPER_PEARSON


def _action_evidence(raw: Mapping[str, _Raw], manifest: RouteManifest, delta: float, anytime: bool, alpha: float
                     ) -> Dict[str, ActionEvidence]:
    """Evidence for the control action of every controlled deviable hop (an action without outcomes gets none, so
    the plan says how many it needs at the same per-hop confidence)."""
    per_hop = delta / max(1, sum(1 for h in manifest.hops if h.deviable))
    out = {}
    for h in manifest.hops:
        if h.deviable and h.control is not None:
            r = raw.get(h.control.action) or _Raw(0, 0)
            out[h.control.action] = ActionEvidence(r.successes, r.n, _method(anytime), per_hop, alpha, r.horizon_s,
                                                   r.latency_s)
    return out


def _action_latency(hop: ManifestHop, raw: Optional[_Raw], atlas: Atlas) -> Tuple[Sampler, str]:
    a = hop.control.action
    if raw is not None and raw.latencies:
        return empirical(raw.latencies), f"{a} latency: {len(raw.latencies)} measured successes"
    if raw is not None and raw.latency_s is not None:
        return constant(raw.latency_s), f"{a} latency: {raw.latency_s} s given with the evidence"
    cell = atlas.cell(hop.rail, a) or {}
    p90 = (cell.get("latency") or {}).get("p90_s")
    if p90 is not None:
        return constant(p90), f"{a} latency: {p90:.3g} s, the Atlas p90 for {hop.rail} (assumed constant)"
    return constant(0.0), f"{a} latency: unknown, taken as 0 s (optimistic; give latency_s with the evidence)"


def _timing(hop: ManifestHop, d_a: Sampler, observer_latency_s: Mapping[str, float]):
    prof = load_profiles()[hop.rail]
    by_name = {o.name: o.latency for o in prof.observers}
    by_name.update({k: constant(v) for k, v in observer_latency_s.items()})
    missing = [o.name for o in hop.observers if o.name not in by_name]
    if missing:
        raise ValueError(f"hop {hop.index}: no latency for observer(s) {', '.join(missing)}: they are not in the "
                         f"{hop.rail} profile of config/rails.yaml ({', '.join(sorted(by_name))}); give each a "
                         "measured latency in seconds (--observer-latency NAME=SECONDS)")
    return mc_catch([by_name[o.name] for o in hop.observers], hop.f, prof.decision, d_a, 1.0, TIMING_DRAWS,
                    TIMING_SEED + hop.f)


def _observer_latencies(x: Optional[Mapping[str, float]]) -> Dict[str, float]:
    out = {}
    for k, v in (x or {}).items():
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not np.isfinite(v) or v < 0:
            raise ValueError(f"observer latency for {k!r} must be a non-negative number of seconds")
        out[str(k)] = float(v)
    return out


def _plan(manifest: RouteManifest, amount: Optional[Union[int, float, str]], target: float, evidence: Evidence,
          delta: float, anytime: bool, alpha: float, observer_latency_s: Optional[Mapping[str, float]]
          ) -> Tuple[ManifestPlan, Dict[str, _Raw], List[str]]:
    _probability(target, "target")
    _probability(delta, "delta")
    if not (isinstance(alpha, (int, float)) and alpha > 0):
        raise ValueError("alpha must be positive")
    obs_lat = _observer_latencies(observer_latency_s)
    cat, atlas = load_catalogue(), Atlas.load()
    raw = load_evidence(evidence, manifest, cat)
    notes: List[str] = ["timing: observers named in config/rails.yaml use its modelled latencies (assumed, not "
                        "measured); decision latency likewise"]
    if amount is not None:
        try:
            minor = int(round(float(amount) * 100))
        except (TypeError, ValueError) as e:
            raise ValueError(f"amount must be a number in major currency units, got {amount!r}") from e
        if minor <= 0:
            raise ValueError("amount must be positive")
        priced = replace(manifest, amount=minor)
    else:
        priced = manifest

    def timing(hop: ManifestHop):
        d_a, note = _action_latency(hop, raw.get(hop.control.action), atlas)
        notes.append(f"hop {hop.index} {note}")
        return _timing(hop, d_a, obs_lat)

    plan = plan_manifest(priced, _action_evidence(raw, manifest, delta, anytime, alpha), target, timing=timing,
                         catalogue=cat)
    return plan, raw, notes


def _plan_dict(plan: ManifestPlan, manifest: RouteManifest, raw: Mapping[str, _Raw], notes: Sequence[str],
               method: str, delta: float) -> Dict[str, Any]:
    d = plan.to_dict()
    d["manifest_hash"] = manifest.manifest_hash()
    for h in d["hops"]:
        mh = manifest.hops[h["index"]]
        h.update({"src": mh.src, "dst": mh.dst, "rail": mh.rail})
    d.update({"payment_id": manifest.payment_id, "amount_minor": manifest.amount, "currency": manifest.currency,
              "ok": plan.mode == "PLAN", "reason_text": REASONS.get(plan.reason, ""), "method": method,
              "delta": delta, "evidence": {a: r.summary() for a, r in raw.items()},
              "notes": list(notes) + ["a declared fallback is recorded but its evidence is not counted"]})
    return _json_safe(d)


def plan(manifest: ManifestLike, amount: Optional[Union[int, float, str]] = None, target: float = 0.99,
         evidence: Evidence = None, *, delta: float = 0.05, anytime: bool = False, alpha: float = ANYTIME_ALPHA,
         observer_latency_s: Optional[Mapping[str, float]] = None) -> Dict[str, Any]:
    """Plan every deviable hop of ``manifest`` for a certified route value >= ``target``.

    ``amount`` (major currency units, two decimals) only sets the amount at risk in the hold's cost term; the
    manifest hash in the result is always the manifest's own. ``delta`` is the total confidence budget, split evenly
    over the deviable hops. ``anytime`` certifies with the anytime-valid bound (T6) instead of Clopper-Pearson.
    ``observer_latency_s`` gives a latency for observers that are not in ``config/rails.yaml``. The result's ``mode``
    is PLAN or REJECT; a REJECT carries ``reason`` (control-limited, evidence-limited, unsafe-hold or
    hold-too-short) and, per hop, ``detail`` and ``more_outcomes``."""
    m = as_manifest(manifest)
    p, raw, notes = _plan(m, amount, target, evidence, delta, anytime, alpha, observer_latency_s)
    return _plan_dict(p, m, raw, notes, _method(anytime), delta)


# ------------------------------------------------------------------------------------------------- keys

@dataclass(frozen=True)
class SigningKey:
    key: KeyPair
    source: str          # what to tell the operator about where the key came from
    ephemeral: bool


def signing_key(path: Optional[str] = None, ephemeral_test_key: bool = False) -> SigningKey:
    """The certificate signing key: an Ed25519 private key in PEM (PKCS8) from ``path``, or, only on request, a
    fresh key that is used once and never saved. Nothing is generated unless ``ephemeral_test_key`` is set."""
    if path and ephemeral_test_key:
        raise ValueError("give a key file or --ephemeral-test-key, not both")
    if ephemeral_test_key:
        return SigningKey(KeyPair(ED25519), "ephemeral test key generated for this run and not saved; only the "
                          "issuer file written beside the certificate can verify it", True)
    if not path:
        raise ValueError("a signing key is required: pass --key FILE (an Ed25519 private key in PEM, for example "
                         "from `openssl genpkey -algorithm ed25519 -out key.pem`) or --ephemeral-test-key for a "
                         "throwaway test certificate")
    try:
        with open(path, "rb") as fh:
            sk = serialization.load_pem_private_key(fh.read(), password=None)
    except OSError as e:
        raise ValueError(f"cannot read key file {path!r}: {e.strerror}") from e
    except (ValueError, TypeError):
        raise ValueError(f"key file {path!r} is not an unencrypted PEM private key") from None
    if not isinstance(sk, ed25519.Ed25519PrivateKey):
        raise ValueError(f"key file {path!r} is not an Ed25519 key")
    return SigningKey(KeyPair(ED25519, sk), f"key file {path}", False)


def issuer_record(pk: PublicKey) -> Dict[str, str]:
    """The public key a verifier needs, in the form of ``docs/spec/vectors/keys.json``."""
    if pk.alg != ED25519:
        raise ValueError("only Ed25519 issuer keys are written")
    return {"alg": pk.alg, "kid": pk.kid, "x": b64u(pk.raw)}


def load_issuer(obj: Union[str, Mapping[str, Any]]) -> PublicKey:
    """A trusted issuer key from the JSON of ``issuer_record`` (a file path or a mapping)."""
    if isinstance(obj, str):
        try:
            with open(obj, encoding="utf-8") as fh:
                obj = json.load(fh)
        except OSError as e:
            raise ValueError(f"cannot read issuer file {obj!r}: {e.strerror}") from e
        except json.JSONDecodeError as e:
            raise ValueError(f"issuer file is not valid JSON: {e}") from e
    if not isinstance(obj, Mapping) or obj.get("alg") != ED25519 or not isinstance(obj.get("x"), str):
        raise ValueError('an issuer key is {"alg": "Ed25519", "kid": ..., "x": <base64url public key>}')
    try:
        pk = PublicKey(ED25519, unb64u(obj["x"]))
    except (ValueError, TypeError) as e:
        raise ValueError(f"issuer key x is not valid base64url: {e}") from e
    if len(pk.raw) != 32 or ("kid" in obj and obj["kid"] != pk.kid):
        raise ValueError("issuer key is malformed or its kid does not match its public key")
    return pk


# ------------------------------------------------------------------------------------------------- certify

def certify(manifest: ManifestLike, evidence: Evidence, key: SigningKey, *, target: float = 0.99,
            delta: float = 0.05, anytime: bool = False, alpha: float = ANYTIME_ALPHA,
            environment: str = "test-mode", checkout_digest: Optional[str] = None, ttl_s: int = 3600,
            status_list: str = STATUS_LIST_UNMANAGED, status_index: int = 0, now: Optional[int] = None,
            observer_latency_s: Optional[Mapping[str, float]] = None) -> Dict[str, Any]:
    """Plan ``manifest`` at ``target`` and, if every deviable hop is a PLAN, sign a ``meridian-r/2`` certificate.

    The result has ``issued`` False and the ``plan`` (with its reasons) when the plan is a REJECT; no certificate is
    made for a route that does not reach the target. ``environment`` says where the evidence was measured and must
    be ``production`` only for evidence measured on production rails; a throwaway key never signs a production
    certificate. ``checkout_digest`` defaults to the manifest hash."""
    m = as_manifest(manifest)
    if environment not in RC.ENVIRONMENTS:
        raise ValueError(f"environment must be one of {', '.join(RC.ENVIRONMENTS)}")
    if key.ephemeral and environment == "production":
        raise ValueError("an ephemeral test key cannot sign a production certificate")
    if isinstance(ttl_s, bool) or not isinstance(ttl_s, int) or ttl_s <= 0:
        raise ValueError("ttl_s must be a positive integer number of seconds")
    status_index = _count(status_index, "status_index")
    p, raw, notes = _plan(m, None, target, evidence, delta, anytime, alpha, observer_latency_s)
    pd = _plan_dict(p, m, raw, notes, _method(anytime), delta)
    if p.mode != "PLAN":
        return {"issued": False, "reason": p.reason, "plan": pd}
    atlas, cat = Atlas.load(), load_catalogue()
    per_hop = delta / max(1, len(p.hops))
    hops, datasets = [], {}
    for pos, hp in enumerate(p.hops):
        mh = m.hops[hp.index]
        r = raw[mh.control.action]
        c = C.certify_end_to_end(r.n, r.n - r.successes, per_hop) if not anytime else \
            RC.anytime_certified(r.successes, r.n, per_hop, alpha)
        if r.file:
            datasets[r.file] = r.sha256
        cat_action = cat.get((mh.rail, mh.control.action))
        hops.append(RC.HopClaimV2(
            pos, mh.src, mh.dst, mh.control.action, cat_action.window_s if cat_action else None,
            [(o.name, o.domain or f"unknown:{o.name}") for o in mh.observers], mh.f, True,
            RC.evidence_block(c, dataset=r.sha256), fallback=mh.control.fallback, finality_horizon_s=hp.horizon_s,
            hold_s=hp.hold_s))
    holds = [h.hold_s for h in hops if h.hold_s is not None]
    cert = RC.issue_v2(key.key, payment_id=m.payment_id, checkout_digest=checkout_digest or m.manifest_hash(),
                       manifest_hash=m.manifest_hash(), hops=hops, adversary=ADAPTIVE_WITHIN_HOP,
                       correlation_model="robust", environment=environment, atlas_version=atlas.version,
                       datasets=datasets, mode="PLAN", hold_s=max(holds) if holds else None,
                       issued_at=int(time.time()) if now is None else now, status=StatusRef(status_list, status_index),
                       commitment_hash=m.commitment_hash, ttl_s=ttl_s)
    warnings = [f"environment {environment}: evidence measured there certifies that environment only"]
    if key.ephemeral:
        warnings.append("signed with an ephemeral test key; not for production")
    if not datasets:
        warnings.append("evidence was given as counts, so no dataset hash is recorded")
    return _json_safe({"issued": True, "certificate": cert.to_json(), "certificate_hash": RC.certificate_hash(cert),
                       "route_value": cert.body["route_value"], "confidence": cert.body["confidence"],
                       "environment": environment, "expires": cert.body["exp"], "signer": cert.body["signer"],
                       "issuer": issuer_record(key.key.public), "key_source": key.source,
                       "manifest_hash": m.manifest_hash(), "plan": pd, "warnings": warnings})


# ------------------------------------------------------------------------------------------------- verify

def _certificate(c: Any) -> RC.ReversibilityCertificate:
    if isinstance(c, RC.ReversibilityCertificate):
        return c
    if isinstance(c, str):
        try:
            c = json.loads(c)
        except json.JSONDecodeError as e:
            raise ValueError(f"certificate is not valid JSON: {e}") from e
    if not isinstance(c, Mapping) or not isinstance(c.get("body"), Mapping) or not isinstance(c.get("sig"), str):
        raise ValueError('a certificate is a JSON object {"body": {...}, "sig": "..."}')
    return RC.ReversibilityCertificate.from_json(c)


def verify(cert: Any, manifest: ManifestLike, snapshot: Union[None, Mapping[str, Any], StatusSnapshot] = None, *,
           issuers: Mapping[str, PublicKey], now: Optional[int] = None, allow_status_unchecked: bool = False,
           data: Optional[Mapping[str, bytes]] = None, max_snapshot_age_s: Optional[int] = 3600,
           environments: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    """Verify ``cert`` against ``manifest`` with the issuer keys the caller trusts (never keys from the certificate).

    ``snapshot`` is the signed status snapshot (wire form, ``certificate.snapshot_to_json``); without one the status
    is unchecked, which is a reason unless ``allow_status_unchecked``. ``data`` maps dataset names to bytes to check
    their hashes. The result has ``ok``, ``reasons`` and ``warnings`` as in ``certificate.verify``."""
    c = _certificate(cert)
    m = as_manifest(manifest)
    if not issuers:
        raise ValueError("at least one trusted issuer key is needed")
    v1 = c.body.get("v") == RC.VERSION
    if v1 and m.commitment_hash is None:
        raise ValueError("a meridian-r/1 certificate binds to a Paper 1 route commitment hash, which this manifest "
                         "does not carry")
    snap = RC.snapshot_from_json(snapshot) if isinstance(snapshot, Mapping) else snapshot
    v = RC.verify(c, issuers, m.commitment_hash if v1 else m.manifest_hash(), int(time.time()) if now is None else now,
                  data, commitment_hash=None if v1 else m.commitment_hash, snapshot=snap,
                  allow_status_unchecked=allow_status_unchecked, max_snapshot_age_s=max_snapshot_age_s,
                  environments=environments)
    b = c.body
    hops = [{"i": h.get("i"), "action": h.get("action"), "value": h.get("value"),
             "method": (h.get("evidence") or {}).get("method"), "hold_ms": h.get("hold_ms")}
            for h in b.get("hops", []) if isinstance(h, dict)] if isinstance(b.get("hops"), list) else []
    return _json_safe({"ok": v.ok, "reasons": v.reasons, "warnings": v.warnings, "version": b.get("v"),
                       "payment_id": b.get("pid"), "route_value": b.get("route_value"),
                       "confidence": b.get("confidence"), "environment": b.get("environment"),
                       "issued_at": b.get("iat"), "expires": b.get("exp"), "signer": b.get("signer"),
                       "manifest_hash": m.manifest_hash(), "hops": hops})


def datasets_from_dir(cert: Any, directory: str) -> Dict[str, bytes]:
    """The files of ``directory`` that the certificate names as datasets (by plain file name), for ``verify``'s
    dataset hash check. A name that is missing from the directory is left out and verify reports it."""
    out = {}
    for name in _certificate(cert).body.get("datasets", {}):
        path = os.path.join(directory, name)
        if isinstance(name, str) and name == os.path.basename(name) and os.path.isfile(path):
            with open(path, "rb") as fh:
                out[name] = fh.read()
    return out


# ------------------------------------------------------------------------------------------------- operator logs

_CARD_NUMBER = re.compile(r"(?<![\d])(?:\d[ -]?){12,18}\d(?![\d])")
_EMAIL = re.compile(r"[^@\s,;]+@[^@\s,;]+\.[A-Za-z]{2,}")
MAX_STRATA = 30
MIN_STRATUM = 30
IMMATURE_WARNING = 0.10


def _luhn(digits: str) -> bool:
    total, flip = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if flip:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
        flip = not flip
    return total % 10 == 0


def _personal_data_columns(cols: Sequence[str], rows: Sequence[Mapping[str, str]], allowed: Sequence[str]
                           ) -> Dict[str, Dict[str, int]]:
    """Columns holding what looks like a card number (13 to 19 digits passing the Luhn check) or an email address,
    with the number of rows affected; never the values."""
    found: Dict[str, Dict[str, int]] = {}
    for c in cols:
        if c in allowed:
            continue
        pan = mail = 0
        for r in rows:
            v = r.get(c) or ""
            if _EMAIL.search(v):
                mail += 1
            if any(13 <= len(d) <= 19 and _luhn(d) for d in (re.sub(r"\D", "", m.group()) for m in
                                                               _CARD_NUMBER.finditer(v))):
                pan += 1
        if pan or mail:
            found[c] = {k: n for k, n in (("card_number_like", pan), ("email_like", mail)) if n}
    return found


def _epoch(value: Any, what: str) -> float:
    """Unix seconds from a number or an ISO 8601 time (a time without a zone is read as UTC)."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    text = str(value).strip()
    try:
        return float(text)
    except ValueError:
        pass
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as e:
        raise ValueError(f"{what}: {text!r} is not a Unix time or an ISO 8601 time") from e
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).timestamp()


def certify_from_logs(action: str, log_csv: str, anytime: bool = False, *, rail: str = "card", delta: float = 0.05,
                      alpha: float = ANYTIME_ALPHA, target: Optional[float] = None, outcome_column: str = "outcome",
                      final_column: str = "final_state", time_column: Optional[str] = None,
                      as_of: Optional[Union[float, str]] = None, horizon_s: Optional[float] = None,
                      by: Optional[str] = None, allow_columns: Sequence[str] = ()) -> Dict[str, Any]:
    """A certified lower bound on one action's success at finality from the operator's own CSV log.

    The file needs ``outcome_column`` (the first report) and ``final_column`` (the state once the action's finality
    horizon had passed). Only the final state is counted; the first report is used to report how often it said
    success and was wrong. The file is read locally and only its SHA-256 appears in the result. With ``target`` the
    result says whether the bound reaches it and, if not, how many further clean outcomes would.

    Maturity. A recent row has not had time to reach its final state. With ``time_column``, ``as_of`` and the
    action's finality horizon (``horizon_s``, else the Atlas value) only rows at least one horizon old are counted
    and the younger ones are reported as ``immature``; excluding by age is valid when age is unrelated to the
    outcome. Without them every row counts and a row without a recognised final state counts against the bound.

    Heterogeneity. With ``by`` (a column such as merchant or country) the log is also certified per stratum at
    delta / strata (all strata hold together), with Fisher's or the Freeman-Halton exact test of equal success
    rates. The overall bound describes the pooled population only; where strata differ, plan per stratum.

    Data minimisation. A log with card-number-like or email-like values is refused before anything is computed,
    naming the columns but never the values. ``allow_columns`` lists columns you have checked hold only identifiers
    that merely look like card numbers; they are skipped and listed in the result."""
    if action not in ACTION_NAMES:
        raise ValueError(f"unknown action {action!r} ({', '.join(ACTION_NAMES)})")
    _probability(delta, "delta")
    if target is not None:
        _probability(target, "target")
    cat = load_catalogue()
    sm = cat.get((rail, action))
    if sm is None or not sm.success_states:
        raise ValueError(f"the Atlas has no state machine for {action} on {rail}, so final states cannot be read "
                         "(see `meridian-r atlas show --rail ...`)")
    cols, rows = _read_csv(log_csv)
    for need in (outcome_column, final_column):
        if need not in cols:
            raise ValueError(f"{log_csv}: no column {need!r} (columns: {', '.join(cols)})")
    if not rows:
        raise ValueError(f"{log_csv}: no rows")
    personal = _personal_data_columns(cols, rows, tuple(allow_columns))
    if personal:
        raise ValueError(
            "the log contains values that look like personal data, so nothing was computed. Remove or hash these "
            "columns first (counts of affected rows, never the values): "
            + "; ".join(f"{c}: {', '.join(f'{k} x{n}' for k, n in d.items())}" for c, d in personal.items())
            + ". If a column holds only identifiers that happen to pass the card-number check, name it with "
              "--allow-column.")
    maturity: Optional[Dict[str, Any]] = None
    if time_column is not None or as_of is not None or horizon_s is not None:
        if time_column is None or as_of is None:
            raise ValueError("--time-column and --as-of are used together")
        if time_column not in cols:
            raise ValueError(f"{log_csv}: no column {time_column!r} (columns: {', '.join(cols)})")
        horizon = horizon_s if horizon_s is not None else sm.finality_horizon_s
        if horizon is None or not np.isfinite(horizon) or horizon < 0:
            raise ValueError(f"no finality horizon for {action} on {rail}: pass --horizon-s")
        now_ts, cutoff = _epoch(as_of, "as-of"), None
        cutoff = now_ts - float(horizon)
        mature_rows = []
        for i, r in enumerate(rows, 2):
            if _epoch(r.get(time_column) or "", f"{log_csv} line {i}, column {time_column}") <= cutoff:
                mature_rows.append(r)
        immature = len(rows) - len(mature_rows)
        if not mature_rows:
            raise ValueError(f"no row is at least {horizon:g} s old as of {as_of}: nothing has reached its final state")
        maturity = {"time_column": time_column, "as_of": now_ts, "horizon_s": float(horizon),
                    "rows": len(rows), "mature": len(mature_rows), "immature_excluded": immature,
                    "immature_fraction": immature / len(rows),
                    "assumption": "rows are excluded by age only, which is valid when age is unrelated to the outcome"}
        if maturity["immature_fraction"] > IMMATURE_WARNING:
            maturity["warning"] = (f"{immature} of {len(rows)} rows are younger than the finality horizon and were "
                                   "left out; the certificate describes older outcomes")
        rows = mature_rows
    r = _count_final(rows, sm, final_column, outcome_column)
    ev = ActionEvidence(r.successes, r.n, _method(anytime), delta, alpha)
    low = ev.lower()
    out: Dict[str, Any] = {
        "action": action, "rail": rail, "method": "cs_anytime" if anytime else "cp_end_to_end", "n": r.n,
        "successes": r.successes, "failures": r.n - r.successes - r.unresolved, "unresolved": r.unresolved,
        "reported_success_not_final": r.reported_success_not_final, "delta": delta, "confidence": 1.0 - delta,
        "lower_bound": low, "certified_value": RC.prob_str(low), "unrecognised_states": dict(r.unrecognised),
        "log_sha256": _sha256_file(log_csv),
        "note": "final states only; rows without a recognised final state count against the bound; the log was read "
                "locally and nothing was sent anywhere"}
    if allow_columns:
        out["allowed_columns_not_checked_for_personal_data"] = sorted(allow_columns)
    if maturity is not None:
        out["maturity"] = maturity
    if by is not None:
        out["strata"] = _strata(rows, sm, by, cols, final_column, outcome_column, anytime, delta, alpha)
    if anytime:
        out["alpha"] = alpha
    if target is not None:
        out.update({"target": target, "meets_target": low >= target,
                    "more_outcomes": 0 if low >= target else ev.more_outcomes(target),
                    "assumption": "further outcomes counted with zero further failures"})
    return _json_safe(out)


def _strata(rows: Sequence[Mapping[str, str]], sm: Action, by: str, cols: Sequence[str], final_col: str,
            first_col: str, anytime: bool, delta: float, alpha: float) -> Dict[str, Any]:
    if by not in cols:
        raise ValueError(f"no column {by!r} to stratify by (columns: {', '.join(cols)})")
    groups: Dict[str, List[Mapping[str, str]]] = {}
    for r in rows:
        groups.setdefault((r.get(by) or "").strip() or "(empty)", []).append(r)
    if len(groups) > MAX_STRATA:
        raise ValueError(f"{len(groups)} distinct values in {by!r}: more than {MAX_STRATA} strata; "
                         "group the values first")
    k = len(groups)
    items = []
    for name, g in groups.items():
        c = _count_final(g, sm, final_col, first_col)
        low = ActionEvidence(c.successes, c.n, _method(anytime), delta / k, alpha).lower()
        items.append({"stratum": name, "n": c.n, "successes": c.successes, "lower_bound": low,
                      "certified_value": RC.prob_str(low), "small": c.n < MIN_STRATUM})
    items.sort(key=lambda x: (x["lower_bound"], x["stratum"]))
    out: Dict[str, Any] = {"by": by, "count": k, "delta_per_stratum": delta / k, "items": items,
                           "weakest": items[0]["stratum"], "weakest_lower_bound": items[0]["lower_bound"],
                           "note": "the strata bounds hold together at the stated confidence; the overall bound "
                                   "describes the pooled population only"}
    if k >= 2:
        pooled = C.pool({i["stratum"]: (i["successes"], i["n"]) for i in items}, alpha=0.05)
        out.update({"heterogeneity_p": pooled.homogeneity_p, "homogeneous": pooled.homogeneous,
                    "heterogeneity_test": pooled.test})
        if not pooled.homogeneous:
            out["warning"] = ("success rates differ between strata: the overall bound hides the weakest one; "
                              "certify and plan per stratum")
    if any(i["small"] for i in items):
        out["small_strata"] = f"strata with fewer than {MIN_STRATUM} outcomes give weak bounds"
    return out


# ------------------------------------------------------------------------------------------------- budget

def budget(target: float, delta: float, factors: int = 1) -> Dict[str, Any]:
    """Proposition E: zero-failure outcomes to collect for a guarantee that is a product of ``factors`` factors."""
    b = C.budget(target, delta, factors)
    return _json_safe({**asdict(b), "target": target, "delta": delta,
                       "assumption": "zero failures among the outcomes; each failure raises the number needed"})


# ------------------------------------------------------------------------------------------------- undo status

def _store_entries(store: str) -> List[Dict[str, Any]]:
    try:
        with open(store, encoding="utf-8") as fh:
            lines = [(i, ln) for i, ln in enumerate(fh, 1) if ln.strip()]
    except OSError as e:
        raise ValueError(f"cannot read the undo store {store!r}: {e.strerror}") from e
    out = []
    for i, ln in lines:
        try:
            x = json.loads(ln)
        except json.JSONDecodeError as e:
            raise ValueError(f"{store}: line {i} is not valid JSON: {e}") from e
        if not isinstance(x, dict):
            raise ValueError(f"{store}: line {i} is not a JSON object")
        out.append(x)
    return out


def undo_status(payment_id: str, store: str, issuers: Mapping[str, PublicKey]) -> Dict[str, Any]:
    """What the signed undo outcomes in ``store`` say about ``payment_id``.

    ``store`` is the JSONL decision log written by ``respond.UndoLoop`` (hash-chained entries) or a file of bare
    signed outcomes. Each outcome's signature is checked against ``issuers``; an outcome that does not verify is
    listed but never decides the status. Per hop the last verified outcome counts. ``status`` is ``not_undone`` if
    any hop is, else ``unresolved`` if any is, else ``undone``; ``no-verified-record`` when nothing verifies."""
    if not isinstance(payment_id, str) or not payment_id.strip():
        raise ValueError("payment_id must be a non-empty string")
    entries = _store_entries(store)
    chained = bool(entries) and all({"prev", "record", "hash"} <= set(e) for e in entries)
    chain_ok = DecisionLog(entries=entries).verify() if chained else None
    records, per_hop = [], {}
    for e in entries:
        rec = e["record"] if chained or "record" in e else e
        body = rec.get("body") if isinstance(rec, dict) else None
        if not (isinstance(rec, dict) and rec.get("type") == "undo_outcome" and isinstance(body, dict)
                and body.get("payment_id") == payment_id):
            continue
        pk = issuers.get(rec.get("signer"))
        sig = "unknown-signer" if pk is None else "valid" if verify_outcome(rec, pk) else "invalid"
        item = {"hop": body.get("hop"), "status": body.get("status"), "signature": sig, "signer": rec.get("signer"),
                "balance_ok": body.get("balance_ok"), "fallback_used": body.get("fallback_used"),
                "first_report": body.get("first_report"),
                "actions": [{"action": a.get("action"), "result": a.get("result"), "final": a.get("final")}
                            for a in body.get("actions", []) if isinstance(a, dict)]}
        records.append(item)
        if sig == "valid":
            per_hop[item["hop"]] = item
    statuses = [h["status"] for h in per_hop.values()]
    status = ("no-verified-record" if not statuses else "not_undone" if "not_undone" in statuses
              else "unresolved" if "unresolved" in statuses else "undone")
    return _json_safe({"payment_id": payment_id, "status": status,
                       "hops": {str(k): v for k, v in sorted(per_hop.items(), key=lambda kv: str(kv[0]))},
                       "records": records, "unverified_records": sum(1 for r in records if r["signature"] != "valid"),
                       "store_chain_ok": chain_ok})
