"""Protocol-neutral route manifest (Paper 2, MERIDIAN-R).

A manifest states, before funds move, everything the reversibility planner needs
about one payment and its route, without assuming Paper 1's signed commitments:

    payment id, amount (integer minor units) and currency;
    hops in order: src -> dst on a named rail (config/rails.yaml), whether the
        hop is deviable, the control a verifier still has on it (action,
        fallback action, hold), the observers that can report on it, and the
        number f of observers an adversary may suppress;
    optionally Paper 1's route commitment hash, which binds the manifest to a
    committed route.

``manifest_hash`` is the SHA-256 of the canonical body (``core.canon``): keys
sorted, observers sorted by name, holds as integer milliseconds, so the hash
does not depend on key order, whitespace, file format or the order in which
observers are listed. A hop is *controlled* when it has a control; a deviable
hop without one is outside the verifier's control and T3(d) gives the route
value 0 (``uncontrolled_deviable``). A hop may also carry a ``visibility`` block (``Visibility``): whether the verifier
can enumerate the hop's outbound movements itself and whether every account the hop can pay into is under its control;
the planner rejects a deviable hop that lacks either (``visibility-limited``). Without the block the hash is unchanged.

Notation follows ``routeplan``: hop j has f_j, deviable set D, controlled set C.
"""

from __future__ import annotations

import json
import math
import os
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import yaml

from ..core.canon import digest
from ..core.decision import Payment
from ..core.routes import RouteBundle
from .actions import ACTION_NAMES
from .rails import load_profiles
from .routeplan import HopSpec, RouteHop, hops_from_bundle, route_commitment_hash

MANIFEST_VERSION = "meridian-route/1"
CONTROL_ACTIONS = ACTION_NAMES + ("escrow",)   # "escrow" is routeplan's name for an escrow hold
OBSERVER_KINDS = ("webhook", "events_poll", "object_poll", "rpc", "record", "other")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_CURRENCY = re.compile(r"^[A-Z]{3}$")


@lru_cache(maxsize=1)
def rail_names() -> Tuple[str, ...]:
    return tuple(load_profiles())


def _fail(msg: str) -> None:
    raise ValueError(f"route manifest: {msg}")


def _is_int(x: Any) -> bool:
    return isinstance(x, int) and not isinstance(x, bool)


def _text(x: Any, what: str) -> str:
    if not isinstance(x, str) or not x.strip():
        _fail(f"{what} must be a non-empty string")
    return x


def _mapping(x: Any, what: str, allowed: Sequence[str], required: Sequence[str]) -> Mapping:
    if not isinstance(x, Mapping):
        _fail(f"{what} must be a mapping")
    unknown = sorted(set(x) - set(allowed))
    if unknown:
        _fail(f"{what}: unknown field(s) {', '.join(map(str, unknown))}")
    missing = [k for k in required if k not in x]
    if missing:
        _fail(f"{what}: missing field(s) {', '.join(missing)}")
    return x


@dataclass(frozen=True)
class Observer:
    """A source of post-authorization evidence. ``domain`` is its failure domain
    (hosting or operator group); None means unknown, which the planner must treat
    as its own domain."""

    name: str
    operator: Optional[str]
    domain: Optional[str]
    kind: str

    def __post_init__(self) -> None:
        _text(self.name, "observer name")
        for k in ("operator", "domain"):
            v = getattr(self, k)
            if v is not None:
                _text(v, f"observer {self.name} {k}")
        if self.kind not in OBSERVER_KINDS:
            _fail(f"observer {self.name}: kind {self.kind!r} is not one of {', '.join(OBSERVER_KINDS)}")

    def to_dict(self) -> Dict[str, Any]:
        return {"name": self.name, "operator": self.operator, "domain": self.domain, "kind": self.kind}


@dataclass(frozen=True)
class Control:
    """What a verifier can still do on a hop: ``action`` (an Atlas action name or
    ``escrow``), an optional ``fallback`` action and the hold, in seconds, during
    which the funds stay reachable (None if the action has no hold)."""

    action: str
    fallback: Optional[str] = None
    hold_s: Optional[float] = None

    def __post_init__(self) -> None:
        if self.action not in CONTROL_ACTIONS:
            _fail(f"control action {self.action!r} is not one of {', '.join(CONTROL_ACTIONS)}")
        if self.fallback is not None:
            if self.fallback not in CONTROL_ACTIONS:
                _fail(f"control fallback {self.fallback!r} is not one of {', '.join(CONTROL_ACTIONS)}")
            if self.fallback == self.action:
                _fail(f"control fallback must differ from the action {self.action!r}")
        if self.hold_s is not None:
            h = self.hold_s
            if isinstance(h, bool) or not isinstance(h, (int, float)) or not math.isfinite(h) or h < 0:
                _fail(f"hold_s must be a non-negative number or null, got {h!r}")
            if abs(h * 1000 - round(h * 1000)) > 1e-6:
                _fail(f"hold_s {h!r} must be a whole number of milliseconds")

    def to_dict(self) -> Dict[str, Any]:
        return {"action": self.action, "fallback": self.fallback, "hold_s": self.hold_s}

    def body(self) -> Dict[str, Any]:
        return {"action": self.action, "fallback": self.fallback,
                "hold_ms": None if self.hold_s is None else int(round(self.hold_s * 1000))}


@dataclass(frozen=True)
class Visibility:
    """What lets the verifier find a deviation of a hop without the help of the party that makes it (Paper 2,
    discovery). ``enumerable``: the verifier can list every outbound movement of the hop's source from its own
    records and processor reads, so a transfer is found whether or not it carries the payment's tags.
    ``contained``: every account the hop can pay into is under the verifier's control (its payouts are held), so a
    discovered diversion can still be undone. A route whose deviable hop lacks either is rejected with
    ``visibility-limited``: no positive reversibility claim is made for it. A manifest without a visibility block
    keeps its earlier meaning and hash."""

    enumerable: bool
    contained: bool

    def __post_init__(self) -> None:
        if not isinstance(self.enumerable, bool) or not isinstance(self.contained, bool):
            _fail("visibility: enumerable and contained must be true or false")

    def to_dict(self) -> Dict[str, Any]:
        return {"enumerable": self.enumerable, "contained": self.contained}


@dataclass(frozen=True)
class ManifestHop:
    index: int
    src: str
    dst: str
    rail: str
    deviable: bool
    control: Optional[Control]
    observers: Tuple[Observer, ...]
    f: int = 0
    visibility: Optional[Visibility] = None

    def __post_init__(self) -> None:
        if not _is_int(self.index) or self.index < 0:
            _fail(f"hop index must be a non-negative integer, got {self.index!r}")
        _text(self.src, f"hop {self.index} src")
        _text(self.dst, f"hop {self.index} dst")
        if self.rail not in rail_names():
            _fail(f"hop {self.index}: unknown rail {self.rail!r} (config/rails.yaml has {', '.join(rail_names())})")
        if not isinstance(self.deviable, bool):
            _fail(f"hop {self.index}: deviable must be true or false")
        if not _is_int(self.f) or self.f < 0:
            _fail(f"hop {self.index}: f must be a non-negative integer, got {self.f!r}")
        names = [o.name for o in self.observers]
        if len(set(names)) != len(names):
            _fail(f"hop {self.index}: duplicate observer names")

    @property
    def controlled(self) -> bool:
        return self.control is not None

    def to_dict(self) -> Dict[str, Any]:
        d = {"index": self.index, "src": self.src, "dst": self.dst, "rail": self.rail,
             "deviable": self.deviable, "control": None if self.control is None else self.control.to_dict(),
             "observers": [o.to_dict() for o in self.observers], "f": self.f}
        if self.visibility is not None:       # absent block: the dict, and so the hash, is what it always was
            d["visibility"] = self.visibility.to_dict()
        return d

    def body(self) -> Dict[str, Any]:
        d = self.to_dict()
        d["control"] = None if self.control is None else self.control.body()
        d["observers"] = sorted((o.to_dict() for o in self.observers), key=lambda o: o["name"])
        return d


@dataclass(frozen=True)
class RouteManifest:
    payment_id: str
    amount: int
    currency: str
    hops: Tuple[ManifestHop, ...]
    commitment_hash: Optional[str] = None
    version: str = MANIFEST_VERSION

    def __post_init__(self) -> None:
        if self.version != MANIFEST_VERSION:
            _fail(f"unsupported version {self.version!r}, expected {MANIFEST_VERSION!r}")
        _text(self.payment_id, "payment_id")
        if not _is_int(self.amount) or self.amount <= 0:
            _fail(f"amount must be a positive integer in minor units, got {self.amount!r}")
        if not isinstance(self.currency, str) or not _CURRENCY.match(self.currency):
            _fail(f"currency must be three upper-case letters, got {self.currency!r}")
        if not self.hops:
            _fail("a route needs at least one hop")
        for i, h in enumerate(self.hops):
            if h.index != i:
                _fail(f"hop indices must run 0..{len(self.hops) - 1} in order, hop {i} has index {h.index}")
            if i and self.hops[i - 1].dst != h.src:
                _fail(f"hop {i} starts at {h.src!r} but hop {i - 1} ends at {self.hops[i - 1].dst!r}")
        if self.commitment_hash is not None and not (isinstance(self.commitment_hash, str)
                                                     and _HEX64.match(self.commitment_hash)):
            _fail("commitment_hash must be 64 lower-case hex characters or null")

    def uncontrolled_deviable(self) -> Tuple[int, ...]:
        """Indices of deviable hops with no control: T3(d) gives the route value 0."""
        return tuple(h.index for h in self.hops if h.deviable and not h.controlled)

    def to_dict(self) -> Dict[str, Any]:
        return {"version": self.version, "payment_id": self.payment_id, "amount": self.amount,
                "currency": self.currency, "commitment_hash": self.commitment_hash,
                "hops": [h.to_dict() for h in self.hops]}

    def body(self) -> Dict[str, Any]:
        d = self.to_dict()
        d["hops"] = [h.body() for h in self.hops]
        return d

    def manifest_hash(self) -> str:
        return digest(self.body())

    def dumps_yaml(self) -> str:
        return yaml.safe_dump(self.to_dict(), sort_keys=False, default_flow_style=False)

    def dumps_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2)

    def to_hop_specs(self, value_for: Callable[[ManifestHop], float]) -> List[HopSpec]:
        """routeplan.HopSpec objects for the existing planner. ``value_for`` gives each
        hop's T1 window value (or its certified lower bound); the control's hold is the window."""
        return [HopSpec(RouteHop(h.index, h.src, h.dst), h.deviable, h.controlled,
                        h.control.action if h.control else "none", [o.name for o in h.observers], h.f,
                        float(value_for(h)), None if h.control is None else h.control.hold_s)
                for h in self.hops]

    @classmethod
    def from_dict(cls, d: Mapping) -> "RouteManifest":
        d = _mapping(d, "manifest", ("version", "payment_id", "amount", "currency", "commitment_hash", "hops"),
                     ("payment_id", "amount", "currency", "hops"))
        raw_hops = d["hops"]
        if not isinstance(raw_hops, Sequence) or isinstance(raw_hops, (str, bytes)):
            _fail("hops must be a list")
        return cls(d["payment_id"], d["amount"], d["currency"], tuple(_hop(h) for h in raw_hops),
                   d.get("commitment_hash"), d.get("version", MANIFEST_VERSION))

    @classmethod
    def loads(cls, text: str) -> "RouteManifest":
        """Parse YAML or JSON (JSON is a YAML subset, so one parser reads both)."""
        try:
            d = yaml.safe_load(text)
        except yaml.YAMLError as e:
            raise ValueError(f"route manifest: not valid YAML or JSON: {e}") from e
        return cls.from_dict(d)

    @classmethod
    def load(cls, path: str) -> "RouteManifest":
        with open(path, encoding="utf-8") as fh:
            return cls.loads(fh.read())

    def dump(self, path: str) -> None:
        text = self.dumps_json() if os.path.splitext(path)[1].lower() == ".json" else self.dumps_yaml()
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    @classmethod
    def from_paper1(cls, bundle: RouteBundle, payment: Payment, spec_for: Callable[[RouteHop], HopSpec],
                    rail_for: Optional[Callable[[RouteHop], str]] = None) -> "RouteManifest":
        """Manifest of a Paper 1 committed route. The hops come from ``hops_from_bundle`` and
        ``spec_for`` (as in ``plan_route``) gives each hop's control and observers; a spec with
        ``controlled`` false or action ``none`` becomes a hop without control. ``rail_for`` names the
        rail of each hop; without it every hop is on the payment's rail. The manifest binds to the
        route through ``route_commitment_hash``."""
        hops = []
        for rh in hops_from_bundle(bundle, payment):
            s = spec_for(rh)
            control = Control(s.action, None, s.window_s) if s.controlled and s.action != "none" else None
            hops.append(ManifestHop(rh.index, rh.src, rh.dst, rail_for(rh) if rail_for else payment.rail,
                                    s.deviable, control, tuple(Observer(n, None, None, "other") for n in s.observers),
                                    s.f))
        return cls(payment.payment_id, payment.amount, payment.currency, tuple(hops),
                   route_commitment_hash(bundle, payment))


def _hop(h: Any) -> ManifestHop:
    h = _mapping(h, "hop", ("index", "src", "dst", "rail", "deviable", "control", "observers", "f", "visibility"),
                 ("index", "src", "dst", "rail", "deviable", "observers"))
    c = h.get("control")
    control = None
    if c is not None:
        c = _mapping(c, f"hop {h['index']} control", ("action", "fallback", "hold_s"), ("action",))
        control = Control(c["action"], c.get("fallback"), c.get("hold_s"))
    obs = h["observers"]
    if not isinstance(obs, Sequence) or isinstance(obs, (str, bytes)):
        _fail(f"hop {h['index']}: observers must be a list")
    observers = []
    for o in obs:
        o = _mapping(o, f"hop {h['index']} observer", ("name", "operator", "domain", "kind"), ("name", "kind"))
        observers.append(Observer(o["name"], o.get("operator"), o.get("domain"), o["kind"]))
    vis = None
    if h.get("visibility") is not None:
        v = _mapping(h["visibility"], f"hop {h['index']} visibility", ("enumerable", "contained"),
                     ("enumerable", "contained"))
        vis = Visibility(v["enumerable"], v["contained"])
    return ManifestHop(h["index"], h["src"], h["dst"], h["rail"], h["deviable"], control, tuple(observers),
                       h.get("f", 0), vis)
