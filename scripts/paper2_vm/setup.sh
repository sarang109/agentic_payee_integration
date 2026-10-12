#!/usr/bin/env bash
# On the collection VM (Debian 12): Python environment with the pinned packages.
set -euo pipefail
cd "$(dirname "$0")/../.."
sudo apt-get update -qq
sudo apt-get install -y -qq python3-venv python3-pip
python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
# the packages the measurement harnesses import, at the versions in requirements.lock
pins=$(grep -iE '^(numpy|scipy|pandas|pyyaml|requests|eth-account|cryptography|tabulate)==' requirements.lock)
.venv/bin/pip install -q $pins
mkdir -p results/paper2/raw results/paper2/logs
.venv/bin/python -m experiments.prereg status
