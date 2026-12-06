# Reversibility certificate v2: bindings for AP2, x402 and ACP

Status: reference code and a proposal, 2026-12-04. Nothing here has been proposed to, reviewed by or agreed with
any protocol maintainer; each section only states what a maintainer would have to add and what the reference code
in this repository does. The reference code follows the protocol versions pinned in the module docstrings
(`meridian/protocols/ap2.py`: AP2 v0.2 SDK types; `x402.py`: the `exact` scheme; `acp.py`: ACP spec 2026-04-17).
They were not re-checked against the upstream specifications when this note was written.

The certificate format is `reversibility-certificate-v2.md`; test vectors are in `vectors/`.

## The carried object

All three protocols carry the same JSON object (`certificate.binding`):

| Member | Type | Meaning |
|---|---|---|
| `version` | string | `"meridian-r/2"`. |
| `certificate_hash` | 64 hex | SHA-256 of the canonical certificate envelope. Always present. |
| `url` | `https` URL, optional | Where the certificate can be fetched. Required when the certificate is not embedded. |
| `certificate` | object, optional | The certificate `{"body", "sig"}` itself (about 1.2 kB for one hop). |

A receiver verifies with `certificate.check_binding(binding, issuers, route_hash, now, policy, ...)`, which: parses
the object (`binding-malformed`); takes the embedded certificate or asks a caller-supplied `resolve(url)` for it
(`certificate-unavailable`; the library never fetches); checks the hash (`certificate-hash-mismatch`); runs the full
verification of the certificate spec; optionally compares the certificate's `checkout` digest
(`checkout-mismatch`); and compares the signed `route_value` with the user's policy
(`route-value-below-policy`). The policy (`ReversibilityPolicy`) holds the minimum route value (default 0.99), the
maximum status-snapshot age (default 3600 s), whether an unchecked status is tolerated (default no) and the accepted
environments (default any, with a warning for anything but `production`).

The receiver supplies the expected route manifest hash itself. It must not take it from the certificate.

## AP2

Field: `reversibility` on the payment mandate, beside the existing `receiving_authority` extension
(`PaymentMandate.reversibility`; `build_mandate(..., reversibility=binding)`).

```json
{
  "transaction_id": "<checkout hash>",
  "payee": {"id": "proc:pspone/acct_1", "name": "Merchant"},
  "payment_amount": {"currency": "USD", "amount": 12000},
  "receiving_authority": null,
  "reversibility": {
    "version": "meridian-r/2",
    "certificate_hash": "277be2b4ce45a3eada158246384dfe5b47f659e305d12259476603b1c396e75f",
    "url": "https://cert.example/c/pay_vector_1"
  }
}
```

Gate (`ap2.reversibility_check`), run by the credential provider before it signs the mandate: no `reversibility`
field gives STEP-UP; a certificate that does not verify, is revoked or unchecked, names another route, has a
`checkout` digest different from the mandate's `transaction_id`, or has a route value below the user's policy gives
DENY, with reasons prefixed `ap2-reversibility:`. Otherwise ALLOW (warnings, such as `environment:test-mode`, are
returned as `warning:` reasons).

Adoption by a maintainer: add an optional `reversibility` object to the payment mandate schema with the members
above; state that a credential provider MAY refuse to sign when the verified route value is below the user's
policy; leave verification to the provider. Whether the field is covered by a signature over the mandate depends on
how a deployment signs mandates; the certificate carries its own signature either way.

## x402

Field: `PaymentRequirements.extra.reversibility`, beside `extra.meridian`
(`x402.payment_requirements(..., reversibility=binding)`). For a hash and URL only, the requirement stays small.

```json
{
  "scheme": "exact",
  "network": "eip155:84532",
  "maxAmountRequired": "500",
  "resource": "https://m.example/x",
  "payTo": "0x1111111111111111111111111111111111111111",
  "extra": {
    "name": "USDC",
    "version": "2",
    "reversibility": {
      "version": "meridian-r/2",
      "certificate_hash": "277be2b4ce45a3eada158246384dfe5b47f659e305d12259476603b1c396e75f",
      "url": "https://cert.example/c/pay_vector_1"
    }
  }
}
```

Client helper (`x402.reversibility_decision`), run by the agent before `sign_payment`, with an amount limit in the
asset's atomic units:

- a certificate that is present but does not verify is refused whatever the amount;
- no certificate, or a verified route value below the policy, is an irreversible requirement: allowed up to the
  limit, refused above it (`x402-irreversible-above-limit`).

An agent that wants protection above the limit can instead look for an escrowed scheme; the reference code only
refuses. An x402 requirement has no checkout digest, so the certificate is bound to the route only.

Adoption by a maintainer: document `extra.reversibility` as an optional, scheme-independent member of `extra`,
with the object above. No change to payment payloads or settlement is needed.

## ACP

Field: `reversibility` on the checkout session, declared in `capabilities.extensions` as
`meridian.reversibility@2026-12-04` extending `$.CheckoutSession.reversibility`, the same way the existing
`receiving_authority` extension is declared (`acp.checkout_session(..., reversibility=binding)`).

```json
{
  "id": "cs_1",
  "status": "ready_for_payment",
  "capabilities": {"extensions": [
    {"name": "meridian.reversibility@2026-12-04", "extends": ["$.CheckoutSession.reversibility"]}
  ]},
  "reversibility": {
    "version": "meridian-r/2",
    "certificate_hash": "277be2b4ce45a3eada158246384dfe5b47f659e305d12259476603b1c396e75f",
    "url": "https://cert.example/c/pay_vector_1"
  }
}
```

Gate (`acp.reversibility_check`), run by the credential provider before it mints an allowance: the same outcomes as
AP2 with reasons prefixed `acp-reversibility:`. ACP has no checkout digest to bind, so the binding is the route.

Adoption by a maintainer: register the extension name and the field. The reference code declares it the way the
existing `receiving_authority` extension is declared; whether that matches what the ACP maintainers allow for
extension fields is for them to say.

## Not covered

The MCP tools (`plan_reversibility`, `verify_certificate`, `undo_status`) are not part of this
note. Object sizes and latency overhead in each protocol are measured separately (E-R13), not here.

## Checked against the public specifications (2026-12-05)

This section records what was and was not verified. The checks were web searches that returned excerpts of the
public pages, not a full read of each specification, so each point says what the excerpt showed. Pin the exact
version of each protocol before relying on a field name.

| Protocol | What the public pages showed | What it means for this binding | Sources |
|---|---|---|---|
| x402 | `PaymentRequirements` has an optional `extra` object for scheme-specific information. The v2 specification reserves some keys inside it (`assetTransferMethod`, `paymentFlow`) and gives the `exact` EVM example as `extra: {name, version}` of the token. | A `reversibility` key under `extra` fits the shape of the field, but each scheme defines what its `extra` may contain, so a strict client may reject unknown keys. Use a namespaced key, pin the x402 version, and read the per-scheme definitions (not read here) before relying on it. The reference code in `meridian/protocols/x402.py` was written against the v1 shape. | [x402 v1](https://raw.githubusercontent.com/coinbase/x402/main/specs/x402-specification-v1.md), [x402 v2](https://raw.githubusercontent.com/coinbase/x402/main/specs/x402-specification-v2.md) |
| AP2 | The current specification describes the Payment Mandate as a signed credential bound to a checkout by the hash of the checkout JWT, expressed as a W3C verifiable credential; the Universal Commerce Protocol's AP2 extension describes mandates as SD-JWT credentials with key binding. AP2's own pages say standardisation continues in FIDO working groups, and an IETF draft says implementations must pin the AP2 version. | The reference binding here treats the mandate as a plain JSON object with a `reversibility` field beside `receiving_authority`. In a real deployment the field would be a claim inside the credential that the user's key or the credential provider signs, and that has not been designed here. Treat `meridian/protocols/ap2.py` as a sketch of the gate (refuse to sign below the policy), not as an AP2-conformant encoding. | [AP2 specification](https://ap2-protocol.org/ap2/specification/), [UCP AP2 mandates extension](https://ucp.dev/latest/specification/ap2-mandates), [IETF draft](https://www.ietf.org/archive/id/draft-stone-vcap-ap2-binding-01.html) |
| ACP | Extensions are optional add-ons negotiated through the checkout's `capabilities` object: the agent lists the extensions it understands and the seller returns the ones active for the session, each with a declaration (and schema and spec URLs for non-core extensions). Stripe lists the OpenAPI and JSON Schema definitions as dated 2026-04-17. | This matches the binding's declaration in `capabilities.extensions`. A real extension also needs a schema URL and a spec URL, which do not exist yet, and the dated schema was not read. | [ACP extensions](https://agenticcommerce.dev/docs/concepts/extensions), [Stripe ACP specification](https://docs.stripe.com/agentic-commerce/protocol/specification) |

Not verified: that any of these maintainers would accept the extension, the exact current version of each
specification, and the x402 per-scheme `extra` definitions. Nothing here has been proposed to any of them.
