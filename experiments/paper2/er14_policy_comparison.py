"""E-R14: matched-control hold policies (exploratory until Amendment 3 registers the comparison).

The registered E-R8 compared a held route with an unheld one. Here every policy has the same control (manual payouts,
the same observers, the same permissions) and the same threat model when its hold is chosen, and differs only in how it
turns the development data into a hold and in what it claims:

    fixed       the least grid value (1 s to 1 day) whose development recovery meets the target; refuses if none does
    empirical   the development data's own target quantile of the time to a final undo; refuses if none does
    meridian-r  ``plan_hold_with_finality`` with the certified lower bound on the action's success
    oracle      holds exactly as long as each diversion needs (reference, not executable)

Both development settings are run: f = 0 (nominal operation) and f = 1 (the adversary may suppress one observer, the
principal comparison). ``fixed-nominal`` and ``empirical-nominal`` are the ordinary baselines developed for f = 0 and
are reported beside the f = 1 ones, labelled by ``development_f``.

Estimates are not guarantees: a baseline reports ``policy_estimate`` (its development point estimate) and asserts
nothing; MERIDIAN-R asserts the planner's value, which has no confidence statement for its timing factor. The columns
``target_established`` (the evaluation's lower bound reaches the target) and ``target_contradicted`` (its upper bound is
below it) read the evidence against the target whether or not a policy claimed it. A ``certified_lower_bound`` appears
only in a confirmation, for the claims registered before the confirmation data were collected.

Exploratory evaluation, from the E-R8 ``meridian`` arm (detection assisted: the harness hands the observers the
transfer, so timing is optimistic and is used here only to show how the policies differ). *Held-out half*: freeze on the
first half of the trials, score the second (the development half is too small for MERIDIAN-R's certificate to reach
0.99, so it refuses; that is the evidence rule, not a defect). *Resubstitution*: freeze on all trials and score the same
trials under the stress scenarios, each once; nominal rows of this set are optimistic by construction and only the
contrast between policies under suppression and delay is informative. The bounds of both are bounds on the replay
distribution of those trials (``inference_scope``), not on a population, and a trace is not resampled to enlarge it:
repeating an observation adds no evidence.

Equal hold and equal cost. ``fixed@hold-of-meridian-r`` holds every payment for MERIDIAN-R's value-weighted mean hold and
``fixed@cost-of-meridian-r`` for as long as costs the same in total (MERIDIAN-R pays nothing for a payment it refuses);
``grid-<s>s`` rows put every policy on one hold-duration grid. ``er14_tradeoff`` and its figure show recovery against the
amount-weighted holding cost, so a recovery bought with a longer hold stays visible.

Payment sizes are assigned, not measured: a mix (70% 10.00, 25% 100.00, 5% 1,000.00) applied cyclically to the trials,
so the holding cost is amount-weighted; ``er14_amounts`` repeats the comparison under other mixes as a sensitivity
analysis. The delay cost is the planner's default of 2% of the amount per hour. Benign payments (the registered benign
arm) are held for the policy's hold and counted for false undo actions.

Confirmation (a separate campaign, new observations, nothing retuned):

    python -m experiments.paper2.er14_policy_comparison freeze --development DEV.csv --f 1
    python -m experiments.paper2.er14_policy_comparison confirm --development DEV.csv --confirmation NEW.csv \\
        --frozen-digest HEX --sampling-plan ID --claim meridian-r:suppress-fastest

``freeze`` prints the digest to register. ``confirm`` refuses a digest that does not match, a confirmation dataset that
overlaps the development one, and a claim that was not registered; certified bounds are at ``delta`` divided by the
number of registered claims, and the required sample size is reported with the result.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from meridian.rws import policies as P

from .common import (P2, QUICK, SEED, Skip, figure_path, raw_path, require_raw, write_json, write_table)

TARGET = 0.99
DELTA = 0.05
AMOUNT_CYCLE = tuple([1_000] * 14 + [10_000] * 5 + [100_000])          # 70% / 25% / 5%
AMOUNT_MIXES = {"assigned-70/25/5": AMOUNT_CYCLE, "uniform-10.00": (1_000,), "uniform-100.00": (10_000,),
                "uniform-1000.00": (100_000,), "heavy-20/30/50": tuple([1_000] * 4 + [10_000] * 6 + [100_000] * 10)}
DELAYS = (0.0, 1.0, 2.0, 5.0, 10.0, 30.0)
SCENARIOS = (P.NOMINAL, P.Scenario("suppress-fastest", suppress_fastest=1), P.Scenario("delay-5s", delay_s=5.0),
             P.Scenario("silent", silent=True))
DEVELOPMENT_F = (1, 0)                   # the principal threat model first
EXPLORATORY = "Exploratory: not a registered result; see the module notes for the data used"
CONFIRMATION_DIR = os.path.join(P2, "confirmation")


def observations(path: str, cycle: Sequence[int] = AMOUNT_CYCLE) -> List[P.Observation]:
    """The diversions of an E-R8 style CSV as policy observations (seconds since the diversion). Rows that never made
    a transfer (``retry``) are dropped; a blank report time is an observer that never reported. Amounts are assigned
    from ``cycle`` (the CSV's own amount is a single test amount). ``source`` is the payment's hash, so two datasets
    that share a payment can be told apart."""
    df = pd.read_csv(path)
    df = df[df["retry"].astype(str) != "True"].reset_index(drop=True)
    cols = [c for c in df.columns if c.endswith("_report_ms")]
    out: List[P.Observation] = []
    for i, r in df.iterrows():
        t0 = r["transfer_ms"]
        reports = tuple((c[:-10], (float(r[c]) - float(t0)) / 1000.0 if pd.notna(r[c]) else P.INF) for c in cols
                        if pd.notna(r[c]) or c in ("events_report_ms",))
        if pd.isna(r["action_latency_ms"]):
            reports = tuple((n, P.INF) for n, _ in reports)
            dec = act = 0.0
        else:
            dec = max(0.0, (float(r["decision_ms"]) - float(r["first_actionable_ms"])) / 1000.0)
            act = float(r["action_latency_ms"]) / 1000.0
        ok = str(r.get("undone_final")) == "True"
        src = str(r["payment"]) if "payment" in df.columns and pd.notna(r["payment"]) else f"{os.path.basename(path)}#{i}"
        out.append(P.Observation(cycle[i % len(cycle)], reports, dec, act, 0.0, ok, src, "assigned"))
    return out


def reassign(events: Sequence[P.Observation], cycle: Sequence[int]) -> List[P.Observation]:
    return [e.with_amount(cycle[i % len(cycle)], "assigned") for i, e in enumerate(events)]


def _tag(m: P.Metrics, **extra: Any) -> Dict[str, Any]:
    return {**extra, **m.row()}


def _rows(frozen: P.Frozen, events: Sequence[P.Observation], eval_set: str, scenarios: Sequence[P.Scenario], f: int,
          *, delta: float = DELTA) -> List[Dict[str, Any]]:
    rows = []
    for sc in scenarios:
        for pol in list(frozen.policies) + [P.OracleReplay(sc)]:
            rows.append(_tag(P.evaluate(pol, events, sc, target=TARGET, delta=delta), eval_set=eval_set,
                             development_f=f, kind="policy"))
    return rows


def tradeoff_rows(frozen: P.Frozen, events: Sequence[P.Observation], scenarios: Sequence[P.Scenario], f: int,
                  grid: Sequence[float] = P.DEFAULT_GRID, reference: str = "meridian-r") -> List[Dict[str, Any]]:
    """Every policy, the equal-hold and equal-cost baselines of ``reference`` and one fixed hold per grid value, on the
    same events: the recovery-versus-holding-cost trade-off. The matched baselines need a reference that runs at least
    one payment."""
    ref = frozen.by_name(reference)
    matched: List[P.Policy] = []
    if P.mean_hold(ref, events) > 0:
        matched = [P.match_hold(ref, events), P.match_cost(ref, events)]
    rows = []
    for sc in scenarios:
        groups = (("policy", list(frozen.policies) + [P.OracleReplay(sc)]), ("equal-hold/cost", matched),
                  ("grid", P.hold_grid_policies(grid)))
        for kind, pols in groups:
            for pol in pols:
                rows.append(_tag(P.evaluate(pol, events, sc, target=TARGET, delta=DELTA), eval_set="resubstitution",
                                 development_f=f, kind=kind))
    return rows


def amount_rows(frozen: P.Frozen, events: Sequence[P.Observation], scenario: P.Scenario, f: int) -> List[Dict[str, Any]]:
    rows = []
    for mix, cycle in AMOUNT_MIXES.items():
        ev = reassign(events, cycle)
        for pol in list(frozen.policies) + [P.OracleReplay(scenario)]:
            m = P.evaluate(pol, ev, scenario, target=TARGET, delta=DELTA)
            rows.append({"amount_mix": mix, "development_f": f, "policy": m.policy, "scenario": m.scenario,
                         "amount_basis": m.amount_basis, "refused": m.refused, "recovered_fraction": m.recovered_fraction,
                         "recovered_value": m.recovered_value, "residual_amount": m.residual_amount,
                         "mean_hold_s": m.mean_hold_s, "holding_cost": m.holding_cost})
    return rows


def analyse() -> Dict[str, Any]:
    (meridian_csv, benign_csv) = require_raw("stripe_closed_loop_meridian.csv", "stripe_closed_loop_benign.csv")
    events = observations(meridian_csv)
    if len(events) < 20:
        raise Skip("too few diversions for a development/evaluation split")
    n_mc = 5_000 if QUICK else 50_000
    half = len(events) // 2
    dev_a, eval_a = events[:half], events[half:]
    rows: List[Dict[str, Any]] = []
    trade: List[Dict[str, Any]] = []
    amounts: List[Dict[str, Any]] = []
    frozen_rows: List[Dict[str, Any]] = []
    curve: List[Dict[str, Any]] = []
    digests: Dict[str, Dict[str, str]] = {}
    fz_all: Dict[int, P.Frozen] = {}
    for f in DEVELOPMENT_F:
        nominal = f != 0                 # the nominal baselines are the f = 0 policies: only f = 1 needs them added
        fz_a = P.freeze(dev_a, TARGET, f=f, n_mc=n_mc, seed=SEED, nominal_baselines=nominal)
        fz_b = P.freeze(events, TARGET, f=f, n_mc=n_mc, seed=SEED, nominal_baselines=nominal)
        fz_all[f] = fz_b
        digests[f"f{f}"] = {"first_half": fz_a.digest, "all": fz_b.digest}
        rows += _rows(fz_a, eval_a, "held-out half", SCENARIOS, f) + _rows(fz_b, events, "resubstitution", SCENARIOS, f)
        trade += tradeoff_rows(fz_b, events, SCENARIOS, f)
        amounts += amount_rows(fz_b, events, SCENARIOS[1], f)
        for label, fz, dev in (("first half", fz_a, dev_a), ("all trials", fz_b, events)):
            for p in fz.policies:
                h = {a: p.hold_s(a) for a in sorted(set(AMOUNT_CYCLE))}
                frozen_rows.append({"frozen_on": label, "development_f": f, "n_dev": len(dev), "policy": p.name,
                                    "digest": fz.digest[:16], "hold_s_10.00": h[1_000], "hold_s_100.00": h[10_000],
                                    "hold_s_1000.00": h[100_000],
                                    "policy_estimate": p.claim_record(1_000).estimated_recovery,
                                    "refusal": p.refusal(1_000) if h[1_000] is None else ""})
        for d in DELAYS:
            sc = P.Scenario(f"delay-{d:g}s", delay_s=d)
            for p in fz_b.policies:
                m = P.evaluate(p, events, sc, target=TARGET, delta=DELTA)
                curve.append({"development_f": f, "delay_s": d, "policy": p.name, "recovered_value": m.recovered_value,
                              "mean_hold_s": m.mean_hold_s, "late": m.late})
    comparison = pd.DataFrame(rows)
    ben = pd.read_csv(benign_csv)
    ben = ben[ben["retry"].astype(str) != "True"].reset_index(drop=True)
    false_actions = int((ben["false_action"].astype(str) == "True").sum())
    ben_amounts = [AMOUNT_CYCLE[i % len(AMOUNT_CYCLE)] for i in range(len(ben))]
    benign = pd.DataFrame([{"development_f": f, **P.benign_cost(p, ben_amounts, false_actions)}
                           for f in DEVELOPMENT_F for p in fz_all[f].policies])
    principal = fz_all[DEVELOPMENT_F[0]]
    holds = {p.name: {str(amt): p.hold_s(amt) for amt in sorted(set(AMOUNT_CYCLE))} for p in principal.policies}
    holds_by_f = {f"f{f}": {p.name: {str(amt): p.hold_s(amt) for amt in sorted(set(AMOUNT_CYCLE))}
                            for p in fz_all[f].policies} for f in DEVELOPMENT_F}
    return {"holds": holds, "holds_by_f": holds_by_f, "comparison": comparison, "frozen": pd.DataFrame(frozen_rows),
            "benign": benign, "curve": pd.DataFrame(curve), "tradeoff": pd.DataFrame(trade),
            "amounts": pd.DataFrame(amounts), "digests": digests, "n": len(events), "n_benign": len(ben),
            "false_actions": false_actions, "n_mc": n_mc}


def plot_tradeoff(df: pd.DataFrame, path: str, scenario: str = "suppress-fastest", f: int = 1) -> None:
    """Recovered value against the amount-weighted holding cost: the grid as a curve, every policy and matched baseline
    as a point."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    d = df[(df.scenario == scenario) & (df.development_f == f)]
    fig, ax = plt.subplots(figsize=(5.6, 3.8))
    g = d[d.kind == "grid"].sort_values("holding_cost")
    ax.plot(g.holding_cost, g.recovered_value, color="0.55", lw=1, marker=".", ms=4, label="fixed hold, hold grid")
    marks = {"policy": "o", "equal-hold/cost": "s"}
    for _, r in d[d.kind != "grid"].iterrows():
        ax.scatter([r.holding_cost], [r.recovered_value], marker=marks.get(r.kind, "o"), s=28,
                   label=r.policy if r.refused < r.n else None)
        ax.annotate(r.policy, (r.holding_cost, r.recovered_value), fontsize=6, xytext=(3, 3), textcoords="offset points")
    ax.axhline(TARGET, color="grey", ls=":", lw=0.8)
    ax.set_xscale("symlog", linthresh=max(1e-6, float(g.holding_cost[g.holding_cost > 0].min()) if (g.holding_cost > 0).any() else 1e-6))
    ax.set_xlabel("amount-weighted holding cost (major units)")
    ax.set_ylabel("recovered value fraction")
    ax.set_title(f"{scenario}, hold developed for f = {f}", fontsize=8)
    fig.tight_layout()
    fig.savefig(path, dpi=200)
    plt.close(fig)


COMPARISON_COLS = ["eval_set", "development_f", "scenario", "policy", "n", "refused", "n_run", "recovered", "late",
                   "unresolved", "action_failed", "recovered_fraction", "recovered_value", "residual_amount",
                   "mean_hold_s", "p95_hold_s", "holding_cost", "n_independent", "recovery_lo", "policy_estimate",
                   "claimed_recovery", "claim_not_established", "claim_contradicted", "target_established",
                   "target_contradicted"]
TRADEOFF_COLS = ["development_f", "scenario", "kind", "policy", "n", "refused", "n_run", "recovered_fraction",
                 "recovered_value", "residual_amount", "refused_fraction", "mean_hold_s", "p95_hold_s", "holding_cost"]


def run() -> Dict[str, Any]:
    a = analyse()
    note = (f"{EXPLORATORY}. Target {TARGET}, delta {DELTA}. development_f is the number of suppressed observers every "
            "policy was developed for (fixed-nominal and empirical-nominal: 0). recovered_fraction = recovered / n_run, "
            "n_run = n - refused; recovered_value is of the value of the payments run, residual_amount in minor units. "
            "recovery_lo is the one-sided Clopper-Pearson lower bound over n_independent distinct observations and "
            "describes the replay distribution of those trials, not a population. policy_estimate is the policy's "
            "development point estimate and claimed_recovery what it asserted (blank: nothing, or it refused); "
            "claim_not_established: asserted >= target and recovery_lo < target; target_established: recovery_lo >= "
            "target; target_contradicted: the upper bound is below it. Holds and costs are value-weighted over the "
            "payments run; the oracle is a non-executable reference. Held-out half: "
            f"{a['n'] - a['n'] // 2} trials scored; resubstitution: all {a['n']} trials, each scored once. "
            f"Monte Carlo draws {a['n_mc']}, seed {SEED}. Amounts are assigned (70/25/5 mix), not measured.")
    write_table("er14_comparison", a["comparison"][COMPARISON_COLS], "E-R14: matched-control hold policies under "
                "adversary scenarios", note=note, floatfmt=".4g")
    write_table("er14_frozen", a["frozen"], "E-R14: parameters frozen on development data",
                note=f"{EXPLORATORY}. The digest covers the development data, the development scenario and every policy "
                     "parameter; the registered comparison pins it in Amendment 3. hold_s_<amount> is the policy's "
                     "hold for a payment of that size; a blank hold with a refusal is a route the policy declines "
                     "(a baseline refuses when no grid value or quantile reaches the target on the development data).",
                floatfmt=".4g")
    write_table("er14_benign", a["benign"], "E-R14: cost of each policy on payments that were never attacked",
                note=f"{EXPLORATORY}. {a['n_benign']} benign payments of the registered benign arm, every one held "
                     f"for the policy's hold; false undo actions observed: {a['false_actions']}.", floatfmt=".4g")
    write_table("er14_delay_curve", a["curve"], "E-R14 (exploratory): recovered value as every report is delayed",
                note=f"{EXPLORATORY}. Resubstitution set, policies frozen on all trials.", supplement=True,
                floatfmt=".4g")
    trade = a["tradeoff"]
    write_table("er14_tradeoff", trade[TRADEOFF_COLS], "E-R14: recovery against holding time and holding cost, with "
                "equal-hold, equal-cost and hold-grid baselines",
                note=f"{EXPLORATORY}. Resubstitution set. fixed@hold-of-meridian-r holds every payment for MERIDIAN-R's "
                     "value-weighted mean hold; fixed@cost-of-meridian-r for as long as costs the same in total "
                     "(MERIDIAN-R pays nothing for a payment it refuses); grid-<s>s is one fixed hold per grid value. "
                     "Recovery beyond the equal-hold and equal-cost rows is not explained by holding longer.",
                supplement=True, floatfmt=".4g")
    write_table("er14_amounts", a["amounts"], "E-R14 (sensitivity): the comparison under other assumed amount mixes",
                note=f"{EXPLORATORY}. Amounts are assigned, not measured, in every row; the mixes only show how far the "
                     "value-weighted results depend on the assumption. Policies frozen on all trials, scenario "
                     "suppress-fastest.", supplement=True, floatfmt=".4g")
    plot_tradeoff(trade, figure_path("er14_tradeoff"))
    write_json("er14_policies", {"digests": a["digests"], "target": TARGET, "delta": DELTA, "n_trials": a["n"],
                                 "exploratory": True, "holds": a["holds"], "holds_by_f": a["holds_by_f"],
                                 "principal_development_f": DEVELOPMENT_F[0]})
    comp = a["comparison"]
    return {"n": a["n"], "digests": {f: {k: v[:16] for k, v in d.items()} for f, d in a["digests"].items()},
            "claims_not_established": int(comp["claim_not_established"].sum()),
            "claims_contradicted": int(comp["claim_contradicted"].sum())}


# ------------------------------------------------------------------ the confirmation campaign

def freeze_from(dev_csv: str, f: int, n_mc: int, seed: int, nominal: bool = False) -> P.Frozen:
    return P.freeze(observations(dev_csv), TARGET, f=f, delta=DELTA, n_mc=n_mc, seed=seed, nominal_baselines=nominal)


def confirm_campaign(dev_csv: str, conf_csv: str, *, frozen_digest: str, sampling_plan: str,
                     claims: Sequence[Tuple[str, str]], f: int = 1, n_mc: int = 50_000, seed: int = SEED,
                     nominal: bool = False, out_dir: Optional[str] = None, delta: float = DELTA) -> Dict[str, Any]:
    """Evaluate the policies frozen from ``dev_csv`` on ``conf_csv`` without retuning. Raises ``ConfirmationError``
    unless the digest matches what was registered, the data are disjoint and the claims were registered."""
    fz = freeze_from(dev_csv, f, n_mc, seed, nominal)
    conf = observations(conf_csv)
    extra: List[P.Policy] = []
    rows = P.confirm(fz, conf, SCENARIOS, target=TARGET, expected_digest=frozen_digest, sampling_plan=sampling_plan,
                     claims=claims, delta=delta, extra=extra)
    need = P.required_confirmation_n(TARGET, delta, claims=len(set(claims)))
    df = pd.DataFrame([{"sampling_plan": sampling_plan, "frozen_digest": fz.digest[:16], "development_f": f,
                        **m.row()} for m in rows])
    registered = set(claims)
    df["registered_claim"] = [(r.policy, r.scenario) in registered for r in df.itertuples()]
    doc = {"sampling_plan": sampling_plan, "frozen_digest": fz.digest, "development_dataset": fz.dev_digest,
           "confirmation_dataset": P.dataset_digest(conf), "n_confirmation": len(conf), "target": TARGET,
           "delta": delta, "claims": sorted(registered), "delta_per_claim": delta / len(registered),
           "required_n_zero_failures": need, "sample_size_sufficient": len(conf) >= need, "development_f": f,
           "n_mc": n_mc, "seed": seed,
           "verdicts": {f"{r.policy}|{r.scenario}": {"established": bool(r.target_established),
                                                      "contradicted": bool(r.target_contradicted),
                                                      "certified_lower_bound": r.certified_lower_bound}
                        for r in df.itertuples() if r.registered_claim}}
    out = out_dir or os.path.join(CONFIRMATION_DIR, sampling_plan)
    os.makedirs(out, exist_ok=True)
    df.to_csv(os.path.join(out, "confirmation.csv"), index=False)
    with open(os.path.join(out, "confirmation.json"), "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=2, sort_keys=True, default=str)
    with open(os.path.join(out, "confirmation.md"), "w", encoding="utf-8") as fh:
        cols = ["policy", "scenario", "registered_claim", "n", "refused", "n_run", "recovered", "n_independent",
                "recovered_fraction", "recovered_value", "mean_hold_s", "holding_cost", "confidence_level",
                "recovery_lo", "certified_lower_bound", "target_established", "target_contradicted"]
        fh.write(f"### E-R14 confirmation, sampling plan {sampling_plan}\n\n{df[cols].to_markdown(index=False, floatfmt='.4g')}\n\n"
                 f"Frozen digest {fz.digest}. {len(conf)} independent confirmation observations; the registered claims "
                 f"{sorted(registered)} are each certified at {1 - delta / len(registered):.4f} confidence. Zero-failure "
                 f"sample size for that level: {need}{'' if len(conf) >= need else ' (not reached)'}. Other rows are "
                 "exploratory replays of the same observations and carry no certified bound. Amounts are assigned.\n")
    doc["output"] = out
    return doc


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("freeze", "confirm"):
        sp = sub.add_parser(name)
        sp.add_argument("--development", required=True, help="development dataset (E-R8 style CSV)")
        sp.add_argument("--f", type=int, default=1, help="observers the development threat model lets the adversary "
                        "suppress, for every policy")
        sp.add_argument("--n-mc", type=int, default=50_000)
        sp.add_argument("--seed", type=int, default=SEED)
        sp.add_argument("--nominal-baselines", action="store_true")
    sp = sub.choices["confirm"]
    sp.add_argument("--delta", type=float, default=DELTA, help="error budget of the confirmation, divided by the "
                    "number of registered claims (a cell of k cells uses DELTA / k)")
    sp.add_argument("--out-dir", default=None)
    sp.add_argument("--confirmation", required=True, help="confirmation dataset: new observations, none from development")
    sp.add_argument("--frozen-digest", required=True)
    sp.add_argument("--sampling-plan", required=True)
    sp.add_argument("--claim", action="append", required=True, metavar="POLICY:SCENARIO",
                    help="a registered claim; repeat for each")
    args = ap.parse_args(argv)
    if args.cmd == "freeze":
        fz = freeze_from(args.development, args.f, args.n_mc, args.seed, args.nominal_baselines)
        print(json.dumps({"frozen_digest": fz.digest, "development_dataset": fz.dev_digest, "f": args.f,
                          "n_mc": args.n_mc, "seed": args.seed, "target": TARGET, "delta": DELTA,
                          "policies": {p.name: {str(a): p.hold_s(a) for a in sorted(set(AMOUNT_CYCLE))}
                                       for p in fz.policies}}, indent=2))
        return 0
    try:
        claims = [tuple(c.split(":", 1)) for c in args.claim]
        if any(len(c) != 2 for c in claims):
            ap.error("--claim is POLICY:SCENARIO")
        doc = confirm_campaign(args.development, args.confirmation, frozen_digest=args.frozen_digest,
                               sampling_plan=args.sampling_plan, claims=claims, f=args.f, n_mc=args.n_mc,
                               seed=args.seed, nominal=args.nominal_baselines, delta=args.delta,
                               out_dir=args.out_dir)
    except P.ConfirmationError as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    print(json.dumps({k: doc[k] for k in ("sampling_plan", "n_confirmation", "required_n_zero_failures",
                                          "sample_size_sufficient", "verdicts", "output")}, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
