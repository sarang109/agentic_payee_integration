# MERIDIAN-R quick start for operators

`meridian-r` answers, before a payment is released: can it still be undone, by which action, until when, and with
what certified confidence. It works offline from a route manifest and counts of clean undo outcomes. Nothing here
moves money, and nothing is sent anywhere.

Every command below is run by `tests/test_cli.py`. The text blocks (installation, the MCP server) are not run.

## Install

From a checkout of this repository (the distribution is called `meridian`; it has not been published to PyPI):

```text
pip install -e .            # the meridian-r command; works offline
pip install -e ".[mcp]"     # adds the optional mcp package, only needed for `meridian-r serve-mcp`
```

The examples run in a scratch directory that sits next to the repository's `results/` folder:

```text
mkdir work && cd work
```

## 1. What can be undone on a rail

```bash
meridian-r atlas show --rail card
```

Each line is one post-authorization action: whether you can start it unilaterally (`yes`, `no`, `cond.` when it
needs another party's decision), its window, its measured median latency, successes over trials, and a tag for where
the facts come from: `[M]` measured here, `[D]` documented by the operator, `[A]` assumed, `[?]` unknown. Sources are
listed under each cell. `meridian-r atlas show` without `--rail` prints the table for every rail.

## 2. Describe the route

A route manifest lists the hops the money takes, which hops could be redirected (`deviable`), what you can still do
on each (`control`), and who reports on it (`observers`). The format is in `docs/spec/route-manifest.md`.

```bash
cat > route.yaml <<'EOF'
version: meridian-route/1
payment_id: pay-2026-12-04-0001
amount: 25000            # 250.00 USD, in cents
currency: USD
commitment_hash: null    # or Paper 1's route commitment hash
hops:
  - index: 0
    src: payer
    dst: marketplace
    rail: card
    deviable: true
    control:
      action: void             # a different action behind it: a real fallback
      fallback: refund
      hold_s: null             # null: the planner sizes the hold
    observers:
      - {name: issuer_authorization_record, operator: issuer, domain: issuer-network, kind: record}
      - {name: network_token_service_record, operator: card-network, domain: network-us, kind: record}
    f: 1
  - index: 1
    src: marketplace
    dst: seller-account
    rail: card
    deviable: true
    control:
      action: payout_hold      # manual payout schedule on the connected account; the reversal inside the hold
      fallback: null           # is a second factor of this guarantee, not a fallback (see the manifest spec)
      hold_s: 142.3
    observers:
      - {name: platform_transfer_record, operator: marketplace, domain: marketplace-vm, kind: record}
      - {name: psp_transfer_webhook, operator: stripe, domain: stripe-us, kind: webhook}
    f: 0
EOF
```

Observer latencies come from `config/rails.yaml` for observers it names (modelling inputs, marked as assumed in the
output). For an observer of your own, give its measured latency: `--observer-latency my_poller=4.5`.

## 3. Plan

With the measured outcomes archived in this repository (`results/paper2/raw`; test mode, 50 hold trials and 735
voids):

```bash
meridian-r plan route.yaml --amount 250 --target 0.99 --evidence ../results/paper2/raw || echo "exit status $?"
```

The plan is a REJECT, exit status 1: the payout hold has 50 clean outcomes, which certify at most 0.929 here, so the
route is evidence-limited and the output says how many more clean outcomes would reach 0.99 (318, assuming none of
them fails). `--amount` is the amount at risk in major units; it only prices the hold.

`--evidence` is a directory of outcome CSV files in the layout of `results/paper2/raw`, or a JSON file of counts.
With counts for a route where you have collected enough outcomes (made-up numbers, to show a PLAN):

```bash
cat > counts.json <<'EOF'
{"void": {"successes": 735, "n": 735}, "payout_hold": {"successes": 785, "n": 785, "latency_s": 1.1}}
EOF
meridian-r plan route.yaml --target 0.99 --evidence counts.json
```

This is a PLAN, exit status 0: per hop the action, the hold that covers detection, the first action and its finality
horizon, and the certified value. `--json` prints the same as JSON; `--anytime` certifies with the anytime-valid
bound (valid while you watch outcomes continuously) instead of Clopper-Pearson.

## 4. Certify and verify

`certify` plans at the target and, only if every deviable hop is a PLAN, signs a certificate. A key is never created
unless you ask. For a throwaway test certificate:

```bash
meridian-r certify route.yaml --evidence counts.json --out cert.json --ephemeral-test-key
```

This writes `cert.json` and the issuer's public key `cert.issuer.json`, and says in its output that the key is
ephemeral and not saved. With a key of your own (an Ed25519 private key in PEM; the file is read, never printed):

```bash
openssl genpkey -algorithm ed25519 -out key.pem
meridian-r certify route.yaml --evidence counts.json --out cert.json --key key.pem
```

Verify against the route you expect, with an issuer key you obtained from a channel you trust. The key beside the
certificate proves nothing by itself. Without a revocation snapshot the status is unchecked, which is a REJECT unless
you allow it:

```bash
meridian-r verify cert.json --route route.yaml --issuer cert.issuer.json || echo "exit status $?"
meridian-r verify cert.json --route route.yaml --issuer cert.issuer.json --allow-status-unchecked
```

A certificate whose number was edited does not verify, and neither does one checked against a different route:

```bash
sed 's/"route_value": "0\.[0-9]*"/"route_value": "0.999999"/' cert.json > tampered.json
meridian-r verify tampered.json --route route.yaml --issuer cert.issuer.json --allow-status-unchecked || echo "exit status $?"
sed 's/amount: 25000 /amount: 25001 /' route.yaml > other-route.yaml
meridian-r verify cert.json --route other-route.yaml --issuer cert.issuer.json --allow-status-unchecked || echo "exit status $?"
```

`--snapshot FILE` takes a signed status snapshot (`certificate.snapshot_to_json`) and then also checks revocation;
`--evidence DIR` checks the hashes of the datasets the certificate names; `--now` verifies as of another time.
The command line does not host a status list: a revocation needs a signed snapshot published by whoever runs one
(`meridian/core/status.py`).

## 5. Certify from your own logs

Your outcome log stays on your machine. It needs a column with the first report (`outcome`) and a column with the
state once the action's finality horizon has passed (`final_state`). Only the final state is counted: a refund that
first says `succeeded` and later `failed` is a failure.

```bash
awk 'BEGIN{print "outcome,final_state"; for(i=0;i<300;i++) print "succeeded,succeeded"; for(i=0;i<5;i++) print "succeeded,failed"}' > refunds.csv
meridian-r certify-from-logs --action refund --log refunds.csv
meridian-r certify-from-logs --action refund --log refunds.csv --anytime --target 0.99 || echo "exit status $?"
```

The bound is a lower bound on the probability that the action succeeds at finality, at the stated confidence. With
`--target` the exit status is 1 when it falls short, and the output says how many further clean outcomes would
reach it. `--anytime` gives a bound that stays valid however often you look at the log.

## 6. How many outcomes to collect

```bash
meridian-r budget --target 0.99 --delta 0.05 --factors 1
meridian-r budget --target 0.99 --delta 0.05 --factors 2
```

End to end, 299 clean outcomes certify 0.99 at 95%. If the guarantee is the product of two separately certified
factors, each needs 735 (1,470 in all); three factors need 1,223 each. Measure the whole undo end to end when you
can.

## 7. Tools for agents (MCP)

```text
meridian-r serve-mcp --issuer cert.issuer.json --store undo.jsonl
```

serves three tools over stdio to any MCP client: `plan_reversibility(route, evidence, target)`,
`verify_certificate(certificate, route)` and `undo_status(payment_id)`. The trusted issuer keys and the undo store
are fixed by the server's command line, not by tool arguments, and the tools read no path they are handed. The
`mcp` package is optional (`pip install -e ".[mcp]"`). The store is the JSONL decision log written by
`meridian/rws/respond.py`'s undo loop; `meridian-r undo-status --payment-id ID --store undo.jsonl --issuer FILE`
prints the same answer on the command line, counting only outcomes whose signature verifies.

## What a REJECT means

Plans and `certify` end in PLAN or REJECT. A REJECT names its reason:

| Reason | Meaning | What to do |
|---|---|---|
| `control-limited` | On a deviable hop you have no control that works in time: none declared, fewer observers than `f + 1`, an action the Atlas lists as not unilateral, or a timing cap no hold removes. By Paper 2's T3(d) the route value is then 0. | Add a hold or escrow on that hop (a manual payout schedule), add observers, or change the route. More evidence does not help. |
| `evidence-limited` | A control exists, but the certified success bound of its action is below the target. | Collect the number of clean outcomes the output names (`meridian-r budget` shows the scale). A longer hold does not help. |
| `unsafe-hold` | The declared `hold_s` ends before the first action can be final, so funds would be released on a provisional success. | Lengthen the hold to at least detection plus the action's finality horizon. |
| `hold-too-short` | The declared hold is safe but does not reach the target; the output gives one that does. | Use the longer hold. |

The `further clean outcomes` figure assumes none of them fails; each failure raises it.

`verify` ends in OK or REJECT with reason codes:

| Reason | Meaning |
|---|---|
| `bad-signature`, `unknown-signer` | The certificate was altered, or its signer is not among the `--issuer` keys. |
| `route-mismatch`, `commitment-mismatch` | The certificate is for another route manifest (or Paper 1 commitment). |
| `expired` | Outside `iat` to `exp`. |
| `value-overstated:i`, `route-value-overstated`, `confidence-overstated` | A claimed bound is above what the recorded evidence supports; the verifier recomputes each statistical bound (it does not check that the evidence is real). |
| `status-unchecked` | No status snapshot was supplied (allowed with `--allow-status-unchecked`, then a warning). |
| `revoked`, `status-snapshot-stale`, `status-snapshot-untrusted`, ... | Revocation problems found in the snapshot. |
| `dataset-hash:name`, `dataset-missing:name` | Evidence files do not match the hashes in the certificate (with `--evidence`). |
| `malformed:path`, `unknown-field:path`, `unknown-method:i`, `version` | Not a certificate this verifier can interpret; it fails closed. |

## What a certificate does and does not promise

It states: under the recorded evidence, a lower confidence bound on the probability that the named action succeeds at
finality on each deviable hop, the route value (the weakest hop), the hold and finality horizon the plan assumed, and
the confidence level, as a signed statement whose statistical bounds anyone can recompute from the evidence (the evidence itself and the declared control are taken as stated). It records the environment the evidence came
from and the dataset hashes.

It does not promise that a particular payment will be recovered. The bound is statistical, at the stated confidence,
and counts outcomes at finality only. It assumes the observers and the action behave on the route as they did in the
evidence; the observer latencies in a plan may be modelling assumptions, which the plan lists. It does not cover
a hop the manifest leaves out, a rail where no unilateral undo exists (the Atlas says so), or a fallback whose value was
not counted. A signature shows who issued the numbers, not that the evidence is honest: check the dataset hashes and
who holds the key.

## Test mode and production

Evidence measured in a sandbox (Stripe test mode, a testnet) certifies the sandbox's state machine and API
behaviour, not production latency or failure rates. `certify` records the environment you pass with `--environment`
(`test-mode` by default, `testnet`, `production`); declare `production` only for outcomes measured on production
rails, and verifiers can refuse other environments with `--environment`. A throwaway `--ephemeral-test-key` cannot
sign a production certificate. Use test credentials and test networks for anything you collect yourself; the
measurement harnesses refuse live Stripe keys and any chain other than Base Sepolia.
