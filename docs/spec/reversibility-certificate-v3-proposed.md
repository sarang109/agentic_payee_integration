# MERIDIAN-R reversibility certificate, version 3 (`meridian-r/3`), proposed

Status: proposed. Version 2 (`reversibility-certificate-v2.md`) is unchanged and keeps verifying. Version 3 is
additive: it changes no probability, it binds the evidence behind each probability to the configuration it was
collected under, and it lets a verifier or an enforcement point check that a payment is executed under a
configuration the evidence covers.

## 1. Why

A v2 certificate says "this hop's undo probability is at least `value`". The number comes from outcomes collected
with one hold, one fallback, one set of observers, one payout mode and one range of amounts. Nothing in v2 stops a
payment from being executed under a different configuration, for example with automatic payouts, a shorter hold or a
single observer, while presenting a certificate that was earned under another. Version 3 closes that gap by making
the configuration an object (the *evidence context*), tying the evidence to it by hash, and defining when an
execution policy is covered by it.

## 2. What changes

Body: everything in v2, with `v` equal to `meridian-r/3`, and one new required field `sampling_plan` (text): the
identifier of the registered plan under which the outcomes were sampled (what was sampled, how many, when and for
which accounts, and how a candidate configuration was chosen).

Hop: everything in v2, with one new required field `context`: an evidence context object (Section 3), or `null` for
a hop that is not controlled or has fewer than `f + 1` observers (such a hop has empty evidence and value 0).

Evidence block: for a hop with a context, the evidence object gains the field `context_hash` (64 lowercase hex).
It is part of the signed body, so the evidence and its context cannot be separated.

JSON Schema: `reversibility-certificate-v3.schema.json`.

## 3. The evidence context

```
{ "v": "meridian-r/context/1", "environment", "rail", "adapter", "route_config", "action", "fallback",
  "payout_mode", "hold_ms", "finality_horizon_ms", "observers", "suppression_budget", "amount_min", "amount_max",
  "currencies", "sampling_plan", "datasets" }
```

| field | meaning |
| --- | --- |
| `environment` | `test-mode`, `testnet` or `production` |
| `rail`, `adapter`, `route_config` | the rail, the adapter including its version, and the control configuration the outcomes were collected on |
| `action`, `fallback` | the undo action and the fallback action (or `null`) |
| `payout_mode` | `manual`, `automatic` or `none` |
| `hold_ms` | hold in force during collection (`null`: funds were not held) |
| `finality_horizon_ms` | how long an action was tracked to its final state |
| `observers` | names of the observers that were running (sorted) |
| `suppression_budget` | the number of observers the adversary was assumed able to silence (equals the hop's `f`) |
| `amount_min`, `amount_max` | smallest and largest payment sampled, minor units |
| `currencies` | currencies sampled (sorted) |
| `sampling_plan` | as in the body |
| `datasets` | SHA-256 of each dataset the outcomes come from (sorted) |

The context hash is the SHA-256 of `canonical(context)` (the encoding of Section 2 of the v2 specification). Lists
are sorted ascending and free of duplicates, so the hash does not depend on the order in which a list was written.
An unknown field, a wrong type, an unsorted list or a negative number is `malformed`.

## 4. Verification

Steps 1 to 12 of the v2 algorithm apply with `meridian-r/3` accepted and the structure of Section 2 required
(a missing `context` or `sampling_plan` is `malformed:<path>`; an unknown field is rejected). In addition, after
the per-hop recomputation of values (step 10), for each hop with a context:

* `context-hash-mismatch:<i>`: `evidence.context_hash` is not the hash of the hop's `context`.
* `context-field-conflict:<i>:<field>`: the hop disagrees with its own context, so the certificate has no single
  meaning. `<field>` is `action`, `fallback`, `f` (differs from `suppression_budget`), `observers`, `hold` (the hop
  claims a shorter hold than the evidence was collected under), `finality_horizon` (the hop watches longer than
  the evidence counted), `environment`, `sampling_plan` or `datasets` (a context dataset is not among the
  certificate's datasets).

### 4.1 Execution compatibility

A caller that is about to execute a payment passes an *execution policy* for each controlled hop. Each hop's
context is compared with its policy by the table below; every failing row is a reason
`context-incompatible:<i>:<row>`, in table order. A controlled hop with no policy is `execution-unspecified:<i>`.
A v1 or v2 certificate, which carries no context, fails closed with `context-missing` when a policy is demanded.

| policy field against context | accepted when | reason |
| --- | --- | --- |
| `environment`, `rail`, `adapter`, `route_config`, `action` | equal | `environment-mismatch`, `rail-mismatch`, `adapter-mismatch`, `route-config-mismatch`, `action-mismatch` |
| `fallback` | context has none: any; context has one: the same | `fallback-unavailable`, `fallback-mismatch` |
| `payout_mode` | equal | `payout-mode-mismatch` |
| hold | policy hold at least the context's (no hold counts as shortest) | `hold-shorter-than-evidence` |
| finality horizon | policy tracks at least as long | `horizon-shorter-than-evidence` |
| observers | the policy runs every observer of the context | `observer-missing` |
| suppression budget | policy's assumed budget at most the context's | `suppression-budget-exceeds` |
| amount, currency | amount within `[amount_min, amount_max]`, currency among `currencies` | `amount-out-of-range`, `currency-mismatch` |
| sampling plan | equal when the policy names one | `sampling-plan-mismatch` |

The direction of each inequality is the one for which the undo probability under the policy is at least that under
the context (monotonicity: more time to catch, more observers, fewer suppressed, an extra fallback each only add
ways to undo). Proposition C in `docs/paper2/proofs.md` states exactly what that licenses.

## 5. What the context does and does not give

It gives configuration consistency: an accepted execution is dominated, field by field, by the configuration the
bound was derived under. It does not give statistical validity (the bound is as valid as the evidence method and
the sampling plan make it), truthfulness of the evidence (a signer can write a context that does not match what it
collected; the datasets hashes make that checkable by an auditor, not by the verifier), or that the adapter
executes the declared policy (the enforcement point in `meridian/rws/enforce.py` reads the payout mode from the
processor before releasing funds and before each intervention and refuses on a mismatch; it can only be as
accurate as that read).

## 6. Test vectors

`vectors/v3/*.json`, same format as Section 8 of the v2 specification with one addition: `input.execution`, a
map from hop index to an execution policy (`environment`, `rail`, `adapter`, `route_config`, `action`, `fallback`,
`payout_mode`, `hold_ms`, `horizon_ms`, `observers`, `suppression_budget`, `amount`, `currency`,
`sampling_plan`), present exactly when the verifier is asked to check execution. The keys are those of
`vectors/keys.json`. Inventory: `valid_v3_covered`, `valid_v3_stronger_execution`, `valid_v3_no_execution`,
`valid_v3_uncontrolled_hop`, `context_hash_mismatch`, `context_field_conflict`, `context_unknown_field`,
`execution_payout_mode_mismatch`, `execution_hold_shorter`, `execution_observer_missing`,
`execution_amount_out_of_range`, `execution_unspecified`, `execution_on_v2_certificate`. `scripts/gen_spec_vectors.py`
regenerates them byte for byte.

## 7. Versions and compatibility

A verifier that does not know `meridian-r/3` MUST reject it (`version`). A verifier that knows it verifies v1, v2
and v3 through one entry point; v1 and v2 results are unchanged.
