# Session 2 — Reference Study Material

Keep-after companion for the Athena deployment session. Covers the integration patterns (not the Session-1 service basics — re-read those if you need a refresher).

---

## The Athena request flow (memorize this)

```
[Browser, S3-hosted index.html]
       │
       │ POST /ask { session_id, question }
       ▼
[FastAPI on EC2, athena-api-server]
       │
       ├─ (1) embed(question)           → Bedrock Titan v2 → 1024-float vector
       │
       ├─ (2) retrieve top-K paragraphs → RDS Postgres + pgvector
       │       SELECT chunk_text FROM documents
       │       ORDER BY embedding <=> $1::vector LIMIT 4
       │
       ├─ (3) build a context-grounded prompt + call Claude → Bedrock Claude 3.5 Sonnet
       │       system: "Answer ONLY from the context. Cite [1][2]."
       │       user:   context blocks + the user question
       │
       ├─ (4) persist the turn        → DynamoDB athena-chat-history
       │       {session_id, timestamp, question, answer, sources}
       │
       └─ return { answer, sources, session_id }
                │
                ▼
        Browser renders answer + clickable source list
```

Memorize the 4 numbered steps. Every RAG question your team will ever ship walks the same path.

---

## Integration cheat sheet (the parts beginners forget)

| Wire | Symptom of failure | Fix |
|---|---|---|
| EC2 → RDS | `psql: timeout` | `athena-db-sg` inbound must allow 5432 from `athena-api-sg` (source = SG, not IP) |
| EC2 → Bedrock | `AccessDeniedException` | IAM role policy needs `bedrock:InvokeModel` on both model ARNs |
| EC2 → S3 docs | `403 Forbidden` | IAM role policy needs `s3:GetObject` + `s3:ListBucket` on the docs bucket ARN *and* its `/*` |
| EC2 → DynamoDB | `AccessDeniedException` | Role needs `dynamodb:PutItem` + `Query` on the table ARN |
| Browser → EC2 API | `Failed to fetch` / CORS | EC2 SG must allow inbound TCP 8000; FastAPI must add `CORSMiddleware(allow_origins=["*"])` for the workshop |
| Frontend → API | mixed-content blocked | S3 website is HTTP; EC2 is HTTP — they match. If you switch the site to HTTPS via CloudFront, the API needs HTTPS too |
| pgvector query | `column "embedding" does not exist` | Forgot `CREATE EXTENSION vector;` before `CREATE TABLE` |
| pgvector dim mismatch | `expected 1024 dims, got 1536` | The model changed; Titan v2 = 1024, v1 = 1536. Recreate the table if you switch |

---

## Configuration values you'll need (per the workshop)

| Key | Value |
|---|---|
| Region | `us-east-1` |
| VPC CIDR | `10.0.0.0/16` |
| Public subnet | `10.0.1.0/24` (us-east-1a) |
| Private subnets | `10.0.2.0/24` (us-east-1a) + `10.0.3.0/24` (us-east-1b) |
| API SG | `athena-api-sg` · HTTP 80, SSH 22 (My IP), Custom TCP 8000 |
| DB SG | `athena-db-sg` · 5432 from `athena-api-sg` |
| EC2 | `t3.micro`, Amazon Linux 2023, role `athena-ec2-role` |
| RDS | Postgres 16, `db.t3.micro`, 20 GB gp3, single-AZ, public access No |
| DynamoDB | `athena-chat-history`, PK `session_id` (S), SK `timestamp` (N), on-demand |
| Embedding model | `amazon.titan-embed-text-v2:0` (1024 dims) |
| Generation model | `anthropic.claude-3-5-sonnet-20241022-v2:0` |
| API port | `8000` |

---

## The least-privilege IAM policy (copy/paste)

This is the only policy `athena-ec2-role` needs in Session 2:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "DocsReadOnly",
      "Effect": "Allow",
      "Action": ["s3:GetObject", "s3:ListBucket"],
      "Resource": [
        "arn:aws:s3:::athena-docs-<bucket-suffix>",
        "arn:aws:s3:::athena-docs-<bucket-suffix>/*"
      ]
    },
    {
      "Sid": "BedrockInvokeAthenaModels",
      "Effect": "Allow",
      "Action": ["bedrock:InvokeModel"],
      "Resource": [
        "arn:aws:bedrock:us-east-1::foundation-model/amazon.titan-embed-text-v2:0",
        "arn:aws:bedrock:us-east-1::foundation-model/anthropic.claude-3-5-sonnet-20241022-v2:0"
      ]
    },
    {
      "Sid": "DynamoDBChatHistory",
      "Effect": "Allow",
      "Action": ["dynamodb:PutItem", "dynamodb:GetItem", "dynamodb:Query"],
      "Resource": "arn:aws:dynamodb:us-east-1:<account-id>:table/athena-chat-history"
    }
  ]
}
```

If you add the SageMaker reranker, append:

```json
{
  "Sid": "SageMakerReranker",
  "Effect": "Allow",
  "Action": ["sagemaker:InvokeEndpoint"],
  "Resource": "arn:aws:sagemaker:us-east-1:<account-id>:endpoint/athena-reranker"
}
```

---

## pgvector quick reference

| Pattern | SQL |
|---|---|
| Install | `CREATE EXTENSION IF NOT EXISTS vector;` |
| Vector column | `embedding VECTOR(1024) NOT NULL` |
| Cosine ANN index | `CREATE INDEX … USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100);` |
| Higher-recall index (larger tables) | `CREATE INDEX … USING hnsw (embedding vector_cosine_ops);` |
| Cosine distance (lower = closer) | `… ORDER BY embedding <=> $1::vector LIMIT 5;` |
| L2 distance | `… ORDER BY embedding <-> $1::vector LIMIT 5;` |
| Inner product | `… ORDER BY embedding <#> $1::vector LIMIT 5;` |

Distance choice: cosine if your model is normalized (Titan v2 is). Pick one and stick to it.

**Tuning rule of thumb:** with `ivfflat`, set `lists ≈ rows / 1000` up to a few thousand. Set `ivfflat.probes` (a runtime GUC) higher for better recall at query time, e.g. `SET ivfflat.probes = 10;`.

---

## Bedrock API patterns

### Embedding

```python
r = bedrock.invoke_model(
    modelId="amazon.titan-embed-text-v2:0",
    body=json.dumps({"inputText": text}))
vec = json.loads(r["body"].read())["embedding"]   # length 1024
```

### Conversational generation

```python
r = bedrock.converse(
    modelId="anthropic.claude-3-5-sonnet-20241022-v2:0",
    system=[{"text": "You are Athena…"}],
    messages=[{"role": "user", "content": [{"text": prompt}]}],
    inferenceConfig={"maxTokens": 350, "temperature": 0.2, "topP": 0.9},
)
text = r["output"]["message"]["content"][0]["text"]
usage = r["usage"]    # inputTokens, outputTokens — log this!
```

### Streaming (typing-style UX)

```python
stream = bedrock.converse_stream(modelId=..., messages=..., ...)
for event in stream["stream"]:
    if "contentBlockDelta" in event:
        delta = event["contentBlockDelta"]["delta"].get("text", "")
        print(delta, end="", flush=True)
```

### Retry / throttle handling

```python
from botocore.config import Config
bedrock = boto3.client(
    "bedrock-runtime",
    region_name="us-east-1",
    config=Config(retries={"max_attempts": 6, "mode": "adaptive"}),
)
```

---

## DynamoDB access patterns Athena uses

```python
table = boto3.resource("dynamodb").Table("athena-chat-history")

# Write
table.put_item(Item={
    "session_id": sid,
    "timestamp":  int(time.time() * 1000),
    "question":   q,
    "answer":     a,
    "sources":    sources,        # list of strings — DynamoDB stores as SS or L
})

# Read most recent N turns of one session
resp = table.query(
    KeyConditionExpression="session_id = :s",
    ExpressionAttributeValues={":s": sid},
    ScanIndexForward=False,        # newest first
    Limit=20,
)
items = resp["Items"]
```

If you ever need "last 100 questions across all sessions" → that's a GSI on `timestamp` with a constant partition key (or stream → analytics).

---

## CORS & static-site gotchas

- The frontend is served by S3 from `http://athena-web-…s3-website-us-east-1.amazonaws.com`. That's an HTTP origin.
- The API is `http://<EC2-DNS>:8000`. Also HTTP. ✅ same scheme, no mixed content.
- The browser still does a CORS preflight. FastAPI must respond. Don't forget `CORSMiddleware(allow_origins=["*"])` for the workshop. In production, restrict to your actual domain.

If you swap to HTTPS:
- Frontend: put CloudFront in front of the S3 website bucket with an ACM cert.
- API: put an ALB in front of EC2 with another ACM cert, or use Caddy on the instance.
- Then both sides are HTTPS and CORS still applies.

---

## Observability — what to log from day one

| Layer | Signal | Why |
|---|---|---|
| FastAPI | request path, status, latency | p95 budget tracking |
| FastAPI | retrieve ms, embed ms, generate ms | find the slow leg |
| Bedrock | `usage.inputTokens` + `usage.outputTokens` | $/request, drift detection |
| pgvector | rows returned, query duration | recall debugging |
| DynamoDB | `ConsumedCapacity` (on-demand still tells you) | spot hot keys |
| EC2 | CPU, memory, network | scale-out trigger |

In production: ship logs via the CloudWatch agent, emit metrics with EMF (Embedded Metric Format), and add an OpenTelemetry tracer that names the four steps explicitly (`embed`, `retrieve`, `generate`, `persist`).

---

## Cost model (rough, us-east-1, 2026)

| Resource | Approx idle cost | At what scale it matters |
|---|---|---|
| EC2 `t3.micro` | Free Tier 12 mo; then ~$8/mo | Tiny workload |
| RDS `db.t3.micro` | Free Tier 12 mo; then ~$14/mo | One DB |
| DynamoDB | $0 idle (on-demand) | $1.25 per million writes, $0.25/M reads |
| S3 (10 GB) | ~$0.23/mo | Negligible until TBs |
| Bedrock Titan v2 embed | $0.02 per 1M tokens | Re-embedding 1M docs ≈ $20 |
| Bedrock Claude 3.5 Sonnet | $3/M input, $15/M output | The dominant line item |
| SageMaker `ml.t2.medium` endpoint | ~$33/mo if left running | Why we delete after the workshop |
| NAT Gateway (didn't use today) | ~$32/mo + $0.045/GB | Common surprise |

**Lesson:** in a RAG app, generation tokens dwarf everything else. Optimize prompts and `maxTokens` before optimizing infrastructure.

---

## Common Session 2 mistakes (and the fix)

1. **`psql: connection timed out`.** Your laptop is trying to reach RDS directly. That's blocked by design — go through EC2.
2. **`InvokeModel` returns `AccessDeniedException` after IAM tightening.** Triple-check the exact model ARN — region `us-east-1` and exact model ID with the `:0` suffix.
3. **pgvector returns the same chunk for every query.** You probably forgot to actually `INSERT` embeddings — only the schema is there. Run `SELECT COUNT(*) FROM documents;`.
4. **Claude answers with general internet knowledge.** Your system prompt isn't strict enough. Reinforce "Answer ONLY using the provided context" and lower `temperature` to 0.1.
5. **Frontend says "Failed to fetch".** Forgot to open SG port 8000. Or the API isn't actually running (`systemctl status athena`).
6. **Session 2 SageMaker endpoint billed overnight.** You forgot to delete it. Set a reminder when you create one. Always.

---

## Where to go next

- **Bedrock Knowledge Bases** — AWS's managed RAG (S3 → OpenSearch Serverless or pgvector → Bedrock). You'd write 80% less code than today, at the cost of less control.
- **Bedrock Agents + tool use** — let Athena call APIs (look up an order, file a ticket) on top of just retrieving documents.
- **Guardrails for Bedrock** — PII filter, denied-topic filter, custom-word block.
- **API Gateway + Lambda** instead of EC2 — for spiky, low-baseline traffic.
- **Aurora Postgres + pgvector** — when RDS Postgres becomes the bottleneck.
- **Multi-tenant RAG** — partition the vector store by `tenant_id`; combine with row-level Postgres policies.

You have the mental model now. Pick one of these for next month's prototype.
