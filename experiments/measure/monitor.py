"""Own availability monitor (measurement plan 7.4, E-R3).

    python -m experiments.measure.monitor --hours 1008 [--pilot]    # six weeks

One low-rate health probe per endpoint per round; every endpoint is probed in
the same round so joint silence is observed directly. The round interval is
at least 30 s (default 60 s) with a small random jitter. The probe schedule,
the user agent and the endpoint list are written next to the data.

Endpoints (override with MERIDIAN_MONITOR_ENDPOINTS="name=url,..."):
  stripe_api      GET https://api.stripe.com/v1/ (unauthenticated; any HTTP
                  answer counts as up, a timeout or connection error as down)
  base_rpc<i>     eth_blockNumber at each URL in MERIDIAN_BASE_RPCS (each must
                  report the Base Sepolia chain id)
  facilitator     GET <MERIDIAN_X402_FACILITATOR>/supported, if set

Respect each provider's rate limits and terms of service.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
import threading
import time
from typing import Dict, List, Tuple

import requests

from . import USER_AGENT, append_rows, heartbeat, require_registration, require_testnet_rpc, utc

MIN_INTERVAL = 30.0


def endpoints() -> List[Tuple[str, str, str]]:
    """(name, kind, url) with kind in {http, rpc}."""
    env = os.environ.get("MERIDIAN_MONITOR_ENDPOINTS")
    if env:
        out = []
        for item in env.split(","):
            name, url = item.split("=", 1)
            out.append((name.strip(), "rpc" if name.startswith("base_rpc") else "http", url.strip()))
    else:
        out = [("stripe_api", "http", "https://api.stripe.com/v1/")]
        rpcs = [u.strip() for u in os.environ.get("MERIDIAN_BASE_RPCS", "https://sepolia.base.org").split(",")
                if u.strip()]
        out += [(f"base_rpc{i}", "rpc", u) for i, u in enumerate(rpcs)]
        fac = os.environ.get("MERIDIAN_X402_FACILITATOR")
        if fac:
            out.append(("facilitator", "http", fac.rstrip("/") + "/supported"))
    for name, kind, url in out:
        if kind == "rpc":
            require_testnet_rpc(url)
    return out


def probe(kind: str, url: str, timeout: float) -> Dict:
    t0 = time.perf_counter()
    try:
        if kind == "rpc":
            r = requests.post(url, json={"jsonrpc": "2.0", "id": 1, "method": "eth_blockNumber", "params": []},
                              headers={"User-Agent": USER_AGENT}, timeout=timeout)
            ok = r.status_code == 200 and "result" in r.json()
            extra = {"block": int(r.json()["result"], 16)} if ok else {}
        else:
            r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
            ok, extra = r.status_code < 500, {}
        return {"up": ok, "status": r.status_code, "latency_s": time.perf_counter() - t0, **extra}
    except Exception as e:
        return {"up": False, "status": type(e).__name__, "latency_s": time.perf_counter() - t0}


def run_round(eps: List[Tuple[str, str, str]], timeout: float) -> List[Dict]:
    rows: Dict[str, Dict] = {}
    t = utc()

    def one(name, kind, url):
        rows[name] = {"round_utc": t, "endpoint": name, **probe(kind, url, timeout)}

    threads = [threading.Thread(target=one, args=e) for e in eps]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    return [rows[n] for n, _, _ in eps]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--hours", type=float, default=1.0)
    ap.add_argument("--interval", type=float, default=60.0)
    ap.add_argument("--timeout", type=float, default=10.0)
    ap.add_argument("--pilot", action="store_true")
    ap.add_argument("--resume", action="store_true", help="after a restart, keep the original schedule and end time")
    ap.add_argument("--heartbeat", default=None, help="JSON file updated after every round")
    args = ap.parse_args(argv)
    if args.interval < MIN_INTERVAL:
        print(f"interval below {MIN_INTERVAL:.0f} s refused")
        return 2
    out_dir = require_registration(args.pilot)
    eps = endpoints()
    sched_path = os.path.join(out_dir, "monitor_schedule.json")
    sched = None
    if args.resume and os.path.exists(sched_path):
        with open(sched_path) as fh:
            sched = json.load(fh)
        sched.setdefault("restarts_utc", []).append(utc())
    if sched is None or "until_epoch" not in sched:
        sched = {"started_utc": utc(), "until_epoch": time.time() + args.hours * 3600, "hours": args.hours,
                 "interval_s": args.interval, "jitter_s": [0, 5], "timeout_s": args.timeout, "user_agent": USER_AGENT,
                 "endpoints": [{"name": n, "kind": k, "url": u} for n, k, u in eps], "restarts_utc": []}
    with open(sched_path, "w") as fh:
        json.dump(sched, fh, indent=2)
    out = os.path.join(out_dir, "monitor.csv")
    end = sched["until_epoch"]  # a restart keeps the original end time
    rounds = 0
    while time.time() < end:
        t0 = time.time()
        append_rows(out, run_round(eps, args.timeout))
        rounds += 1
        heartbeat(args.heartbeat, job="monitor", rounds_this_run=rounds, until_epoch=end)
        time.sleep(max(0.0, args.interval - (time.time() - t0)) + random.uniform(0, 5))
    heartbeat(args.heartbeat, job="monitor", finished=True, until_epoch=end)
    return 0


if __name__ == "__main__":
    sys.exit(main())
