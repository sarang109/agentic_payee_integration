"""Stripe test mode: post-authorization actions (measurement plan 7.1, E-R1).

    python -m experiments.measure.stripe_actions --action void --n 735 [--pilot]

Actions and what each row records (``latency_s`` is the API round trip of the
action; ``settle_s`` is the time until the object reached its final state,
found by polling the object every ``--poll`` seconds; the method is recorded
in every row because webhook tunnels add latency):

  void               manual-capture PaymentIntent, then cancel; final state
  refund             automatic-capture PaymentIntent, then a refund; time to
                     ``succeeded``
  refund_async_ok    refund on the asynchronous-success test card
  refund_async_fail  refund on the asynchronous-failure test card (a refund
                     that reports success and later fails); both asynchronous
                     cards run as one batch: all refunds are created, then the
                     refund list is polled until each is final or --timeout
  transfer_reversal  separate charges and transfers to a test connected
                     account, then a full reversal; ``--edge`` adds the edge
                     cases (over-reversal on a fresh transfer, second
                     reversal of a fully reversed transfer)
  payout_cancel      a funded test connected account with manual payouts pays
                     out, then the pending payout is cancelled (reported as not exercisable if test
                     mode refuses it)

Needs STRIPE_SECRET_KEY=sk_test_...; a live key is refused before any request.
The test payment-method ids for the asynchronous refund cards are read from
the environment so the pilot can confirm them against Stripe's testing page.
"""

from __future__ import annotations

import argparse
import os
import sys
import threading
import time
from typing import Callable, Dict, List, Optional

import requests

from . import USER_AGENT, append_rows, require_registration, require_stripe_test_key, utc

API = "https://api.stripe.com/v1"
PM_VISA = "pm_card_visa"
PM_ASYNC_OK = os.environ.get("MERIDIAN_PM_REFUND_ASYNC_OK", "pm_card_pendingRefund")       # 4000000000007726
PM_ASYNC_FAIL = os.environ.get("MERIDIAN_PM_REFUND_ASYNC_FAIL", "pm_card_refundFail")      # 4000000000005126
AMOUNT = 1000  # 10.00 in test mode
FINAL_REFUND = ("succeeded", "failed", "canceled")


class StripeTest:
    def __init__(self, key: Optional[str]) -> None:
        self.s = requests.Session()
        self.s.auth = (require_stripe_test_key(key), "")
        self.s.headers["User-Agent"] = USER_AGENT

    def _once(self, method: str, path: str, data: Optional[dict], account: Optional[str]) -> dict:
        h = {"Stripe-Account": account} if account else {}
        r = self.s.request(method, f"{API}{path}", data=data if method == "POST" else None,
                           params=data if method == "GET" else None, headers=h, timeout=60)
        out = r.json()
        if "error" in out:
            code = out["error"].get("code") or out["error"].get("message", "stripe error")
            raise (RateLimited if r.status_code == 429 else RuntimeError)(code)
        return out

    def call(self, method: str, path: str, data: Optional[dict] = None, account: Optional[str] = None) -> dict:
        return self.timed(method, path, data, account)[0]

    def timed(self, method: str, path: str, data: Optional[dict] = None, account: Optional[str] = None):
        """One API call and its latency. A rate-limited (429) attempt is retried
        with backoff and its time is not counted: the latency is that of the
        attempt that answered."""
        for attempt in range(6):
            t0 = time.perf_counter()
            try:
                out = self._once(method, path, data, account)
                return out, time.perf_counter() - t0
            except RateLimited:
                time.sleep(0.5 * 2 ** attempt)
        raise RuntimeError("rate_limit")


class RateLimited(RuntimeError):
    pass


def poll(st: StripeTest, path: str, done: Callable[[dict], bool], timeout: float, every: float,
         account: Optional[str] = None):
    """Poll an object until ``done``; returns (object, seconds, list of (t, status))."""
    t0, seen = time.perf_counter(), []
    while True:
        obj = st.call("GET", path, account=account)
        t = time.perf_counter() - t0
        if not seen or seen[-1][1] != obj.get("status"):
            seen.append((round(t, 3), obj.get("status")))
        if done(obj) or t > timeout:
            return obj, t, seen
        time.sleep(every)


def _pi(st: StripeTest, pm: str, manual: bool, extra: Optional[dict] = None) -> dict:
    data = {"amount": AMOUNT, "currency": "usd", "payment_method": pm, "confirm": "true",
            "payment_method_types[]": "card", "metadata[meridian]": "paper2-er1"}
    if manual:
        data["capture_method"] = "manual"
    data.update(extra or {})
    return st.call("POST", "/payment_intents", data)


def void(st: StripeTest, args) -> Dict:
    pi = _pi(st, PM_VISA, manual=True)
    out, lat = st.timed("POST", f"/payment_intents/{pi['id']}/cancel")
    return {"pre_state": pi["status"], "latency_s": lat, "final_state": out["status"],
            "ok": out["status"] == "canceled"}


def _refund(st: StripeTest, pm: str, args) -> Dict:
    pi = _pi(st, pm, manual=False)
    rf, lat = st.timed("POST", "/refunds", {"payment_intent": pi["id"]})
    obj, t, seen = poll(st, f"/refunds/{rf['id']}", lambda o: o["status"] in FINAL_REFUND, args.timeout, args.poll)
    return {"latency_s": lat, "first_state": rf["status"], "final_state": obj["status"], "settle_s": t,
            "transitions": ";".join(f"{a}:{b}" for a, b in seen), "failure_reason": obj.get("failure_reason"),
            "ok": obj["status"] == "succeeded", "pm": pm}


def refund(st, args):
    return _refund(st, PM_VISA, args)


def refund_batch(st: StripeTest, pm: str, args) -> List[Dict]:
    """Asynchronous refund cards: create all refunds first, then poll the
    refund list every ``--batch-poll`` seconds until each reaches its final
    state (the failure card: ``failed``) or ``--timeout`` passes. A refund on
    the failure card that still reports ``succeeded`` at the timeout is
    recorded as ``timeout:succeeded``."""
    want = ("failed",) if pm == PM_ASYNC_FAIL else ("succeeded", "failed", "canceled")
    live: Dict[str, Dict] = {}
    t0 = time.time()
    for i in range(args.n):
        try:
            pi = _pi(st, pm, manual=False)
            rf, lat = st.timed("POST", "/refunds", {"payment_intent": pi["id"]})
            live[rf["id"]] = {"trial": i, "latency_s": lat, "first_state": rf["status"], "t": time.time(),
                              "seen": [(0.0, rf["status"])], "pm": pm}
        except RuntimeError as e:
            live[f"error{i}"] = {"trial": i, "error": str(e), "pm": pm, "done": True, "seen": []}
        time.sleep(args.pause)
    while any(not r.get("done") for r in live.values()) and time.time() - t0 < args.timeout:
        page = st.call("GET", "/refunds", {"limit": 100, "created[gte]": int(t0) - 5})
        now = time.time()
        for obj in page["data"]:
            r = live.get(obj["id"])
            if r is None or r.get("done"):
                continue
            if r["seen"][-1][1] != obj["status"]:
                r["seen"].append((round(now - r["t"], 1), obj["status"]))
            r["status"], r["failure_reason"] = obj["status"], obj.get("failure_reason")
            if obj["status"] in want:
                r["done"], r["settle_s"] = True, now - r["t"]
        time.sleep(args.batch_poll)
    rows = []
    for r in live.values():
        if "error" in r:
            rows.append({"trial": r["trial"], "ok": False, "error": r["error"], "pm": pm})
            continue
        status = r.get("status", r["first_state"])
        rows.append({"trial": r["trial"], "latency_s": r["latency_s"], "first_state": r["first_state"],
                     "final_state": status if r.get("done") else f"timeout:{status}",
                     "settle_s": r.get("settle_s", time.time() - r["t"]),
                     "transitions": ";".join(f"{a}:{b}" for a, b in r["seen"]),
                     "failure_reason": r.get("failure_reason"), "ok": status == "succeeded" and r.get("done", False),
                     "pm": pm})
    return sorted(rows, key=lambda x: x["trial"])


def _destination(st: StripeTest, args) -> str:
    if args.account:
        return args.account
    from ..stripe_connect import Stripe, connected_account

    acct = connected_account(Stripe(st.s.auth[0]), f"meridian-p2-{int(time.time())}")["id"]
    args.account = acct
    return acct


def _funded_transfer(st: StripeTest, acct: str, amount: int = AMOUNT) -> dict:
    """Separate charges and transfers: a charge whose funds are available at
    once (test card ``pm_card_bypassPending``) and a transfer funded by it."""
    group = f"p2-{time.time_ns()}"
    pi = _pi(st, "pm_card_bypassPending", manual=False, extra={"transfer_group": group})
    return st.call("POST", "/transfers", {"amount": amount, "currency": "usd", "destination": acct,
                                          "transfer_group": group, "source_transaction": pi["latest_charge"]})


def _attempt(st: StripeTest, path: str, data: dict) -> str:
    try:
        st.call("POST", path, data)
        return "accepted"
    except RuntimeError as e:
        return f"refused:{e}"


def transfer_reversal(st: StripeTest, args) -> Dict:
    acct = _destination(st, args)
    tr = _funded_transfer(st, acct)
    rev, lat = st.timed("POST", f"/transfers/{tr['id']}/reversals", {"amount": AMOUNT})
    row = {"latency_s": lat, "reversed_amount": rev["amount"], "ok": rev["amount"] == AMOUNT}
    if args.edge:
        # reversing more than was transferred, on a fresh transfer
        fresh = _funded_transfer(st, acct)
        row["edge_over_reversal"] = _attempt(st, f"/transfers/{fresh['id']}/reversals", {"amount": AMOUNT + 1})
        st.call("POST", f"/transfers/{fresh['id']}/reversals", {"amount": AMOUNT})
        # reversing again after a full reversal
        row["edge_second_reversal"] = _attempt(st, f"/transfers/{tr['id']}/reversals", {"amount": 1})
    return row


def payout_cancel(st: StripeTest, args) -> Dict:
    acct = _destination(st, args)
    try:
        st.call("POST", f"/accounts/{acct}", {"settings[payouts][schedule][interval]": "manual"})
        _funded_transfer(st, acct)  # the connected account needs available funds to pay out
        po = st.call("POST", "/payouts", {"amount": 100, "currency": "usd"}, account=acct)
    except RuntimeError as e:
        return {"ok": False, "final_state": "not-exercisable", "error": str(e)}
    try:
        out, lat = st.timed("POST", f"/payouts/{po['id']}/cancel", account=acct)
        return {"pre_state": po["status"], "latency_s": lat, "final_state": out["status"],
                "ok": out["status"] == "canceled"}
    except RuntimeError as e:
        now = st.call("GET", f"/payouts/{po['id']}", account=acct).get("status")
        return {"pre_state": po["status"], "state_at_cancel": now, "ok": False, "final_state": "cancel-refused",
                "error": str(e)}


ACTIONS = {f.__name__: f for f in (void, refund, transfer_reversal, payout_cancel)}
BATCH = {"refund_async_ok": PM_ASYNC_OK, "refund_async_fail": PM_ASYNC_FAIL}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--action", choices=sorted(ACTIONS) + sorted(BATCH), required=True)
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--pilot", action="store_true")
    ap.add_argument("--edge", action="store_true")
    ap.add_argument("--account", default=None, help="existing test connected account id")
    ap.add_argument("--poll", type=float, default=0.5)
    ap.add_argument("--timeout", type=float, default=900.0)
    ap.add_argument("--pause", type=float, default=1.0, help="seconds between trials (rate limit)")
    ap.add_argument("--batch-poll", type=float, default=5.0, help="refund-list polling interval, asynchronous cards")
    ap.add_argument("--workers", type=int, default=1, help="trials run in parallel (each on its own client)")
    ap.add_argument("--start", type=int, default=0, help="index of the first trial (to continue a file)")
    args = ap.parse_args(argv)
    st = StripeTest(os.environ.get("STRIPE_SECRET_KEY"))
    out = os.path.join(require_registration(args.pilot), f"stripe_{args.action}.csv")
    if args.action in BATCH:
        meta = {"action": args.action, "time_utc": utc(), "environment": "test-mode",
                "settle_method": f"poll-refund-list-{args.batch_poll}s", "timeout_s": args.timeout}
        rows = [{**meta, **r} for r in refund_batch(st, BATCH[args.action], args)]
        append_rows(out, rows)
        print(f"wrote {len(rows)} rows to {out}")
        return 0
    if args.action in ("transfer_reversal", "payout_cancel"):
        _destination(st, args)  # one connected account for every worker
    n = run_trials(args.action, args, out, lambda: StripeTest(os.environ.get("STRIPE_SECRET_KEY")))
    print(f"wrote {n} rows to {out}")
    return 0


def run_trials(action: str, args, out: str, client: Callable[[], "StripeTest"]) -> int:
    """Run ``args.n`` independent trials on ``args.workers`` threads, each with its
    own client; rows are appended as trials finish (``trial`` keeps the index).
    Each worker pauses ``args.pause`` between its trials."""
    lock = threading.Lock()
    todo = iter(range(args.start, args.start + args.n))
    done = [0]

    def worker() -> None:
        st = client()
        while True:
            with lock:
                i = next(todo, None)
            if i is None:
                return
            row = {"trial": i, "action": action, "time_utc": utc(), "environment": "test-mode",
                   "settle_method": f"poll-object-{args.poll}s", "workers": args.workers}
            try:
                row.update(ACTIONS[action](st, args))
            except RuntimeError as e:
                row.update({"ok": False, "error": str(e)})
            with lock:
                append_rows(out, [row])
                done[0] += 1
            time.sleep(args.pause)

    threads = [threading.Thread(target=worker) for _ in range(max(1, args.workers))]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    return done[0]


if __name__ == "__main__":
    sys.exit(main())
