"""LaTeX rows of the Amendment 3 table of the Paper 2 manuscript, generated from the registered analysis.

Every number in the table comes from experiments/paper2/er16_amendment3.py applied to results/paper2/raw; nothing is
typed by hand. Usage:

    python scripts/paper2_a3_tex.py [out.tex]

The output holds tabular rows only (for the table* of main.tex, columns: hypothesis, cell 1, cell 2, verdict).
"""
from __future__ import annotations

import sys
from typing import Any, Dict, List

from experiments.paper2 import er16_amendment3 as A

CELLS = A.CELLS


def _f(x: float, nd: int = 3) -> str:
    return "--" if x != x else f"{x:.{nd}f}"


def _pair(rows: List[Dict[str, Any]], fmt) -> List[str]:
    by = {r["cell"]: r for r in rows}
    return [fmt(by[c]) if c in by and (by[c].get("n", 0) or by[c].get("n_run", 0)) else "n/c" for c in CELLS]


def build() -> str:
    reg = A.registration()
    out: List[str] = []

    def row(label: str, cells: List[str], verdict: str) -> None:
        out.append(f"{label} & {cells[0]} & {cells[1]} & {verdict} \\\\")

    # H19 (paper hypothesis 10)
    h19 = A.h19(reg)
    ok = all(r.get("n") and r.get("confidence_supported") for r in h19)
    row("10\\; no-hold, assisted: undone $\\le0.05$",
        _pair(h19, lambda r: f"{r['undone']}/{r['n']}; $\\le${_f(r['cp_upper'], 4)}"), "met" if ok else "not met")

    # H20 (paper hypothesis 11)
    cases, benign = A.h20(reg)
    names = {"omit_metadata": "metadata omitted", "wrong_metadata": "metadata false", "partial": "split transfers",
             "decoy": "decoy transfers", "delayed_events": "delayed events"}
    for c in ["omit_metadata", "wrong_metadata", "partial", "decoy", "delayed_events"]:
        rs = [r for r in cases if r["case"] == c]
        ok = all(r.get("n") and r.get("supported") for r in rs) and len(rs) == len(CELLS)
        unsafe = sum(int(r.get("safety_failures", 0)) for r in rs)
        row(f"11\\; discovery, {names[c]}: undone $\\ge0.95$",
            _pair(rs, lambda r: f"{r['recovered']}/{r['n']}; $\\ge${_f(r['cp_lower'], 3)}"),
            ("met" if ok else "not met") + ("" if unsafe == 0 else f", {unsafe} unsafe"))
    for a, nm in (("plain", "legitimate payment"), ("decoy", "legitimate, with decoys")):
        rs = [r for r in benign if r["arm"] == a]
        ok = all(r.get("n") and r.get("supported") for r in rs) and len(rs) == len(CELLS)
        row(f"11\\; benign, {nm}: actions $\\le0.05$",
            _pair(rs, lambda r: f"{r['actions']}/{r['n']}; $\\le${_f(r['cp_upper'], 3)}"), "met" if ok else "not met")

    # H21 (paper hypothesis 12): the registered claim, the fixed hold of equal length, the fixed development hold
    h21 = A.h21(reg)

    def pick(policy: str) -> List[Dict[str, Any]]:
        return [r for r in h21 if r.get("policy") == policy and r.get("scenario") == "suppress-fastest"]

    reg_rows = [r for r in h21 if r.get("registered_claim")]
    ok = len(reg_rows) == len(CELLS) and all(r["established"] and not r["contradicted"] for r in reg_rows)
    row("12\\; MERIDIAN-R, one report suppressed: undone $\\ge0.99$",
        _pair(reg_rows, lambda r: f"{r['recovered']}/{r['n_run']}; $\\ge${_f(r['certified_lower_bound'], 3)}"),
        "established" if ok else "not established")
    for pol, lab in (("fixed@hold-of-meridian-r", "fixed hold of equal length"), ("fixed", "fixed 5\\,s hold")):
        rs = pick(pol)
        row(f"12\\; \\quad {lab}",
            _pair(rs, lambda r: f"{r['recovered']}/{r['n_run']}"), "comparator")

    # H22 (hypothesis 13): any violation fails, by scenario; the table gives the total
    h22 = A.h22(reg)
    ok = all(r.get("n") and r.get("supported") for r in h22) and len(h22) == len(CELLS) * len(A.H22_SCENARIOS)

    def agg22(c: str) -> str:
        rs = [r for r in h22 if r["cell"] == c and r.get("n")]
        return f"{sum(r['violations'] for r in rs)}/{sum(r['n'] for r in rs)}" if rs else "n/c"

    row("13\\; adversarial execution, 9 scenarios: violations", [agg22(c) for c in CELLS],
        "met" if ok else "not met")

    # H23 (hypothesis 14): the complete defender, by scenario
    h23 = A.h23(reg)
    nm = {"omit_metadata_strict": "metadata omitted, strict", "decoy_strict": "decoys, strict",
          "delayed_events_one_observer_suppressed": "delayed events, one observer silent",
          "timeout_after_reversal_took_effect": "timeout after effect", "restart_during_recovery": "restart in recovery",
          "payout_configuration_change_strict": "payout change, strict",
          "payout_configuration_change_record": "payout change, record"}
    for sc, lab in nm.items():
        rs = [r for r in h23 if r["scenario"] == sc]
        ok = len(rs) == len(CELLS) and all(r.get("n") and r.get("supported") for r in rs)
        unsafe = sum(int(r.get("incorrect_intervention", 0)) + int(r.get("duplicate_effects", 0)) for r in rs)
        row(f"14\\; complete defender, {lab}",
            _pair(rs, lambda r: f"{r['fully_recovered']}/{r['n']} rec.; {r['unresolved']} unres."),
            ("safe" if ok else "not safe") + ("" if unsafe == 0 else f" ({unsafe})"))
    return "\n".join(out)


if __name__ == "__main__":
    txt = build()
    if len(sys.argv) > 1:
        open(sys.argv[1], "w", encoding="utf-8").write(txt + "\n")
    else:
        print(txt)
