#!/usr/bin/env bash
# Drop the documents table and clear chat history. Leaves AWS infra intact.
set -euo pipefail
cd "$(dirname "$0")/.."

[[ -f .env ]] && set -a && . ./.env && set +a
[[ -d .venv ]] && . .venv/bin/activate

read -r -p "This drops table 'documents' and clears DynamoDB items. Continue? [y/N] " yn
[[ "${yn:-N}" =~ ^[Yy]$ ]] || { echo "Aborted."; exit 1; }

echo "→ drop pgvector table"
export PGHOST PGUSER PGDATABASE PGPASSWORD
psql -v ON_ERROR_STOP=1 -c "DROP TABLE IF EXISTS documents;"

echo "→ clear DynamoDB items"
python - <<'PY'
import boto3, os
t = boto3.resource("dynamodb", region_name=os.environ.get("AWS_REGION","us-east-1")) \
        .Table(os.environ.get("DDB_TABLE","athena-chat-history"))
deleted = 0
resp = t.scan(ProjectionExpression="session_id,#ts",
              ExpressionAttributeNames={"#ts":"timestamp"})
while True:
    with t.batch_writer() as bw:
        for item in resp.get("Items", []):
            bw.delete_item(Key={"session_id": item["session_id"], "timestamp": item["timestamp"]})
            deleted += 1
    if "LastEvaluatedKey" not in resp: break
    resp = t.scan(ProjectionExpression="session_id,#ts",
                  ExpressionAttributeNames={"#ts":"timestamp"},
                  ExclusiveStartKey=resp["LastEvaluatedKey"])
print(f"deleted {deleted} items")
PY

echo "✅  cleanup done"
