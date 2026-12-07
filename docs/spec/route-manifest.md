# Route manifest, version `meridian-route/1`

A route manifest is the protocol-neutral input of MERIDIAN-R. It states, before funds move, which rails a
payment crosses, which hops can deviate, what a verifier can still do on each hop, and who can report on it.
It does not depend on Paper 1's signed commitments; when a Paper 1 route commitment hash exists it can be
attached and the manifest binds to it.

Reference implementation: `meridian/rws/manifest.py` (`RouteManifest`). Tests: `tests/test_manifest.py`.

## Format

YAML or JSON (JSON is read by the YAML parser, so one loader reads both). Unknown fields are rejected.

| Field | Type | Meaning |
|---|---|---|
| `version` | string, optional | Must be `meridian-route/1` when present. |
| `payment_id` | string | Identifier of the payment; non-empty. |
| `amount` | integer | Amount in minor units (cents); greater than 0. |
| `currency` | string | Three upper-case letters (ISO 4217 style). |
| `commitment_hash` | string or null, optional | Paper 1's `route_commitment_hash`, 64 lower-case hex characters. |
| `hops` | list | At least one hop, in order. |

Each hop:

| Field | Type | Meaning |
|---|---|---|
| `index` | integer | 0, 1, 2, ... in list order. |
| `src`, `dst` | string | Sender and receiver of this custody transfer. Hop `i + 1` starts where hop `i` ends. |
| `rail` | string | A rail name from `config/rails.yaml` (`card`, `psp_token`, `wallet`, `bnpl`, `a2a_instant`, `stablecoin`). |
| `deviable` | boolean | True if the payee or a custodian could redirect the funds on this hop. |
| `control` | mapping or null | What the verifier can still do on this hop; see below. Null means no control. |
| `observers` | list | Sources of evidence about this hop; may be empty. |
| `f` | integer, optional | Number of observers an adversary may suppress (default 0). |
| `visibility` | mapping, optional | What lets the verifier find a deviation of this hop without the deviating party's help; see below. Absent means the manifest makes no statement. |

`control`:

| Field | Type | Meaning |
|---|---|---|
| `action` | string | An Atlas action (`void`, `refund`, `transfer_reversal`, `payout_hold`, `payout_cancel`, `escrow_release`, `escrow_refund`, `chargeback`, `recall_request`) or `escrow`. |
| `fallback` | string or null | Another action to use if `action` fails; must differ from `action`. |
| `hold_s` | number or null | Seconds the funds stay reachable (a payout hold or an escrow window); a whole number of milliseconds. |

Each observer:

| Field | Type | Meaning |
|---|---|---|
| `name` | string | Unique within the hop. |
| `operator` | string or null | Who runs it. |
| `domain` | string or null | Its failure domain (hosting or operator group). Null means unknown; a planner must treat an unknown domain as its own. |
| `kind` | string | `webhook`, `events_poll`, `object_poll`, `rpc`, `record` or `other`. |

`visibility`:

| Field | Type | Meaning |
|---|---|---|
| `enumerable` | boolean | The verifier can list every outbound movement of the hop's source from its own records and read access to the processor, so a transfer is found whether or not it carries the payment's tags or names the payment. |
| `contained` | boolean | Every account the hop can pay into is under the verifier's control (its payouts are held), so a discovered diversion can still be undone. |

## Hash

`manifest_hash()` is the SHA-256 (hex) of the canonical body: `core.canon` encoding (sorted keys, no
insignificant whitespace), observers sorted by name, and `hold_s` as integer milliseconds (`hold_ms`), so the
hashed body contains no floats. The hash therefore does not change with key order, whitespace, YAML versus
JSON, `60` versus `60.0`, or the order in which observers are listed. It changes with every other field.
Certificates carry it as `route.manifest_hash`.

## Controlled and uncontrolled hops

A hop with a `control` is controlled; a deviable hop without one is outside the verifier's control, and by
Paper 2's T3(d) the route value is 0 for every policy. A manifest with such a hop is valid; the check is
`RouteManifest.uncontrolled_deviable()`, which returns the indices of those hops. A custodial hop that pays
out automatically is the usual case; the measured fix is a manual payout schedule (`payout_hold`).

## Visibility

A hop's `visibility` states the assumption discovery needs (`meridian/rws/discovery.py`, `VisibilityAssumption`).
`scheduler2.plan_manifest` rejects a route whose deviable hop has `enumerable` or `contained` false with the reason
`visibility-limited`: a diversion on that hop may go unfound, or be found where it cannot be undone, so no positive
reversibility claim is made. A manifest with no `visibility` block is planned as before, and its `manifest_hash()` is
unchanged; a block, when present, is part of the hashed body.

## Use with the existing planner

`RouteManifest.to_hop_specs(value_for)` returns `routeplan.HopSpec` objects (control action and hold become
`action` and `window_s`; observers become their names), so `routeplan.route_value` and the scheduler can consume
a manifest. `value_for(hop)` supplies the hop's T1 window value or its certified lower bound.

## Binding to Paper 1

`RouteManifest.from_paper1(bundle, payment, spec_for, rail_for=None)` builds a manifest from a Paper 1
`RouteBundle`. The hops come from `routeplan.hops_from_bundle`; `spec_for` is the same callable that
`routeplan.plan_route` takes and supplies each hop's control, observers and `f`; `rail_for` names each hop's
rail (without it every hop uses the payment's rail). `commitment_hash` is `routeplan.route_commitment_hash(bundle,
payment)`. Paper 1 does not record observer operators or domains, so those are null and the kind is `other`
until the operator supplies them.

## Fallback and second factor

`control.fallback` is an alternative: a different action that is tried only when the first action's *final* state is
a failure (Lemma F). The planner then credits it as `s_a + (1 - s_a) * s_b`, where `s_a` is the certified success of
the action and `s_b` the certified success of the fallback after a failed first action, and it sizes the hold to
cover the fallback's latency (`scheduler2.plan_hold_with_finality`). Use it for a void that is refused with a
refund behind it, or a refund that fails at finality with a transfer reversal behind it.

A transfer reversal inside a payout hold is not that. The hold keeps the onward payout from leaving the platform's
balance and the reversal pulls the diverted transfer back during the hold; both must work for the money to return.
They are two *factors* of one guarantee (Proposition E): the success is their product, not `s_a + (1 - s_a) * s_b`,
and each factor needs its own evidence unless the two are measured together. Declaring `transfer_reversal` as the
fallback of `payout_hold` and giving the planner evidence for both would credit the reversal as a second chance that
does not exist and report a value above what the route supports. With 50 of 50 clean hold outcomes (lower bound
0.9418 at 95%) and 735 of 735 reversals (0.9959), the alternative reading gives 0.9998 and the product 0.9380.

So declare `control: {action: payout_hold, fallback: null}` and give the evidence for the hop as outcomes of the
whole undo: a trial counts only when the reversal inside the hold succeeded (the `manual_hold` arm of
`results/paper2/raw/stripe_route.csv` is measured that way, and `meridian-r` reads it for `payout_hold`). Two
separately certified factors go into a certificate as `cp_two_factor` evidence. `meridian-r` counts the evidence of a
hop's control action only, so a declared fallback is recorded in the certificate and is not added to its value.

## Example

```yaml
version: meridian-route/1
payment_id: pay-2026-12-04-0001
amount: 25000          # 250.00 USD
currency: USD
commitment_hash: null  # or Paper 1's route_commitment_hash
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
      fallback: null           # is a second factor of this guarantee, not a fallback (see above)
      hold_s: 142.3
    observers:
      - {name: platform_transfer_record, operator: marketplace, domain: marketplace-vm, kind: record}
      - {name: psp_transfer_webhook, operator: stripe, domain: stripe-us, kind: webhook}
    f: 0
```

Validation errors are `ValueError`s that start with `route manifest:` and name the field, for example
`route manifest: hop 0: unknown rail 'telegraph' (config/rails.yaml has card, psp_token, ...)`.
