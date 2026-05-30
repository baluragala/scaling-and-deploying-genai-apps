# Athena — Northwind Logistics Knowledge Assistant

A complete, runnable RAG application that answers Northwind employee questions
using their own HR / IT / product documents — built on AWS with Bedrock, RDS
(Postgres + pgvector), DynamoDB, S3, and EC2.

This is the deployable implementation that accompanies the workshop guides in
`../session-1/` and `../session-2/`. If you finished Session 2's
hands-on guide, you've manually built every piece of what's in this folder.
This codebase is the same thing, packaged so you can re-deploy it in one
command.

---

## 1. What it does

```
[Browser, S3-hosted index.html]
       │
       │ POST /ask { session_id, question }
       ▼
[FastAPI on EC2]
       │
       ├─ (1) embed(question)         → Bedrock Titan v2  (1024-dim vector)
       ├─ (2) top-K vector search     → RDS Postgres + pgvector
       ├─ (3) prompt + retrieved docs → Bedrock Claude 3.5 Sonnet
       └─ (4) persist Q&A             → DynamoDB athena-chat-history
       │
       └─ returns { answer, sources, session_id }
```

Three sample documents (`docs/`) ship with the app; the ingest pipeline embeds
them once and stores the embeddings in Postgres. After that, the `/ask`
endpoint answers grounded, cited questions in plain English.

---

## 2. Repository layout

```
athena-app/
├── README.md                   ← you are here
├── requirements.txt            ← Python deps
├── .env.example                ← copy → .env, then fill in
├── Makefile                    ← one-line shortcuts for every task
│
├── backend/                    ← The FastAPI application
│   ├── app.py                  ← HTTP entrypoint: /ask, /history, /health
│   ├── rag.py                  ← retrieve-augment-generate pipeline
│   ├── bedrock.py              ← embed() + generate() wrappers
│   ├── db.py                   ← Postgres connection + vector helpers
│   ├── config.py               ← env-var loader (single source of truth)
│   └── ingest.py               ← S3 → embed → pgvector batch ingest
│
├── frontend/
│   └── index.html              ← single-file chat UI for S3 static hosting
│
├── docs/                       ← sample knowledge base
│   ├── vacation.md
│   ├── vpn-setup.md
│   ├── shipping.md
│   ├── onboarding.md
│   └── expenses.md
│
├── infra/
│   ├── iam-policy.json         ← least-privilege policy for athena-ec2-role
│   ├── schema.sql              ← pgvector extension + documents table
│   ├── security-groups.md      ← the SG rules in plain English
│   └── athena.service          ← systemd unit for the backend on EC2
│
├── scripts/                    ← every operational task wrapped
│   ├── setup-env.sh            ← interactive .env builder
│   ├── init-db.sh              ← runs infra/schema.sql against RDS
│   ├── upload-docs-to-s3.sh    ← pushes docs/* to athena-docs-…
│   ├── ingest.sh               ← runs backend/ingest.py
│   ├── run-local.sh            ← starts uvicorn locally
│   ├── deploy-to-ec2.sh        ← rsync + systemd reload on EC2
│   ├── upload-frontend-to-s3.sh
│   ├── smoke-test.sh           ← all four AWS wires
│   └── cleanup.sh              ← drop documents table + dynamo items
│
└── tests/
    ├── test_bedrock.py
    ├── test_dynamodb.py
    ├── test_pgvector.py
    └── test_e2e.py             ← hits the running API end-to-end
```

---

## 3. Prerequisites

- **AWS account** with:
  - Programmatic credentials (access key + secret key) for a user that can
    create IAM/EC2/RDS/DynamoDB/S3/Bedrock resources. For the workshop the
    simplest path is `AdministratorAccess`; production needs the policy
    documented in `infra/README.md` §5.
  - Bedrock model access **already enabled** for Titan Embed v2 and Claude 3.5
    Sonnet (request at Bedrock → Model access). This step is manual because
    Anthropic requires a use-case form; `make provision` verifies it at the
    end.
- **Local machine** (or EC2): Python 3.11+, `psql` 15+, `aws` CLI v2, `make`.

**You do not need to pre-create any other AWS infrastructure.** Run
`make provision` (described below) and the script creates the whole VPC + IAM
+ S3 + EC2 + RDS + DynamoDB stack in one shot. If you went through the
workshop sessions you'll recognize each piece — `infra/provision.py` does
exactly what you did by hand, faster.

If you already have everything from the workshop, skip provisioning and just
fill in `.env` manually (`make setup-env` is the interactive way).

---

## 4. Quickstart (TL;DR — fully automated from a blank AWS account)

```bash
make install                               # pip install -r requirements.txt
make provision                             # prompts for access/secret keys; ~10 min
make init-db upload-docs ingest            # schema → push docs → embed
make run-local                             # uvicorn on http://localhost:8000
# …or deploy to the EC2 the provision step just created:
make deploy
make upload-frontend API=http://$(grep EC2_HOST .env | cut -d= -f2):8000
```

After `make provision` the `.env` is auto-written with every endpoint
including the generated DB password; the SSH key is at `./athena-key.pem`
(mode 0600). To wipe everything at the end, run `make teardown`.

Then visit `http://localhost:8000/docs` (FastAPI auto-docs) or `POST /ask`:

```bash
curl -s -X POST http://localhost:8000/ask \
     -H "Content-Type: application/json" \
     -d '{"session_id":"s-1","question":"How many vacation days do new hires get?"}' \
     | jq
```

Expected:

```json
{
  "session_id": "s-1",
  "answer": "New hires receive 15 vacation days in their first year, increasing to 20 after year two [1].",
  "sources": ["vacation.md"]
}
```

---

## 5. Step-by-step — from zero to deployed

The Makefile wraps each step. Run them in order the first time.

### Step 1 — install Python dependencies

```bash
make install
# equivalent: python3.11 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

### Step 2 — provision AWS infrastructure (or skip if you already have it)

If you don't already have the workshop infra (VPC, IAM role, S3 buckets,
EC2, RDS, DynamoDB):

```bash
make provision           # prompts for access key + secret key; ~10 min
```

This creates everything tagged `Project=Athena`, saves resource IDs to
`infra/state.json`, writes the SSH key to `./athena-key.pem` (mode 0600),
and writes the app's `.env`. See `infra/README.md` for the full inventory
and the IAM permissions the provisioning user needs.

If you already have everything (e.g. from going through the workshop):

```bash
cp .env.example .env
./scripts/setup-env.sh           # interactive prompts, OR edit .env by hand
```

`.env` holds:

| Key | Example | Why |
|---|---|---|
| `AWS_REGION` | `us-east-1` | Pinned region for every service. |
| `DOCS_BUCKET` | `athena-docs-123456789012` | S3 bucket the ingest reads from. |
| `WEB_BUCKET` | `athena-web-123456789012` | S3 bucket the frontend lives in. |
| `PGHOST` | `athena-pg.cxyz.us-east-1.rds.amazonaws.com` | RDS endpoint. |
| `PGUSER` | `athena_admin` | DB user (from Session 1). |
| `PGDATABASE` | `athena` | DB name. |
| `PGPASSWORD` | _your password_ | Master password you set. |
| `DDB_TABLE` | `athena-chat-history` | DynamoDB table name. |
| `EMBED_MODEL` | `amazon.titan-embed-text-v2:0` | Bedrock embedding model. |
| `CHAT_MODEL` | `anthropic.claude-3-5-sonnet-20241022-v2:0` | Bedrock generation model. |

⚠️ **Do not commit `.env`.** It's in `.gitignore`. Use AWS Secrets Manager
in production.

### Step 3 — smoke-test the AWS wires

```bash
make smoke
```

This runs `scripts/smoke-test.sh`, which sequentially checks Bedrock,
DynamoDB, RDS, and S3 from your current shell. Any failure prints the exact
fix.

### Step 4 — initialize the database

```bash
make init-db
```

Runs `infra/schema.sql` against `$PGHOST`: enables the pgvector extension and
creates the `documents` table with a 1024-dim vector column and an IVFFLAT
cosine index.

### Step 5 — upload the sample documents to S3

```bash
make upload-docs
```

Pushes everything in `docs/*` to `s3://$DOCS_BUCKET/`. Replace these with
your own corpus any time; the ingest is idempotent (it `TRUNCATE`s the
table before re-inserting).

### Step 6 — ingest documents into pgvector

```bash
make ingest
```

Streams every object in `$DOCS_BUCKET`, chunks it (~500 chars with 80-char
overlap), embeds each chunk via Titan v2, and bulk-inserts into Postgres.
Takes ~10s for the sample corpus.

### Step 7 — run the backend

Pick **one** of:

```bash
make run-local        # uvicorn at http://localhost:8000 (good for development)
make deploy           # rsync to EC2 + restart systemd unit
```

`make run-local` uses your current AWS credentials. `make deploy` uploads
`backend/` to `~/athena-app/` on EC2 and uses the EC2 instance role.

### Step 8 — point the frontend at the API and publish

```bash
make upload-frontend API=http://<ec2-public-dns>:8000
# or, when developing locally:
make upload-frontend API=http://localhost:8000
```

The script rewrites the `API` constant in `frontend/index.html` and uploads
the file to `$WEB_BUCKET`. Open the bucket website endpoint to use the chat
UI.

### Step 9 — verify end-to-end

```bash
make test
```

Runs `tests/test_e2e.py`, which hits `/ask` with the three canonical
questions and verifies each answer cites the right document.

---

## 6. Common workflows

### Re-ingest after editing a document

```bash
make upload-docs ingest
```

(`ingest.sh` truncates first, so this is safe to re-run.)

### Inspect what's in pgvector

```bash
psql "host=$PGHOST user=$PGUSER dbname=$PGDATABASE" -c \
  "SELECT source_key, chunk_index, LEFT(chunk_text, 80) FROM documents ORDER BY source_key, chunk_index;"
```

### Watch the API logs on EC2

```bash
ssh -i ~/.ssh/athena-key.pem ec2-user@<ec2-dns> "sudo journalctl -u athena -f"
```

### Tail Bedrock token usage

The backend logs `inputTokens=X outputTokens=Y` on every `/ask`. Grep the
journal:

```bash
sudo journalctl -u athena | grep "tokens="
```

### Clear the chat history

```bash
make cleanup
```

Drops the `documents` table and clears the DynamoDB items for the workshop
session. Leaves all AWS infrastructure intact.

---

## 7. Configuration reference

| Behavior | Where to change it |
|---|---|
| Embedding model | `EMBED_MODEL` in `.env` |
| Chat model | `CHAT_MODEL` in `.env` |
| Top-K retrieval | `TOP_K` constant in `backend/rag.py` (default 4) |
| Chunk size / overlap | `CHUNK_SIZE`, `CHUNK_OVER` in `backend/ingest.py` |
| Answer length | `MAX_TOKENS` in `backend/rag.py` |
| Temperature | `TEMPERATURE` in `backend/rag.py` |
| System prompt | `SYSTEM_PROMPT` in `backend/rag.py` |
| CORS origins | `ALLOWED_ORIGINS` env var (comma-sep) — defaults to `*` for the workshop |

---

## 8. Production checklist (what we deliberately skipped)

- [ ] Put the EC2 behind an **ALB** with an ACM TLS cert.
- [ ] Put the frontend bucket behind **CloudFront** for HTTPS + global CDN.
- [ ] Read `PGPASSWORD` from **Secrets Manager** instead of an env var.
- [ ] Add **Bedrock Guardrails** (PII, denied topics) to the Converse call.
- [ ] Replace the `0.0.0.0/0` rule on port 8000 with `SG = ALB-SG`.
- [ ] Multi-AZ on RDS; raise backup retention to 7 days; enable PITR on Dynamo.
- [ ] Wire **CloudWatch Logs** (agent) + **EMF metrics** for the three RAG stages.
- [ ] Wrap retrieval with a **rate limit** per `session_id` (cheapest at
      the API Gateway layer if you migrate off raw EC2).
- [ ] Add an **eval set** (questions + expected answers) and run it on every
      ingest to catch regressions.

The workshop reference (`../session-2/reference.md`) explains the *why* for
each item.

---

## 9. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `psql: connection timed out` | Your laptop reaching RDS. RDS is private by design. | SSH into EC2 first, or open RDS to your IP in `athena-db-sg` *temporarily*. |
| `AccessDeniedException` from Bedrock | IAM policy or model access | `infra/iam-policy.json` attached? Both models enabled in Bedrock → Model access? |
| `column "embedding" does not exist` | Schema not applied | `make init-db`. |
| `expected 1024 dimensions, got 1536` | Model mismatch | Confirm `EMBED_MODEL=amazon.titan-embed-text-v2:0`. v1 returns 1536. |
| Frontend says `Failed to fetch` | SG port 8000 closed, backend not running, CORS | `curl http://<dns>:8000/health` from your laptop. Check `journalctl -u athena`. |
| Claude answers with internet trivia | System prompt too lax / temperature too high | Lower `TEMPERATURE` (`backend/rag.py`) and reinforce "Answer ONLY using context". |
| Same chunk returned every query | Embeddings weren't inserted | `SELECT COUNT(*) FROM documents;` — should be > 0. Re-run `make ingest`. |

Anything else: open the matching `tests/test_*.py` and run it in isolation.

---

## 10. Cleanup

Two scopes — pick whichever matches what you want to do:

```bash
make cleanup        # app-level: drop the `documents` table + clear chat history.
                    # AWS infra stays intact, ready for a re-ingest.

make teardown       # full-infra: delete every VPC/IAM/EC2/RDS/DDB/S3 resource
                    # that `make provision` created. Reads infra/state.json,
                    # prompts you to type 'delete' to confirm.
```

`make teardown` tolerates "already gone" errors so partial failures can be
cleaned up by re-running. If you provisioned manually (workshop style), use
the master cleanup checklist at the end of `../session-2/hands-on-guide.md`
instead — `state.json` won't be populated.
