#!/usr/bin/env bash
# Push docs/* to s3://$DOCS_BUCKET/.
set -euo pipefail
cd "$(dirname "$0")/.."

[[ -f .env ]] && set -a && . ./.env && set +a
: "${DOCS_BUCKET:?Set DOCS_BUCKET in .env}"
: "${AWS_REGION:=us-east-1}"

echo "→ syncing docs/ → s3://$DOCS_BUCKET/"
aws s3 sync docs/ "s3://$DOCS_BUCKET/" \
    --region "$AWS_REGION" \
    --delete \
    --exclude ".*"
echo "✅  $(ls docs/ | wc -l | tr -d ' ') docs synced"
