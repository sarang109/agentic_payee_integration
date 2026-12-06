"""Output layout and manifest for Paper 2 results (results/paper2)."""

from __future__ import annotations

import hashlib
import json
import os
from typing import Any, Dict, List, Optional

import pandas as pd

from ..common import RESULTS, ROOT, environment

P2 = os.path.join(RESULTS, "paper2")
RAW = os.path.join(P2, "raw")          # measurements (inputs); written only by experiments/measure
DERIVED = os.path.join(P2, "derived")  # JSON written by the runners
TABLES = os.path.join(P2, "tables")
SUPPLEMENT = "supplement"              # subfolder of tables/ for full grids and exploratory detail
FIGURES = os.path.join(P2, "figures")
SEED = int(os.environ.get("MERIDIAN_P2_SEED", "20261012"))
QUICK = os.environ.get("MERIDIAN_QUICK", "0") == "1"


def ensure_dirs() -> None:
    for d in (DERIVED, TABLES, FIGURES):
        os.makedirs(d, exist_ok=True)


class Skip(Exception):
    """A runner cannot run because a measured input is missing."""


def raw_path(name: str) -> str:
    return os.path.join(RAW, name)


def require_raw(*names: str) -> List[str]:
    missing = [n for n in names if not os.path.exists(raw_path(n))]
    if missing:
        raise Skip("missing measured input: " + ", ".join(f"results/paper2/raw/{m}" for m in missing))
    return [raw_path(n) for n in names]


def write_json(name: str, obj: Any) -> str:
    ensure_dirs()
    path = os.path.join(DERIVED, f"{name}.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=2, sort_keys=True, default=str)
    return path


def write_table(name: str, df: pd.DataFrame, title: str, note: Optional[str] = None, index: bool = False,
                floatfmt: str = ".6g", supplement: bool = False) -> str:
    """Write ``name.md`` and ``name.csv`` under tables/, or under tables/supplement/ when ``supplement``."""
    ensure_dirs()
    folder = os.path.join(TABLES, SUPPLEMENT) if supplement else TABLES
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{name}.md")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(f"### {title}\n\n")
        fh.write(df.to_markdown(index=index, floatfmt=floatfmt))
        fh.write("\n")
        if note:
            fh.write(f"\n{note}\n")
    df.to_csv(os.path.join(folder, f"{name}.csv"), index=index)
    return path


def figure_path(name: str) -> str:
    ensure_dirs()
    return os.path.join(FIGURES, f"{name}.png")


def file_sha256(path: str) -> str:
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def walk_files(folder: str) -> List[str]:
    """Every file under ``folder``, subfolders included, in a stable order."""
    out: List[str] = []
    for root, dirs, files in os.walk(folder):
        dirs.sort()
        out += [os.path.join(root, fn) for fn in sorted(files)]
    return out


def manifest(status: Dict[str, Any]) -> str:
    """SHA-256 of every input measurement and every output, with the run
    environment (commit, versions, seed) and each runner's status."""
    entries: List[Dict[str, Any]] = []
    for folder in (RAW, DERIVED, TABLES, FIGURES):
        for p in walk_files(folder):
            entries.append({"path": os.path.relpath(p, ROOT), "sha256": file_sha256(p), "bytes": os.path.getsize(p)})
    out = os.path.join(P2, "MANIFEST.sha256.json")
    env = environment()
    env["seed_p2"] = SEED
    with open(out, "w", encoding="utf-8") as fh:
        json.dump({"environment": env, "status": status, "files": entries}, fh, indent=2)
    return out


def registration() -> Dict[str, Any]:
    """Parameters from preregistration/paper2.yaml. ``settled`` is false while
    any value is still marked `confirm`; runners then use the provisional
    defaults they name and say so in their output."""
    import yaml

    with open(os.path.join(ROOT, "preregistration", "paper2.yaml"), encoding="utf-8") as fh:
        reg = yaml.safe_load(fh) or {}
    from ..prereg import p2_status

    reg["_status"] = p2_status()
    return reg


def reg_value(reg: Dict[str, Any], path: str, default: Any) -> tuple:
    """(value, settled) for a dotted path; `confirm` or missing gives the default."""
    cur: Any = reg
    for k in path.split("."):
        if not isinstance(cur, dict) or k not in cur:
            return default, False
        cur = cur[k]
    if cur is None or cur == "confirm":
        return default, False
    return cur, True


def quantiles(x, qs=(0.5, 0.9, 0.99)) -> Dict[str, float]:
    import numpy as np

    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    if not len(x):
        return {f"p{int(q * 100)}": float("nan") for q in qs} | {"max": float("nan")}
    return {f"p{int(q * 100)}": float(np.quantile(x, q)) for q in qs} | {"max": float(x.max())}
