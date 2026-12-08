"""The real hold game of the matched-control policy comparison (Paper 2, E-R14), in Stripe test mode.

    python -m experiments.measure.stripe_policy_compare --policy meridian-r --attack omit_metadata --n 20 --pilot \\
        [--hold-s SECONDS] [--delays 0,2,4,8] [--frozen results/paper2/derived/er14_policies.json]

Every policy runs the same independent-discovery loop (``stripe_discovery``): the same observers, permissions and
fault schedule. What differs is the hold. A release gate pays the destination account's balance out ``hold`` seconds
after the diversion, as the payout schedule of a held route would; the funds are recovered only if the undo took them
back before that. ``--delays`` places a delay (seconds) on every observer, cycled over the trials, to put the detection
time near the hold boundary. A benign arm (``--arm benign``) measures what the hold costs a payment nobody attacked:
the time until it is delivered.

Holds are in seconds, not hours: the state machines of a test-mode transfer and payout do not depend on duration, and
the measured detection latencies are seconds, so the game is run at the scale of the data. The production-scale
comparison is the replay evaluator ``experiments/paper2/er14_policy_comparison.py`` over the same measured timings. The
oracle is a reference of the replay and is not run here. Results are written under the pilot directory until
Amendment 3 is approved and locked, and the rows say which policy, hold and delay they ran under.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import List, Optional

from . import stripe_closed_loop as CL

POLICIES = ("fixed", "empirical", "meridian-r", "fixed-nominal", "empirical-nominal")


def hold_from_frozen(path: str, policy: str, amount: int) -> float:
    """The hold of ``policy`` frozen on development data (written by E-R14), for a payment of ``amount`` minor units."""
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    hold = (doc.get("holds") or {}).get(policy, {}).get(str(amount))
    if hold is None:
        raise SystemExit(f"{path} has no hold for policy {policy!r} and amount {amount}: the policy refuses the route "
                         "or the amount is not in the frozen set")
    return float(hold)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    ap.add_argument("--policy", choices=POLICIES, required=True)
    ap.add_argument("--hold-s", type=float, default=None, help="override the frozen hold, seconds")
    ap.add_argument("--frozen", default=None, help="E-R14 JSON with the frozen holds (default: derived/er14_policies)")
    ap.add_argument("--amount", type=int, default=CL.AMOUNT)
    ap.add_argument("--without-enforcement", action="store_true",
                    help="run the loop without the enforcement point (default: strict, reading the payout schedule "
                         "from the processor), so discovery, enforcement and recovery run together")
    args, rest = ap.parse_known_args(argv)
    hold = args.hold_s
    if hold is None:
        from experiments.paper2.common import DERIVED
        import os
        hold = hold_from_frozen(args.frozen or os.path.join(DERIVED, "er14_policies.json"), args.policy, args.amount)
    forward = ["--discovery", "independent", "--policy", args.policy, "--hold-s", repr(hold)] + rest
    if not args.without_enforcement and "--enforce" not in rest:
        forward += ["--enforce", "strict"]
    if "--arm" not in rest:
        forward = ["--arm", "meridian"] + forward
    return CL.main(forward)


if __name__ == "__main__":
    sys.exit(main())
