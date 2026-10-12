"""E-R2: does a controlled payout hold fix the custodian row, and at what friction?

Measured part (results/paper2/raw/stripe_route.csv): per arm, the reversal
outcome after the onward hop ran (no hold) or was held (manual payouts), its
latency, and the connected balance before and after. Funds count as still
controllable when the reversal succeeded and the balance ended no lower than
before the transfer (the reversal took back the transferred funds). A no-hold
trial whose payout did not go out (refused) never ran the onward hop: it is
excluded and counted in ``excluded_invalid``.

Model part: the onward hop is detected by the platform's G3 observers
(platform transfer record, PSP transfer webhook; assumed latencies from
config/rails.yaml) and undone by a transfer reversal with the measured latency
and success, inside a hold of w seconds. Residual loss is 1 - catch(w) for the
hold chosen by scheduler2 (T4) and for fixed holds of 1 h and 24 h, f = 0, 1.
H12 asks for residual loss <= 0.01 with the manual hold; the hold rule is a
registration parameter (provisional: the hold scheduler2 sizes to reach catch
0.99).
"""

from __future__ import annotations

import os

import numpy as np
import pandas as pd

from meridian.core.decision import G3
from meridian.rws import scheduler2 as S
from meridian.rws.certify import cp_lower
from meridian.rws.escrow import mc_catch

from . import profiles
from .common import QUICK, SEED, quantiles, reg_value, registration, require_raw, write_json, write_table

PHI = 0.02 / 3600      # friction per second held (meridian.rws.scheduler escrow_cost_per_hour)
PRIOR = 0.002          # deviation prior after a G2 allow (meridian.rws.scheduler p_post_g2)
AMOUNTS = (100.0, 1_000.0, 10_000.0)
TARGET = 0.99


def measured_arms(path: str) -> pd.DataFrame:
    df = pd.read_csv(path)
    payout = df.get("payout_state", pd.Series("", index=df.index)).fillna("").astype(str)
    invalid = (df["arm"] == "no_hold") & ~payout.isin(["pending", "in_transit", "paid"])
    rows = []
    for arm, d in df[~invalid].groupby("arm"):
        ok = d["reversal"].astype(str) == "ok" if "reversal" in d else pd.Series(False, index=d.index)
        if "balance_change" in d:
            ctrl = ok & (d["balance_change"].astype(float) >= 0)
        else:  # rows without the before/after balances
            bal = d.get("balance_available", pd.Series(np.nan, index=d.index)).astype(float) + \
                d.get("balance_pending", pd.Series(0.0, index=d.index)).astype(float)
            ctrl = ok & (bal >= 0)
        lat = quantiles(d.loc[ok, "reversal_latency_s"]) if "reversal_latency_s" in d else {}
        rows.append({"arm": arm, "n": len(d), "reversal_ok": int(ok.sum()), "controllable": int(ctrl.sum()),
                     "controllable_rate": ctrl.mean(), "cp_lower_95": cp_lower(int(ctrl.sum()), len(d), 0.05),
                     "residual_loss_measured": 1 - ctrl.mean(), "reversal_p50_s": lat.get("p50"),
                     "reversal_p90_s": lat.get("p90"),
                     "payout_states": "; ".join(f"{k}: {v}" for k, v in
                                                d.get("payout_state", pd.Series(dtype=str)).fillna("none")
                                                .value_counts().items())})
    out = pd.DataFrame(rows)
    out["excluded_invalid"] = [int(invalid[df["arm"] == a].sum()) for a in out["arm"]]
    return out


def run() -> dict:
    (path,) = require_raw("stripe_route.csv")
    arms = measured_arms(path)
    prof = profiles.load()
    card = prof.rails["card"]
    obs = [o.latency for o in card.observers_at(G3)]
    n = 20_000 if QUICK else 100_000
    rows = []
    for f in (0, 1):
        for label, s_e in (("point", prof.reversal_success),
                           ("certified", prof.provenance["reversal_success"].get("cp_lower", prof.reversal_success))):
            c = mc_catch(obs, f, card.decision, prof.reversal, s_e, n=n, seed=SEED + f)
            for amount in AMOUNTS:
                hop = [S.HopInput(1, True, [S.HopOption(S.HOLD, c, phi=PHI, w_max=7 * 86_400)])]
                plan = S.schedule_route(hop, amount, PRIOR)
                w = plan.hops[0].hold_s
                rows.append({"f": f, "success": label, "amount": amount, "mode": "HOLD (T4)", "hold_s": w,
                             "residual_loss": 1 - c(w), "friction": PHI * w})
            tgt = S.schedule_route([S.HopInput(1, True, [S.HopOption(S.HOLD, c, phi=PHI, w_max=7 * 86_400)])],
                                   AMOUNTS[0], PRIOR, target=TARGET)
            w = tgt.hops[0].hold_s if tgt.mode == "PLAN" else 7 * 86_400.0
            rows.append({"f": f, "success": label, "amount": None, "mode": f"HOLD (target {TARGET})", "hold_s": w,
                         "residual_loss": 1 - c(w), "friction": PHI * w})
            for w in (3600.0, 86_400.0):
                rows.append({"f": f, "success": label, "amount": None, "mode": f"HOLD fixed {int(w)} s", "hold_s": w,
                             "residual_loss": 1 - c(w), "friction": PHI * w})
    model = pd.DataFrame(rows)
    write_table("er2_route_measured", arms, "E-R2: card -> platform -> connected account -> payout (Stripe test mode)",
                note="Controllable: the reversal succeeded and the connected balance ended no lower than before "
                     "the transfer.")
    write_table("er2_route_hold", model, "E-R2: custodian hop under a payout hold (residual loss = 1 - catch)",
                note="Onward-hop observers from config/rails.yaml (assumed); reversal latency and success as "
                     f"recorded in results/paper2/derived/profiles_used.json. Friction {PHI * 3600:.2f} per hour held.")
    reg = registration()
    rule, settled = reg_value(reg, "hypotheses.H12.parameters.hold_rule", f"HOLD (target {TARGET})")
    h = model[(model["mode"] == rule) & (model["success"] == "point")]
    verdict = {"H12_hold_rule": rule, "H12_rule_settled": settled,
               "H12_max_residual_loss": float(h["residual_loss"].max()),
               "H12_supported": bool(h["residual_loss"].max() <= 0.01),
               "reversal_provenance": prof.provenance["reversal"]}
    write_json("er2_route", {"measured": arms.to_dict(orient="records"), "verdict": verdict})
    return verdict
