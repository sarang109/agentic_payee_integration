#!/usr/bin/env bash
# On the collection VM (Debian 12): Python 3.12 (as in the Dockerfile) with the
# pinned packages the measurement harnesses import.
set -euo pipefail
cd "$(dirname "$0")/../.."
sudo apt-get update -qq
sudo apt-get install -y -qq curl ca-certificates
# Debian 12 ships Python 3.11; uv provides the same 3.12 the artifact uses
if ! command -v uv > /dev/null && [ ! -x "$HOME/.local/bin/uv" ]; then
  curl -LsSf https://astral.sh/uv/install.sh | sh
fi
UV="$(command -v uv || echo "$HOME/.local/bin/uv")"
"$UV" python install 3.12
"$UV" venv --clear --python 3.12 .venv
pins=$(grep -iE '^(numpy|scipy|pandas|pyyaml|requests|eth-account|cryptography|tabulate)==' requirements.lock)
"$UV" pip install --python .venv/bin/python $pins
mkdir -p results/paper2/raw results/paper2/logs
.venv/bin/python -m experiments.prereg status
