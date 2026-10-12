"""E-R5: optimal escrow window (T4) against the fixed 600 s window.

For the instant rails (a2a_instant, stablecoin) the catch is
c(w) = Pr[d_(f+1) + d_d + d_e <= w] * 0.999 from the rail profile (Monte Carlo
with common random numbers), the friction is 0.02 per hour held, and the
amount at risk is kappa = amount * 0.002 (the scheduler's prior after a G2
allow). The table compares w*(kappa) with 600 s on cost and catch (H13: lower
cost, catch within the registered tolerance of the 600 s catch); the figure
shows w*(kappa).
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


def run() -> dict:
    prof = profiles.load()
    tol, tol_settled = reg_value(registration(), "hypotheses.H13.parameters.catch_tolerance", 0.001)
    tol = float(tol)
    n = 20_000 if QUICK else 200_000
    rows, curves, verdict = [], {}, {}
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
            ks = np.geomspace(0.01, 1e4, 25)
            curves[f"{rail} f={f}"] = (ks, [optimal_window(c, kk, PHI, w_max=7 * 86_400, refine=False)[0] for kk in ks])
    t = pd.DataFrame(rows)
    write_table("er5_escrow", t, "E-R5: T4 escrow window against the fixed 600 s window",
                note=f"Friction {PHI * 3600:.2f} per hour held; kappa = amount x {PRIOR}. Observer, decision and "
                     "escrow latencies as recorded in results/paper2/derived/profiles_used.json.")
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
    write_json("er5_escrow", {"rows": rows, **out})
    return out
