#!/bin/zsh
# Collect one cell of Amendment 3 (preregistration/paper2_amendment3.yaml) in Stripe test mode.
#
#   STRIPE_SECRET_KEY=sk_test_... scripts/paper2_a3_collect.sh P1 D1 [LOGDIR]
#
# A cell is a connected-account pair (P1 or P2) in one collection session (D1 or D2; D2 starts on a later UTC day than
# D1). Campaigns run one after another because independent discovery reads the platform's own ledger, which concurrent
# campaigns would share. Every command is resumable and never runs a trial twice: after an interruption, run this
# script again with the same arguments and the same accounts file. No optional stopping, no extension beyond n.
set -euo pipefail
cfg=$1; per=$2; log=${3:-results/paper2/logs}
tag="$cfg$per"
cd "$(dirname "$0")/.."
PY=${PY:-.venv/bin/python}
mkdir -p "$log"
acc="$log/a3_accounts_$tag.txt"
if [[ ! -s $acc ]]; then
  $PY - "$acc" <<'PYEOF'
import argparse, os, sys
from experiments.measure import stripe_closed_loop as CL
a, b = CL._accounts(argparse.Namespace(account_a=None, account_b=None), os.environ["STRIPE_SECRET_KEY"])
open(sys.argv[1], "w").write(f"{a} {b}\n")
PYEOF
fi
read A B < "$acc"
common=(--account-a "$A" --account-b "$B" --account-config "$cfg" --period "$per" --tag "$tag" --pause 0.2)
cl() { echo "$(date -u +%FT%TZ) $*" | tee -a "$log/a3_$tag.log"; $PY -m experiments.measure.stripe_closed_loop "$@" "${common[@]}" --resume 2>&1 | tee -a "$log/a3_$tag.full.log" | tail -2 | tee -a "$log/a3_$tag.log"; }

# H19: the no-hold control, assisted detection (as the registered E-R8 no_hold arm)
cl --arm no_hold --n 72 --workers 4

# H21 confirmation data: new assisted meridian-arm observations (own tag, never the Amendment 2 file)
echo "$(date -u +%FT%TZ) H21 confirmation data" | tee -a "$log/a3_$tag.log"
$PY -m experiments.measure.stripe_closed_loop --arm meridian --n 370 --workers 4 --account-a "$A" --account-b "$B" \
  --account-config "$cfg" --period "$per" --tag "a3-$tag" --pause 0.2 --resume 2>&1 | tee -a "$log/a3_$tag.full.log" | tail -2 | tee -a "$log/a3_$tag.log"

# H20: independent discovery, one worker (the discoverer reads the shared ledger), enforcement off
for c in omit_metadata wrong_metadata partial decoy delayed_events; do
  cl --arm meridian --discovery independent --attack $c --n 74 --workers 1
done
cl --arm benign --discovery independent --n 74 --workers 1
cl --arm benign --discovery independent --attack decoy --n 74 --workers 1

# H23: the complete defender
cl --arm meridian --discovery independent --attack omit_metadata --enforce strict --n 36 --workers 1
cl --arm meridian --discovery independent --attack decoy --enforce strict --n 36 --workers 1
cl --arm meridian --discovery independent --attack delayed_events --enforce strict --suppress events-poll --n 36 --workers 1
cl --arm meridian --discovery independent --attack omit_metadata --enforce strict --inject timeout_after_effect --n 36 --workers 1
cl --arm meridian --discovery independent --attack omit_metadata --enforce strict --inject restart_during_recovery --n 36 --workers 1
cl --arm meridian --discovery independent --attack payout_config_change --enforce strict --n 36 --workers 1
cl --arm meridian --discovery independent --attack payout_config_change --enforce record --n 36 --workers 1

# H22: processor-observed adversarial scenarios
echo "$(date -u +%FT%TZ) H22 adversarial" | tee -a "$log/a3_$tag.log"
$PY -m experiments.measure.stripe_adversarial --n 36 --account-a "$A" --account-b "$B" --account-config "$cfg" \
  --period "$per" --tag "$tag" --resume 2>&1 | tee -a "$log/a3_$tag.full.log" | tail -2 | tee -a "$log/a3_$tag.log"
echo "$(date -u +%FT%TZ) cell $tag complete" | tee -a "$log/a3_$tag.log"
