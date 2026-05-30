#!/usr/bin/env bash
# Rewrite the API base URL in frontend/index.html and upload to S3.
# Usage:  ./scripts/upload-frontend-to-s3.sh http://ec2-...:8000
set -euo pipefail
cd "$(dirname "$0")/.."

[[ -f .env ]] && set -a && . ./.env && set +a
: "${WEB_BUCKET:?Set WEB_BUCKET in .env}"
: "${AWS_REGION:=us-east-1}"

API="${1:-}"
[[ -n "$API" ]] || {
  echo "Usage: $0 <api-base-url>"
  echo "Example: $0 http://ec2-3-87-12-34.compute-1.amazonaws.com:8000"
  exit 1
}

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

sed "s|__API__|$API|g" frontend/index.html > "$TMP/index.html"

echo "→ uploading index.html (API=$API) → s3://$WEB_BUCKET/"
aws s3 cp "$TMP/index.html" "s3://$WEB_BUCKET/index.html" \
    --region "$AWS_REGION" \
    --content-type "text/html" \
    --cache-control "no-cache"

WEB_URL="http://${WEB_BUCKET}.s3-website-${AWS_REGION}.amazonaws.com"
echo "✅  open: $WEB_URL"
