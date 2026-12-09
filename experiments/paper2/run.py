"""Run every Paper 2 experiment from archived inputs and write the report.

    python -m experiments.paper2.run            # all runners
    python -m experiments.paper2.run --only er5_escrow er7_certificate
    MERIDIAN_QUICK=1 python -m experiments.paper2.run   # smaller Monte Carlo, for a smoke test

Runners whose measured inputs are missing are reported as skipped with the
reason. Writes results/paper2/REPORT.md, run_status.json and
MANIFEST.sha256.json (hashes of every input measurement and output).
"""

from __future__ import annotations

import argparse
import glob
import importlib
import json
import os
import sys
import time
import traceback

from ..common import git_rev
from .common import (DERIVED, FIGURES, P2, QUICK, SEED, SUPPLEMENT, TABLES, Skip, ensure_dirs, manifest, registration,
                     walk_files)

STEPS = ("er1_actions", "er2_route", "er3_correlation", "er4_models", "er5_escrow", "er6_adversary",
         "er7_certificate", "e6_rails_v2", "er8_closed_loop", "er9_card_observers", "er10_escrow",
         "er11_anytime", "er12_atlas", "er13_integration", "er14_policy_comparison",
         "er15_adversarial_matrix", "er16_amendment3")


def report(status: dict) -> str:
    reg = registration()["_status"]
    lines = ["# MERIDIAN Paper 2 results (After Authorization, ACM TOPS)", "",
             f"- Commit: `{git_rev()}`", f"- Seed: {SEED}; quick mode: {QUICK}",
             f"- Registration (preregistration/paper2.yaml): "
             f"{'locked, unchanged' if reg['ok'] else 'NOT LOCKED: ' + reg['reason']}", "",
             "| Step | Status | Detail |", "|---|---|---|"]
    for s in STEPS:
        st = status.get(s, {"state": "not run"})
        detail = st.get("reason") or json.dumps(st.get("result", ""), default=str)[:300]
        lines.append(f"| {s} | {st['state']} | {detail.replace('|', '/')} |")
    lines += ["", "Inputs and provenance per field: `results/paper2/derived/profiles_used.json`.", ""]
    for path in sorted(glob.glob(os.path.join(TABLES, "*.md"))):
        with open(path) as fh:
            lines += [fh.read(), ""]
    supp = sorted(os.path.splitext(os.path.basename(p))[0]
                  for p in glob.glob(os.path.join(TABLES, SUPPLEMENT, "*.md")))
    if supp:
        lines += ["Supplement tables (`results/paper2/tables/supplement/`, not reproduced here): "
                  + ", ".join(f"`{n}`" for n in supp), ""]
    figs = sorted(os.path.basename(p) for p in glob.glob(os.path.join(FIGURES, "*.png")))
    if figs:
        lines += ["Figures: " + ", ".join(f"`results/paper2/figures/{f}`" for f in figs), ""]
    out = os.path.join(P2, "REPORT.md")
    with open(out, "w") as fh:
        fh.write("\n".join(lines))
    return out


def clean_outputs() -> None:
    for folder in (DERIVED, TABLES, FIGURES):
        for p in walk_files(folder):
            os.remove(p)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*")
    args = ap.parse_args(argv)
    ensure_dirs()
    steps = args.only or list(STEPS)
    if not args.only:
        clean_outputs()
    status, failed = {}, False
    for s in steps:
        t0 = time.perf_counter()
        print(f"[{time.strftime('%H:%M:%S')}] {s} ...", flush=True)
        try:
            res = importlib.import_module(f"experiments.paper2.{s}").run()
            status[s] = {"state": "ok", "result": res}
        except Skip as e:
            status[s] = {"state": "skipped", "reason": str(e)}
        except Exception as e:  # noqa: BLE001 - recorded and reported
            failed = True
            status[s] = {"state": "failed", "reason": f"{type(e).__name__}: {e}"}
            traceback.print_exc()
        status[s]["seconds"] = round(time.perf_counter() - t0, 1)
        print(f"    {status[s]['state']} ({status[s]['seconds']} s) {status[s].get('reason', '')}", flush=True)
    with open(os.path.join(P2, "run_status.json"), "w") as fh:
        json.dump(status, fh, indent=2, default=str)
    print("report:", report(status))
    print("manifest:", manifest(status))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
