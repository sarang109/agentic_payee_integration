"""Reversibility Atlas (Paper 2, deliverable D1): load, validate, render, diff.

For each rail and post-authorization action the Atlas states whether the verifier
can take the action unilaterally, its window, measured latency and success, the
finality horizon (when a reported success becomes final), the failure modes, and
where each fact comes from. Every cell carries a provenance tag:

    measured    from results/paper2 (derived file plus the SHA-256 of the raw input);
    documented  from a primary source (URL and the date it was read);
    assumed     a modelling input (config/rails.yaml);
    unknown     not measured and no source read yet.

``validate`` rejects a cell without a tag, a measured or documented cell without
its source, a count in a cell that is not measured, and (``strict``) any unknown
cell. ``check_measured`` compares every measured value with the derived file it
cites, so the Atlas cannot drift from the results. The data live in
``config/atlas.yaml``; ``documents`` and ``data_files`` there are shared source
records that ``ref`` and ``raw_ref`` expand when the file is loaded.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import re
from dataclasses import dataclass
from datetime import date
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import yaml

from .actions import ACTION_NAMES, check_unilateral, unilateral_label
from .certify import cp_lower

RAILS = ("card", "psp_token", "wallet", "bnpl", "a2a_instant", "ach", "stablecoin", "x402")
PROVENANCE = ("measured", "documented", "assumed", "unknown")
SOURCE_KINDS = ("measured", "documented", "assumed")
DELTA = 0.05

_ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
_CONFIG = os.path.join(_ROOT, "config", "atlas.yaml")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")

LATENCY_KEYS = {"p50_s", "p90_s"}
SUCCESS_KEYS = {"successes", "n", "cp_lower_95", "rate", "reported_then_failed"}
COUNT_KEYS = {"successes", "n", "cp_lower_95", "reported_then_failed"}   # only a measurement has these
FINALITY_KEYS = {"p50_s", "p90_s", "max_s", "text"}
CELL_KEYS = {"unilateral", "window", "window_s", "latency", "success", "finality_horizon", "failure_modes",
             "fallback", "provenance", "source", "scenarios", "note"}
SCENARIO_KEYS = {"name", "latency", "success", "finality_horizon", "note", "source"}
OBSERVER_KEYS = {"name", "provenance", "source", "note", "names", "n", "silent", "p50_s", "p90_s", "p99_s", "max_s",
                 "rounds", "joint_outage_rounds", "joint_outage_upper_95"}
SOURCE_KEYS = {"kind", "fields", "quote", "derived", "key", "checks", "contains", "raw", "raw_sha256", "title",
               "url", "read", "path"}


@dataclass
class Atlas:
    version: str
    generated_from: Dict[str, Any]
    rails: Dict[str, Dict[str, Any]]
    actions: Dict[str, str]
    state_machines: Dict[str, Any]
    cells: Dict[str, Dict[str, Dict[str, Any]]]

    def cell(self, rail: str, action: str) -> Optional[Dict[str, Any]]:
        return self.cells.get(rail, {}).get(action)

    def counts(self) -> Dict[str, int]:
        """Number of cells per provenance tag."""
        out = {p: 0 for p in PROVENANCE}
        for _, _, c in self.iter_cells():
            out[c.get("provenance")] = out.get(c.get("provenance"), 0) + 1
        return out

    def iter_cells(self) -> List[Tuple[str, str, Dict[str, Any]]]:
        return [(r, a, self.cells[r][a]) for r in RAILS if r in self.cells for a in ACTION_NAMES if a in self.cells[r]]

    def to_dict(self) -> Dict[str, Any]:
        return {"atlas_version": self.version, "generated_from": self.generated_from, "rails": self.rails,
                "actions": self.actions, "state_machines": self.state_machines, "cells": self.cells}

    def dumps(self) -> str:
        return yaml.safe_dump(self.to_dict(), sort_keys=False, default_flow_style=False, allow_unicode=True)

    def dump(self, path: str) -> None:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(self.dumps())

    @classmethod
    def from_dict(cls, d: Mapping) -> "Atlas":
        d = _fresh(d)
        docs, files = d.get("documents", {}), d.get("data_files", {})
        for rail, r in d.get("rails", {}).items():
            for o in r.get("observers", []):
                o["source"] = _expand(o.get("source", []), docs, files, f"rails.{rail}.observers.{o.get('name')}")
        for rail, cells in d.get("cells", {}).items():
            for action, c in cells.items():
                where = f"cells.{rail}.{action}"
                if "source" in c:
                    c["source"] = _expand(c["source"], docs, files, where)
                for s in c.get("scenarios", []):
                    s["source"] = _expand(s.get("source", []), docs, files, f"{where}.scenarios.{s.get('name')}")
        for need in ("atlas_version", "generated_from", "rails", "actions", "cells"):
            if need not in d:
                raise ValueError(f"Atlas: missing top-level field {need}")
        return cls(str(d["atlas_version"]), d["generated_from"], d["rails"], d["actions"],
                   d.get("state_machines", {}), d["cells"])

    @classmethod
    def loads(cls, text: str) -> "Atlas":
        return cls.from_dict(yaml.safe_load(text))

    @classmethod
    def load(cls, path: Optional[str] = None) -> "Atlas":
        with open(os.path.abspath(path or _CONFIG), encoding="utf-8") as fh:
            return cls.loads(fh.read())


def _fresh(x: Any) -> Any:
    """A copy without shared containers: YAML aliases and merge keys make cells share nested dicts."""
    if isinstance(x, Mapping):
        return {k: _fresh(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_fresh(v) for v in x]
    return x


def _expand(sources: Any, docs: Mapping, files: Mapping, where: str) -> List[Dict[str, Any]]:
    """Fill in ``ref`` (a shared document) and ``raw_ref`` (a shared raw-input record)."""
    out = []
    for s in sources or []:
        s = dict(s)
        if "ref" in s:
            ref = s.pop("ref")
            if ref not in docs:
                raise ValueError(f"Atlas: {where}: unknown document {ref!r}")
            s = {**docs[ref], **s}
        if "raw_ref" in s:
            ref = s.pop("raw_ref")
            if ref not in files:
                raise ValueError(f"Atlas: {where}: unknown data file {ref!r}")
            s["raw"], s["raw_sha256"] = files[ref]["path"], files[ref]["sha256"]
        out.append(s)
    return out


# ----------------------------------------------------------------------------------------------------------------
# validation

def _num(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _block(where: str, b: Any, allowed: set, probs: List[str]) -> Dict[str, Any]:
    if not isinstance(b, Mapping):
        probs.append(f"{where}: must be a mapping")
        return {}
    extra = sorted(set(b) - allowed)
    if extra:
        probs.append(f"{where}: unknown field(s) {', '.join(extra)}")
    for k, v in b.items():
        if k in allowed and k not in ("text",) and v is not None and not _num(v):
            probs.append(f"{where}.{k}: must be a number, got {v!r}")
    return dict(b)


def _ordered(where: str, b: Mapping, keys: Sequence[str], probs: List[str]) -> None:
    vals = [b[k] for k in keys if _num(b.get(k))]
    if any(x < 0 for x in vals) or vals != sorted(vals):
        probs.append(f"{where}: values must be non-negative and ordered {' <= '.join(keys)}")


def _success(where: str, b: Any, measured: bool, probs: List[str]) -> None:
    b = _block(where, b, SUCCESS_KEYS, probs)
    if not measured and (set(b) & COUNT_KEYS):
        probs.append(f"{where}: counts ({', '.join(sorted(set(b) & COUNT_KEYS))}) are only allowed in a measured cell")
        return
    rate = b.get("rate")
    if rate is not None and _num(rate) and not 0 <= rate <= 1:
        probs.append(f"{where}.rate: must be in [0, 1]")
    k, n = b.get("successes"), b.get("n")
    if k is None and n is None:
        return
    if not (isinstance(k, int) and isinstance(n, int) and 0 <= k <= n and n > 0):
        probs.append(f"{where}: successes and n must be integers with 0 <= successes <= n")
        return
    if rate is not None and abs(rate - k / n) > 1e-9:
        probs.append(f"{where}.rate: {rate} is not successes / n = {k / n}")
    cp = b.get("cp_lower_95")
    if cp is not None and abs(cp - cp_lower(k, n, DELTA)) > 1e-9:
        probs.append(f"{where}.cp_lower_95: {cp} is not the Clopper-Pearson bound {cp_lower(k, n, DELTA)}")


def _source(where: str, s: Any, probs: List[str]) -> str:
    if not isinstance(s, Mapping):
        probs.append(f"{where}: a source must be a mapping")
        return ""
    extra = sorted(set(s) - SOURCE_KEYS)
    if extra:
        probs.append(f"{where}: unknown field(s) {', '.join(extra)}")
    kind = s.get("kind")
    if kind not in SOURCE_KINDS:
        probs.append(f"{where}: kind must be one of {', '.join(SOURCE_KINDS)}, got {kind!r}")
    elif kind == "measured":
        d = s.get("derived")
        if not (isinstance(d, str) and d.startswith("results/paper2/") and d.endswith((".json", ".csv"))):
            probs.append(f"{where}: a measured source needs `derived`, a .json or .csv path under results/paper2")
        if s.get("raw") is not None:
            if not (isinstance(s["raw"], str) and s["raw"].startswith("results/paper2/raw/")):
                probs.append(f"{where}: `raw` must be a path under results/paper2/raw")
            if not (isinstance(s.get("raw_sha256"), str) and _HEX64.match(s["raw_sha256"])):
                probs.append(f"{where}: `raw` needs `raw_sha256`, 64 lower-case hex characters")
        for k in ("checks", "contains"):
            if k in s and not (isinstance(s[k], Mapping) and all(isinstance(a, str) and isinstance(b, str)
                                                                 for a, b in s[k].items())):
                probs.append(f"{where}.{k}: must map strings to strings")
    elif kind == "documented":
        if not (isinstance(s.get("url"), str) and s["url"].startswith("https://")):
            probs.append(f"{where}: a documented source needs `url` (https)")
        try:
            date.fromisoformat(str(s.get("read")))
        except ValueError:
            probs.append(f"{where}: a documented source needs `read`, the date it was read (YYYY-MM-DD)")
    elif not (isinstance(s.get("path"), str) and s["path"]):
        probs.append(f"{where}: an assumed source needs `path`, the file holding the assumption")
    return kind or ""


def _provenance(where: str, e: Mapping, probs: List[str], strict: bool) -> Tuple[str, bool]:
    """Check the tag and the sources of a cell or observer entry; returns (provenance, is measured)."""
    p = e.get("provenance")
    if p not in PROVENANCE:
        probs.append(f"{where}: provenance must be one of {', '.join(PROVENANCE)}, got {p!r}")
        return "", False
    if strict and p == "unknown":
        probs.append(f"{where}: provenance is unknown (strict mode)")
    srcs = e.get("source") or []
    if not isinstance(srcs, list):
        probs.append(f"{where}.source: must be a list")
        srcs = []
    kinds = [_source(f"{where}.source[{i}]", s, probs) for i, s in enumerate(srcs)]
    if p in ("measured", "documented") and p not in kinds:
        probs.append(f"{where}: a {p} cell needs at least one {p} source")
    if p == "unknown" and not str(e.get("note") or "").strip():
        probs.append(f"{where}: an unknown cell needs a note saying what is needed")
    return p, p == "measured"


def _cell(where: str, action: str, c: Any, probs: List[str], strict: bool) -> None:
    if not isinstance(c, Mapping):
        probs.append(f"{where}: must be a mapping")
        return
    extra = sorted(set(c) - CELL_KEYS)
    if extra:
        probs.append(f"{where}: unknown field(s) {', '.join(extra)}")
    p, measured = _provenance(where, c, probs, strict)
    u = c.get("unilateral")
    if u is None and p != "unknown":
        probs.append(f"{where}.unilateral: required unless provenance is unknown")
    elif u is not None:
        try:
            check_unilateral(u)
        except ValueError as e:
            probs.append(f"{where}.unilateral: {e}")
    if p == "unknown" and any(k in c for k in ("latency", "success", "finality_horizon", "scenarios", "window_s")):
        probs.append(f"{where}: an unknown cell carries no numbers")
    for k in ("window", "note"):
        if c.get(k) is not None and not isinstance(c[k], str):
            probs.append(f"{where}.{k}: must be a string")
    if c.get("window_s") is not None and not (_num(c["window_s"]) and c["window_s"] >= 0):
        probs.append(f"{where}.window_s: must be a non-negative number or null")
    fm = c.get("failure_modes", [])
    if not (isinstance(fm, list) and all(isinstance(x, str) for x in fm)):
        probs.append(f"{where}.failure_modes: must be a list of strings")
    fb = c.get("fallback")
    if fb is not None and (fb not in ACTION_NAMES or fb == action):
        probs.append(f"{where}.fallback: {fb!r} must be another action name")
    _numbers(where, c, measured, probs)
    scen = c.get("scenarios", [])
    if scen and not measured:
        probs.append(f"{where}.scenarios: only a measured cell has scenarios")
    names = set()
    for i, s in enumerate(scen if measured else []):
        w = f"{where}.scenarios[{i}]"
        if not isinstance(s, Mapping):
            probs.append(f"{w}: must be a mapping")
            continue
        extra = sorted(set(s) - SCENARIO_KEYS)
        if extra:
            probs.append(f"{w}: unknown field(s) {', '.join(extra)}")
        if not s.get("name") or s["name"] in names:
            probs.append(f"{w}: needs a unique name")
        names.add(s.get("name"))
        kinds = [_source(f"{w}.source[{j}]", x, probs) for j, x in enumerate(s.get("source") or [])]
        if "measured" not in kinds:
            probs.append(f"{w}: a scenario needs a measured source")
        _numbers(w, s, True, probs)


def _numbers(where: str, c: Mapping, measured: bool, probs: List[str]) -> None:
    if "latency" in c:
        b = _block(f"{where}.latency", c["latency"], LATENCY_KEYS, probs)
        _ordered(f"{where}.latency", b, ("p50_s", "p90_s"), probs)
    if "success" in c:
        _success(f"{where}.success", c["success"], measured, probs)
    if "finality_horizon" in c:
        b = _block(f"{where}.finality_horizon", c["finality_horizon"], FINALITY_KEYS, probs)
        _ordered(f"{where}.finality_horizon", b, ("p50_s", "p90_s", "max_s"), probs)


def validate(atlas: Atlas, strict: bool = False) -> None:
    """Raise ValueError listing every problem: a cell needs a provenance tag and, unless the tag is unknown
    or assumed, a source of that kind; counts only appear in measured cells; strict rejects ``unknown``."""
    probs: List[str] = []
    if not atlas.version or not isinstance(atlas.version, str):
        probs.append("atlas_version must be a non-empty string")
    if not isinstance(atlas.generated_from, Mapping) or not atlas.generated_from:
        probs.append("generated_from must be a non-empty mapping")
    for rail, r in atlas.rails.items():
        if rail not in RAILS:
            probs.append(f"rails.{rail}: unknown rail")
        for i, o in enumerate(r.get("observers", [])):
            w = f"rails.{rail}.observers[{i}]"
            extra = sorted(set(o) - OBSERVER_KEYS)
            if extra:
                probs.append(f"{w}: unknown field(s) {', '.join(extra)}")
            if not o.get("name"):
                probs.append(f"{w}: needs a name")
            _, measured = _provenance(w, o, probs, strict)
            if not measured and {"n", "silent", "rounds", "joint_outage_rounds"} & set(o):
                probs.append(f"{w}: counts are only allowed in a measured entry")
    for a in atlas.actions:
        if a not in ACTION_NAMES:
            probs.append(f"actions.{a}: unknown action")
    for rail, cells in atlas.cells.items():
        if rail not in RAILS:
            probs.append(f"cells.{rail}: unknown rail")
        for action, c in cells.items():
            if action not in ACTION_NAMES:
                probs.append(f"cells.{rail}.{action}: unknown action")
            else:
                _cell(f"cells.{rail}.{action}", action, c, probs, strict)
    if probs:
        raise ValueError("invalid Atlas:\n  - " + "\n  - ".join(probs))


# ----------------------------------------------------------------------------------------------------------------
# agreement with the results

def _get(obj: Any, path: str) -> Any:
    for part in path.split("."):
        obj = obj[int(part)] if isinstance(obj, list) else obj[part]
    return obj


def _load_derived(path: str) -> Any:
    if path.endswith(".json"):
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    with open(path, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    first = list(rows[0])[0] if rows else None

    def conv(v: str) -> Any:
        try:
            return float(v)
        except ValueError:
            return v if v != "" else None
    return {r[first]: {k: conv(v) for k, v in r.items() if k != first} for r in rows}


def _same(a: Any, b: Any) -> bool:
    if a is None or b is None:
        return (a is None or (isinstance(a, float) and math.isnan(a))) and (b is None or (isinstance(b, float)
                                                                                           and math.isnan(b)))
    return math.isclose(float(a), float(b), rel_tol=1e-9, abs_tol=1e-12)


def _blocks(atlas: Atlas) -> List[Tuple[str, Dict[str, Any]]]:
    out: List[Tuple[str, Dict[str, Any]]] = []
    for rail, r in atlas.rails.items():
        out += [(f"rails.{rail}.observers.{o.get('name')}", o) for o in r.get("observers", [])]
    for rail, action, c in atlas.iter_cells():
        out.append((f"cells.{rail}.{action}", c))
        out += [(f"cells.{rail}.{action}.scenarios.{s.get('name')}", s) for s in c.get("scenarios", [])]
    return out


def derived_files(atlas: Atlas) -> List[str]:
    """Paths (relative to the repository) of every derived file the measured cells cite."""
    return sorted({s["derived"] for _, blk in _blocks(atlas) for s in blk.get("source") or []
                   if s.get("kind") == "measured"})


def check_measured(atlas: Atlas, root: Optional[str] = None) -> List[str]:
    """Problems found when comparing the measured values with the derived files they cite (``checks`` pairs a
    path in the derived file, relative to ``key``, with a path in the cell) and the raw files' SHA-256 when
    the raw file is present. An empty list means the Atlas agrees with the results."""
    root = os.path.abspath(root or _ROOT)
    probs: List[str] = []
    cache: Dict[str, Any] = {}
    for where, blk in _blocks(atlas):
        for s in blk.get("source") or []:
            if s.get("kind") != "measured":
                continue
            raw = s.get("raw")
            if raw and os.path.exists(os.path.join(root, raw)):
                with open(os.path.join(root, raw), "rb") as fh:
                    if hashlib.sha256(fh.read()).hexdigest() != s["raw_sha256"]:
                        probs.append(f"{where}: {raw} does not match its recorded SHA-256")
            path = os.path.join(root, s["derived"])
            if not os.path.exists(path):
                probs.append(f"{where}: derived file {s['derived']} is missing")
                continue
            data = cache.setdefault(path, _load_derived(path))
            try:
                sub = _get(data, s["key"]) if s.get("key") else data
            except (KeyError, IndexError, ValueError):
                probs.append(f"{where}: key {s['key']!r} not found in {s['derived']}")
                continue
            for dpath, cpath in (s.get("checks") or {}).items():
                try:
                    want, have = _get(sub, dpath), _get(blk, cpath)
                except (KeyError, IndexError, ValueError, TypeError):
                    probs.append(f"{where}: {dpath} (derived) or {cpath} (Atlas) not found")
                    continue
                if not _same(want, have):
                    probs.append(f"{where}.{cpath} = {have!r} but {s['derived']} {s.get('key', '')} {dpath} = {want!r}")
            for col, text in (s.get("contains") or {}).items():
                if text not in str(sub.get(col)):
                    probs.append(f"{where}: {s['derived']} {s.get('key', '')} {col} does not contain {text!r}")
    return probs


def overlay_finality(atlas: Atlas, root: Optional[str] = None) -> List[str]:
    """Where a measured source's derived file carries ``finality_horizon_s`` ({p50, p90, max}) for its key,
    set that cell's or scenario's finality horizon from it, in place. Tolerates files without the object.
    Returns the blocks updated."""
    root = os.path.abspath(root or _ROOT)
    done: List[str] = []
    for where, blk in _blocks(atlas):
        for s in blk.get("source") or []:
            path = os.path.join(root, s.get("derived", ""))
            if s.get("kind") != "measured" or not s.get("key") or not path.endswith(".json") \
                    or not os.path.exists(path):
                continue
            with open(path, encoding="utf-8") as fh:
                try:
                    h = _get(json.load(fh), s["key"]).get("finality_horizon_s")
                except (KeyError, IndexError, ValueError, AttributeError):
                    continue
            if isinstance(h, Mapping) and all(_num(h.get(k)) for k in ("p50", "p90", "max")):
                blk["finality_horizon"] = {**blk.get("finality_horizon", {}), "p50_s": h["p50"], "p90_s": h["p90"],
                                           "max_s": h["max"]}
                done.append(where)
                break
    return done


# ----------------------------------------------------------------------------------------------------------------
# rendering

CSV_FIELDS = ("rail", "action", "scenario", "unilateral", "window", "window_s", "latency_p50_s", "latency_p90_s",
              "successes", "n", "cp_lower_95", "rate", "finality_p50_s", "finality_p90_s", "finality_max_s",
              "finality_text", "failure_modes", "fallback", "provenance", "source", "note")
_LETTER = {"measured": "M", "documented": "D", "assumed": "A", "unknown": "?"}


def human_seconds(s: float) -> str:
    for unit, size in (("d", 86400), ("h", 3600), ("min", 60)):
        if s >= size * 2:
            return f"{s / size:.3g} {unit}"
    return f"{s:.3g} s"


def _source_text(sources: Sequence[Mapping]) -> str:
    parts = []
    for s in sources or []:
        if s["kind"] == "measured":
            parts.append(f"{s['derived']}" + (f"#{s['key']}" if s.get("key") else "")
                         + (f" (raw sha256 {s['raw_sha256'][:12]})" if s.get("raw_sha256") else ""))
        elif s["kind"] == "documented":
            parts.append(f"{s['url']} (read {s['read']})")
        else:
            parts.append(f"{s['path']} (assumed)")
    return "; ".join(parts)


def _csv_row(rail: str, action: str, scenario: str, c: Mapping, top: Mapping) -> Dict[str, Any]:
    lat, suc, fin = c.get("latency", {}), c.get("success", {}), c.get("finality_horizon", {})
    u = top.get("unilateral")
    return {"rail": rail, "action": action, "scenario": scenario,
            "unilateral": "unknown" if u is None else unilateral_label(u),
            "window": top.get("window", ""), "window_s": top.get("window_s"),
            "latency_p50_s": lat.get("p50_s"), "latency_p90_s": lat.get("p90_s"),
            "successes": suc.get("successes"), "n": suc.get("n"), "cp_lower_95": suc.get("cp_lower_95"),
            "rate": suc.get("rate"), "finality_p50_s": fin.get("p50_s"), "finality_p90_s": fin.get("p90_s"),
            "finality_max_s": fin.get("max_s"), "finality_text": fin.get("text", ""),
            "failure_modes": " | ".join(top.get("failure_modes", [])), "fallback": top.get("fallback"),
            "provenance": top.get("provenance"), "source": _source_text(c.get("source", [])),
            "note": (c.get("note") or "").strip()}


def rows(atlas: Atlas) -> List[Dict[str, Any]]:
    """The long-format dataset: one row per cell, and one per measured scenario of a cell."""
    out = []
    for rail, action, c in atlas.iter_cells():
        out.append(_csv_row(rail, action, "", c, c))
        out += [_csv_row(rail, action, s["name"], s, c) for s in c.get("scenarios", [])]
    return out


def render_csv(atlas: Atlas) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=CSV_FIELDS, lineterminator="\n")
    w.writeheader()
    w.writerows({k: ("" if v is None else v) for k, v in r.items()} for r in rows(atlas))
    return buf.getvalue()


def short(c: Optional[Mapping]) -> str:
    """One table cell: unilateral, window, p50 latency, successes/n and the provenance letter."""
    if c is None:
        return "-"
    u = c.get("unilateral")
    parts = ["?" if u is None else {"yes": "yes", "no": "no", "conditional": "cond."}[unilateral_label(u)]]
    if c.get("window_s") is not None:
        parts.append(f"window {human_seconds(c['window_s'])}")
    if c.get("latency", {}).get("p50_s") is not None:
        parts.append(f"p50 {human_seconds(c['latency']['p50_s'])}")
    s = c.get("success", {})
    if s.get("n"):
        parts.append(f"{s['successes']}/{s['n']}")
    return f"{', '.join(parts)} [{_LETTER[c['provenance']]}]"


def matrix(atlas: Atlas) -> List[Dict[str, str]]:
    """Rail rows by action columns, each entry a ``short`` cell ("-" where the action does not apply)."""
    return [{"rail": r, **{a: short(atlas.cell(r, a)) for a in ACTION_NAMES}} for r in RAILS if r in atlas.cells]


def render_markdown(atlas: Atlas) -> str:
    m = matrix(atlas)
    cols = ["rail", *ACTION_NAMES]
    lines = [f"# Reversibility Atlas {atlas.version}", "",
             "| " + " | ".join(cols) + " |", "|" + "|".join(["---"] * len(cols)) + "|"]
    lines += ["| " + " | ".join(r[c] for c in cols) + " |" for r in m]
    n = atlas.counts()
    lines += ["", "Cell: unilateral (yes, no, cond.), window, p50 latency, successes/n, provenance. "
              "[M] measured, [D] documented, [A] assumed, [?] unknown, - not applicable. "
              + ", ".join(f"{n[p]} {p}" for p in PROVENANCE) + ". "
              "Test-mode trials certify the sandbox, not production rails."]
    return "\n".join(lines) + "\n"


# ----------------------------------------------------------------------------------------------------------------
# versions

@dataclass(frozen=True)
class Change:
    path: str
    old: Any
    new: Any


def _flatten(x: Any, prefix: str = "") -> Dict[str, Any]:
    if isinstance(x, Mapping):
        out: Dict[str, Any] = {}
        for k, v in x.items():
            out.update(_flatten(v, f"{prefix}.{k}" if prefix else str(k)))
        return out
    if isinstance(x, list):
        out = {}
        for i, v in enumerate(x):
            out.update(_flatten(v, f"{prefix}.{i}"))
        return out
    return {prefix: x}


def diff(old: Atlas, new: Atlas) -> List[Change]:
    """Every leaf that differs between two versions, by dotted path (``cells.card.void.latency.p50_s``);
    ``old`` or ``new`` is None where the leaf was added or removed. Source ``read`` dates and the
    ``generated_from`` block are compared too, so a refreshed source shows up."""
    a, b = _flatten(old.to_dict()), _flatten(new.to_dict())
    return [Change(k, a.get(k), b.get(k)) for k in sorted(set(a) | set(b)) if k not in a or k not in b
            or a[k] != b[k]]
