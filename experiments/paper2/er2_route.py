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

Exploratory (Amendment 2), kept apart from the registered tables and from H12:
``er2_route_certified`` sizes the same hold with the Clopper-Pearson lower
bound as success probability for each body of reversal evidence (route-only,
transfer-reversal-only, pooled when the homogeneity check allows it) and
reports PLAN or REJECT; a REJECT is ``evidence-limited`` when the bound is
below the target (no hold helps) and ``control-limited`` otherwise.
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
from .profiles import EXPLORATORY, POOLED, ROUTE_ONLY, TRANSFER_ONLY
from .common import QUICK, SEED, quantiles, reg_value, registration, require_raw, write_json, write_table

PHI = 0.02 / 3600      # friction per second held (meridian.rws.scheduler escrow_cost_per_hour)
PRIOR = 0.002          # deviation prior after a G2 allow (meridian.rws.scheduler p_post_g2)
AMOUNTS = (100.0, 1_000.0, 10_000.0)
TARGET = 0.99
W_MAX = 7 * 86_400.0
MC_SEEDS = 5           # Monte Carlo seeds over which the exploratory hold is also reported (min, max)
HYPOTHETICAL_N = 299   # zero-failure trials that certify TARGET at delta = 0.05 (Proposition E, k = 1)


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


def certified_rows(prof: profiles.Profiles, n: int, delta: float = 0.05) -> pd.DataFrame:
    """Exploratory: the hold sized to TARGET with each body of reversal evidence at its Clopper-Pearson bound,
    f = 0 and 1, plus the labelled planning row for HYPOTHETICAL_N clean outcomes (not data)."""
    card = prof.rails["card"]
    obs = [o.latency for o in card.observers_at(G3)]
    bodies = [(ev.name, "data", ev.successes, ev.n, ev.cp_lower, ev.latency, ev.pooling or "none",
               ev.certificate_used) for ev in prof.reversal_evidence.values()]
    ref = prof.reversal_evidence.get(TRANSFER_ONLY) or prof.reversal_evidence.get(ROUTE_ONLY)
    if ref is not None:
        bodies.append((f"hypothetical {HYPOTHETICAL_N}", "planning row (not data)", HYPOTHETICAL_N, HYPOTHETICAL_N,
                       cp_lower(HYPOTHETICAL_N, HYPOTHETICAL_N, delta), ref.latency, "none", "unpooled"))
    rows = []
    for name, kind, k, n_obs, s_e, latency, pooling, used in bodies:
        for f in (0, 1):
            holds = []   # hold per Monte Carlo seed; the first seed is the registered one (SEED + f)
            for j in range(MC_SEEDS):
                c = mc_catch(obs, f, card.decision, latency, s_e, n=n, seed=SEED + f + 1_000 * j)
                plan = S.schedule_route([S.HopInput(1, True, [S.HopOption(S.HOLD, c, phi=PHI, w_max=W_MAX)])],
                                        AMOUNTS[0], PRIOR, target=TARGET)
                if j == 0:
                    first = plan, c
                if plan.mode == "PLAN":
                    holds.append(plan.hops[0].hold_s)
            plan, c = first
            w = plan.hops[0].hold_s if plan.mode == "PLAN" else None
            reason = "" if plan.mode == "PLAN" else "evidence-limited" if s_e < TARGET else "control-limited"
            rows.append({"evidence": name, "kind": kind, "successes": k, "n": n_obs, "cp_lower": s_e,
                         "pooling": pooling, "certificate_used": used, "f": f, "plan": plan.mode,
                         "hold_s": w if w is not None else float("nan"),
                         "residual_loss": 1 - c(w) if w is not None else float("nan"),
                         "hold_s_seed_min": min(holds) if holds else float("nan"),
                         "hold_s_seed_max": max(holds) if holds else float("nan"),
                         "residual_loss_at_cap": 1 - c(W_MAX), "reason": reason, "label": EXPLORATORY})
    return pd.DataFrame(rows)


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
                hop = [S.HopInput(1, True, [S.HopOption(S.HOLD, c, phi=PHI, w_max=W_MAX)])]
                plan = S.schedule_route(hop, amount, PRIOR)
                w = plan.hops[0].hold_s
                rows.append({"f": f, "success": label, "amount": amount, "mode": "HOLD (T4)", "hold_s": w,
                             "residual_loss": 1 - c(w), "friction": PHI * w})
            tgt = S.schedule_route([S.HopInput(1, True, [S.HopOption(S.HOLD, c, phi=PHI, w_max=W_MAX)])],
                                   AMOUNTS[0], PRIOR, target=TARGET)
            w = tgt.hops[0].hold_s if tgt.mode == "PLAN" else W_MAX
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
    out = {"measured": arms.to_dict(orient="records"), "verdict": verdict}
    if prof.reversal_evidence:
        cert = certified_rows(prof, 10_000 if QUICK else 50_000)
        write_table("er2_route_certified", cert,
                    f"E-R2, {EXPLORATORY}: custodian hold sized to {TARGET} with certified reversal evidence",
                    note="Not registered; H12 above is unchanged. Success probability = one-sided Clopper-Pearson "
                         f"lower bound at delta = 0.05 (cap {W_MAX / 86_400:.0f} days). Pooled = route plus "
                         "transfer-reversal outcomes, used only if the pre-specified homogeneity check passes "
                         "(Fisher exact on counts, Kolmogorov-Smirnov on latencies, alpha = 0.05); otherwise flagged "
                         f"'{profiles.NOT_POOLED}'. REJECT is evidence-limited when the bound is below the target. "
                         "hold_s uses the registered seed; hold_s_seed_min/max span "
                         f"{MC_SEEDS} Monte Carlo seeds (sampling noise of the hold). The hypothetical row is a "
                         "planning row, not data. Onward-hop observers are assumed (config/rails.yaml).")
        out["exploratory_certified"] = {
            "label": EXPLORATORY, "target": TARGET, "monte_carlo_samples": 10_000 if QUICK else 50_000,
            "rows": cert.to_dict(orient="records"),
            "pooling": {k: v.pooling for k, v in prof.reversal_evidence.items() if k == POOLED}}
    write_json("er2_route", out)
    return verdict
