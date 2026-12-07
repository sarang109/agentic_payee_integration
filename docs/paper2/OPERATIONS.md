# Operating MERIDIAN-R: notes for deployers

These notes turn the measurements and the checks of this work into practice. Everything measured here was measured
in Stripe test mode and on Base Sepolia; nothing was measured on a production rail, so every number that depends on
timing must be re-measured in your environment before you rely on it.

## 1. What a certificate lets you say

A certificate states, for a route manifest, a lower bound on the probability that a diversion is undone at finality,
at a stated confidence, from outcomes measured in a stated environment. It does not say that a particular payment
will be recovered, that the rail will behave as it did in the sample, or that a legal right of recovery exists. The
`environment` field says where the evidence came from; do not let a `test-mode` certificate stand in for a
production one.

## 2. Certifying from your own data (`certify-from-logs`)

The data stays on your machine; only the file's SHA-256 appears in the result.

| Problem | What goes wrong | What the tool does |
|---|---|---|
| The first report is not the outcome | In test mode all 50 asynchronous-failure refunds reported `succeeded` and then `failed` about 130 s later. Counting first reports overstates recovery. | Counts final states only, and reports how often the first report said success and the final state did not. |
| Recent rows have not finished | A log read today contains outcomes that have not reached their final state. They either drag the bound down (counted as failures) or, if dropped quietly, bias it. | With `--time-column`, `--as-of` and a finality horizon, only rows at least one horizon old are counted; the younger ones are reported, with a warning above 10%. Excluding by age is valid only if age is unrelated to the outcome. |
| One segment hides in the average | A pooled 0.95 can be 0.98 for most merchants and 0.90 for one. | `--by COLUMN` certifies each stratum at delta divided by the number of strata and tests equal success rates exactly. Where they differ, certify and plan per stratum. |
| Personal data in the log | A log with card numbers or emails should not be processed or shared. | A log with card-number-like (Luhn-valid, 13 to 19 digits) or email-like values is refused before anything is computed; the error names columns and counts, never values. `--allow-column` vouches for identifier columns that merely look like card numbers. |
| Drift | A certificate computed last quarter may not describe today. | Use `--anytime` bounds, issue with a margin and revoke when the monitor drops (T6). See the limits in `LIMITATIONS.md`: the revocation number registered for the windowed monitor was not confirmed on a fresh seed. |

How many clean outcomes you need: `meridian-r budget --target 0.99 --delta 0.05` gives 299 end to end and 735 per
factor if two factors are certified separately (1,223 for three). Measure end to end whenever you can. The
anytime-valid bound needs more (472 clean outcomes at the registered mixing parameter) in exchange for staying valid
while you watch the outcomes.

## 3. Running the undo loop

- **Idempotency.** Every action carries a key derived from payment, hop and action, so a repeated report or a
  restarted loop does not act twice. Stripe's v1 API may remove an idempotency key once it is at least 24 hours old
  (its v2 API treats requests within 30 days as replays; read 2026-12-05 at
  <https://docs.stripe.com/api/idempotent_requests> and <https://docs.stripe.com/api-v2-overview>). After a long
  outage, check the object's state before acting again, because a reused key may create a new request.
- **Finality horizon.** Track every action to its horizon, not to its first success. The test-mode refund horizon
  reached 139.9 s, so the experiments track to 145 s; measure yours and add a margin.
- **Fallback.** A failed or provisionally successful action may need a fallback on the same hop. An action that is
  unresolved at its horizon does not trigger the fallback automatically, because a second action could return the
  money twice; decide that policy deliberately.
- **Observers.** Use observers that do not share a failure. In the E-R8 trials both observers were Stripe APIs, so
  they share Stripe's event pipeline; that is two views, not two independent operators.
- **Webhooks.** Verify the signature in constant time, reject timestamps outside a tolerance (both directions),
  de-duplicate by event id, cap the body size, bind to loopback and put TLS and a proxy in front. During secret
  rotation accept both secrets for a bounded overlap.
- **Clocks.** Delays are measured against clocks. Keep hosts on NTP, record their offsets (the E-R9 harness has a
  `clock` command) and refuse to compute delays when the offset is uncertain.
- **Journal and restart.** Give the loop a `journal.Journal` (append-only, fsynced, hash-chained). The loop writes
  its intent before it asks the processor to act and the result and signed outcome after, so a restarted loop does
  not act on a finished hop, reconciles a request that has no result on record, and keeps counting the finality
  horizon from the original request. A torn last line is dropped on open; a broken chain is refused. It is the record
  of one process on one disk, not a replicated log.
- **Errors after the processor acted.** A timeout can arrive after the processor did the work. The loop (with
  `retries` above zero) first asks the adapter's optional `lookup` for the action the processor already holds, and
  otherwise asks again with the same key; it never issues a second action under a new key. An adapter that cannot
  look up must be idempotent on the key.
- **Partial reversals.** Give the hop's `amount_minor` and implement the adapter's optional `recovered` read: an
  outcome then records `recovered_minor` and `residual_minor`, and a reversal that returned less than the amount is
  `partial`, not `undone`. The loop reports the residual and does not act on it; that decision is yours. Outcomes
  without amounts are unchanged (`undo-outcome/1`); with amounts they are `undo-outcome/2`.
- **Rate limits.** Poll at a modest fixed interval, back off on 429 and 5xx, and do not let several jobs share one
  key's budget without checking.
- **Finding the diversion.** Do not rely on the diverting component to tag its transfers or to tell you where they
  went. `meridian.rws.discovery` builds the defender from your own ledger (each payment, its funding charge, its
  committed destinations, the transfers you made yourself) and read access, and attributes a transfer from what the
  processor recorded: the charge that funded it. Metadata is a hint and never decides. A transfer funded by a charge
  you do not hold, or beyond the payment's amount, or one that several open payments could have funded, is reported
  and never reversed. A transfer with no funding charge is attributed only when a single open payment can explain it,
  so run payments one at a time or keep the funding link. The assumption this needs is stated by
  `VisibilityAssumption` and, per hop, by the manifest's `visibility` block: you can list every outbound transfer
  (and read the balance's transfer debits), and every account the hop can pay into has its payouts held. A route
  where that does not hold is rejected as `visibility-limited`, not given a reversibility claim.
- **The hold.** The measured result is that without a controlled hold on the onward hop the money is gone (0 of 50
  recovered) and with manual payouts it is recoverable (299 of 299 undone at finality). That result holds when the
  platform controls the payout schedule of the accounts it pays. If it does not, the route has a deviable hop outside
  your control and the planner rejects it (control-limited).

## 4. The certificate issuer

- Use a dedicated issuer key, kept in a KMS or HSM, never in the repository. The test keys in `docs/spec/vectors`
  are published and must never be trusted.
- Keep certificates short-lived (the default is one hour) and re-issue rather than extend.
- Rotate by publishing the new key id, keeping the old one in the verifiers' trust set until its certificates have
  expired, then removing it. If the issuer key is compromised, remove its id from the trust set: certificates then
  fail as `unknown-signer`.
- Revoke through a signed status list; verifiers should require a fresh snapshot (the default bound is an hour) and
  treat a missing one as `status-unchecked`, which fails unless the caller opts in.

## 5. What to monitor

Alert on: any revocation; undo outcomes that end `unresolved` or `not_undone`; finality timeouts; observer silence
(and especially all observers silent at once); clock offset above your limit; rate-limit errors; certificates about
to expire without a successor; and the immature fraction of your certification log.

## 6. Failure-injection checklist before you rely on it

Suppress one observer; delay events; make the action fail; return a provisional success that later fails;
restart the loop between the action and the balance check; deliver duplicate and out-of-order events; skew a clock;
return 429 and 5xx from the API; revoke a certificate while a payment is in flight. The test suite covers each of
these against fakes; run them against your own sandbox.

The ten scenarios of E-R15 are these cases, run on the real loop with the failures injected on a scripted
processor (`experiments/measure/faults.py`, `experiments/paper2/er15_adversarial_matrix.py`: simulated), and a
selection run against Stripe test mode (`experiments/measure/stripe_adversarial.py`: processor-observed, with the part
done by the processor and the part injected at the client named in each row). Keep the two apart when you report them.

## 7. What this does not do

It does not decide who may receive a payment (that is Paper 1), move money in production, handle disputes or
chargeback representment, or replace legal advice. The route manifest and certificate are an engineering aid for
making the post-authorization position explicit and checkable.
