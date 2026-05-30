#!/usr/bin/env bash
# Wrapper around infra/teardown.py. Same credentials handling as provision-aws.sh.
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ -d .venv ]]; then
  # shellcheck disable=SC1091
  . .venv/bin/activate
fi
python -c "import boto3" 2>/dev/null || {
  echo "boto3 not installed. Run 'make install' first."; exit 1;
}

if [[ -z "${AWS_ACCESS_KEY_ID:-}" ]]; then
  read -r  -p "AWS access key id: " AWS_ACCESS_KEY_ID
fi
if [[ -z "${AWS_SECRET_ACCESS_KEY:-}" ]]; then
  read -rs -p "AWS secret access key: " AWS_SECRET_ACCESS_KEY; echo
fi
export AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY

exec python infra/teardown.py "$@"
