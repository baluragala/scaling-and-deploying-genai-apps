#!/usr/bin/env bash
# Run the ingest pipeline. Assumes the venv is active OR will activate it.
set -euo pipefail
cd "$(dirname "$0")/.."

[[ -f .env ]] && set -a && . ./.env && set +a
[[ -d .venv ]] && . .venv/bin/activate

echo "→ python -m backend.ingest"
python -m backend.ingest
