#!/usr/bin/env bash
# Interactive .env builder. Prompts only for the values that differ between
# accounts; leaves the rest at sensible defaults.
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ -f .env ]]; then
  read -r -p ".env already exists. Overwrite? [y/N] " yn
  [[ "${yn:-N}" =~ ^[Yy]$ ]] || { echo "Aborted."; exit 1; }
fi

# AWS account id is the easiest discriminator for default bucket names.
ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text 2>/dev/null || echo CHANGE-ME)"

read -r -p "AWS region [us-east-1]: "            AWS_REGION;   AWS_REGION="${AWS_REGION:-us-east-1}"
read -r -p "Docs S3 bucket [athena-docs-${ACCOUNT_ID}]: " DOCS; DOCS="${DOCS:-athena-docs-${ACCOUNT_ID}}"
read -r -p "Web S3 bucket  [athena-web-${ACCOUNT_ID}]:  " WEB;  WEB="${WEB:-athena-web-${ACCOUNT_ID}}"
read -r -p "RDS endpoint (PGHOST): "             PGHOST
read -r -p "RDS username [athena_admin]: "       PGUSER;       PGUSER="${PGUSER:-athena_admin}"
read -r -p "RDS database [athena]: "             PGDB;         PGDB="${PGDB:-athena}"
read -r -s -p "RDS password: "                   PGPW;         echo
read -r -p "DynamoDB table [athena-chat-history]: " DDB;       DDB="${DDB:-athena-chat-history}"

cat > .env <<EOF
AWS_REGION=$AWS_REGION
DOCS_BUCKET=$DOCS
WEB_BUCKET=$WEB
PGHOST=$PGHOST
PGPORT=5432
PGUSER=$PGUSER
PGDATABASE=$PGDB
PGPASSWORD=$PGPW
DDB_TABLE=$DDB
EMBED_MODEL=amazon.titan-embed-text-v2:0
CHAT_MODEL=anthropic.claude-3-5-sonnet-20241022-v2:0
API_HOST=0.0.0.0
API_PORT=8000
ALLOWED_ORIGINS=*
EOF

chmod 600 .env
echo "✅  .env written ($(wc -l < .env) lines, mode 600)"
