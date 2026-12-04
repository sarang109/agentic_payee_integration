# Redactions in the published raw data

`stripe_transfer_reversal.csv`: the columns `edge_over_reversal` and `edge_second_reversal` hold Stripe's
error text for the edge-case trials, which names the transfer (for example "The transfer tr_... is already
fully reversed."). Each Stripe transfer id was replaced by `tr_REDACTED`; nothing else was changed. The
analysis (experiments/paper2/er1_actions.py) already treats every Stripe id in these strings as one value,
so no table changes.

SHA-256 of the file as collected (before redaction): `bd580c16e044ce5eece81f32d8a5f9056d5f2ad3f76f518e48aa069f8772f3d0`
SHA-256 of the file as published: see `results/paper2/DATA_SHA256SUMS`.

All other raw files are exactly as collected. The unredacted original is kept in the author's private archive.
