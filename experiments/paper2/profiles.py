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

Every field is tagged measured / assumed with n, source file and its SHA-256,
and the result is written to results/paper2/derived/profiles_used.json so each
table names the inputs it used.
"""

from __future__ import annotations

import copy
import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from meridian.core.decision import G4
from meridian.rws.certify import cp_lower
from meridian.rws.rails import ObserverSpec, RailProfile, load_profiles
from meridian.rws.window import Sampler, empirical, lognormal

from .common import RAW, file_sha256, write_json

ASSUMED_REVERSAL = {"median": 1.5, "sigma": 0.5, "success": 0.995}  # used only until E-R1/E-R2 data exist


@dataclass
class Profiles:
    rails: Dict[str, RailProfile]
    reversal: Sampler
    reversal_success: float
    provenance: Dict[str, Dict] = field(default_factory=dict)
    base_delays: Optional[pd.DataFrame] = None  # per-RPC receipt delays (rows = transfers), if measured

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

    rev_file, rev_df = None, None
    p = os.path.join(RAW, "stripe_route.csv")
    if os.path.exists(p):
        d = pd.read_csv(p)
        d = d[d.get("arm", pd.Series(dtype=str)) == "manual_hold"]
        if len(d):
            rev_file, rev_df = "stripe_route.csv", d.assign(ok=d["reversal"].astype(str) == "ok",
                                                            latency_s=d.get("reversal_latency_s"))
    if rev_df is None and os.path.exists(os.path.join(RAW, "stripe_transfer_reversal.csv")):
        rev_file, rev_df = "stripe_transfer_reversal.csv", pd.read_csv(os.path.join(RAW, "stripe_transfer_reversal.csv"))
    if rev_df is not None:
        ok = _ok(rev_df)
        lat = rev_df.loc[ok, "latency_s"].astype(float).dropna().to_numpy()
        if len(lat):
            rev, rev_s = empirical(lat), int(ok.sum()) / len(rev_df)
            prov["reversal"] = _source(rev_file, len(lat), statistic="empirical latency")
            prov["reversal_success"] = _source(rev_file, len(rev_df), successes=int(ok.sum()),
                                               cp_lower=cp_lower(int(ok.sum()), len(rev_df), delta), delta=delta)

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

    out = Profiles(rails, rev, rev_s, prov, base)
    if write:
        write_json("profiles_used", {"provenance": prov})
    return out


def _with_silence(seen: np.ndarray, n_total: int) -> Sampler:
    """Empirical delays where transfers never seen by this observer count as silent (inf)."""
    arr = np.concatenate([seen, np.full(n_total - len(seen), np.inf)])
    return empirical(arr)


def clone(p: Profiles) -> Profiles:
    return copy.deepcopy(p)
