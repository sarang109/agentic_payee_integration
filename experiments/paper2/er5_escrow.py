"""E-R5: optimal escrow window (T4) against the fixed 600 s window.

For the instant rails (a2a_instant, stablecoin) the catch is
c(w) = Pr[d_(f+1) + d_d + d_e <= w] * 0.999 from the rail profile (Monte Carlo
with common random numbers), the friction is 0.02 per hour held, and the
amount at risk is kappa = amount * 0.002 (the scheduler's prior after a G2
allow). The table compares w*(kappa) with 600 s on cost and catch (H13: lower
cost, catch within the registered tolerance of the 600 s catch); the figure
shows w*(kappa).

Exploratory (Amendment 2), computed from the same catch curves and leaving the
H13 computation above untouched:
  friction sweep      w*(kappa) against 600 s at phi = 0.005, 0.02 and 0.1 per hour
  documented delays   the cost and catch of holding for each payout delay in
                      Stripe's documentation (DOCUMENTED below, with the URL, the
                      date it was read and the documented wording) instead of 600 s
A documented delay stands for how long a platform holds funds before they can
move onward; business days are taken as 24 h each (weekends and holidays would
only lengthen them), so the documented baselines are lower bounds on the delay.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from meridian.rws.escrow import cost, hold_for_target, mc_catch, optimal_window

from . import profiles
from .common import QUICK, SEED, figure_path, reg_value, registration, write_json, write_table
from .engine import ESCROW_SUCCESS

PHI = 0.02 / 3600
PRIOR = 0.002
FIXED = 600.0
AMOUNTS = (100.0, 1_000.0, 10_000.0, 100_000.0)
PHI_SWEEP_PER_HOUR = (0.005, 0.02, 0.1)
EXPLORATORY = "exploratory (Amendment 2)"
DAY = 86_400.0
PAYOUTS_DOC, SCHEDULE_DOC, READ_ON = "https://docs.stripe.com/payouts", \
    "https://docs.stripe.com/connect/manage-payout-schedule", "2026-12-04"
# Delays documented by Stripe, read on READ_ON; `wording` is the documented text the value comes from.
DOCUMENTED = (
    {"baseline": "instant payout", "delay_s": 30 * 60.0, "source": PAYOUTS_DOC,
     "wording": "funds usually appear in the associated bank account within 30 minutes"},
    {"baseline": "US initial settlement, 2 business days", "delay_s": 2 * DAY, "source": PAYOUTS_DOC,
     "wording": "United States | Initial settlement timing: 2 business days"},
    {"baseline": "default settlement, 3 business days", "delay_s": 3 * DAY, "source": PAYOUTS_DOC,
     "wording": "United Kingdom and Germany | Default settlement timing: 3 business days"},
    {"baseline": "initial settlement, 7 calendar days", "delay_s": 7 * DAY, "source": PAYOUTS_DOC,
     "wording": "United Kingdom and Germany | Initial settlement timing: 7 calendar days"},
    {"baseline": "first payout, up to 14 days", "delay_s": 14 * DAY, "source": PAYOUTS_DOC,
     "wording": "your first payout ... typically completes within 7-14 days"},
    {"baseline": "maximum delay_days override, 31 days", "delay_s": 31 * DAY, "source": SCHEDULE_DOC,
     "wording": "delay_days_override ... a number up to 31"},
)


def exploratory_rows(rail: str, f: int, c, tol: float, friction: list, documented: list) -> None:
    """Friction sweep and documented-delay baselines for one catch curve."""
    for ph in PHI_SWEEP_PER_HOUR:
        phi = ph / 3600
        for a in AMOUNTS:
            kappa = a * PRIOR
            w, j = optimal_window(c, kappa, phi, w_max=7 * 86_400, refine=False)
            j600 = cost(c, FIXED, kappa, phi)
            key = {"rail": rail, "f": f, "amount": a, "kappa": kappa, "phi_per_hour": ph}
            friction.append({**key, "w_star_s": w, "catch_w_star": c(w), "cost_w_star": j, "catch_600": c(FIXED),
                             "cost_600": j600, "cost_saving": j600 - j, "cheaper": j <= j600 + 1e-12,
                             "catch_within_tol": c(w) >= c(FIXED) - tol - 1e-12, "status": EXPLORATORY})
            for d in DOCUMENTED:
                jd = cost(c, d["delay_s"], kappa, phi)
                documented.append({**key, "baseline": d["baseline"], "delay_s": d["delay_s"], "w_star_s": w,
                                   "cost_w_star": j, "catch_w_star": c(w), "catch_baseline": c(d["delay_s"]),
                                   "cost_baseline": jd, "cost_saving": jd - j, "cost_ratio": jd / j if j > 0 else None,
                                   "status": EXPLORATORY})


def run() -> dict:
    prof = profiles.load()
    tol, tol_settled = reg_value(registration(), "hypotheses.H13.parameters.catch_tolerance", 0.001)
    tol = float(tol)
    n = 20_000 if QUICK else 200_000
    rows, curves, verdict, friction, documented = [], {}, {}, [], []
    for k, rail in enumerate(("a2a_instant", "stablecoin")):
        p = prof.rails[rail]
        for f in (0, 1):
            if len(p.observers) < f + 1:
                continue
            c = mc_catch([o.latency for o in p.observers], f, p.decision, p.escrow_latency, ESCROW_SUCCESS, n=n,
                         seed=SEED + 10 * k + f)
            ok_all = True
            for a in AMOUNTS:
                kappa = a * PRIOR
                w, j = optimal_window(c, kappa, PHI, w_max=7 * 86_400, refine=False)
                j600 = cost(c, FIXED, kappa, PHI)
                cheaper, catch_ok = j <= j600 + 1e-12, c(w) >= c(FIXED) - tol - 1e-12
                ok_all &= cheaper and catch_ok
                rows.append({"rail": rail, "f": f, "amount": a, "kappa": kappa, "w_star_s": w, "catch_w_star": c(w),
                             "cost_w_star": j, "catch_600": c(FIXED), "cost_600": j600, "cost_saving": j600 - j,
                             "cheaper": cheaper, "catch_within_tol": catch_ok,
                             "hold_for_0.99_s": hold_for_target(c, 0.99, 7 * 86_400)})
            verdict[f"{rail}/f={f}"] = ok_all
            exploratory_rows(rail, f, c, tol, friction, documented)
            ks = np.geomspace(0.01, 1e4, 25)
            curves[f"{rail} f={f}"] = (ks, [optimal_window(c, kk, PHI, w_max=7 * 86_400, refine=False)[0] for kk in ks])
    t = pd.DataFrame(rows)
    write_table("er5_escrow", t, "E-R5: T4 escrow window against the fixed 600 s window",
                note=f"Friction {PHI * 3600:.2f} per hour held; kappa = amount x {PRIOR}. Observer, decision and "
                     "escrow latencies as recorded in results/paper2/derived/profiles_used.json.")
    doc = pd.DataFrame(documented)
    reg_phi = PHI * 3600
    doc_note = (f"{EXPLORATORY}. Baselines are payout delays from Stripe's documentation, read on {READ_ON}: "
                + "; ".join(f"{d['baseline']} = {d['delay_s']:g} s ({d['source']}: \"{d['wording']}\")"
                            for d in DOCUMENTED)
                + ". Business days are taken as 24 h, so these are lower bounds on the delay. cost_saving = "
                  "cost_baseline - cost_w_star; catch_baseline is the catch if funds are held for the "
                  "documented delay. Shown at the registered friction; all frictions in "
                  "tables/supplement/er5_escrow_documented_phi.")
    write_table("er5_escrow_documented", doc[np.isclose(doc["phi_per_hour"], reg_phi)].reset_index(drop=True),
                f"E-R5 (exploratory): T4 window against documented payout delays, friction {reg_phi:.2f} per hour",
                note=doc_note)
    write_table("er5_escrow_documented_phi", doc, "E-R5 (exploratory): documented payout delays at every friction",
                note=doc_note, supplement=True)
    write_table("er5_escrow_friction", pd.DataFrame(friction),
                "E-R5 (exploratory): friction sweep, T4 window against 600 s",
                note=f"{EXPLORATORY}. Friction phi in {list(PHI_SWEEP_PER_HOUR)} per hour held; kappa = amount x "
                     f"{PRIOR}. `cheaper` and `catch_within_tol` repeat the H13 checks at each friction; the "
                     "registered H13 verdict uses 0.02 per hour only.")
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(5, 3.4))
    for label, (ks, ws) in curves.items():
        ax.plot(ks, ws, marker="o", ms=3, label=label)
    ax.axhline(FIXED, color="grey", ls="--", lw=1, label="fixed 600 s")
    ax.set_xscale("log")
    ax.set_xlabel("expected loss at stake kappa")
    ax.set_ylabel("optimal hold w* (s)")
    ax.legend(fontsize=7)
    fig.tight_layout()
    fig.savefig(figure_path("er5_escrow_window"), dpi=200)
    plt.close(fig)
    out = {"H13_per_profile": verdict, "H13_supported": bool(all(verdict.values())), "H13_catch_tolerance": tol,
           "H13_tolerance_settled": tol_settled}
    write_json("er5_escrow", {"rows": rows, **out,
                              "exploratory": {"status": EXPLORATORY, "friction": friction, "documented": documented,
                                              "documented_delays": list(DOCUMENTED), "read_on": READ_ON}})
    return out
