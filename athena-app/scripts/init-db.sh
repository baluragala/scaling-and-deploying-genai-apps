#!/usr/bin/env bash
# Apply infra/schema.sql against $PGHOST. Idempotent.
set -euo pipefail
cd "$(dirname "$0")/.."

# Load .env if present
[[ -f .env ]] && set -a && . ./.env && set +a

: "${PGHOST:?Set PGHOST in .env or shell}"
: "${PGUSER:?Set PGUSER}"
: "${PGDATABASE:?Set PGDATABASE}"
: "${PGPASSWORD:?Set PGPASSWORD}"

export PGHOST PGUSER PGDATABASE PGPASSWORD

echo "→ applying infra/schema.sql to $PGHOST/$PGDATABASE"
psql -v ON_ERROR_STOP=1 -f infra/schema.sql
echo "✅  schema applied"
