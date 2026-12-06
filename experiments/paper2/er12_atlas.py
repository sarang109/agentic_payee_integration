"""E-R12: render the Reversibility Atlas (deliverable D1) from config/atlas.yaml.

The Atlas states, per rail and post-authorization action, whether the verifier can
act unilaterally, the window, measured latency and success, the finality horizon,
failure modes and the source of each fact (measured, documented, assumed or
unknown). The runner validates the file, checks every measured value against the
derived result it cites, takes finality horizons from ``finality_horizon_s`` in
the derived E-R1 file where that exists, writes the main table
(``tables/er12_atlas``) and the full dataset (CSV, JSON with the version, and
Markdown) to ``results/paper2/atlas``. Nothing is measured here.
"""

from __future__ import annotations

import hashlib
import json
import os
from typing import Dict, Optional

import pandas as pd
import yaml

from meridian.rws import atlas as A

from ..common import ROOT
from . import common as P2C
from .common import Skip, write_json, write_table


def atlas_dir() -> str:
    """results/paper2/atlas, next to the tables folder."""
    return os.path.join(os.path.dirname(P2C.TABLES), "atlas")


def write_dataset(atlas: A.Atlas, folder: Optional[str] = None, config_path: Optional[str] = None) -> Dict[str, str]:
    """atlas.csv (long format), atlas.json (the Atlas with its version and cell counts) and atlas.md."""
    folder = folder or atlas_dir()
    os.makedirs(folder, exist_ok=True)
    with open(config_path or A._CONFIG, "rb") as fh:
        config_sha = hashlib.sha256(fh.read()).hexdigest()
    paths = {"csv": os.path.join(folder, "atlas.csv"), "json": os.path.join(folder, "atlas.json"),
             "markdown": os.path.join(folder, "atlas.md")}
    with open(paths["csv"], "w", encoding="utf-8", newline="") as fh:
        fh.write(A.render_csv(atlas))
    with open(paths["json"], "w", encoding="utf-8") as fh:
        json.dump({"atlas_version": atlas.version, "cells_by_provenance": atlas.counts(),
                   "config_sha256": config_sha, "atlas": atlas.to_dict()}, fh, indent=2, sort_keys=True, default=str)
    with open(paths["markdown"], "w", encoding="utf-8") as fh:
        fh.write(A.render_markdown(atlas))
    return paths


def run() -> dict:
    try:
        atlas = A.Atlas.load()
        A.validate(atlas)
    except (OSError, ValueError, yaml.YAMLError) as e:
        raise Skip(f"config/atlas.yaml cannot be validated: {e}")
    missing = [p for p in A.derived_files(atlas) if not os.path.exists(os.path.join(ROOT, p))]
    if missing:
        raise Skip("missing derived input: " + ", ".join(missing))
    problems = A.check_measured(atlas, ROOT)
    if problems:
        raise ValueError("Atlas measured cells disagree with the results:\n  - " + "\n  - ".join(problems))
    overlaid = A.overlay_finality(atlas, ROOT)
    A.validate(atlas)
    counts = atlas.counts()
    write_table("er12_atlas", pd.DataFrame(A.matrix(atlas)), f"E-R12: Reversibility Atlas {atlas.version}",
                note=("Cell: unilateral (yes, no, cond.), window, p50 latency, successes/n, provenance. "
                      "[M] measured, [D] documented, [A] assumed, [?] unknown, - not applicable. "
                      + ", ".join(f"{counts[p]} {p}" for p in A.PROVENANCE) + " cells. Test-mode trials certify "
                      "the sandbox, not production rails. Full dataset: results/paper2/atlas."))
    files = write_dataset(atlas)
    write_json("er12_atlas", {"atlas_version": atlas.version, "cells_by_provenance": counts,
                              "finality_from_derived": overlaid,
                              "files": {k: os.path.relpath(v, ROOT) for k, v in files.items()}})
    return {"atlas_version": atlas.version, "cells": counts, "finality_from_derived": overlaid}
