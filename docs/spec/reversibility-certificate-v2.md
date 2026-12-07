# MERIDIAN-R reversibility certificate, version 2 (`meridian-r/2`)

Status: working specification accompanying Paper 2 (reference implementation: `meridian/rws/certificate.py`).
It has not been submitted to, reviewed by or adopted by any standards body or protocol maintainer. Date of this
text: 2026-12-04.

The key words MUST, MUST NOT, SHOULD, SHOULD NOT and MAY are used as in RFC 2119 and RFC 8174.

Companion files: `reversibility-certificate-v2.schema.json` (JSON Schema, draft 2020-12), `vectors/` (test
vectors, rebuilt by `scripts/gen_spec_vectors.py`), `bindings.md` (AP2, x402, ACP). The statistical
statements are proved in `docs/paper2/proofs.md` (T5, Proposition E, T6).

## 1. Purpose

Before an agent releases a payment, a certificate states, per hop of the payment route, which action can still
undo a diversion, until when, after what hold, and with what lower confidence bound on the probability that the
undo succeeds at finality. A verifier checks the bindings and recomputes the statistical bounds from the recorded evidence, so an issuer
that signs an inflated bound is detected, not trusted. It does not check that the evidence is real, that the
declared control (hold, payout schedule, observers) is available, or the operational assumptions the bound rests on
(Sections 10 and 11). The certificate can be revoked, and a revocation is
checkable offline from a signed snapshot.

A certificate is a statement about a route manifest and about measured undo outcomes. It is not a guarantee that
a particular payment will be recovered (Section 11).

## 2. Object and encoding

A certificate is a JSON object (RFC 8259) `{"body": <object>, "sig": <string>}`.

**Value types.** Every value in `body` is a string, an integer, a boolean, null, an array or an object. A signed
body MUST NOT contain a floating-point number (including `1.0` or `1e3`). Probabilities and confidence levels are
decimal strings. Durations are integer milliseconds. Times (`iat`, `exp`) are integer seconds since the Unix
epoch.

**Canonical encoding.** `canonical(body)` is the UTF-8 encoding of the JSON text of `body` with object members
sorted by key, no insignificant whitespace (separators `,` and `:`), strings in UTF-8 without `\u` escapes for
non-ASCII characters, and only the escapes `\" \\ \b \f \n \r \t` and `\u00xx` (lower-case hex) for control
characters. For the value types above this is the encoding of RFC 8785, with one difference: this reference
implementation sorts keys by Unicode code point, RFC 8785 by UTF-16 code unit, and the two orders differ only for
keys containing characters outside the Basic Multilingual Plane. Every key defined by this specification is ASCII;
issuers SHOULD keep dataset names and `ext` keys ASCII.

**Signature.** `sig` is the unpadded base64url (RFC 4648, Section 5) encoding of the signature over
`canonical(body)`. Ed25519 (RFC 8032) MUST be supported. ES256 (ECDSA P-256 with SHA-256, signature as the 64
bytes `r || s`) MAY be supported. `body.signer` is a key identifier, `"k_"` followed by the first 20 hex
characters of SHA-256 of the algorithm name concatenated with the raw public key bytes. A verifier maps `signer`
to a public key it trusts; the key is never taken from the certificate.

**Certificate hash.** `certificate_hash = hex(SHA-256(canonical({"body": body, "sig": sig})))`.

## 3. Body fields

All fields are required unless marked optional. A field not listed here MUST cause rejection (Section 6, step 5),
except inside `ext`.

| Field | Type | Meaning |
|---|---|---|
| `v` | string | The constant `"meridian-r/2"`. |
| `pid` | string, non-empty | Payment identifier. |
| `checkout` | string, non-empty | Digest of the checkout object the certificate is for. A protocol binding that defines such a digest compares it (`bindings.md`). |
| `route.manifest_hash` | 64 lower-case hex | SHA-256 of the canonical route manifest (`docs/spec/route-manifest.md`, maintained separately). The verifier supplies the value it expects. |
| `route.commitment_hash` | 64 lower-case hex, optional | Paper 1 route commitment hash. Checked when the verifier supplies one. |
| `hops` | array | One object per hop, in route order (Section 3.1). May be empty (no deviable hop, route value 1). |
| `route_value` | probability string | Certified lower bound on the probability that a diversion on the route is undone at finality (Section 5). |
| `adversary` | string | Adversary class that fixes how hop values combine: `hop-fixed/adaptive-suppression` or `hop-adaptive`. |
| `correlation` | enum | `independent`, `domain`, `copula` or `robust`: the observer correlation model behind the evidence. |
| `confidence` | probability string | Joint confidence, 1 minus the sum of the per-hop confidence costs (union bound). |
| `environment` | enum | `test-mode`, `testnet` or `production`: where the evidence was measured. See Section 11. |
| `atlas_version` | string, non-empty | Version of the Reversibility Atlas the action, window and finality assumptions come from. Informational: the verifier does not recompute it. |
| `datasets` | object name -> 64 hex | SHA-256 of each evidence dataset. Checked when the verifier holds the data. |
| `mode` | string, non-empty | Scheduling mode chosen by the planner (for example `PLAN`, `ESCROW`). Informational. |
| `hold_ms` | integer or null | Route-level hold in milliseconds. Informational (planner output). |
| `iat`, `exp` | integer | Issue and expiry times; the certificate is valid for `iat <= now <= exp`. |
| `signer` | string, non-empty | Key identifier (Section 2). |
| `status.list` | string, non-empty | Identifier (URL) of the status list that holds this certificate's revocation bit. |
| `status.idx` | integer >= 0 | Index of the bit in that list. |
| `ext` | object, optional | Extension space, ignored by verification, signed with the body. No floats. It MUST NOT carry anything that changes the meaning of a value; such a field needs a new version. |

### 3.1 Hop

| Field | Type | Meaning |
|---|---|---|
| `i` | integer | Position of the hop; MUST equal its index in `hops`. |
| `src`, `dst` | string, non-empty | Hop endpoints, as in the route manifest. |
| `action` | string, non-empty | The post-authorization action that undoes a diversion on this hop (for example `void`, `refund`, `transfer_reversal`, `payout_hold`, `escrow_refund`). |
| `fallback` | string or null | Action tried when `action` reports success but fails at finality. When non-null, the evidence SHOULD count outcomes of the action together with its fallback. |
| `window_ms` | integer or null | How long the action remains available. |
| `finality_horizon_ms` | integer or null | Time after which a reported success of the action is final. |
| `hold_ms` | integer or null | Hold the planner applies to this hop. |
| `observers` | array of `{name, domain}` | Observers that can report on the hop and their failure domains. |
| `f` | integer, 0 to 16 | Number of observers an adversary may suppress. |
| `controlled` | boolean | Whether the verifier has the action on this hop. |
| `value` | probability string | Certified lower bound for this hop (Section 5). |
| `evidence` | object | Evidence the value is recomputed from (Section 4). |

`window_ms`, `finality_horizon_ms`, `hold_ms`, `fallback` and `action` are claims about the route that the verifier
reads but does not recompute; their source is the Atlas and the planner. A hop is *effective* when `controlled`
is true and `observers` has at least `f + 1` entries. A hop that is not effective has value `0.000000` and may
carry an empty `evidence` object.

### 3.2 Number formats

- Probability string: `^(0\.[0-9]{6}|1\.000000)$`, rounded down from the computed value (never up).
- Decimal string (`delta`, `alpha`, `homogeneity.*`): digits with an optional fraction, no sign, no exponent, no
  whitespace, at most 30 digits after the point; `delta` is strictly between 0 and 1, `alpha` in `evidence` is
  strictly positive.
- Counts (`n`, `m`, `failures`, `successes`, ...): integers between 0 and 10^12 (`n` and `m` at least 1).
- Hex hashes: 64 lower-case hexadecimal characters.

## 4. Evidence

`evidence.method` is one of `cp_end_to_end`, `cp_two_factor`, `lp_box`, `cs_anytime`. Any other value MUST be
rejected. Per method (all numbers below are the strings and integers of the schema; `delta` costs are in the
confidence budget):

| Method | Fields | Recomputed value | Confidence cost |
|---|---|---|---|
| `cp_end_to_end` | `n`, `failures`, `delta` | CP_low(n - failures, n; delta), the one-sided Clopper-Pearson lower bound, for trials that observe timing and response success together | `delta` |
| `cp_two_factor` | `n`, `k_T`, `m`, `k_S`, `delta1`, `delta2` | CP_low(n - k_T, n; delta1) x CP_low(m - k_S, m; delta2); needs timing independent of response success, which the certificate thereby states | `delta1 + delta2` |
| `lp_box` | `n`, `f`, `delta`, `single` (per-observer on-time counts), `pairs` (counts keyed `"i,j"` with i < j, all C(N,2) present), optionally `m`, `k_S`, `delta_s` together | The T2 linear program over the Bonferroni Clopper-Pearson confidence box of the single and pairwise on-time probabilities, times CP_low(m - k_S, m; delta_s) when present. `f` MUST equal the hop's `f`. | `delta` (+ `delta_s`) |
| `cs_anytime` | `successes`, `n`, `delta`, `alpha` | l_n = inf{p0 : M_n(p0) < 1/delta} with M_n(p0) = alpha B(S + alpha, n - S + 1) / (p0^S (1 - p0)^(n - S)), S = `successes` (T6, `certify.cs_lower`); alpha is the parameter of the Beta(alpha, 1) mixing prior, fixed before the data | `delta` |

Optional fields on every method:

- `dataset`: hash of the evidence dataset.
- `pooled_from`: non-empty list of distinct dataset hashes whose counts were pooled into this evidence. Every entry
  MUST also be a value of `body.datasets`.
- `homogeneity`: `{"test": string, "p": decimal in [0, 1], "alpha": decimal in (0, 1)}`, the pre-specified test of
  whether the pooled sources may be pooled (`certify.pool`), its p-value rounded down, and its level. Allowed only
  with `pooled_from`.
- `pooled`: boolean. `false` states that the counts come from a single source, so `pooled_from` has at most one
  entry. Absent means true.

**Pooling rule.** If `pooled` is not false and `pooled_from` has two or more entries, `homogeneity` MUST be present
and its `p` MUST NOT be below its `alpha`; otherwise the verifier rejects. A certificate for evidence whose sources
failed the homogeneity test is valid only if it uses one source and says `pooled: false`; it may keep the failed
test in `homogeneity` for transparency. Not rejecting homogeneity does not show that the sources are exchangeable:
pooling remains an assumption the certificate records, and the verifier cannot check that the counts equal the sum
over the listed sources unless it holds and audits the datasets. `pooled: false` is an assertion of the same kind.

## 5. Values

Per hop: `value` is the recomputed bound for an effective hop and 0 otherwise. Route value over hop values
v_1 ... v_k: under `hop-fixed/adaptive-suppression` it is min_j v_j; under `hop-adaptive` it is
max(0, 1 - sum_j (1 - v_j)); with no hops it is 1. `confidence` is 1 minus the sum of the hops' confidence costs,
not below 0 (each hop is certified at its own confidence; the union bound gives the joint one). Every probability
is rounded down to six places before it is written or compared.

Comparison is exact on decimals: a claimed value is accepted when it is not greater than the rounded-down
recomputed value (a lower claim is always allowed). Two correct implementations may differ in the sixth place when
a value lies within double-precision rounding error of a six-place boundary; issuers that interoperate across
implementations SHOULD subtract 0.000001 from a recomputed value before claiming it.

## 6. Verification

Inputs: the certificate; trusted public keys by `signer`; the expected `route.manifest_hash`; the current time;
optionally the expected `route.commitment_hash`, the evidence datasets by name, a signed status snapshot, and a
policy (accepted environments, maximum snapshot age, whether an unchecked status is tolerated). Output: `ok`, a
list of `reasons` (each makes the certificate invalid) and a list of `warnings` (information; never change `ok`).
`ok` is true exactly when `reasons` is empty. Steps, in order; steps 1 to 5 end verification at the first failure.

1. Body not an object or `sig` not a string: `malformed`.
2. `signer` not a trusted key: `unknown-signer`.
3. Signature invalid over `canonical(body)`, or `sig` not base64url, or `sig` not the canonical unpadded base64url
   text of the bytes it decodes to (so one signature has exactly one text, and the envelope hash is not malleable):
   `bad-signature`.
4. `v` is not `meridian-r/1` or `meridian-r/2`: `version`. (Version 1 certificates are verified by the version 1
   algorithm of `certificate.py`, unchanged; they have no status object and the rest of this section does not
   apply to them.)
5. Structure (version 2): any missing field, wrong type, malformed number (Section 3.2), unknown enum value, hop
   index not equal to position, or field outside the schema stops verification with one reason:
   `malformed:<path>`, `unknown-field:<path>`, `unknown-method:<i>` or `evidence-f-mismatch:<i>`. Verification does
   not continue past a structural failure: an unreadable body has no values to check.
6. `route.manifest_hash` differs from the expected one: `route-mismatch`. If an expected commitment hash is given
   and differs from, or is absent in, the certificate: `commitment-mismatch`; if the certificate carries one and
   none is expected: warning `commitment-unchecked`.
7. `now` outside `[iat, exp]`: `expired`.
8. `environment` not in the policy's accepted set: `environment-not-accepted`. Any environment other than
   `production`: warning `environment:<name>`.
9. With datasets supplied: for each `datasets` entry, `dataset-missing:<name>` or `dataset-hash:<name>`.
10. For each hop: recompute the value from its evidence (Section 4). Failure or a non-finite result:
    `evidence-error:<i>`. Apply the pooling rule: `pooled-from-unlisted:<i>`, `pooled-flag-inconsistent:<i>`,
    `homogeneity-missing:<i>`, `pooled-heterogeneous:<i>`. Claimed value above the recomputed one:
    `value-overstated:<i>`.
11. Recompute the route value (`route-value-overstated`; `adversary` for an unknown class) and the confidence
    (`confidence-overstated`).
12. Status (Section 7): `status-unchecked`, `status-snapshot-mismatch`, `status-snapshot-untrusted`,
    `status-snapshot-bad-signature`, `revoked`, `status-snapshot-future`, `status-snapshot-stale`.

Fail closed: a verifier MUST reject, not ignore, an unknown version, evidence method or field, and a number that
is not in the format of Section 3.2. A verifier MUST NOT raise an exception to its caller on hostile input; an
implementation error is a rejection.

The protocol bindings add `binding-malformed`, `certificate-unavailable`, `certificate-hash-mismatch`,
`checkout-mismatch` and `route-value-below-policy` (`bindings.md`).

## 7. Revocation

**Status list.** `status.list` names a list of bits maintained by the issuer or by a status-list operator
(`meridian/core/status.py`, as in Paper 1). A set bit at `status.idx` means revoked. The list operator publishes
signed snapshots, `{"list", "iat", "bits", "iss", "sig"}`: `bits` is the base64url of the zlib-compressed bit
string (bit `idx` is bit `7 - idx mod 8` of byte `idx div 8`, most significant first; an index beyond the string
is not revoked), `iss` the operator's key identifier and `sig` the base64url signature over the canonical encoding
of `{"list", "iat", "bits", "iss"}`. A verifier MUST bound the decompressed size (the reference implementation
accepts at most 1 MiB).

**Offline check.** Given a snapshot, the verifier checks that its `list` equals `status.list`
(`status-snapshot-mismatch`), that `iss` is a trusted key (`status-snapshot-untrusted`) and that the signature
verifies (`status-snapshot-bad-signature`); then that the bit is not set (`revoked`), that the snapshot is not
issued after `now` (`status-snapshot-future`) and that it is no older than the policy's maximum age
(`status-snapshot-stale`; the reference default is 3600 s, and it can be disabled). A set bit is reported as
`revoked` even from a stale snapshot: revocation is not undone by age.

**No snapshot.** The verifier cannot tell whether the certificate was revoked. This is reported as the explicit
outcome `status-unchecked`. By default it is a reason (certificate not accepted). A caller that decides to accept
certificates without a status check sets the policy flag, and the same string moves to `warnings`. The decision
belongs to the caller; it is not hidden.

**Freshness.** Revocation takes effect only as fast as snapshots are published and fetched. A verifier with maximum
snapshot age rho may accept a certificate that was revoked up to rho earlier.

**When to revoke.** The specification fixes how a revocation is checked, not why one is issued. For `cs_anytime`
evidence the intended rule (T6 (ii)) is: re-evaluate l_n after every new undo outcome, over all outcomes or over a
sliding or discounted window, and revoke when it falls below the certified value. Operators MAY revoke for any
other reason (a changed route, a rail incident, key compromise).

### 7.1 What the statistical guarantee says, and what it does not (T6, corrected direction)

Let X_i = 1 when the i-th undo succeeded at finality, and let p be the success probability.

- `cs_anytime`. If the X_i are independent with common mean p, or more generally if each has conditional mean
  exactly p given the past, then with probability at least 1 - delta no l_n is above p at any n simultaneously
  (T6 (a)). Hence a certificate may be issued at any data-dependent time, and every certificate issued by the rule
  "claim v only when v <= l_n" is simultaneously correct with probability at least 1 - delta (T6 (c)). The same
  holds, for delta below 1/e, when the conditional means are **at most** p (T6 (b)).
- **The direction matters.** An earlier statement of T6 allowed conditional means *at least* p. That is wrong: if
  every outcome is a success the bound tends to 1 whatever p is. Under drift, l_n is guaranteed to lie below the
  largest conditional mean seen, not below the current one. A certificate therefore does not promise that the
  current undo probability is at least `value` after the process has changed. That is the reason a certificate can
  be revoked and expires, and a windowed bound (which tracks drift) has a weaker guarantee: at one time it is valid
  at level delta for the window's own outcomes if they are stationary, but not uniformly over all times, because
  overlapping windows are many dependent tests.
- **Revocation is a safety statement, not an error rate.** Under the rule "a certificate stands only while
  l_n >= value, and is revoked at the first n at which l_n < value", the probability that some standing certificate
  overstates p is at most delta (T6 (d)). The rule says nothing about false revocations (revoked while p >= value);
  that rate is measured (E-R11), not guaranteed.
- `cp_end_to_end`, `cp_two_factor`, `lp_box` are fixed-sample-size bounds. They are valid for a sample size chosen
  before looking at the data. An issuer that chooses when to issue by looking at the bound (re-issuing after each
  outcome, stopping when the bound is high enough) loses the guarantee. A verifier cannot detect this from the
  certificate; `cs_anytime` is the method for evidence that is watched continuously.
- Every probability statement is about the measured population of undo outcomes, under the correlation model and
  independence assumptions the fields name, and holds with probability at least `confidence`.

## 8. Test vectors

`vectors/*.json`, one file per case; `vectors/keys.json` publishes the two test keys. Keys are derived with
`KeyPair.from_seed(seed_label.encode())`: the Ed25519 private key is SHA-256 of `"meridian-test-key|"` followed by
the seed label (`meridian-r2-vectors/issuer` and `meridian-r2-vectors/status`); the public keys are in `keys.json`.
They are test keys: the labels are public. Each vector has `input` (certificate, trusted public keys, expected
route hash, optional expected commitment hash, time, optional status snapshot, optional datasets in base64,
options `allow_status_unchecked`, `max_snapshot_age_s`, `environments`), `expected` (`ok`, `reasons`, `warnings`,
compared exactly and in order) and `schema_valid` (whether the certificate conforms to the JSON Schema). The values
in the vectors that depend on floating-point evaluation (Clopper-Pearson and mixture bounds) were produced by the
reference implementation; other implementations should reproduce them to six places.

Inventory: `valid_cp_end_to_end`, `valid_cs_anytime`, `valid_pooled`, `valid_pooled_false`, `valid_v1`,
`valid_status_unchecked_allowed`, `status_unchecked_denied`, `tampered_body`, `wrong_route`, `commitment_mismatch`,
`expired`, `revoked`, `stale_snapshot`, `overclaimed_value`, `pooled_heterogeneous`, `unknown_version`,
`unknown_method`, `unknown_field`, `malformed_number`.

## 9. Protocol bindings

`bindings.md` describes carrying `{"version", "certificate_hash", "url", "certificate"}` in an AP2 payment mandate,
x402 `PaymentRequirements.extra` and an ACP checkout session, and the policy checks the reference code applies.

## 10. Security considerations

- **Issuer trust.** A signature proves who issued the certificate, not that the evidence is real. Recomputation
  catches an inflated value; it cannot catch invented counts. `datasets` commits to the data by hash; only a
  verifier that holds and audits the data can check the counts. Verifiers SHOULD trust issuers per environment and
  per route, and SHOULD treat an issuer that signs a certificate failing recomputation as faulty.
- **Binding.** A certificate speaks about a route. The verifier MUST obtain the expected manifest hash itself (by
  hashing the route manifest it has, or from a source it trusts) and not from the certificate. A protocol that has
  a checkout digest SHOULD bind `checkout` to it.
- **Replay.** The same certificate is valid for any payment over the same route until it expires or is revoked.
  That is intended (it describes the route); a verifier that needs per-payment freshness binds `checkout` and sets
  short `exp`.
- **Status.** Without a fresh signed snapshot the revocation state is unknown (Section 7). A status-list URL is an
  identifier: this specification does not require, and the reference implementation does not perform, any fetch.
  A verifier that fetches snapshots leaks which certificates it checks to the list operator.
- **Key separation.** The key that signs snapshots MAY differ from the certificate key. A verifier that accepts one
  trusted-key set for both lets any trusted key sign a snapshot for any list; deployments SHOULD pin which key
  operates which list.
- **Resource limits.** Verifiers bound counts (10^12), observers (16), and decompressed status lists (1 MiB), and
  recomputation is a closed-form bound or a small linear program.
- **Floating point.** Values are computed in IEEE double precision and rounded down to six places (Section 5).
- **Test keys.** The keys in `vectors/` are public. A verifier that trusts them accepts forgeries by anyone.

## 11. What the certificate does not claim

- **No production guarantee from test-mode evidence.** `environment` names where the trials ran. `test-mode` and
  `testnet` certify the state machine and API behaviour of a sandbox, not production latency, failure rates or
  issuer and network behaviour. A verifier that needs production assurance MUST require `environment` =
  `production`, which needs evidence from production operation. The reference verifier warns on any other value.
- **No claim that undo is possible where the rail has no unilateral action.** A hop that is not controlled is worth
  0, and a deviable hop outside the verifier's control makes the route value 0.
- **No claim about a particular payment.** The bound is on the probability of undo over the measured population,
  not a promise for one payment, and not a statement that no diversion will be attempted.
- **No claim beyond the stated assumptions.** Two-factor evidence assumes timing independent of response success;
  pooled evidence assumes the sources exchangeable (failing to reject homogeneity does not show it); the
  correlation model is as named; outcomes drawn from a drifting process are covered only as in Section 7.1.
- **No claim the verifier recomputes `window_ms`, `finality_horizon_ms`, `hold_ms`, `fallback`, `action`,
  `atlas_version`, `mode`.** They are read, not checked; their sources are the Atlas and the planner.
- **No new probability theory.** The confidence sequence is classical (Ville; Robbins; Howard, Ramdas, McAuliffe
  and Sekhon 2021; Waudby-Smith and Ramdas 2024; the exact statements to cite are listed in `proofs.md`, which marks
  those not yet verified).

## 12. Versions and compatibility

`meridian-r/1` certificates keep verifying through the same entry point. Version 2 adds the route manifest hash
(with the Paper 1 commitment optional), per-hop action, fallback, finality horizon, hold and evidence provenance,
the `cs_anytime` method, pooling records, the status object, the atlas version and the `ext` space, and it makes
unknown fields a rejection. A verifier that does not know a version MUST reject it. Any change that adds a field
that affects a value, or a new method, is a new version.
