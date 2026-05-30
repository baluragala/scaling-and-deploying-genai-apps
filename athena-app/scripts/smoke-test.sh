#!/usr/bin/env bash
# Walk every AWS wire Athena depends on. Exits 0 only if all four pass.
set -euo pipefail
cd "$(dirname "$0")/.."

[[ -f .env ]] && set -a && . ./.env && set +a
[[ -d .venv ]] && . .venv/bin/activate

pass() { echo "  ✅  $1"; }
fail() { echo "  ❌  $1"; exit 1; }

echo "→ smoke test"

echo "[1/4] Bedrock"
python - <<'PY' || fail "Bedrock failed — check IAM and model access"
import json, boto3, os
br = boto3.client("bedrock-runtime", region_name=os.environ.get("AWS_REGION","us-east-1"))
r = br.invoke_model(modelId=os.environ.get("EMBED_MODEL","amazon.titan-embed-text-v2:0"),
                    body=json.dumps({"inputText":"smoke test"}))
assert len(json.loads(r["body"].read())["embedding"]) == 1024
PY
pass "embeddings returned 1024 dims"

echo "[2/4] DynamoDB"
python - <<'PY' || fail "DynamoDB failed — check table name and IAM"
import boto3, time, os
t = boto3.resource("dynamodb", region_name=os.environ.get("AWS_REGION","us-east-1")) \
        .Table(os.environ.get("DDB_TABLE","athena-chat-history"))
t.put_item(Item={"session_id":"s-smoke","timestamp":int(time.time()*1000),"question":"x","answer":"y","sources":[]})
r = t.query(KeyConditionExpression="session_id = :s",
            ExpressionAttributeValues={":s":"s-smoke"}, Limit=1)
assert len(r["Items"]) >= 1
PY
pass "put + query"

echo "[3/4] RDS"
python - <<'PY' || fail "RDS failed — check SG, endpoint, password"
import os, psycopg2
c = psycopg2.connect(host=os.environ["PGHOST"], user=os.environ["PGUSER"],
                     dbname=os.environ["PGDATABASE"], password=os.environ["PGPASSWORD"],
                     connect_timeout=5)
cur = c.cursor(); cur.execute("SELECT 1;"); assert cur.fetchone()[0] == 1
c.close()
PY
pass "connected to $PGHOST"

echo "[4/4] S3 docs bucket"
aws s3 ls "s3://$DOCS_BUCKET/" --region "$AWS_REGION" > /dev/null 2>&1 \
    || fail "S3 list failed — check DOCS_BUCKET and IAM"
pass "listed s3://$DOCS_BUCKET/"

echo ""
echo "✅  all four wires are alive"
