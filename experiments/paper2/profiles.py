"""Rail profiles for Paper 2 with provenance per field.

Starts from the modelling assumptions in config/rails.yaml and replaces a field
with its measurement when the measurement exists in results/paper2/raw:

  card.void, card.void_success          stripe_void.csv (E-R1)
  psp_token.void, psp_token.void_success same measurement (same PSP void path)
  reversal (onward custodial hop)       stripe_route.csv manual_hold arm, else
                                        stripe_transfer_reversal.csv (E-R1/E-R2)
  stablecoin observers                  base_observers.csv: one observer per RPC
                                        (E-R3), replacing the assumed chain
                                        receipt latency

The registered custodian-hop reversal evidence is the route file alone
(``Profiles.reversal``, ``Profiles.reversal_success``). Labelled
``exploratory (Amendment 2)``, ``Profiles.reversal_evidence`` also carries the
route-only, transfer-reversal-only and pooled evidence with the Clopper-Pearson
lower bound, the empirical latency sampler and the pre-specified homogeneity
check of each (Proposition E iii); pooled evidence is used only when the check
passes.

Every field is tagged measured / assumed with n, source file and its SHA-256,
and the result is written to results/paper2/derived/profiles_used.json so each
table names the inputs it used.
"""

from __future__ import annotations

import copy
import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from meridian.core.decision import G4
from meridian.rws.certify import Pooled, cp_lower, pool
from meridian.rws.rails import ObserverSpec, RailProfile, load_profiles
from meridian.rws.window import Sampler, empirical, lognormal

from .common import RAW, file_sha256, write_json

ASSUMED_REVERSAL = {"median": 1.5, "sigma": 0.5, "success": 0.995}  # used only until E-R1/E-R2 data exist
EXPLORATORY = "exploratory (Amendment 2)"
HOMOGENEITY_ALPHA = 0.05  # pre-specified level of the pooling check
ROUTE_ONLY, TRANSFER_ONLY, POOLED = "route-only", "transfer-reversal-only", "pooled"
NOT_POOLED = "not pooled: heterogeneous"


@dataclass
class ReversalEvidence:
    """One body of custodian-hop reversal evidence: counts, bound, latencies and (pooled only) the pooling check."""
    name: str                          # ROUTE_ONLY | TRANSFER_ONLY | POOLED
    successes: int
    n: int
    cp_lower: float                    # one-sided Clopper-Pearson lower bound at ``delta``
    delta: float
    latency: Sampler                   # empirical latency of the successful reversals
    sources: Tuple[str, ...]           # raw files
    certificate_used: str              # "pooled" or "unpooled": the one that may be certified
    pooling: str = ""                  # pooled evidence: "pooled" or NOT_POOLED
    homogeneity: Optional[Pooled] = None
    alpha: float = HOMOGENEITY_ALPHA
    label: str = EXPLORATORY


@dataclass
class Profiles:
    rails: Dict[str, RailProfile]
    reversal: Sampler
    reversal_success: float
    provenance: Dict[str, Dict] = field(default_factory=dict)
    base_delays: Optional[pd.DataFrame] = None  # per-RPC receipt delays (rows = transfers), if measured
    reversal_evidence: Dict[str, ReversalEvidence] = field(default_factory=dict)  # exploratory, by name

    def measured(self, key: str) -> bool:
        return self.provenance.get(key, {}).get("provenance") == "measured"


def _source(fn: str, n: int, **extra) -> Dict:
    p = os.path.join(RAW, fn)
    return {"provenance": "measured", "n": int(n), "source": f"results/paper2/raw/{fn}", "sha256": file_sha256(p),
            **extra}


def _ok(df: pd.DataFrame) -> pd.Series:
    return df["ok"].astype(str).str.lower().isin(["true", "1"])


def load(write: bool = True, delta: float = 0.05) -> Profiles:
    rails = load_profiles()
    prov: Dict[str, Dict] = {}
    for name, r in rails.items():
        for f_ in ("window", "observers", "decision", "void", "void_success", "escrow_latency"):
            prov[f"{name}.{f_}"] = {"provenance": "assumed", "source": "config/rails.yaml"}
    rev: Sampler = lognormal(ASSUMED_REVERSAL["median"], ASSUMED_REVERSAL["sigma"])
    rev_s = ASSUMED_REVERSAL["success"]
    prov["reversal"] = {"provenance": "assumed", "source": "experiments/paper2/profiles.py ASSUMED_REVERSAL"}
    prov["reversal_success"] = dict(prov["reversal"])

    p = os.path.join(RAW, "stripe_void.csv")
    if os.path.exists(p):
        df = pd.read_csv(p)
        ok = _ok(df)
        lat = df.loc[ok, "latency_s"].astype(float).to_numpy()
        if len(lat):
            k, n = int(ok.sum()), len(df)
            for rail in ("card", "psp_token"):
                rails[rail].void = empirical(lat)
                rails[rail].void_success = k / n
                prov[f"{rail}.void"] = _source("stripe_void.csv", len(lat), statistic="empirical latency")
                prov[f"{rail}.void_success"] = _source("stripe_void.csv", n, successes=k,
                                                       cp_lower=cp_lower(k, n, delta), delta=delta)

    route_df = transfer_df = None
    p = os.path.join(RAW, "stripe_route.csv")
    if os.path.exists(p):
        d = pd.read_csv(p)
        d = d[d.get("arm", pd.Series(dtype=str)) == "manual_hold"]
        if len(d):
            route_df = d.assign(ok=d["reversal"].astype(str) == "ok", latency_s=d.get("reversal_latency_s"))
    p = os.path.join(RAW, "stripe_transfer_reversal.csv")
    if os.path.exists(p):
        transfer_df = pd.read_csv(p)
    rev_file, rev_df = ("stripe_route.csv", route_df) if route_df is not None else \
        ("stripe_transfer_reversal.csv", transfer_df)
    if rev_df is not None:
        ok = _ok(rev_df)
        lat = rev_df.loc[ok, "latency_s"].astype(float).dropna().to_numpy()
        if len(lat):
            rev, rev_s = empirical(lat), int(ok.sum()) / len(rev_df)
            prov["reversal"] = _source(rev_file, len(lat), statistic="empirical latency")
            prov["reversal_success"] = _source(rev_file, len(rev_df), successes=int(ok.sum()),
                                               cp_lower=cp_lower(int(ok.sum()), len(rev_df), delta), delta=delta)
    evidence = _reversal_evidence({ROUTE_ONLY: ("stripe_route.csv", route_df),
                                   TRANSFER_ONLY: ("stripe_transfer_reversal.csv", transfer_df)}, delta, prov)

    base = None
    p = os.path.join(RAW, "base_observers.csv")
    if os.path.exists(p):
        df = pd.read_csv(p)
        cols = sorted(c for c in df.columns if c.startswith("rpc") and c.endswith("_delay_s"))
        if cols:
            base = df[cols].astype(float).fillna(np.inf)
            base.columns = [c[: -len("_delay_s")] for c in cols]
            obs: List[ObserverSpec] = []
            for c in base.columns:
                seen = base[c][np.isfinite(base[c])].to_numpy()
                obs.append(ObserverSpec(f"base_{c}", G4, _with_silence(seen, len(base))))
            sc = rails["stablecoin"]
            sc.observers = obs + [o for o in sc.observers if o.name != "chain_receipt"]
            prov["stablecoin.observers"] = _source("base_observers.csv", len(base), observers=list(base.columns),
                                                   note="facilitator record stays assumed")

    out = Profiles(rails, rev, rev_s, prov, base, evidence)
    if write:
        write_json("profiles_used", {"provenance": prov})
    return out


def _reversal_evidence(frames: Dict[str, Tuple[str, Optional[pd.DataFrame]]], delta: float,
                       prov: Dict[str, Dict]) -> Dict[str, ReversalEvidence]:
    """Exploratory evidence bodies from the route and transfer-reversal files (those present), plus the pooled one
    when both are. Adds ``reversal_evidence.*`` entries to ``prov``; the registered keys are not touched."""
    out: Dict[str, ReversalEvidence] = {}
    counts: Dict[str, Tuple[int, int]] = {}
    lats: Dict[str, np.ndarray] = {}
    for name, (fn, df) in frames.items():
        if df is None:
            continue
        ok = _ok(df)
        k, n = int(ok.sum()), len(df)
        lat = df.loc[ok, "latency_s"].astype(float).dropna().to_numpy()
        if not len(lat):
            continue
        counts[name], lats[name] = (k, n), lat
        out[name] = ReversalEvidence(name, k, n, cp_lower(k, n, delta), delta, empirical(lat), (fn,), "unpooled")
        prov[f"reversal_evidence.{name}"] = _source(fn, n, successes=k, cp_lower=cp_lower(k, n, delta), delta=delta,
                                                    label=EXPLORATORY)
    if len(out) == 2:
        h = pool(counts, lats, HOMOGENEITY_ALPHA)
        k, n = h.successes, h.n
        pooling = "pooled" if h.homogeneous else NOT_POOLED
        files = tuple(f for f, _ in frames.values())
        out[POOLED] = ReversalEvidence(POOLED, k, n, cp_lower(k, n, delta), delta,
                                       empirical(np.concatenate(list(lats.values()))), files,
                                       "pooled" if h.homogeneous else "unpooled", pooling, h)
        prov[f"reversal_evidence.{POOLED}"] = {
            "provenance": "measured", "label": EXPLORATORY, "n": n, "successes": k, "cp_lower": out[POOLED].cp_lower,
            "delta": delta, "source": [f"results/paper2/raw/{f}" for f in files],
            "sha256": [file_sha256(os.path.join(RAW, f)) for f in files], "pooling": pooling,
            "certificate_used": out[POOLED].certificate_used, "homogeneity_p": h.homogeneity_p,
            "homogeneous": h.homogeneous, "homogeneity_test": h.test, "alpha": HOMOGENEITY_ALPHA}
    return out


def _with_silence(seen: np.ndarray, n_total: int) -> Sampler:
    """Empirical delays where transfers never seen by this observer count as silent (inf)."""
    arr = np.concatenate([seen, np.full(n_total - len(seen), np.inf)])
    return empirical(arr)


def clone(p: Profiles) -> Profiles:
    return copy.deepcopy(p)
