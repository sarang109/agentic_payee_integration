"""E-R6: adversary-class gap (T1) on the rail profiles.

For each rail mode with at least f+1 observers: L_f against the
realization-aware adversary, P_obl against the worst fixed suppressed set, and
the T1 upper end 1 - (1 - L_f)/C(N, f). Delays are independent draws from the
profile marginals; for the stablecoin with Base Sepolia data the RPC delays are
resampled jointly by transfer (the facilitator record stays an independent,
assumed observer).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from . import profiles
from .common import QUICK, SEED, write_json, write_table
from .engine import adversary_gap, mode_input
from .er4_models import RAILS


def _joint_stablecoin(prof, mi, rng, n) -> np.ndarray:
    base = prof.base_delays.to_numpy()
    rows = base[rng.integers(0, len(base), n)]
    cols = []
    names = list(prof.base_delays.columns)
    for k, o in enumerate(mi.observers):
        if o.startswith("base_") and o[5:] in names:
            cols.append(rows[:, names.index(o[5:])])
        else:
            cols.append(mi.marginals[rng.integers(0, len(mi.marginals), n), k])
    return np.stack(cols, axis=1)


def run() -> dict:
    prof = profiles.load()
    n = 5_000 if QUICK else 50_000
    rows = []
    for k, (rail, mode) in enumerate(RAILS):
        mi = mode_input(prof.rails[rail], mode, SEED + k)
        if mi is None:
            continue
        joint = None
        if rail == "stablecoin" and prof.base_delays is not None:
            joint = _joint_stablecoin(prof, mi, np.random.default_rng(SEED), n)
        for f in (1, 2):
            if len(mi.observers) < f + 1:
                continue
            g = adversary_gap(mi, f, joint=joint, seed=SEED + f, n_joint=n)
            rows.append({"rail": rail, "mode": mode, "N": len(mi.observers), "f": f,
                         "delays": "measured joint" if joint is not None else "independent",
                         "L_f (realization-aware)": g["L_f"], "P_obl (oblivious)": g["P_obl"],
                         "T1 upper": g["upper"], "worst fixed set": ", ".join(g["worst_F"])})
    t = pd.DataFrame(rows)
    write_table("er6_adversary", t, "E-R6: undo probability by adversary class (T1)",
                note="P_obl is the minimum over fixed suppressed sets; T1 guarantees L_f <= P_obl <= upper.")
    write_json("er6_adversary", {"rows": rows})
    return {"rows": len(rows)}
