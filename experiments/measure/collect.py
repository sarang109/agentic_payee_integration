"""Main Paper 2 collection, driven by the locked registration.

    python -m experiments.measure.collect stripe        # all Stripe trials (parallel workers), about 1 hour
    python -m experiments.measure.collect background    # Base transfers + monitor, detached, kept awake
    python -m experiments.measure.collect statuspage    # fetch the registered status pages
    python -m experiments.measure.collect estimate      # status-page estimate over the monitor window
    python -m experiments.measure.collect status        # progress of every input file
    python -m experiments.measure.collect run-base      # foreground, resumable (systemd on the collection VM)
    python -m experiments.measure.collect run-monitor   # foreground, resumable, keeps the original end time
    python -m experiments.measure.collect closed-loop   # E-R8: the three Stripe arms (Amendment 2)
    python -m experiments.measure.collect observers     # E-R9: print the per-host commands (Amendment 2)

Every count, URL, interval and timeout comes from preregistration/paper2.yaml and
its amendments (E-R8 and E-R9 from paper2_amendment2.yaml), which must be locked
(the harnesses refuse otherwise). Credentials are read
from the environment (STRIPE_SECRET_KEY, MERIDIAN_X402_KEY_FILE), never from
the repository. Logs go to results/paper2/logs.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
from typing import Dict, List

import yaml

from ..common import ROOT
from . import P2_RAW, require_registration

LOGS = os.path.join(ROOT, "results", "paper2", "logs")
WORKERS = 4


def reg() -> Dict:
    require_registration(pilot=False)
    with open(os.path.join(ROOT, "preregistration", "paper2.yaml")) as fh:
        return yaml.safe_load(fh)


def _run(args: List[str], log: str) -> int:
    os.makedirs(LOGS, exist_ok=True)
    with open(os.path.join(LOGS, log), "a") as fh:
        fh.write(f"$ {' '.join(args)}\n")
        fh.flush()
        return subprocess.call([sys.executable, "-m", *args], stdout=fh, stderr=subprocess.STDOUT, cwd=ROOT)


def amendment(k: int) -> Dict:
    """A locked amendment's content; refuses while the registration or any amendment is unlocked."""
    require_registration(pilot=False)
    with open(os.path.join(ROOT, "preregistration", f"paper2_amendment{k}.yaml")) as fh:
        return yaml.safe_load(fh)


def closed_loop(account_a: str | None = None, account_b: str | None = None) -> int:
    """E-R8: the three arms in the registered order, with the registered n and workers, on one pair of connected
    accounts (created once when not given). Resumable: rerun to continue; finished arms are skipped."""
    cl = amendment(2)["protocol"]["stripe_closed_loop"]
    if not (account_a and account_b):
        from ..stripe_connect import Stripe, connected_account

        st, tag = Stripe(os.environ["STRIPE_SECRET_KEY"]), "meridian-er8"
        account_a = account_a or connected_account(st, f"{tag}-a")["id"]
        account_b = account_b or connected_account(st, f"{tag}-b")["id"]
    rc: Dict[str, int] = {}
    for arm in ("meridian", "no_hold", "benign"):
        out = os.path.join(P2_RAW, f"stripe_closed_loop_{arm}.csv")
        n = int(cl["arms"][arm]["n"])
        done = max(0, sum(1 for _ in open(out)) - 1) if os.path.exists(out) else 0
        if done >= n:
            rc[arm] = 0
            continue
        args = ["experiments.measure.stripe_closed_loop", "--arm", arm, "--n", str(n), "--workers",
                str(cl["workers"][arm]), "--account-a", account_a, "--account-b", account_b]
        rc[arm] = _run(args + (["--resume"] if done else []), "closed_loop.log")
        if rc[arm]:
            break
    print("exit codes:", rc)
    return max(rc.values(), default=0)


def observers_plan() -> int:
    """E-R9 needs two hosts, so this prints the registered commands for each host instead of running them."""
    co = amendment(2)["protocol"]["card_observers"]
    n = int(co["payments"])
    run_id = "er9-main-1"
    hosts = {"vm": "clock, then: observe --role events", "laptop": "clock, then: observe --role objects; produce"}
    print(f"E-R9, {n} payments, run id {run_id} (choose it once). Start the observers before the producer.")
    for h, what in hosts.items():
        print(f"  host {h}: {what}")
    m = "python -m experiments.measure.stripe_observers"
    print(f"  {m} clock --host-label vm            # on the VM, before and after the run")
    print(f"  {m} clock --host-label laptop        # on the laptop, before and after the run")
    print(f"  {m} observe --role events  --run-id {run_id} --host-label vm     --n {n}   # on the VM")
    print(f"  {m} observe --role objects --run-id {run_id} --host-label laptop --n {n}   # on the laptop")
    print(f"  {m} produce --host-label laptop --n {n} --run-id {run_id} --workers {co['producer']['workers']}")
    return 0


def stripe(account: str | None = None) -> int:
    r = reg()["protocol"]["stripe_test_mode"]
    if account is None:
        from ..stripe_connect import Stripe, connected_account

        account = connected_account(Stripe(os.environ["STRIPE_SECRET_KEY"]), "meridian-p2-main")["id"]
    a = ["--account", account, "--workers", str(WORKERS), "--pause", "0.2"]
    sa = "experiments.measure.stripe_actions"
    rc: Dict[str, int] = {}

    def async_batches() -> None:
        for name in ("refund_async_ok", "refund_async_fail"):
            rc[name] = _run([sa, "--action", name, "--n", str(r[name]["n"]), "--timeout",
                             str(r[name]["timeout_s"]), "--pause", "0.2"], "stripe.log")

    th = threading.Thread(target=async_batches)  # mostly waiting on Stripe: runs alongside the rest
    th.start()
    tr = r["transfer_reversal"]
    jobs = [("void", ["--action", "void", "--n", str(r["void"]["n"])]),
            ("transfer_reversal_edge", ["--action", "transfer_reversal", "--n", str(tr["edge_cases"]), "--edge"]),
            ("transfer_reversal", ["--action", "transfer_reversal", "--n", str(tr["n"] - tr["edge_cases"]),
                                   "--start", str(tr["edge_cases"])]),
            ("refund", ["--action", "refund", "--n", str(r["refund"]["n"])]),
            ("payout_cancel", ["--action", "payout_cancel", "--n", str(r["payout_cancel"]["n"])])]
    for name, extra in jobs:
        rc[name] = _run([sa, *extra, *a], "stripe.log")
    rc["route"] = _run(["experiments.measure.stripe_route", "--n", str(r["route_experiment"]["n_per_arm"]),
                        "--account", account, "--pause", "0.2"], "stripe.log")
    th.join()
    print("exit codes:", rc)
    return max(rc.values())


def background() -> int:
    """Base transfers and the monitor as detached processes, with macOS
    `caffeinate -is` (no idle or system sleep while on power) when available."""
    p = reg()["protocol"]
    b, m = p["base_sepolia"], p["monitor"]
    env = dict(os.environ, MERIDIAN_BASE_RPCS=",".join(b["rpc_observers"]["urls"]))
    awake = [shutil.which("caffeinate"), "-is"] if shutil.which("caffeinate") else []
    os.makedirs(LOGS, exist_ok=True)
    cmds = {
        "base": ["experiments.measure.base_observers", *_base_args(b)],
        "monitor": ["experiments.measure.monitor", "--hours", str(m["duration_weeks"] * 7 * 24), "--interval",
                    str(m["interval_s"])],
    }
    for name, args in cmds.items():
        log = open(os.path.join(LOGS, f"{name}.log"), "a")
        proc = subprocess.Popen([*awake, sys.executable, "-m", *args], stdout=log, stderr=subprocess.STDOUT,
                                cwd=ROOT, env=env, start_new_session=True)
        with open(os.path.join(LOGS, f"{name}.pid"), "w") as fh:
            fh.write(str(proc.pid))
        print(f"{name}: pid {proc.pid}, log results/paper2/logs/{name}.log")
    return 0


def _base_args(b: Dict) -> List[str]:
    return ["--n", str(b["transfers"]), "--pause", str(b["schedule"]["every_s"]), "--jitter",
            str(b["schedule"]["jitter_s"]), "--timeout", str(b["timeout_s"])]


def run_foreground(job: str) -> int:
    """One long-running job in the foreground, for a service manager (systemd on
    the collection VM): resumes after a restart and writes a heartbeat."""
    p = reg()["protocol"]
    b, m = p["base_sepolia"], p["monitor"]
    os.environ["MERIDIAN_BASE_RPCS"] = ",".join(b["rpc_observers"]["urls"])
    os.makedirs(LOGS, exist_ok=True)
    hb = ["--resume", "--heartbeat", os.path.join(LOGS, f"{job}.heartbeat.json")]
    if job == "base":
        from .base_observers import main as base_main

        return base_main(_base_args(b) + hb)
    from .monitor import main as monitor_main

    return monitor_main(["--hours", str(m["duration_weeks"] * 7 * 24), "--interval", str(m["interval_s"])] + hb)


def statuspage() -> int:
    pages = reg()["protocol"]["statuspage"]["pages"]
    return _run(["experiments.measure.statuspage", "fetch", *sum((["--page", f"{k}={v}"] for k, v in
                                                                  pages.items()), [])], "statuspage.log")


def estimate() -> int:
    import json

    sp = reg()["protocol"]["statuspage"]
    with open(os.path.join(P2_RAW, "monitor_schedule.json")) as fh:
        since = json.load(fh)["started_utc"][:10]
    return _run(["experiments.measure.statuspage", "estimate", "--since", since, "--components",
                 *sp["observer_components"]], "statuspage.log")


def status() -> int:
    import csv

    for fn in sorted(os.listdir(P2_RAW)) if os.path.isdir(P2_RAW) else []:
        path = os.path.join(P2_RAW, fn)
        if fn.endswith(".csv"):
            with open(path) as fh:
                n = sum(1 for _ in csv.reader(fh)) - 1
            print(f"{fn:40s} {n} rows")
        else:
            print(f"{fn:40s} {os.path.getsize(path)} bytes")
    for name in ("base", "monitor"):
        pid_file = os.path.join(LOGS, f"{name}.pid")
        if os.path.exists(pid_file):
            pid = int(open(pid_file).read())
            try:
                os.kill(pid, 0)
                state = "running"
            except OSError:
                state = "finished"
            print(f"{name}: pid {pid} {state}")
    return 0


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    cmd = argv[0] if argv else "status"
    fns = {"stripe": stripe, "background": background, "statuspage": statuspage, "estimate": estimate,
           "status": status, "run-base": lambda: run_foreground("base"),
           "run-monitor": lambda: run_foreground("monitor"), "closed-loop": closed_loop,
           "observers": observers_plan}
    if cmd not in fns:
        print(__doc__)
        return 2
    if cmd == "stripe" and len(argv) > 1:
        return stripe(argv[1])
    return fns[cmd]()


if __name__ == "__main__":
    sys.exit(main())
