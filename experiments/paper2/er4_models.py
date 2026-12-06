"""E-R4: how much does each correlation model lower the guarantee?

Rail x mode x f x scenario: the window guarantee under the independent,
failure-domain (common cause gamma), Gaussian-copula and robust-LP models, and
the provisioning N_min (identical copies of the rail's fastest observer needed
to reach 0.99) under each. POST for rails with a capture window, ESCROW (fixed
600 s) for instant rails. The scenario is measured (E-R3) when the Base
Sepolia data exist, otherwise the assumed sensitivity grid; rails other than
the stablecoin get the measured correlation only as a sensitivity input.

Two tables. The main table has one row per rail, mode and f: the measured
scenario where the rail's observers are measured, otherwise the independent-
model value labelled assumed (the correlation models add nothing to assumed
inputs). The full model x scenario grid is the supplement table
er4_models_grid.
"""

from __future__ import annotations

import pandas as pd

from . import profiles
from .common import QUICK, SEED, write_json, write_table
from .engine import MODELS, correlation_scenarios, corr_for, guarantee, main_rows, mode_input, n_min

RAILS = (("card", "POST"), ("psp_token", "POST"), ("wallet", "POST"), ("bnpl", "POST"),
         ("a2a_instant", "ESCROW"), ("stablecoin", "ESCROW"))
TARGET = 0.99


def run() -> dict:
    prof = profiles.load()
    scen = correlation_scenarios()
    n_slack, n_joint = (41, 5_000) if QUICK else (101, 100_000)
    rows = []
    for k, (rail, mode) in enumerate(RAILS):
        mi = mode_input(prof.rails[rail], mode, SEED + k, n_slack=n_slack)
        if mi is None:
            continue
        prov = prof.provenance.get(f"{rail}.observers", {}).get("provenance", "assumed")
        for f in (0, 1):
            for sc in scen:
                C = corr_for(mi, sc)
                row = {"rail": rail, "mode": mode, "f": f, "N": len(mi.observers), "scenario": sc["label"],
                       "observers": prov, "observers_provenance": prov}
                for m in MODELS:
                    row[m] = guarantee(mi, f, m, gamma=sc["gamma"], corr=C, seed=SEED, n_joint=n_joint)
                for m in MODELS:
                    row[f"N_min_{m}"] = n_min(mi, f, m, TARGET, gamma=sc["gamma"], rho=sc["rho"], seed=SEED)
                rows.append(row)
    value_cols = list(MODELS) + [f"N_min_{m}" for m in MODELS]
    main = main_rows(rows, ("rail", "mode", "f"), value_cols, scen, ("independent", "N_min_independent"))
    write_table("er4_models", pd.DataFrame(main), "E-R4: guarantee and N_min, one row per rail, mode and f",
                note="Presentation restructured under Amendment 2 (A3, exploratory label): the registered values are "
                     "unchanged; "
                     "observers_provenance and model_spread are added columns. "
                     "Guarantee = Pr[at least f+1 observers on time] x response success, averaged over the slack "
                     "distribution. N_min: copies of the fastest observer to reach 0.99 (blank: not reachable "
                     "with 12). observers_provenance: measured rows use the measured correlation scenario with "
                     "all four models (model_spread: largest minus smallest); assumed rows show the "
                     "independent-model point value only, because the correlation models add nothing to "
                     "assumed inputs. The stablecoin's facilitator record "
                     "stays assumed. Full model x scenario grid: tables/supplement/er4_models_grid.")
    write_table("er4_models_grid", pd.DataFrame(rows), "E-R4: guarantee and N_min by correlation model, full grid",
                note="Guarantee = Pr[at least f+1 observers on time] x response success, averaged over the slack "
                     "distribution. N_min: copies of the fastest observer to reach 0.99 (blank: not reachable "
                     "with 12). Domain model: one common cause of probability gamma. Robust: T2 LP on the copula "
                     "model's marginal and pairwise on-time probabilities. Where observers_provenance is assumed, "
                     "the scenarios are sensitivity inputs, not findings.", supplement=True)
    write_json("er4_models", {"scenarios": [{k: v for k, v in s.items() if k != "corr"} for s in scen],
                              "rows": rows})
    return {"rows": len(rows), "main_rows": len(main), "scenarios": [s["label"] for s in scen]}
