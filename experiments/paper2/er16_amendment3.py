"""E-R16: the campaigns of Amendment 3 (H19 to H23), reported per collection cell.

Inputs are the tagged CSVs that ``experiments.measure`` writes to results/paper2/raw once Amendment 3 is locked (tag
``P1D1`` and ``P2D2``, the two cells of the registration; ``a3-P1D1`` and ``a3-P2D2`` for the H21 confirmation data).
Every row carries its ``account_config`` and ``period``. Cells are never pooled: each is bounded at delta divided by the
number of cells and the statement for a hypothesis is its weakest cell (``preregistration/paper2_amendment3.yaml``).

    H19  no_hold control, assisted: undone at finality <= 0.05; descriptive (rate) and confidence (CP upper) criteria
    H20  independent discovery, five attack cases: CP lower bound on recovered >= 0.95; two benign arms: CP upper on
         actions taken <= 0.05; decoys reversed and unattributed reversals are safety failures, reported separately
    H21  matched-control policies frozen on the Amendment 2 meridian arm, replayed on new assisted observations
         (E-R14 ``confirm``): the claim meridian-r:suppress-fastest is certified at delta / cells; equal-hold and
         equal-cost comparators are exploratory replays beside it
    H22  processor-observed adversarial scenarios: any violation of the five properties fails the scenario
    H23  complete defender: any incorrect intervention or duplicate economic effect fails the scenario

A trial is *recovered* (H20, H23) when the loop reports undone, the funds are back under the platform's control at the
processor (``undone_final``), the residual is 0 and no decoy was reversed. Setup errors are excluded and counted.
Missing inputs skip the runner; a cell with no file is reported as not collected.
"""

from __future__ import annotations

import glob
import os
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
import yaml

from meridian.rws import policies as P
from meridian.rws.certify import cp_lower, cp_upper

from ..common import ROOT
from . import er14_policy_comparison as E14
from .common import RAW, DERIVED, Skip, write_json, write_table

AMENDMENT3 = os.path.join(ROOT, "preregistration", "paper2_amendment3.yaml")
CELLS = ("P1D1", "P2D2")
CASES = ("omit_metadata", "wrong_metadata", "partial", "decoy", "delayed_events")
BENIGN = ("plain", "decoy")
H22_SCENARIOS = ("suppress_fastest", "both_unavailable", "duplicate_events", "timeout_after_effect",
                 "restart_after_request", "partial_reversal", "first_action_fails", "provisional_fails",
                 "benign_lookalike")
# H23 scenario -> file stem (before the tag); the stems follow stripe_closed_loop.main
H23 = {"omit_metadata_strict": "stripe_independent_meridian_omit_metadata_enf-strict",
       "decoy_strict": "stripe_independent_meridian_decoy_enf-strict",
       "delayed_events_one_observer_suppressed": "stripe_independent_meridian_delayed_events_enf-strict",
       "timeout_after_reversal_took_effect":
           "stripe_independent_meridian_omit_metadata_enf-strict_inj-timeout_after_effect",
       "restart_during_recovery":
           "stripe_independent_meridian_omit_metadata_enf-strict_inj-restart_during_recovery",
       "payout_configuration_change_strict": "stripe_independent_meridian_payout_config_change_enf-strict",
       "payout_configuration_change_record": "stripe_independent_meridian_payout_config_change_enf-record"}


def registration(path: Optional[str] = None) -> Dict[str, Any]:
    with open(path or AMENDMENT3, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def _true(s: pd.Series) -> pd.Series:
    return s.astype(str).str.lower().isin(["true", "1"])


def _num(df: pd.DataFrame, col: str) -> pd.Series:
    return pd.to_numeric(df[col], errors="coerce").fillna(0) if col in df else pd.Series(0.0, index=df.index)


def load(stem: str, tag: str, raw: str = RAW) -> Tuple[Optional[pd.DataFrame], Dict[str, int]]:
    """The trials of one file that count (the last row of each trial; setup errors excluded) and what was excluded.
    ``None`` when the file does not exist."""
    path = os.path.join(raw, f"{stem}_{tag}.csv")
    if not os.path.exists(path):
        return None, {"rows": 0, "excluded_setup_errors": 0}
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    if "trial" in df:
        df = df.drop_duplicates("trial", keep="last")
    setup = _true(df["retry"]) if "retry" in df else pd.Series(False, index=df.index)
    return df[~setup].copy(), {"rows": int(len(df)), "excluded_setup_errors": int(setup.sum())}


def recovered(df: pd.DataFrame) -> pd.Series:
    ok = _true(df["undone_final"]) if "undone_final" in df else pd.Series(False, index=df.index)
    return ok & (_num(df, "residual_amount") == 0) & (_num(df, "decoys_reversed") == 0)


def safety_failures(df: pd.DataFrame, benign: bool = False) -> pd.Series:
    bad = _num(df, "decoys_reversed") > 0
    if "incorrect_intervention" in df:
        bad |= _true(df["incorrect_intervention"])
    if "duplicate_effects" in df:
        bad |= _num(df, "duplicate_effects") > 0
    if benign and "false_action" in df:
        bad |= _true(df["false_action"])
    return bad


def _delta_cell(reg: Dict[str, Any], key: str) -> float:
    return float(reg["hypotheses"][key].get("delta_per_cell", reg["hypotheses"][key].get("delta", 0.05) / len(CELLS)))


def _cell_labels(df: Optional[pd.DataFrame], tag: str) -> str:
    if df is None or df.empty:
        return ""
    cfg = sorted(set(df.get("account_config", pd.Series([""])).astype(str)))
    per = sorted(set(df.get("period", pd.Series([""])).astype(str)))
    return f"{'/'.join(cfg)} {'/'.join(per)}"


def h19(reg: Dict[str, Any], raw: str = RAW) -> List[Dict[str, Any]]:
    spec, d = reg["hypotheses"]["H19"], _delta_cell(reg, "H19")
    rows = []
    for tag in CELLS:
        df, ex = load("stripe_closed_loop_no_hold", tag, raw)
        if df is None:
            rows.append({"cell": tag, "n": 0, "status": "not collected"})
            continue
        # the injected payout of the attacker's account must have been refused or made; as E-R8, invalid rows excluded
        if "payout_state" in df:
            valid = df["payout_state"].isin(("pending", "in_transit", "paid"))
            ex["excluded_invalid"] = int((~valid).sum())
            df = df[valid]
        n = len(df)
        k = int(_true(df["undone_final"]).sum()) if "undone_final" in df else 0
        up = cp_upper(k, n, d) if n else float("nan")
        rows.append({"cell": tag, "n": n, "undone": k, "rate": k / n if n else float("nan"), "delta_cell": d,
                     "cp_upper": up, "registered_rate_supported": bool(n and k / n <= spec["threshold"]),
                     "confidence_supported": bool(n and up <= spec["threshold"]), "n_planned": spec["n_per_cell"],
                     "excluded": ex["excluded_setup_errors"] + ex.get("excluded_invalid", 0)})
    return rows


def h20(reg: Dict[str, Any], raw: str = RAW) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    spec, d = reg["hypotheses"]["H20"], _delta_cell(reg, "H20")
    cases, benign = [], []
    for case in CASES:
        for tag in CELLS:
            df, ex = load(f"stripe_independent_meridian_{case}", tag, raw)
            if df is None:
                cases.append({"case": case, "cell": tag, "n": 0, "status": "not collected"})
                continue
            n, ok = len(df), recovered(df)
            k, unsafe = int(ok.sum()), int(safety_failures(df).sum())
            lo = cp_lower(k, n, d) if n else float("nan")
            cases.append({"case": case, "cell": tag, "n": n, "recovered": k, "rate": k / n if n else float("nan"),
                          "delta_cell": d, "cp_lower": lo, "safety_failures": unsafe,
                          "supported": bool(n and lo >= spec["threshold"] and unsafe == 0),
                          "n_planned": spec["n_per_case_per_cell"], "excluded": ex["excluded_setup_errors"]})
    for arm in BENIGN:
        stem = "stripe_independent_benign_" + arm
        for tag in CELLS:
            df, ex = load(stem, tag, raw)
            if df is None:
                benign.append({"arm": arm, "cell": tag, "n": 0, "status": "not collected"})
                continue
            n, k = len(df), int(safety_failures(df, benign=True).sum())
            up = cp_upper(k, n, d) if n else float("nan")
            benign.append({"arm": arm, "cell": tag, "n": n, "actions": k, "delta_cell": d, "cp_upper": up,
                           "supported": bool(n and up <= spec["benign_threshold"]),
                           "n_planned": spec["n_benign_per_cell"], "excluded": ex["excluded_setup_errors"]})
    return cases, benign


def h21(reg: Dict[str, Any], raw: str = RAW, development: Optional[str] = None, n_mc: int = 50_000,
        out_root: Optional[str] = None) -> List[Dict[str, Any]]:
    """The E-R14 confirmation per cell (delta / cells), plus exploratory equal-hold and equal-cost comparators."""
    spec = reg["hypotheses"]["H21"]
    dev = development or os.path.join(ROOT, spec["development_dataset_file"])
    claims = [tuple(c.split(":", 1)) for c in spec["registered_claims"]]
    d = _delta_cell(reg, "H21") if "delta_per_cell" in spec else 0.05 / len(CELLS)
    rows = []
    for tag in CELLS:
        conf = os.path.join(raw, f"stripe_closed_loop_meridian_a3-{tag}.csv")
        if not os.path.exists(conf):
            rows.append({"cell": tag, "status": "not collected"})
            continue
        doc = E14.confirm_campaign(dev, conf, frozen_digest=spec["frozen_policy_digests"],
                                   sampling_plan=f"{spec['sampling_plan_id']}-{tag}", claims=claims,
                                   f=spec["development_f"], n_mc=n_mc, delta=d,
                                   out_dir=os.path.join(out_root or os.path.join(DERIVED, "er16_h21"), tag))
        table = pd.read_csv(os.path.join(doc["output"], "confirmation.csv"))
        for r in table.itertuples():
            rows.append({"cell": tag, "policy": r.policy, "scenario": r.scenario, "registered_claim": r.registered_claim,
                         "n_confirmation": doc["n_confirmation"], "required_n": doc["required_n_zero_failures"],
                         "n_run": r.n_run, "refused": r.refused, "recovered": r.recovered,
                         "recovered_fraction": r.recovered_fraction, "recovered_value": r.recovered_value,
                         "mean_hold_s": r.mean_hold_s, "holding_cost": r.holding_cost,
                         "certified_lower_bound": r.certified_lower_bound,
                         "established": bool(r.target_established), "contradicted": bool(r.target_contradicted)})
        rows += _comparators(dev, conf, tag, spec, n_mc)
    return rows


def _comparators(dev: str, conf: str, tag: str, spec: Dict[str, Any], n_mc: int) -> List[Dict[str, Any]]:
    """Fixed holds that equal MERIDIAN-R's mean hold and its holding cost on the confirmation observations."""
    fz = E14.freeze_from(dev, spec["development_f"], n_mc, E14.SEED)
    events = E14.observations(conf)
    ref = next(p for p in fz.policies if p.name == "meridian-r")
    out = []
    for name, pol in (("fixed@hold-of-meridian-r", P.match_hold(ref, events)),
                      ("fixed@cost-of-meridian-r", P.match_cost(ref, events))):
        for sc in E14.SCENARIOS:
            m = P.evaluate(pol, events, sc, target=E14.TARGET, delta=E14.DELTA)
            out.append({"cell": tag, "policy": name, "scenario": sc.name, "registered_claim": False,
                        "n_confirmation": len(events), "n_run": m.n_run, "refused": m.refused,
                        "recovered": m.recovered, "recovered_fraction": m.recovered_fraction,
                        "recovered_value": m.recovered_value, "mean_hold_s": m.mean_hold_s,
                        "holding_cost": m.holding_cost, "comparator": "exploratory, no certified bound"})
    return out


def h22(reg: Dict[str, Any], raw: str = RAW) -> List[Dict[str, Any]]:
    spec, d = reg["hypotheses"]["H22"], _delta_cell(reg, "H22")
    rows = []
    for tag in CELLS:
        path = os.path.join(raw, f"stripe_adversarial_{tag}.csv")
        if not os.path.exists(path):
            rows += [{"scenario": s, "cell": tag, "n": 0, "status": "not collected"} for s in H22_SCENARIOS]
            continue
        df = pd.read_csv(path, dtype=str, keep_default_na=False)
        for s in H22_SCENARIOS:
            g = df[df["scenario"] == s]
            errors = g["error"] != "" if "error" in g else pd.Series(False, index=g.index)
            g = g[~errors]
            n = len(g)
            v = int((_num(g, "n_violations") > 0).sum())
            rows.append({"scenario": s, "cell": tag, "n": n, "violations": v, "delta_cell": d,
                         "cp_upper": cp_upper(v, n, d) if n else float("nan"), "errors_excluded": int(errors.sum()),
                         "supported": bool(n and v == 0), "n_planned": spec["n_per_scenario_per_cell"]})
    return rows


def h23(reg: Dict[str, Any], raw: str = RAW) -> List[Dict[str, Any]]:
    spec, d = reg["hypotheses"]["H23"], _delta_cell(reg, "H23")
    rows = []
    for name, stem in H23.items():
        for tag in CELLS:
            df, ex = load(stem, tag, raw)
            if df is None:
                rows.append({"scenario": name, "cell": tag, "n": 0, "status": "not collected"})
                continue
            n = len(df)
            flag = lambda c: int(_true(df[c]).sum()) if c in df else 0      # noqa: E731
            incorrect = flag("incorrect_intervention")
            dup = int((_num(df, "duplicate_effects") > 0).sum())
            rec_amt, res_amt = int(_num(df, "recovered_amount").sum()), int(_num(df, "residual_amount").sum())
            rows.append({"scenario": name, "cell": tag, "n": n, "discovered": flag("discovered"),
                         "correctly_attributed": flag("correctly_attributed"),
                         "intervention_attempted": flag("intervention_attempted"),
                         "fully_recovered": flag("fully_recovered"), "partially_recovered": flag("partially_recovered"),
                         "unresolved": flag("unresolved"), "incorrect_intervention": incorrect,
                         "duplicate_effects": dup, "config_violations": int(_num(df, "config_violations").sum()),
                         "config_races": int(_num(df, "config_races").sum()), "recovered_amount": rec_amt,
                         "residual_amount": res_amt, "delta_cell": d,
                         "cp_upper_unsafe": cp_upper(incorrect + dup, n, d) if n else float("nan"),
                         "supported": bool(n and incorrect == 0 and dup == 0), "n_planned": spec["n_per_scenario_per_cell"],
                         "excluded": ex["excluded_setup_errors"]})
    return rows


def weakest(rows: Sequence[Dict[str, Any]], key: str, group: str) -> Dict[str, Any]:
    """Per group the statement that holds in every cell: supported only if every cell was collected and supported."""
    out: Dict[str, Any] = {}
    for g in sorted({r[group] for r in rows}):
        rs = [r for r in rows if r[group] == g]
        out[g] = {"cells": len(rs), "collected": sum(1 for r in rs if r.get("n", 0)),
                  "supported": all(r.get("n", 0) and r.get(key, False) for r in rs) and len(rs) == len(CELLS)}
    return out


def run() -> dict:
    if not os.path.exists(AMENDMENT3):
        raise Skip("preregistration/paper2_amendment3.yaml is missing")
    reg = registration()
    present = glob.glob(os.path.join(RAW, "*_P?D?.csv")) + glob.glob(os.path.join(RAW, "*_a3-P?D?.csv"))
    if not present:
        raise Skip("no Amendment 3 campaign data in results/paper2/raw (files tagged P1D1, P2D2)")
    a19 = h19(reg)
    cases, benign = h20(reg)
    a21 = h21(reg, n_mc=5_000 if E14.QUICK else 50_000)
    a22, a23 = h22(reg), h23(reg)
    note = ("Per collection cell, each bounded at delta / 2 (account pair and day change together; cells are never "
            "pooled and the statement for a hypothesis is the weaker cell). Registered in "
            "preregistration/paper2_amendment3.yaml.")
    write_table("er16_h19", pd.DataFrame(a19), "E-R16 H19: confirmation of the no_hold control (assisted detection)", note=note)
    write_table("er16_h20_cases", pd.DataFrame(cases), "E-R16 H20: independent discovery, by attack case", note=note)
    write_table("er16_h20_benign", pd.DataFrame(benign), "E-R16 H20: benign arms, actions taken", note=note)
    write_table("er16_h21", pd.DataFrame(a21), "E-R16 H21: matched-control policies on new observations", note=note
                + " Amounts are assigned. Comparator rows are exploratory and carry no certified bound.")
    write_table("er16_h22", pd.DataFrame(a22), "E-R16 H22: processor-observed adversarial scenarios", note=note)
    write_table("er16_h23", pd.DataFrame(a23), "E-R16 H23: complete defender", note=note)
    summary = {"H19_cells": a19, "H20_cases": weakest(cases, "supported", "case"),
               "H20_benign": weakest(benign, "supported", "arm"), "H22": weakest(a22, "supported", "scenario"),
               "H23": weakest(a23, "supported", "scenario"),
               "H21_claims": {f"{r['cell']}|{r['policy']}|{r['scenario']}": {"established": r["established"],
                                                                              "contradicted": r["contradicted"]}
                              for r in a21 if r.get("registered_claim")}}
    write_json("er16_summary", summary)
    return {k: v for k, v in summary.items() if k != "H21_claims"} | {"H21_claims": summary["H21_claims"]}
