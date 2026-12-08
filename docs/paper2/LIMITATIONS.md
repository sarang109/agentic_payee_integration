# Limitations and threats to validity (for the paper)

Each item states what the evidence does not show. They are written to be used in the paper's limitations section.

## Results that did not come out as hoped

- **H10 (positive lateness correlation between RPC observers) was rejected by its registered rule.** The pairwise
  coefficients are positive (0.09 to 0.50) but every interval includes zero: at the registered threshold of 1 s only
  4 to 46 of 500 receipts per observer were late, so the test has little power. The log-delay correlations are
  positive in every pair, 0.28 to 0.75, with every interval above zero (exploratory); the paper's claim about correlation rests on those and is labelled so.
- **H17 (anytime-valid revocation within 636 outcomes of a drop) was not supported.** On a fresh seed 93.75% of
  certificates were revoked within 636 outcomes (interval 92.6 to 94.8%), against the registered 95%. The false
  revocation clause held (2.7%). The windowed monitor's validity is pointwise in time, not time-uniform, and is
  presented as a heuristic with measured behaviour.
- **H16 (card-rail observers are late together more often than independence predicts) was rejected by its registered
  rule.** In E-R9 (500 test card payments, an Events API poller on a cloud VM and an object poller on the laptop,
  clocks corrected against NTP) 39.4% of payments had no observer on time at t = 1 s (interval 35.1 to 43.8%) where
  independence predicts 39.25%. The log-delay correlation between the two observers is -0.05 (interval -0.14 to
  0.04, exploratory). The verdict does not change within the clock-correction uncertainty (39 ms). This says that
  two pollers with independent poll phases are not late together; it does not say that a card rail has no common
  cause, because a Stripe-wide outage would silence both and none occurred in the 20 minutes of the run.
- **Pooling failed its check.** The route-experiment reversals and the stand-alone reversals differ in latency
  (Kolmogorov-Smirnov p about 4e-6), so their evidence is not pooled and the certified hold uses the stand-alone
  reversals only.
- **The four correlation models barely differ** on measured inputs (below 0.0005 in residual loss), and the card,
  wallet and BNPL rails still use assumed observers. The correlation result is small and is stated as such.

## Threats to the closed-loop evaluation (E-R8)

- **Test mode.** The evidence describes Stripe's sandbox state machine and API, not production latency, failure
  rates or fraud behaviour.
- **The diversion is injected.** The harness performs the diversion, so detection measures the observers and the
  undo loop, not an adversary who tries to evade them. The adversary classes of T1 are analysed, not played.
- **The platform controls the payout schedule** of both connected accounts (manual payouts in the meridian arm).
  The result shows that the undo works when the platform can hold the funds; it does not show it for an attacker
  who controls an account outside the platform. That case is the control-limited rejection (T3 d).
- **Minimum sample.** 299 of 299 certifies 0.99 only just (lower bound 0.99003); a single failure would have
  missed the target. The benign arm likewise clears 0.01 by a hair (upper bound 0.00997).
- **One platform, one pair of accounts, one day.** Trials share two connected accounts and ran within hours of each
  other, so they are not independent of the account and of Stripe's state that day.
- **The observers are not independent of each other.** Both are Stripe APIs. The Events API poller reported first in
  all 299 trials (median 0.14 s after the transfer; the object poller 1.2 s), so detection effectively rested on one
  observer. The unit tests cover the case where it is suppressed; the data do not.
- **H15 is a descriptive criterion.** The registered test is that the rate of undone at finality is at most 0.05;
  0 of 50 meets it. As a confidence statement it does not: the one-sided Clopper-Pearson upper bound for 0 of 50 is
  0.0582, above 0.05 (59 clean trials are needed for 0.0495). Both are reported side by side (`er8_confidence`); the
  registered result is not changed. A separate 60-trial confirmation is proposed in the draft Amendment 3. The
  contrast with manual payouts also mostly shows what manual payouts are; matched-control policies (E-R14) compare
  holds that share the same control.
- **Pooling and selection.** Pooled counts are a bound on one common probability only if the sources share it, the
  trials are independent given the context and the trials were not selected by their outcomes; the Fisher and
  Kolmogorov-Smirnov tests are diagnostics that can reject, not evidence that the assumptions hold. The hold,
  fallback and alpha were chosen on data that are also used to report; a bound on a selected configuration needs
  independent confirmation data (`certify.confirm_selected`), which the registered runs do not have. The rolling
  window of the revocation monitor is a heuristic with no guarantee, unlike the anytime-valid bound.
- **A refund can fail after it looks successful.** Stripe documents that refund failures arrive later, by the
  `refund.failed` event, and that the money then returns to the balance
  (<https://docs.stripe.com/refunds>, read 2026-12-07). The loop follows an action to its finality horizon for this
  reason; a failure later than the measured horizon (139.9 s in test mode) would be missed, and the horizon is part
  of the evidence context.
- **Anytime-valid bound.** At n = 299 the anytime-valid bound is 0.985, below the registered 0.99; it is reported
  for comparison and needs 472 clean outcomes to reach 0.99.

## Threats to the policy comparison (E-R14) and to enforcement

- **The comparison now gives every policy the same threat model.** Fixed and empirical holds are developed for the same
  f as MERIDIAN-R (f = 0 and f = 1; f = 1 is the principal comparison). On the E-R8 timings (all 299 trials, replay,
  one observer suppressed) the f = 1 holds are fixed 5.0 s, empirical 4.4 s and MERIDIAN-R 7.5 s; the earlier
  comparison against the nominal empirical hold (2.1 s) was 3.6 times in hold and is not the matched one. Matched, MERIDIAN-R
  holds 1.7 times the empirical hold and costs 71% more (0.98 against 0.57, assigned amounts), and recovers 299 of 299
  against 298 (fixed) and 297 (empirical). A fixed hold equal to MERIDIAN-R's mean hold, or with its total cost, also
  recovers 299 of 299, so the recovery MERIDIAN-R shows over the matched baselines is explained by holding longer; what
  separates it is what it claims and when it refuses, and a difference of one or two trials of 299 is not a result. The
  nominal baselines lose under suppression (215 and 290 of 299), which is the cost of ignoring f, not of the planner.
- **A baseline's number is an estimate, not a guarantee.** A baseline reports its development point estimate and asserts
  nothing; an evaluation lower bound below 0.99 means the evidence does not establish 0.99, and an upper bound below it
  means the evidence contradicts a 0.99 claim under the sampling assumptions, nothing more. MERIDIAN-R's planner value
  multiplies a Clopper-Pearson bound on action success by a plug-in timing estimate, so it is asserted but not a
  certified bound; certified bounds exist only in a confirmation, for claims registered before the data.
- **The exploratory sets are replays.** The held-out half and the resubstitution set score the same E-R8 trials, whose
  detection was assisted, with assigned amounts; their bounds describe the replay distribution of those trials. A
  resampled trace is not used to enlarge them (repeating a trial adds no evidence), and the bounds count each trial once.
- **A confirmation needs its own data.** `er14_policy_comparison confirm` refuses a digest that does not match the
  registered one and any confirmation observation that is also in the development data. The sample size for one 0.99 claim
  is 299 clean observations at delta 0.05; several claims need the union-bound split (368 for two, 408 for three), and
  every allowed failure raises it (473 for one claim with one failure).
- **Enforcement is exact as of its read.** The platform's own configuration changes and releases are serialised against
  its actions (`enforce.ChangeGate`), and a change that lands under an action is detected after the fact
  (`EnforcingAdapter.races`), not prevented. The remaining assumption: a configuration change that does not pass through
  the gate (the account holder, another service, an operator in a dashboard) does not land between the read and the
  processor handling the request, a window of one round trip. Where the payout schedule can be changed only by the
  platform, the processor's authorisation model closes that window; where not, `races` is the only evidence, and the
  guarantee of that action is unknown. In strict mode a changed payout schedule blocks the undo and leaves the exposure; the
  record mode acts and records, and the campaign reports both.
- **A restart in the processor runs is a restart of the loop component**, rebuilt on its journal in the same process;
  a process kill is the separate adversarial campaign.

## What was not run

- **E-R9 measured two observers only.** Both are Stripe APIs (the Events API and the object API), so they share
  Stripe's pipeline; no webhook endpoint was used (a public endpoint was not assumed). The delays are measured from
  the producer's request time, so they include the API round trip and are conservative; the 0.5 s poll interval
  quantises them. The card rail's other observers (issuer and network records) remain assumed, and the E-R9 table
  for the card first hop shows the guarantee is not limited by observer timing (delays of seconds against a window of
  hours) rather than that every observer was measured.
- **E-R10 (escrow on Base Sepolia)** was not run: the wallet's test ETH is far below the estimated need. The
  contract compiles but has never been executed on-chain; its model is a Python model of its source, not a test of
  it. A review found one defect before deployment (release could only be triggered by the payee) and it was fixed.
- **No production data of any kind.** `certify-from-logs` exists so that operators can do this themselves.

## Documented facts that are weak

The Atlas has cells whose provenance is `unknown` (listed in `config/atlas.yaml`) and documented cells that rest on
secondary sources (card chargeback windows come from Stripe's description of the scheme rules; the Visa and
Mastercard rules, the Nacha rules, the RTP rules and FedNow return timing were not read in full). Documented cells
are rules read from public pages on the stated dates; they are not legal advice and not measurements.

## Process

- The registration is locked and two amendments are locked. Amendment 2 was written after the first collection and
  after developing the exploratory analyses on the collected data; its text says which outputs were seen and every
  such output is labelled exploratory.
- The exploratory analyses are many. None changes a registered verdict, but a reader should treat them as
  hypothesis-generating.
- The binding of the certificate to AP2, x402 and ACP is reference code and a proposal. It was checked against
  excerpts of the public specifications, not agreed with any maintainer, and the AP2 form is a sketch of the gate,
  not a conformant credential encoding.
