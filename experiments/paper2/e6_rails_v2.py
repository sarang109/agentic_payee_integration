"""E6': residual loss by rail, diversion class, mode and correlation model.

Replaces the archived E6 table for Paper 2. Residual loss = 1 - probability
that the diversion is undone, at the window level:

  first-hop   PRE (no post-authorization control: loss 1); POST on rails with
              a capture window; ESCROW with the fixed 600 s window and with
              the T4 window (amount 1,000); instant rails have no POST
  custodian   the onward custodial hop after capture: without a hold it is
              outside the controlled set (T3d, loss 1); with a payout hold
              sized to reach 0.99 (scheduler2) it is undone by a transfer
              reversal (latency and success from E-R2 when measured)

Every catch is computed under the independent, failure-domain, copula and
robust-LP models (engine.py) for each correlation scenario. The main table has
one row per rail, class, mode and f: the measured scenario where the rail's
observers are measured, otherwise the independent-model value labelled assumed
(`structural` for PRE and no-hold rows, which use no observers); the full model
x scenario grid is the supplement table e6_rails_v2_grid.
"""

from __future__ import annotations

import pandas as pd

from meridian.core.decision import G3
from meridian.rws import scheduler2 as S
from meridian.rws.escrow import mc_catch, optimal_window

from . import profiles
from .common import QUICK, SEED, write_json, write_table
from .engine import (ESCROW_SUCCESS, MODELS, STRUCTURAL, correlation_scenarios, corr_for, custom_input, guarantee,
                     main_rows, mode_input)

PHI, PRIOR, AMOUNT = 0.02 / 3600, 0.002, 1_000.0
CUSTODIAL = ("card", "psp_token", "wallet", "bnpl")
INSTANT = ("a2a_instant", "stablecoin")


def run() -> dict:
    prof = profiles.load()
    scen = correlation_scenarios()
    n_slack, n_joint, n_mc = (41, 5_000, 20_000) if QUICK else (101, 100_000, 100_000)
    rows = []

    def add(rail, cls, mode, mi, f, detail="", structural=False):
        prov = STRUCTURAL if structural else prof.provenance.get(f"{rail}.observers", {}).get("provenance", "assumed")
        for sc in scen:
            row = {"rail": rail, "class": cls, "mode": mode, "f": f, "scenario": sc["label"], "detail": detail,
                   "observers_provenance": prov}
            if mi is None:
                row.update({m: 1.0 for m in MODELS})
            else:
                C = corr_for(mi, sc)
                row.update({m: 1.0 - guarantee(mi, f, m, gamma=sc["gamma"], corr=C, seed=SEED, n_joint=n_joint)
                            for m in MODELS})
            rows.append(row)

    for k, rail in enumerate(CUSTODIAL + INSTANT):
        p = prof.rails[rail]
        for f in (0, 1):
            add(rail, "first-hop", "PRE", None, f, structural=True)
            if rail in CUSTODIAL:
                add(rail, "first-hop", "POST", mode_input(p, "POST", SEED + k, n_slack=n_slack), f)
            else:
                add(rail, "first-hop", "ESCROW 600 s", mode_input(p, "ESCROW", SEED + k, n_slack=n_slack), f)
                c = mc_catch([o.latency for o in p.observers], f, p.decision, p.escrow_latency, ESCROW_SUCCESS,
                             n=n_mc, seed=SEED + k)
                w, _ = optimal_window(c, AMOUNT * PRIOR, PHI, w_max=7 * 86_400, refine=False)
                add(rail, "first-hop", "ESCROW T4", mode_input(p, "ESCROW", SEED + k, n_slack=n_slack,
                                                                escrow_window=w), f, f"w* = {w:.1f} s")
            if rail in CUSTODIAL:
                add(rail, "custodian", "no hold", None, f, "onward hop outside C (T3d)", structural=True)
                obs = p.observers_at(G3)
                if len(obs) < f + 1:
                    add(rail, "custodian", "payout hold", None, f,
                        f"{len(obs)} onward-hop observer(s), fewer than f+1: L_j = 0")
                    continue
                c = mc_catch([o.latency for o in obs], f, p.decision, prof.reversal, prof.reversal_success, n=n_mc,
                             seed=SEED + 100 + k)
                plan = S.schedule_route([S.HopInput(1, True, [S.HopOption(S.HOLD, c, phi=PHI, w_max=7 * 86_400)])],
                                        AMOUNT, PRIOR, target=0.99)
                w = plan.hops[0].hold_s if plan.mode == "PLAN" else 7 * 86_400.0
                mi = custom_input(rail, "HOLD", [o.name for o in obs], [o.latency for o in obs], w, p.decision,
                                  prof.reversal, prof.reversal_success, SEED + 100 + k, n_slack=n_slack)
                add(rail, "custodian", "payout hold", mi, f, f"hold = {w:.1f} s")
    main = main_rows(rows, ("rail", "class", "mode", "f", "detail"), list(MODELS), scen, ("independent",))
    write_table("e6_rails_v2", pd.DataFrame(main), "E6': residual loss by rail, diversion class and mode",
                note="Presentation restructured under Amendment 2 (A3, exploratory label): the registered values are "
                     "unchanged; "
                     "observers_provenance and model_spread are added columns. "
                     "Residual loss = 1 - undo probability (window level). observers_provenance: measured rows use "
                     "the measured correlation scenario with all four models (model_spread: largest minus "
                     "smallest); assumed rows show the independent-model value only, because the correlation "
                     "models add nothing to assumed inputs; structural "
                     "rows (no hold, PRE) use no observers. Inputs and their provenance in "
                     "results/paper2/derived/profiles_used.json. Full model x scenario grid: "
                     "tables/supplement/e6_rails_v2_grid.")
    write_table("e6_rails_v2_grid", pd.DataFrame(rows), "E6': residual loss by rail, diversion class, mode and "
                "correlation model, full grid",
                note="Residual loss = 1 - undo probability (window level). Where observers_provenance is assumed, "
                     "the scenarios are sensitivity inputs, not findings.", supplement=True)
    write_json("e6_rails_v2", {"rows": rows, "scenarios": [s["label"] for s in scen]})
    return {"rows": len(rows), "main_rows": len(main)}
