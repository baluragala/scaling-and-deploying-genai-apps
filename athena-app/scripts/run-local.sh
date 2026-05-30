#!/usr/bin/env bash
# Start uvicorn in the foreground. Ctrl-C stops it.
set -euo pipefail
cd "$(dirname "$0")/.."

[[ -f .env ]] && set -a && . ./.env && set +a
[[ -d .venv ]] && . .venv/bin/activate

: "${API_HOST:=0.0.0.0}"
: "${API_PORT:=8000}"

echo "→ uvicorn backend.app:app on http://$API_HOST:$API_PORT  (Ctrl-C to stop)"
exec uvicorn backend.app:app --host "$API_HOST" --port "$API_PORT" \
     --log-level info --reload
