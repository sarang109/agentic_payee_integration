"""Status-page incident histories to outage intervals (Paper 2 measurement plan 7.4, E-R3).

    python -m experiments.measure.statuspage fetch --page stripe=https://status.stripe.com ...
    python -m experiments.measure.statuspage estimate --since 2026-01-01

``fetch`` reads the public Atlassian Statuspage API of each page
(``/api/v2/incidents.json``, which returns only the 50 most recent incidents,
and ``/api/v2/components.json``) and stores the raw JSON with its retrieval
time. Older history is not machine-readable through that endpoint; a page
whose history is needed further back is recorded as truncated.

``estimate`` converts incidents to outage intervals per component (created ->
resolved; unresolved incidents run to the retrieval time), starts the window no
earlier than the oldest incident of any truncated page it uses (older outages
are invisible there), then estimates
the marginal outage fraction per component, pairwise co-outage and the
joint-silence fraction over a window. Status pages are self-reported and
under-report, so these are lower bounds on gamma; the paper reports a
sensitivity analysis rather than treating them as exact.
"""

from __future__ import annotations

import argparse
import itertools
import json
import os
import sys
from datetime import datetime, timezone
from typing import Dict, List, Tuple

import requests

from . import USER_AGENT, require_registration, utc

Interval = Tuple[float, float]


def _ts(s: str) -> float:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def fetch(pages: Dict[str, str], out_dir: str) -> None:
    for name, base in pages.items():
        rec = {"page": name, "base": base, "retrieved_utc": utc()}
        try:
            for ep in ("incidents", "components"):
                r = requests.get(f"{base.rstrip('/')}/api/v2/{ep}.json", headers={"User-Agent": USER_AGENT},
                                 timeout=30)
                r.raise_for_status()
                rec[ep] = r.json().get(ep, [])
        except (requests.RequestException, ValueError) as e:
            # not a machine-readable Statuspage page: recorded, and left to the own monitor
            rec.update({"incidents": [], "components": [], "error": f"{type(e).__name__}: {e}"[:300]})
        rec["truncated"] = len(rec["incidents"]) >= 50
        with open(os.path.join(out_dir, f"statuspage_{name}.json"), "w") as fh:
            json.dump(rec, fh, indent=1)


def component_labels(rec: dict) -> Dict[str, str]:
    """Component id -> "Group/Name" (names repeat across groups, e.g. mainnet and testnet)."""
    comps = rec.get("components", [])
    groups = {c["id"]: c["name"] for c in comps if c.get("group")}
    return {c["id"]: (f"{groups[c['group_id']]}/{c['name']}" if c.get("group_id") in groups else c["name"])
            for c in comps if "id" in c}


def intervals(rec: dict, impacts=("major", "critical")) -> Dict[str, List[Interval]]:
    """Outage intervals per component ("page:Group/Name") from incidents with the given impact."""
    end_default = _ts(rec["retrieved_utc"])
    labels = component_labels(rec)
    out: Dict[str, List[Interval]] = {}
    for inc in rec["incidents"]:
        if inc.get("impact") not in impacts:
            continue
        a = _ts(inc["created_at"])
        b = _ts(inc["resolved_at"]) if inc.get("resolved_at") else end_default
        comps = inc.get("components") or [{"name": "(page)"}]
        for c in comps:
            out.setdefault(f"{rec['page']}:{labels.get(c.get('id'), c['name'])}", []).append((a, b))
    return {k: merge(v) for k, v in out.items()}


def coverage_start(rec: dict) -> float:
    """Earliest time a page's incident list covers: its oldest incident when the
    list was truncated at 50, otherwise unbounded (-inf)."""
    if not rec.get("truncated"):
        return float("-inf")
    return min(_ts(i["created_at"]) for i in rec["incidents"])


def merge(iv: List[Interval]) -> List[Interval]:
    out: List[Interval] = []
    for a, b in sorted(iv):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def intersect(x: List[Interval], y: List[Interval]) -> List[Interval]:
    i = j = 0
    out = []
    while i < len(x) and j < len(y):
        a, b = max(x[i][0], y[j][0]), min(x[i][1], y[j][1])
        if a < b:
            out.append((a, b))
        if x[i][1] < y[j][1]:
            i += 1
        else:
            j += 1
    return out


def covered(iv: List[Interval], lo: float, hi: float) -> float:
    return sum(max(0.0, min(b, hi) - max(a, lo)) for a, b in iv)


def estimate(by_comp: Dict[str, List[Interval]], lo: float, hi: float) -> dict:
    T = hi - lo
    names = sorted(by_comp)
    marg = {n: covered(by_comp[n], lo, hi) / T for n in names}
    pairs = {f"{a}|{b}": covered(intersect(by_comp[a], by_comp[b]), lo, hi) / T
             for a, b in itertools.combinations(names, 2)}
    joint = by_comp[names[0]] if names else []
    for n in names[1:]:
        joint = intersect(joint, by_comp[n])
    return {"window": [lo, hi], "marginal": marg, "pairwise": pairs,
            "joint_silence": covered(joint, lo, hi) / T if names else 0.0,
            "note": "self-reported incidents: lower bounds on outage probabilities"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--page", action="append", required=True, help="name=https://status.example.com")
    f.add_argument("--pilot", action="store_true")
    e = sub.add_parser("estimate")
    e.add_argument("--since", required=True)
    e.add_argument("--components", nargs="*", help="page:component names acting as observers")
    e.add_argument("--pilot", action="store_true")
    args = ap.parse_args(argv)
    out_dir = require_registration(args.pilot)
    if args.cmd == "fetch":
        fetch(dict(p.split("=", 1) for p in args.page), out_dir)
        return 0
    by_comp: Dict[str, List[Interval]] = {}
    coverage: Dict[str, float] = {}
    hi = 0.0
    for fn in sorted(os.listdir(out_dir)):
        if fn.startswith("statuspage_") and fn.endswith(".json") and fn != "statuspage_estimate.json":
            with open(os.path.join(out_dir, fn)) as fh:
                rec = json.load(fh)
            if rec.get("error"):
                continue
            hi = max(hi, _ts(rec["retrieved_utc"]))
            by_comp.update(intervals(rec))
            coverage[rec["page"]] = coverage_start(rec)
    if args.components:
        by_comp = {k: v for k, v in by_comp.items() if k in set(args.components)}
    lo = datetime.fromisoformat(args.since).replace(tzinfo=timezone.utc).timestamp()
    used = {k.split(":", 1)[0] for k in by_comp}
    lo = max([lo] + [coverage[p] for p in used if p in coverage])
    res = estimate(by_comp, lo, hi)
    res["window_utc"] = [datetime.fromtimestamp(lo, timezone.utc).isoformat(), datetime.fromtimestamp(hi, timezone.utc).isoformat()]
    with open(os.path.join(out_dir, "statuspage_estimate.json"), "w") as fh:
        json.dump(res, fh, indent=1)
    print(json.dumps(res, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
