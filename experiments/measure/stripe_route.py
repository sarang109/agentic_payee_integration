"""Stripe test mode: card -> platform -> connected account -> payout (measurement plan 7.2, E-R2).

    python -m experiments.measure.stripe_route --n 50 [--pilot]

Two arms on test connected accounts:

  no_hold      the connected account is paid out right after the transfer
               (the onward hop runs); the reversal attempt then shows
               whether the funds are still controllable and what the
               connected balance becomes
  manual_hold  payouts are manual: the onward hop is held, so it is in the
               controlled set; the reversal latency inside the hold is the
               measured input to the route-aware scheduler

Rows record the arm, payout state, reversal outcome and latency, and the
connected account's available and pending balance before the transfer and
after the reversal. Both arms share one connected account, so control is
judged per trial by the balance change: the funds were still controllable if
the reversal succeeded and the balance ended no lower than before the
transfer. A negative balance left by an earlier no-hold trial is topped up
first (recorded in ``top_up``); a no-hold trial whose payout was refused did
not run the onward hop and is flagged invalid by the analysis.
Test keys only.
"""

from __future__ import annotations

import argparse
import os
import sys
import time

from . import append_rows, require_registration, utc
from .stripe_actions import AMOUNT, StripeTest, _destination, _funded_transfer


def balance(st: StripeTest, acct: str) -> dict:
    b = st.call("GET", "/balance", account=acct)
    pick = lambda xs: sum(x["amount"] for x in xs if x["currency"] == "usd")  # noqa: E731
    return {"available": pick(b["available"]), "pending": pick(b["pending"])}


def trial(st: StripeTest, acct: str, arm: str) -> dict:
    st.call("POST", f"/accounts/{acct}",
            {"settings[payouts][schedule][interval]": "manual" if arm == "manual_hold" else "daily"})
    before = balance(st, acct)
    deficit = -(before["available"] + before["pending"])
    row = {"arm": arm, "payout_state": None, "top_up": 0}
    if deficit > 0:
        # an earlier no-hold trial left the account negative; restore it so this
        # trial's payout can run and its balance change is its own
        _funded_transfer(st, acct, deficit)
        row["top_up"] = deficit
        before = balance(st, acct)
    tr = _funded_transfer(st, acct)
    if arm == "no_hold":
        try:
            po = st.call("POST", "/payouts", {"amount": AMOUNT, "currency": "usd"}, account=acct)
            row["payout_state"] = po["status"]
        except RuntimeError as e:
            row["payout_state"] = f"refused:{e}"
    try:
        rev, lat = st.timed("POST", f"/transfers/{tr['id']}/reversals", {"amount": AMOUNT})
        row.update({"reversal": "ok", "reversal_latency_s": lat, "reversed": rev["amount"]})
    except RuntimeError as e:
        row.update({"reversal": f"refused:{e}"})
    after = balance(st, acct)
    row.update({f"balance_{k}": v for k, v in after.items()})
    row.update({f"balance_before_{k}": v for k, v in before.items()})
    # controllable: the reversal took back the transferred funds themselves, so the
    # account ends no lower than before the transfer (trials share one account)
    row["balance_change"] = sum(after.values()) - sum(before.values())
    return row


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--n", type=int, default=10, help="trials per arm")
    ap.add_argument("--pilot", action="store_true")
    ap.add_argument("--account", default=None)
    ap.add_argument("--pause", type=float, default=1.0)
    args = ap.parse_args(argv)
    args.edge = False
    st = StripeTest(os.environ.get("STRIPE_SECRET_KEY"))
    out = os.path.join(require_registration(args.pilot), "stripe_route.csv")
    acct = _destination(st, args)
    for i in range(args.n):
        for arm in ("no_hold", "manual_hold"):
            row = {"trial": i, "time_utc": utc(), "environment": "test-mode"}
            try:
                row.update(trial(st, acct, arm))
            except RuntimeError as e:
                row.update({"arm": arm, "error": str(e)})
            append_rows(out, [row])
            time.sleep(args.pause)
    print(f"wrote {2 * args.n} rows to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
