"""``meridian-r``: can this payment still be undone, by what, until when, and how sure are we (Paper 2).

Commands (every one except ``serve-mcp`` works offline and needs no optional dependency):

    atlas show [--rail R]               what can be undone on a rail (the Reversibility Atlas)
    plan ROUTE [--amount A --target T]  per deviable hop: action, hold, certified value, or REJECT
    certify ROUTE --evidence P --out F  plan, then sign a meridian-r/2 certificate if the plan reaches the target
    verify CERT --route ROUTE --issuer K  check bindings, recompute the statistical bounds (evidence and
                                        control availability are declared, not checked)
    certify-from-logs --action A --log F  certified bound from your own CSV log (final states only; stays local)
    budget --target T --delta D --factors K  clean outcomes to collect (Proposition E)
    undo-status --payment-id P --store F --issuer K  what the signed undo outcomes of a payment say
    serve-mcp                           MCP tools for agents (needs the optional ``mcp`` package)

Output is text by default and JSON with ``--json``. Exit status: 0 success, 1 a REJECT (the plan does not reach the
target, the certificate does not verify, the evidence is below the target), 2 a usage or input error. The logic is in
``tools.py``; this module parses arguments and formats results.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

from . import tools as T
from .manifest import RouteManifest
from .tools import ANYTIME_ALPHA

OK, REJECT, USAGE = 0, 1, 2


def _secs(x: Optional[float]) -> str:
    if x is None:
        return "-"
    if x < 120:
        return f"{x:.1f} s"
    if x < 7200:
        return f"{x / 60:.1f} min"
    return f"{x / 3600:.1f} h" if x < 172_800 else f"{x / 86_400:.1f} days"


def _when(t: Optional[int]) -> str:
    return "-" if t is None else datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")


def _table(rows: Sequence[Sequence[str]]) -> List[str]:
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    return ["  ".join(c.ljust(w) for c, w in zip(r, widths)).rstrip() for r in rows]


# ------------------------------------------------------------------------------------------------- renderers

def _render_atlas(d: Dict[str, Any]) -> List[str]:
    if d["rail"] is None:
        return [d["markdown"].rstrip()]
    out = [f"Reversibility Atlas {d['atlas_version']}, rail {d['rail']}", ""]
    for action, c in d["rails"][d["rail"]].items():
        out.append(f"{action:18} {c['summary']}")
        for s in c["sources"]:
            out.append(f"{'':18}   source: {s}")
    out += ["", d["legend"]]
    return out


def _render_plan(p: Dict[str, Any]) -> List[str]:
    out = [f"Route {p['payment_id']}: {p['amount_minor']} minor units {p['currency']}, "
           f"manifest {p['manifest_hash'][:16]}",
           f"Target {p['target']} at {p['confidence']:.3f} confidence ({p['method']}, delta {p['delta']} split over "
           "the "
           "deviable hops)", ""]
    if p["hops"]:
        rows = [("hop", "route", "action", "hold", "value", "result")]
        for h in p["hops"]:
            res = h["mode"] if h["mode"] == "PLAN" else f"REJECT {h['reason']}"
            rows.append((str(h["index"]), f"{h['src']} -> {h['dst']}", h["action"] or "none", _secs(h["hold_s"]),
                         f"{h['value']:.4f}", res))
        out += _table(rows)
        for h in p["hops"]:
            if h["detail"]:
                out.append(f"  hop {h['index']}: {h['detail']}")
    else:
        out.append("No deviable hop: nothing to undo.")
    out += ["", f"Route value {p['route_value']:.4f} (hop fixed in advance); {p['route_value_adaptive_lower']:.4f} "
            "if the adversary picks the hop after seeing the delays"]
    if p["ok"]:
        out.append(f"PLAN: every deviable hop reaches {p['target']}. "
                   f"Assumes {p['assumption'].replace(' assumed', '')}.")
    else:
        out.append(f"REJECT ({p['reason']}): {p['reason_text']}.")
    out += [""] + [f"note: {n}" for n in p["notes"]]
    return out


def _render_certify(r: Dict[str, Any], out_path: str, issuer_path: str) -> List[str]:
    if not r["issued"]:
        return _render_plan(r["plan"]) + ["", "No certificate issued."]
    out = [f"Certificate written to {out_path}",
           f"  route value {r['route_value']}, confidence {r['confidence']}, environment {r['environment']}, "
           f"expires {_when(r['expires'])}",
           f"  certificate hash {r['certificate_hash']}", f"Issuer public key written to {issuer_path} "
           f"(signer {r['signer']}); give it to verifiers through a channel they trust",
           f"Signing key: {r['key_source']}"]
    return out + [f"warning: {w}" for w in r["warnings"]]


def _render_verify(v: Dict[str, Any]) -> List[str]:
    out = [f"{'OK' if v['ok'] else 'REJECT'}: {v['version']} certificate for {v['payment_id']}",
           f"  route value {v['route_value']}, confidence {v['confidence']}, environment {v['environment']}, "
           f"expires {_when(v['expires'])}, signer {v['signer']}"]
    for h in v["hops"]:
        out.append(f"  hop {h['i']}: {h['action']} value {h['value']} ({h['method']})")
    out += [f"reason: {r}" for r in v["reasons"]] + [f"warning: {w}" for w in v["warnings"]]
    return out


def _render_logs(r: Dict[str, Any]) -> List[str]:
    out = [f"{r['action']} on {r['rail']}: {r['successes']} successes at final state in {r['n']} outcomes "
           f"({r['failures']} failed, {r['unresolved']} unresolved)",
           f"  first report said success but the final state did not: {r['reported_success_not_final']} "
           "(not counted as successes)",
           f"  certified lower bound {r['lower_bound']:.4f} at {r['confidence']:.2f} confidence ({r['method']})"]
    if r["unrecognised_states"]:
        out.append("  unrecognised final states, counted against the bound: "
                   + ", ".join(f"{k} x{v}" for k, v in r["unrecognised_states"].items()))
    if "maturity" in r:
        m = r["maturity"]
        out.append(f"  maturity: {m['mature']} of {m['rows']} outcomes are at least {m['horizon_s']:g} s old and "
                   "counted; "
                   f"{m['immature_excluded']} younger ones left out")
        if "warning" in m:
            out.append(f"  WARNING: {m['warning']}")
    if "strata" in r:
        st = r["strata"]
        out.append(f"  by {st['by']} ({st['count']} strata, each bound at delta {st['delta_per_stratum']:.4f}):")
        out += ["    " + ln for ln in _table([("stratum", "n", "successes", "lower bound")] +
                [(i["stratum"], str(i["n"]), str(i["successes"]), f"{i['lower_bound']:.4f}"
                  + ("  (small)" if i["small"] else "")) for i in st["items"]])]
        if "heterogeneity_p" in st:
            out.append(f"    equal success rates: p = {st['heterogeneity_p']:.3g} ({st['heterogeneity_test']})")
        if "warning" in st:
            out.append(f"  WARNING: {st['warning']}")
    if "target" in r:
        out.append(f"  target {r['target']}: " + ("reached" if r["meets_target"] else
                   f"not reached; {r['more_outcomes']} more clean outcomes would reach it ({r['assumption']})"))
    return out + [f"log sha256 {r['log_sha256']}; the log was read locally and nothing was sent"]


def _render_budget(b: Dict[str, Any]) -> List[str]:
    out = [f"Target {b['target']} at confidence {1 - b['delta']:.2f}, {b['factors']} factor(s)"]
    out += _table([("per-factor target", "per-factor delta", "outcomes per factor", "total", "end to end"),
                   (f"{b['per_factor_target']:.6f}", f"{b['per_factor_delta']:.4f}", str(b["n_per_factor"]),
                    str(b["n_total"]), str(b["end_to_end"]))])
    return out + [b["assumption"]]


def _render_undo(s: Dict[str, Any]) -> List[str]:
    out = [f"Payment {s['payment_id']}: {s['status']}"]
    for h, rec in s["hops"].items():
        acts = ", ".join(f"{a['action']} {a['result']}" for a in rec["actions"])
        out.append(f"  hop {h}: {rec['status']} ({acts}; balance_ok {rec['balance_ok']})")
    if s["unverified_records"]:
        out.append(f"{s['unverified_records']} record(s) did not verify and were not used")
    if s["store_chain_ok"] is False:
        out.append("the store's hash chain is broken")
    return out


# ------------------------------------------------------------------------------------------------- commands

def _issuers(paths: Sequence[str]) -> Dict[str, Any]:
    keys = [T.load_issuer(p) for p in paths]
    return {k.kid: k for k in keys}


def _latencies(items: Optional[Sequence[str]]) -> Dict[str, float]:
    out = {}
    for it in items or []:
        name, _, val = it.partition("=")
        try:
            out[name] = float(val)
        except ValueError:
            raise ValueError(f"--observer-latency expects NAME=SECONDS, got {it!r}") from None
        if not name:
            raise ValueError(f"--observer-latency expects NAME=SECONDS, got {it!r}")
    return out


def _cmd_atlas(a: argparse.Namespace) -> Any:
    return T.atlas_show(a.rail), _render_atlas, OK


def _cmd_plan(a: argparse.Namespace) -> Any:
    p = T.plan(RouteManifest.load(a.route), a.amount, a.target, a.evidence, delta=a.delta, anytime=a.anytime,
               alpha=a.alpha, observer_latency_s=_latencies(a.observer_latency))
    return p, _render_plan, OK if p["ok"] else REJECT


def _cmd_certify(a: argparse.Namespace) -> Any:
    key = T.signing_key(a.key, a.ephemeral_test_key)
    r = T.certify(RouteManifest.load(a.route), a.evidence, key, target=a.target, delta=a.delta, anytime=a.anytime,
                  alpha=a.alpha, environment=a.environment, checkout_digest=a.checkout, ttl_s=a.ttl_s,
                  status_list=a.status_list, status_index=a.status_index,
                  observer_latency_s=_latencies(a.observer_latency))
    issuer_path = a.issuer_out or (a.out[:-5] if a.out.endswith(".json") else a.out) + ".issuer.json"
    if r["issued"]:
        with open(a.out, "w", encoding="utf-8") as fh:
            json.dump(r["certificate"], fh, indent=2)
        with open(issuer_path, "w", encoding="utf-8") as fh:
            json.dump(r["issuer"], fh, indent=2)
        r = {**r, "certificate_file": a.out, "issuer_file": issuer_path}
    return r, lambda x: _render_certify(x, a.out, issuer_path), OK if r["issued"] else REJECT


def _cmd_verify(a: argparse.Namespace) -> Any:
    with open(a.cert, encoding="utf-8") as fh:
        cert = json.load(fh)
    snap = None
    if a.snapshot:
        with open(a.snapshot, encoding="utf-8") as fh:
            snap = json.load(fh)
    data = T.datasets_from_dir(cert, a.evidence) if a.evidence else None
    v = T.verify(cert, RouteManifest.load(a.route), snap, issuers=_issuers(a.issuer), now=a.now,
                 allow_status_unchecked=a.allow_status_unchecked, data=data,
                 environments=a.environment or None)
    return v, _render_verify, OK if v["ok"] else REJECT


def _cmd_logs(a: argparse.Namespace) -> Any:
    r = T.certify_from_logs(a.action, a.log, a.anytime, rail=a.rail, delta=a.delta, alpha=a.alpha, target=a.target,
                            outcome_column=a.outcome_column, final_column=a.final_column,
                            time_column=a.time_column, as_of=a.as_of, horizon_s=a.horizon_s, by=a.by,
                            allow_columns=a.allow_column or ())
    return r, _render_logs, REJECT if r.get("meets_target") is False else OK


def _cmd_budget(a: argparse.Namespace) -> Any:
    return T.budget(a.target, a.delta, a.factors), _render_budget, OK


def _cmd_undo(a: argparse.Namespace) -> Any:
    s = T.undo_status(a.payment_id, a.store, _issuers(a.issuer))
    return s, _render_undo, REJECT if s["unverified_records"] or s["store_chain_ok"] is False else OK


def _cmd_serve(a: argparse.Namespace) -> Any:
    from .mcp_server import serve
    serve(_issuers(a.issuer), a.store)
    return None, None, OK


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="meridian-r", description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog="Exit status: 0 ok, 1 REJECT, 2 usage or input error.")
    sub = ap.add_subparsers(dest="command", required=True, metavar="command")

    def cmd(name: str, fn, help_: str, json_flag: bool = True) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=help_, description=help_)
        p.set_defaults(fn=fn)
        if json_flag:
            p.add_argument("--json", action="store_true", help="print JSON instead of text")
        return p

    def stats(p: argparse.ArgumentParser, target_default: Optional[float]) -> None:
        p.add_argument("--target", type=float, default=target_default,
                       help="route value to reach (default 0.99)" if target_default else "value to reach (optional)")
        p.add_argument("--delta", type=float, default=0.05, help="total confidence budget (default 0.05 = 95%%)")
        p.add_argument("--anytime", action="store_true", help="use the anytime-valid bound (T6), valid under "
                       "continuous monitoring, instead of Clopper-Pearson")
        p.add_argument("--alpha", type=float, default=ANYTIME_ALPHA,
                       help=f"mixing parameter of the anytime bound (default {ANYTIME_ALPHA:g}); fix it in advance")

    at = cmd("atlas", _cmd_atlas, "Show what can be undone on a rail.", json_flag=False)
    at_sub = at.add_subparsers(dest="atlas_command", required=True, metavar="show")
    show = at_sub.add_parser("show", help="print the Atlas")
    show.set_defaults(fn=_cmd_atlas)
    show.add_argument("--rail", help="one rail (card, psp_token, wallet, bnpl, a2a_instant, ach, stablecoin, x402)")
    show.add_argument("--json", action="store_true", help="print JSON instead of text")

    p = cmd("plan", _cmd_plan, "Plan the hold and certified value of every deviable hop of a route manifest.")
    p.add_argument("route", help="route manifest (YAML or JSON)")
    p.add_argument("--amount", help="amount at risk in major currency units (default: the manifest's amount)")
    stats(p, 0.99)
    p.add_argument("--evidence", help="directory of outcome CSVs, or a JSON file of counts "
                   '{"void": {"successes": 735, "n": 735}}')
    p.add_argument("--observer-latency", action="append", metavar="NAME=SECONDS",
                   help="latency of an observer that config/rails.yaml does not model (repeatable)")

    p = cmd("certify", _cmd_certify, "Plan a route and sign a certificate if it reaches the target.")
    p.add_argument("route", help="route manifest (YAML or JSON)")
    p.add_argument("--evidence", required=True, help="directory of outcome CSVs, or a JSON file of counts")
    p.add_argument("--out", required=True, help="certificate file to write")
    p.add_argument("--key", help="Ed25519 private key in PEM (never printed)")
    p.add_argument("--ephemeral-test-key", action="store_true",
                   help="sign with a throwaway key generated for this run and not saved (test certificates only)")
    p.add_argument("--issuer-out", help="where to write the issuer public key (default: <out>.issuer.json)")
    stats(p, 0.99)
    p.add_argument("--environment", default="test-mode", choices=("test-mode", "testnet", "production"),
                   help="where the evidence was measured (default test-mode)")
    p.add_argument("--checkout", help="digest of the checkout object to bind (default: the manifest hash)")
    p.add_argument("--ttl-s", type=int, default=3600, help="certificate lifetime in seconds (default 3600)")
    p.add_argument("--status-list", default=T.STATUS_LIST_UNMANAGED, help="status list identifier for revocation")
    p.add_argument("--status-index", type=int, default=0, help="index of this certificate in the status list")
    p.add_argument("--observer-latency", action="append", metavar="NAME=SECONDS",
                   help="latency of an observer that config/rails.yaml does not model (repeatable)")

    p = cmd("verify", _cmd_verify, "Verify a certificate against a route manifest.")
    p.add_argument("cert", help="certificate file")
    p.add_argument("--route", required=True, help="the route manifest the certificate must be for")
    p.add_argument("--issuer", action="append", required=True, metavar="FILE",
                   help="trusted issuer public key (JSON), from a channel you trust; repeatable")
    p.add_argument("--snapshot", help="signed status snapshot (JSON) for the revocation check")
    p.add_argument("--allow-status-unchecked", action="store_true", help="accept a certificate without a status "
                   "snapshot (reported as a warning)")
    p.add_argument("--evidence", help="directory holding the datasets the certificate names, to check their hashes")
    p.add_argument("--environment", action="append", choices=("test-mode", "testnet", "production"),
                   help="accept only this environment (repeatable)")
    p.add_argument("--now", type=int, help="verify as of this Unix time (default: now)")

    p = cmd("certify-from-logs", _cmd_logs, "Certified bound from your own CSV log (stays local).")
    p.add_argument("--action", required=True, help="void, refund, transfer_reversal, ...")
    p.add_argument("--log", required=True, help="CSV with a first-report column and a final-state column")
    p.add_argument("--rail", default="card", help="rail whose state machine reads the states (default card)")
    stats(p, None)
    p.add_argument("--outcome-column", default="outcome", help="column with the first report (default outcome)")
    p.add_argument("--final-column", default="final_state", help="column with the final state (default final_state)")
    p.add_argument("--time-column", help="column with each outcome's time (Unix seconds or ISO 8601)")
    p.add_argument("--as-of", help="count only outcomes at least one finality horizon old at this time "
                   "(with --time-column)")
    p.add_argument("--horizon-s", type=float, help="finality horizon in seconds (default: the Atlas value)")
    p.add_argument("--by", help="column to stratify by (merchant, country, ...): per-stratum bounds and a test "
                   "of equal rates")
    p.add_argument("--allow-column", action="append", metavar="NAME",
                   help="skip the card-number check for a column you know holds only identifiers (repeatable)")

    p = cmd("budget", _cmd_budget, "How many clean outcomes to collect for a target.")
    p.add_argument("--target", type=float, required=True)
    p.add_argument("--delta", type=float, required=True)
    p.add_argument("--factors", type=int, default=1, help="separately certified factors (default 1 = end to end)")

    p = cmd("undo-status", _cmd_undo, "What the signed undo outcomes of a payment say.")
    p.add_argument("--payment-id", required=True)
    p.add_argument("--store", required=True, help="JSONL decision log written by the undo loop")
    p.add_argument("--issuer", action="append", required=True, metavar="FILE", help="trusted signer public key")

    p = cmd("serve-mcp", _cmd_serve, "Serve plan_reversibility, verify_certificate and undo_status over MCP (stdio).",
            json_flag=False)
    p.add_argument("--issuer", action="append", default=[], metavar="FILE",
                   help="trusted issuer public key for verify_certificate and undo_status (repeatable)")
    p.add_argument("--store", help="undo store (JSONL) that undo_status reads")
    return ap


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = _parser()
    try:
        args = ap.parse_args(argv)
    except SystemExit as e:
        return int(e.code or 0)
    try:
        result, render, code = args.fn(args)
    except ImportError as e:
        print(f"meridian-r: error: {e}", file=sys.stderr)
        return USAGE
    except (ValueError, OSError) as e:
        print(f"meridian-r: error: {e}", file=sys.stderr)
        return USAGE
    if result is not None:
        if getattr(args, "json", False):
            print(json.dumps(result, indent=2))
        else:
            print("\n".join(render(result)))
    return code


if __name__ == "__main__":
    sys.exit(main())
