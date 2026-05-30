# Session 2 — Deploying Athena

> **The story so far:** in Session 1 we met IAM, VPC, S3, EC2, RDS, DynamoDB, SageMaker, and Bedrock. Each piece exists in our account. Today we wire them together into a working RAG application Northwind employees can actually use.

---

## Prerequisites (re-check before starting)

- Same AWS account, signed in as **`athena-admin`**, in region **`us-east-1`**.
- Resources from Session 1 still present:
  - IAM role `athena-ec2-role`
  - VPC `athena-vpc` with 1 public + 2 private subnets
  - Security groups `athena-api-sg` and `athena-db-sg`
  - S3 buckets `athena-docs-<account>` and `athena-web-<account>`
  - EC2 `athena-api-server` (stopped — we'll start it)
  - RDS `athena-pg` (Available — endpoint in your notes)
  - DynamoDB `athena-chat-history`
  - Bedrock model access granted for Titan Embed v2 + Claude 3.5 Sonnet
- Local: SSH `.pem` key and the master DB password handy.

If anything is missing, jump back to the matching Session 1 section and rebuild it before continuing.

---

## 0. Recap + Deployment Plan (10 min)

### Today's diagram (highlighted = what we touch this session)

```
                         ┌──── VPC athena-vpc 10.0.0.0/16 ────┐
                         │                                    │
   [Browser]─────────────┼─→ ★ S3 athena-web (index.html)     │
                         │                                    │
                         │  Public subnet                     │
                         │   └─→ ★ EC2 athena-api-server      │
                         │            (FastAPI, just deployed)│
                         │                                    │
                         │            ├─→ ★ Bedrock           │
                         │            ├─→ ★ S3 athena-docs    │
                         │            ├─→ ★ DynamoDB          │
                         │  Private    │                      │
                         │  subnets    │                      │
                         │            └─→ ★ RDS athena-pg     │
                         │                (pgvector ingested) │
                         └────────────────────────────────────┘
```

### The 9-step plan

1. Tighten IAM (least-privilege policy for `athena-ec2-role`).
2. Sanity-check VPC + SGs.
3. Upload real knowledge-base docs to S3 + publish the frontend.
4. Verify Bedrock from the SDK on EC2.
5. Connect EC2 → RDS; enable pgvector; ingest doc embeddings.
6. Use DynamoDB from the backend (write/read).
7. Deploy the FastAPI RAG backend on EC2; expose via security group.
8. (Stretch) deploy a SageMaker reranker endpoint.
9. End-to-end test + cleanup.

---

## 1. VPC + IAM — Tighten the Permissions (18 min)

### WHY

In Session 1 we gave `athena-ec2-role` broad managed policies (`AmazonS3ReadOnlyAccess`, `AmazonBedrockFullAccess`, `AmazonDynamoDBFullAccess`). Beginners-friendly, not production-friendly. Now we replace them with a single least-privilege policy scoped to *just* the resources Athena uses.

### HOW

Three changes:

- Replace the managed policies on `athena-ec2-role` with one custom inline policy.
- Confirm the VPC layout and security groups are exactly as designed.
- Verify the EC2 instance still wears the role.

### WHAT

#### 1.1 Write Athena's custom policy

1. IAM → **Roles** → `athena-ec2-role`.
2. **Permissions** tab → for each existing attached policy (`AmazonS3ReadOnlyAccess`, etc.) → **Remove**.
3. Click **Add permissions → Create inline policy** → **JSON** tab → paste (replace `<account-id>` and `<bucket-suffix>` with yours):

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
         "Action": [
           "dynamodb:PutItem",
           "dynamodb:GetItem",
           "dynamodb:Query"
         ],
         "Resource": "arn:aws:dynamodb:us-east-1:<account-id>:table/athena-chat-history"
       }
     ]
   }
   ```

4. **Review** → name `athena-ec2-inline-policy` → **Create policy**.
5. [screenshot placeholder: athena-ec2-role with only `athena-ec2-inline-policy` attached]

#### 1.2 Confirm the VPC topology

1. VPC → **Resource map** for `athena-vpc`. Confirm: 1 IGW, 1 public subnet, 2 private subnets, public route table → IGW.
2. Security groups → `athena-api-sg` inbound: HTTP 80 from `0.0.0.0/0`, SSH 22 from `My IP`. If your IP changed since last session, update the SSH rule:
   - Select the rule → **Edit** → Source: **My IP**.
3. `athena-db-sg` inbound: PostgreSQL 5432 with source = `athena-api-sg`.

#### 1.3 Open one extra inbound port for the API

The FastAPI backend will listen on port 8000. Open it:

1. `athena-api-sg` → **Edit inbound rules** → **Add rule** → Custom TCP, port **8000**, Source `0.0.0.0/0` (workshop only — restrict in prod).
2. Save.

### Scaling note (prod follow-up)
In production, swap port 8000 for an Application Load Balancer in front with a TLS certificate from ACM, and restrict the EC2 SG to *only* accept traffic from the ALB SG.

---

## 2. S3 — Upload Knowledge Base + Publish Frontend (13 min)

### WHY

Athena needs real documents to retrieve from and a real frontend for users.

### WHAT

#### 2.1 Upload three sample documents

Create three local files (or use your own):

**`vacation.md`**
```
# Northwind Logistics — Time Off Policy

New hires accrue 15 vacation days in their first year, increasing
to 20 after year two. Sick leave is unlimited subject to manager
approval. Carryover up to 5 days is permitted at year-end.
```

**`vpn-setup.md`**
```
# IT — Connecting to the Northwind VPN

1. Download the Northwind VPN client from the IT portal.
2. Choose the region closest to your home (us-east, eu-west, ap-south).
3. Enter your corporate username and the OTP from your hardware token.
4. The VPN auto-disconnects after 12 hours; reconnect as needed.
```

**`shipping.md`**
```
# Products — Standard Ground Shipping SLA

Northwind Ground delivers within 3-5 business days for domestic
shipments under 50 lb. Premium tier (Northwind Express) ships
overnight for an upcharge. Tracking numbers are available in the
shipper portal within 30 minutes of pickup.
```

Then in the Console:

1. S3 → `athena-docs-<suffix>` → **Upload** → add all three files. Keep keys at top level. Upload.
2. [screenshot placeholder: docs bucket listing 3 files]

#### 2.2 Build the frontend

Save as **`index.html`** locally (replace `<API-PUBLIC-DNS>` in the JS later):

```html
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Athena · Northwind AI Assistant</title>
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <style>
    body { font-family: system-ui, sans-serif; max-width: 760px; margin: 40px auto; padding: 0 16px; color:#1b2240; }
    h1 { color:#1b2240; }
    .turn { padding: 14px 16px; border-radius: 12px; margin: 10px 0; }
    .you { background: #eef1ff; }
    .athena { background: #fff7e6; border-left: 4px solid #ffb547; }
    .sources { font-size: 12px; color: #6b6b6b; margin-top: 6px; }
    form { display: flex; gap: 8px; margin-top: 16px; }
    input { flex: 1; padding: 12px; border-radius: 10px; border: 1px solid #ccd; font-size: 16px; }
    button { padding: 12px 18px; border: 0; border-radius: 10px; background: #1b2240; color: white; font-size: 16px; cursor: pointer; }
    .meta { color: #999; font-size: 12px; }
  </style>
</head>
<body>
  <h1>🦉 Athena</h1>
  <p class="meta">Northwind Logistics internal knowledge assistant. Ask in plain English.</p>
  <div id="conversation"></div>
  <form id="ask">
    <input id="q" autocomplete="off" placeholder="e.g. How many vacation days do new hires get?" required>
    <button type="submit">Ask</button>
  </form>
<script>
  const API = "http://<API-PUBLIC-DNS>:8000";        // ← edit after EC2 deploy
  const SESSION = "s-" + Math.random().toString(36).slice(2, 10);
  const conv = document.getElementById("conversation");
  const form = document.getElementById("ask");
  const input = document.getElementById("q");

  function add(role, text, sources = []) {
    const div = document.createElement("div");
    div.className = "turn " + (role === "you" ? "you" : "athena");
    div.innerHTML = "<b>" + (role === "you" ? "You" : "Athena") + ":</b> " + text;
    if (sources.length) {
      const s = document.createElement("div");
      s.className = "sources";
      s.textContent = "Sources: " + sources.join(", ");
      div.appendChild(s);
    }
    conv.appendChild(div);
    div.scrollIntoView({ behavior: "smooth" });
  }

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const q = input.value.trim();
    if (!q) return;
    add("you", q);
    input.value = "";
    add("athena", "<i>thinking…</i>");
    try {
      const r = await fetch(API + "/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: SESSION, question: q }),
      });
      const data = await r.json();
      conv.lastChild.remove();
      add("athena", data.answer, data.sources || []);
    } catch (err) {
      conv.lastChild.remove();
      add("athena", "Error reaching the backend: " + err.message);
    }
  });
</script>
</body>
</html>
```

#### 2.3 Upload the frontend

1. S3 → `athena-web-<suffix>` → **Upload** → add `index.html`. Upload.
2. Open the **Bucket website endpoint** (Properties tab). You'll see the chat UI — the form submits won't work yet because we haven't deployed the backend. We'll fix `<API-PUBLIC-DNS>` after Step 7.

### Cleanup checklist (master cleanup at end)
- Empty + delete both buckets.

---

## 3. Bedrock — Verify From Code (20 min)

### WHY

Today we go from "Playground worked" to "the SDK works from EC2 with our IAM role."

### WHAT

#### 3.1 Start EC2 and SSH in

1. EC2 → Instances → select `athena-api-server` → **Start instance**. Wait until **2/2 checks**. Copy the **Public IPv4 DNS** (e.g. `ec2-3-87-12-34.compute-1.amazonaws.com`).
2. From your terminal:
   ```bash
   ssh -i ~/.ssh/athena-key.pem ec2-user@<public-dns>
   ```

#### 3.2 Install Python deps inside EC2

```bash
sudo dnf install -y python3.11 python3.11-pip postgresql16
python3.11 -m venv ~/athena-venv
source ~/athena-venv/bin/activate
pip install --upgrade pip
pip install boto3 fastapi 'uvicorn[standard]' pydantic psycopg2-binary pgvector
```

⚠️ If `dnf install postgresql16` fails on Amazon Linux 2023, run:
```bash
sudo dnf install -y postgresql15  # client only; works against PG16 server
```

#### 3.3 Smoke-test Bedrock from Python

```bash
python3.11 - <<'PY'
import boto3, json
br = boto3.client("bedrock-runtime", region_name="us-east-1")

# Embedding
r = br.invoke_model(
    modelId="amazon.titan-embed-text-v2:0",
    body=json.dumps({"inputText": "How many vacation days?"}),
)
vec = json.loads(r["body"].read())["embedding"]
print("Embedding length:", len(vec), "first 5:", vec[:5])

# Generation
r = br.converse(
    modelId="anthropic.claude-3-5-sonnet-20241022-v2:0",
    messages=[{"role": "user", "content": [{"text": "Say hello in 5 words."}]}],
    inferenceConfig={"maxTokens": 50, "temperature": 0.2},
)
print("Claude:", r["output"]["message"]["content"][0]["text"])
PY
```

Expected: `Embedding length: 1024 first 5: [...]` and a one-line Claude greeting. If you see `AccessDeniedException`, re-check IAM (Step 1.1) and Bedrock model access.

### Scaling note
For high QPS you'd wrap these calls with exponential-backoff retries and emit metrics for tokens-per-minute. Bedrock's SDK has built-in retries, but `ThrottlingException` still happens during burst traffic.

---

## 4. RDS — pgvector + Ingest Documents (22 min)

### WHY

The retrieval step of RAG lives here. We connect from EC2, install the `pgvector` extension, create a table, embed each doc through Titan, and write the embeddings into Postgres.

### WHAT

#### 4.1 Connect from EC2 to RDS

Still SSH'd into EC2:

```bash
PGHOST="<your-rds-endpoint>"        # from your notes file
PGUSER="athena_admin"
PGDATABASE="athena"
export PGPASSWORD="<the-password-you-set-in-session-1>"

psql -h $PGHOST -U $PGUSER -d $PGDATABASE -c '\conninfo'
```

You should see `You are connected to database "athena"`. If you get a timeout, the SG path is wrong — re-check that `athena-db-sg` allows 5432 from `athena-api-sg`.

#### 4.2 Enable pgvector and create the table

```bash
psql -h $PGHOST -U $PGUSER -d $PGDATABASE <<'SQL'
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS documents (
    id          BIGSERIAL PRIMARY KEY,
    source_key  TEXT NOT NULL,
    chunk_index INT  NOT NULL,
    chunk_text  TEXT NOT NULL,
    embedding   VECTOR(1024) NOT NULL,
    created_at  TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS documents_embedding_idx
    ON documents USING ivfflat (embedding vector_cosine_ops)
    WITH (lists = 100);

SELECT 'pgvector ready: ' || extversion FROM pg_extension WHERE extname = 'vector';
SQL
```

Expected: `pgvector ready: 0.x.x`.

#### 4.3 Write the ingest script

Save as `~/ingest.py` on EC2 (use `nano ~/ingest.py`):

```python
"""
Ingest: read every object in s3://athena-docs-*/, chunk it,
embed each chunk via Titan, INSERT into Postgres.
"""
import os, json, re, boto3, psycopg2
from psycopg2.extras import execute_values

BUCKET   = os.environ["DOCS_BUCKET"]
PGHOST   = os.environ["PGHOST"]
PGUSER   = os.environ["PGUSER"]
PGDB     = os.environ["PGDATABASE"]
PGPW     = os.environ["PGPASSWORD"]

EMBED_MODEL = "amazon.titan-embed-text-v2:0"
CHUNK_SIZE  = 500          # characters per chunk
CHUNK_OVER  = 80           # character overlap

s3  = boto3.client("s3", region_name="us-east-1")
br  = boto3.client("bedrock-runtime", region_name="us-east-1")

def chunk(text, size=CHUNK_SIZE, overlap=CHUNK_OVER):
    text = re.sub(r"\s+", " ", text).strip()
    out, i = [], 0
    while i < len(text):
        out.append(text[i:i+size])
        i += size - overlap
    return out

def embed(text):
    body = json.dumps({"inputText": text})
    r = br.invoke_model(modelId=EMBED_MODEL, body=body)
    return json.loads(r["body"].read())["embedding"]

def main():
    conn = psycopg2.connect(host=PGHOST, user=PGUSER, dbname=PGDB, password=PGPW)
    conn.autocommit = True
    cur = conn.cursor()
    cur.execute("TRUNCATE documents;")          # idempotent re-ingest

    objects = s3.list_objects_v2(Bucket=BUCKET).get("Contents", [])
    rows = []
    for obj in objects:
        key = obj["Key"]
        body = s3.get_object(Bucket=BUCKET, Key=key)["Body"].read().decode("utf-8", "ignore")
        for idx, c in enumerate(chunk(body)):
            v = embed(c)
            rows.append((key, idx, c, v))
            print(f"  chunk {idx} of {key} embedded ({len(v)} dims)")

    execute_values(
        cur,
        "INSERT INTO documents (source_key, chunk_index, chunk_text, embedding) VALUES %s",
        rows,
        template="(%s, %s, %s, %s)",
    )
    print(f"Inserted {len(rows)} chunks from {len(objects)} files.")

if __name__ == "__main__":
    main()
```

#### 4.4 Run the ingest

```bash
export DOCS_BUCKET="athena-docs-<your-suffix>"
# PGHOST/PGUSER/PGDATABASE/PGPASSWORD already exported above
python3.11 ~/ingest.py
```

Expected last line: `Inserted N chunks from 3 files.` (N ≈ 4-9 depending on doc length).

#### 4.5 Test nearest-neighbor retrieval by hand

```bash
psql -h $PGHOST -U $PGUSER -d $PGDATABASE -c "SELECT COUNT(*) FROM documents;"

# embed a question, then query
python3.11 - <<'PY'
import boto3, json, os, psycopg2
br = boto3.client("bedrock-runtime", region_name="us-east-1")
v = json.loads(br.invoke_model(
    modelId="amazon.titan-embed-text-v2:0",
    body=json.dumps({"inputText":"vacation policy for new hires"})
)["body"].read())["embedding"]

conn = psycopg2.connect(host=os.environ["PGHOST"], user=os.environ["PGUSER"],
                        dbname=os.environ["PGDATABASE"], password=os.environ["PGPASSWORD"])
cur = conn.cursor()
cur.execute(
    "SELECT source_key, chunk_index, LEFT(chunk_text, 80) FROM documents "
    "ORDER BY embedding <=> %s::vector LIMIT 3", (v,)
)
for r in cur.fetchall(): print(r)
PY
```

You should see the vacation chunk on top. Vector search is alive.

### Scaling note
At >1M rows, swap `ivfflat` for `hnsw` (better recall, slower writes). For >100M rows, partition by document collection or move to a dedicated vector DB. RDS goes far before you'd need that.

---

## 5. DynamoDB — Read & Write From Code (12 min)

### WHY

The backend will save every Q&A to `athena-chat-history` so users can see the conversation grow. Quick test before wiring it into the full API.

### WHAT

#### 5.1 Smoke test from EC2

Still on EC2:

```bash
python3.11 - <<'PY'
import boto3, time
ddb = boto3.resource("dynamodb", region_name="us-east-1")
t = ddb.Table("athena-chat-history")

t.put_item(Item={
    "session_id": "s-smoke",
    "timestamp": int(time.time()*1000),
    "user_id": "ec2-test",
    "question": "smoke test",
    "answer": "hello from EC2",
    "sources": ["none"],
})
print("wrote item")

resp = t.query(
    KeyConditionExpression="session_id = :s",
    ExpressionAttributeValues={":s": "s-smoke"},
)
print("read back:", resp["Items"])
PY
```

If you see the written item come back: IAM, region, table name, all correct.

---

## 6. EC2 — Deploy the FastAPI Backend (28 min)

### WHY

This is where retrieve + augment + generate finally come together as one HTTP endpoint.

### HOW

Two endpoints:

- `POST /ask` — accepts `{session_id, question}`, returns `{answer, sources, session_id}`.
- `GET /history?session_id=…` — returns the recent conversation.

We run it with `uvicorn` on port 8000.

### WHAT

#### 6.1 Save the backend

`~/app.py` on EC2:

```python
"""
Athena RAG backend.
Wire: Bedrock (Titan + Claude) + RDS pgvector + DynamoDB.
"""
import os, json, time, boto3, psycopg2
from psycopg2.extras import RealDictCursor
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List

EMBED_MODEL = "amazon.titan-embed-text-v2:0"
CHAT_MODEL  = "anthropic.claude-3-5-sonnet-20241022-v2:0"
TOP_K       = 4

br  = boto3.client("bedrock-runtime", region_name="us-east-1")
ddb = boto3.resource("dynamodb", region_name="us-east-1").Table("athena-chat-history")

def db():
    return psycopg2.connect(
        host=os.environ["PGHOST"], user=os.environ["PGUSER"],
        dbname=os.environ["PGDATABASE"], password=os.environ["PGPASSWORD"],
        cursor_factory=RealDictCursor,
    )

app = FastAPI(title="Athena")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
)

class Ask(BaseModel):
    session_id: str
    question: str

class Answer(BaseModel):
    session_id: str
    answer: str
    sources: List[str]

def embed(text: str):
    r = br.invoke_model(modelId=EMBED_MODEL,
                        body=json.dumps({"inputText": text}))
    return json.loads(r["body"].read())["embedding"]

def retrieve(q_vec, k=TOP_K):
    with db() as c, c.cursor() as cur:
        cur.execute(
            "SELECT source_key, chunk_text FROM documents "
            "ORDER BY embedding <=> %s::vector LIMIT %s",
            (q_vec, k),
        )
        return cur.fetchall()

def generate(question: str, contexts):
    context_block = "\n\n".join(
        f"[{i+1}] (from {c['source_key']})\n{c['chunk_text']}"
        for i, c in enumerate(contexts)
    )
    system = (
        "You are Athena, Northwind Logistics' internal knowledge assistant. "
        "Answer ONLY using the provided context. If the answer isn't in the "
        "context, say you don't know. Cite sources inline as [1], [2], etc. "
        "Keep answers under 4 sentences."
    )
    prompt = f"Context:\n{context_block}\n\nQuestion: {question}"
    r = br.converse(
        modelId=CHAT_MODEL,
        system=[{"text": system}],
        messages=[{"role": "user", "content": [{"text": prompt}]}],
        inferenceConfig={"maxTokens": 350, "temperature": 0.2},
    )
    return r["output"]["message"]["content"][0]["text"]

@app.get("/health")
def health():
    return {"status": "ok"}

@app.post("/ask", response_model=Answer)
def ask(payload: Ask):
    q_vec = embed(payload.question)
    contexts = retrieve(q_vec)
    answer = generate(payload.question, contexts)
    sources = sorted({c["source_key"] for c in contexts})
    ddb.put_item(Item={
        "session_id": payload.session_id,
        "timestamp": int(time.time() * 1000),
        "question": payload.question,
        "answer": answer,
        "sources": sources,
    })
    return Answer(session_id=payload.session_id, answer=answer, sources=sources)

@app.get("/history")
def history(session_id: str):
    resp = ddb.query(
        KeyConditionExpression="session_id = :s",
        ExpressionAttributeValues={":s": session_id},
        ScanIndexForward=True,
        Limit=50,
    )
    return {"items": resp.get("Items", [])}
```

#### 6.2 Run it

```bash
# environment variables (re-export if you closed the shell)
export PGHOST="<your-rds-endpoint>"
export PGUSER="athena_admin"
export PGDATABASE="athena"
export PGPASSWORD="<your-password>"

source ~/athena-venv/bin/activate
uvicorn app:app --host 0.0.0.0 --port 8000 &
sleep 2
curl http://localhost:8000/health
```

Expected: `{"status":"ok"}`.

#### 6.3 Call it from your laptop

```bash
curl -X POST http://<EC2-public-dns>:8000/ask \
     -H "Content-Type: application/json" \
     -d '{"session_id":"s-test","question":"How many vacation days do new hires get?"}'
```

Expected: a JSON answer mentioning 15 days, with a `sources` array including `vacation.md`.

#### 6.4 Wire the frontend

1. Edit `index.html` you saved earlier — replace `<API-PUBLIC-DNS>` with the EC2 DNS name (no scheme prefix needed since we hard-coded `http://` in the script).
2. Re-upload to `athena-web-<suffix>`.
3. Open the website endpoint, ask the question. Watch the answer + sources come back.
4. [screenshot placeholder: Athena UI answering with cited sources]

#### 6.5 Make uvicorn survive logout (optional)

```bash
sudo tee /etc/systemd/system/athena.service > /dev/null <<EOF
[Unit]
Description=Athena RAG API
After=network.target

[Service]
User=ec2-user
WorkingDirectory=/home/ec2-user
Environment=PGHOST=<rds-endpoint>
Environment=PGUSER=athena_admin
Environment=PGDATABASE=athena
Environment=PGPASSWORD=<password>
ExecStart=/home/ec2-user/athena-venv/bin/uvicorn app:app --host 0.0.0.0 --port 8000
Restart=always

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now athena
systemctl status athena --no-pager
```

### Scaling note
Single t3.micro = a demo. Production goes: ALB + Auto Scaling Group of 2-N instances + a managed cache layer (ElastiCache Redis) for repeated questions + per-conversation rate limits.

---

## 7. SageMaker Stretch — Deploy a Reranker (12 min) · *optional*

### WHY

`ivfflat` returns approximate top-K. A cross-encoder reranker (small model that scores `(question, candidate)` pairs) re-orders the candidates so the most relevant chunk is on top before we feed Claude. Demonstrably better answers, especially for tricky queries.

⚠️ A SageMaker endpoint costs from the moment it exists. Set a 1-hour timer and tear it down.

### WHAT

#### 7.1 Pick the model

JumpStart catalogue has `cross-encoder/ms-marco-MiniLM-L-6-v2` (Sentence Transformers reranker). Tiny, CPU-friendly.

#### 7.2 Deploy via JumpStart

1. SageMaker → **JumpStart → Foundation Models** → search `MiniLM-L-6-v2`.
2. Open the card → **Deploy**.
3. Endpoint name: `athena-reranker`.
4. Instance type: `ml.t2.medium` (cheapest CPU).
5. Initial instance count: 1.
6. **Deploy** — ~5-7 minutes to InService.

#### 7.3 Call it from the backend

Add to `app.py`:

```python
sm = boto3.client("sagemaker-runtime", region_name="us-east-1")

def rerank(question, contexts):
    payload = {"inputs": [(question, c["chunk_text"]) for c in contexts]}
    r = sm.invoke_endpoint(
        EndpointName="athena-reranker",
        ContentType="application/json",
        Body=json.dumps(payload),
    )
    scores = json.loads(r["Body"].read())  # list of floats
    ranked = sorted(zip(scores, contexts), key=lambda x: -x[0])
    return [c for _, c in ranked]
```

Then in `ask`, call `contexts = rerank(payload.question, contexts)` before `generate`.

#### 7.4 ⚠️ Tear it down

SageMaker → Inference → Endpoints → `athena-reranker` → **Delete endpoint**. Also delete the endpoint config and model from the same console (Endpoints → Endpoint configurations and Models).

---

## 8. End-to-End Test + Observability (10 min)

### WHAT

#### 8.1 Three demo questions

Ask all three from the frontend:

1. *How many vacation days do new hires get?* — should cite `vacation.md`, mention 15/20.
2. *How do I connect to the company VPN?* — should cite `vpn-setup.md`, list the steps.
3. *What's the standard ground shipping SLA?* — should cite `shipping.md`, mention 3-5 days.

#### 8.2 Observability — minimum viable

1. **CloudWatch Logs** — by default, FastAPI logs go to stdout. If you used systemd:
   ```bash
   sudo journalctl -u athena -f
   ```
2. **DynamoDB → Explore items** → filter by your session_id to see persisted turns.
3. **Bedrock → Inference → Recent invocations** (if logging enabled) shows token counts.
4. **EC2 → Monitoring** tab gives you CPU / network for free.

### Scaling note
In production, wire FastAPI logging through CloudWatch Logs, add OpenTelemetry for per-request traces (retrieval ms, embed ms, generate ms), and set CloudWatch alarms on backend p95 latency and Bedrock token spend.

---

## 9. ⚠️ MASTER CLEANUP (5 min)

Do these in order. Anything you skip can charge you.

```text
[ ]  EC2 → Instances → athena-api-server → Terminate
[ ]  EC2 → Key pairs → delete athena-key, delete the local .pem too
[ ]  RDS → Databases → athena-pg → Delete
        - Untick "Create final snapshot"
        - Tick the acknowledgement, type "delete me"
[ ]  RDS → Subnet groups → athena-db-subnets → Delete
[ ]  DynamoDB → Tables → athena-chat-history → Delete
[ ]  SageMaker (if you used it) →
        - Inference → Endpoints → athena-reranker → Delete
        - Inference → Endpoint configurations → Delete
        - Inference → Models → Delete
[ ]  Bedrock → Model access → optional: revoke access to the two models
[ ]  S3 → athena-docs-<suffix> → Empty, then Delete
[ ]  S3 → athena-web-<suffix>  → Empty, then Delete
[ ]  VPC → Security groups → athena-db-sg → Delete
[ ]  VPC → Security groups → athena-api-sg → Delete
[ ]  VPC → Your VPCs → athena-vpc → Delete (removes subnets, IGW, route tables)
[ ]  IAM → Roles → athena-ec2-role → Delete
[ ]  CloudWatch → Alarms → keep the $5 billing alarm
[ ]  Billing → next day, sanity-check no unexpected charges
```

If you keep `athena-admin` and the billing alarm, you can use this account safely for future workshops.

---

## Done.

You shipped a Gen AI app on AWS:

- A real RAG pipeline (S3 corpus → Titan embeddings → pgvector retrieval → Claude generation → DynamoDB history).
- Served from EC2 in a properly-segmented VPC, behind least-privilege IAM.
- A working frontend on S3.

You now know each piece both in isolation (Session 1) and as part of a working system (Session 2). That mental model transfers to every Gen AI architecture you'll build on AWS.

Welcome to scaling and deploying Gen AI apps. 🦉
