# Session 1 — Reference Study Material

A keep-after companion to the hands-on guide. Skim it before Session 2; come back to it when you forget which knob does what.

---

## Service-by-service cards

### IAM — Identity & Access Management

**One-line definition.** AWS's permission system: who (user / role) can do what (action) on what (resource).

**Use it when…**
- Anything in your account needs to talk to anything else.
- A service (EC2, Lambda) needs AWS credentials without baking them into code.

**Don't use it for…**
- End-user authentication of your app's customers (use Cognito or your own auth).

**Key terms.**
- **Principal** — the entity making a request (user, role, or AWS service).
- **User** — long-lived human identity with optional password / access key.
- **Group** — a bag of users that share policies. Quick way to grant a whole team `ReadOnly`.
- **Role** — short-lived identity another entity *assumes*. EC2 wears roles to get temporary credentials automatically rotated by AWS.
- **Policy** — a JSON doc describing allowed/denied actions. Two flavors: *AWS managed* (AWS authors and updates them, e.g. `AmazonS3ReadOnlyAccess`) and *customer managed* (you write them).
- **Trust policy** — *who* can assume a role (e.g. "only the EC2 service").
- **Permissions boundary** — a ceiling that limits what a role can do, regardless of its policies.

**5–7 most common settings.**
1. **Inline vs managed policy** — prefer managed (reusable, versioned). Inline only when one-off.
2. **MFA on console users** — non-negotiable for humans.
3. **Access keys** — for programmatic use; rotate every 90 days, never check into Git.
4. **Instance profile** — the wrapper that makes a role usable by EC2.
5. **Conditions** — narrow policies further (only from this IP, only with MFA, only between 9-5).
6. **Resource-based policies** — some services (S3, KMS, Lambda) let you put the policy *on the resource* instead of the principal. Either grant works.
7. **IAM Identity Center (SSO)** — for >1 person in the account; replaces individual users.

**Beginner mistakes.**
- Using the root account for daily work.
- Sharing access keys in Slack / committing them to GitHub.
- `Action: "*"` on real resources. Use specific actions.
- Forgetting that *deny always wins* over allow.

**Docs.**
- https://docs.aws.amazon.com/IAM/latest/UserGuide/introduction.html
- https://docs.aws.amazon.com/IAM/latest/UserGuide/best-practices.html
- https://docs.aws.amazon.com/IAM/latest/UserGuide/access_policies.html

---

### VPC — Virtual Private Cloud

**One-line definition.** A logically isolated, virtual private network inside AWS that you fully control.

**Use it when…**
- You're running EC2, RDS, ECS, EKS, etc. Most services live inside a VPC.

**Don't use it for…**
- S3, DynamoDB, Bedrock — fully managed, region-scoped, no VPC needed (though you can reach them privately via VPC Endpoints).

**Key terms.**
- **CIDR** — IP range, e.g. `10.0.0.0/16`. The "/16" = 65,536 IPs.
- **Subnet** — a slice of the CIDR, tied to one Availability Zone.
- **Availability Zone** — a distinct data center within a region. Use ≥2 for HA.
- **Public subnet** — has a route to an Internet Gateway. Things in it can get public IPs.
- **Private subnet** — no route to IGW. Reachable only from within the VPC.
- **Internet Gateway (IGW)** — the only way in/out of the VPC for public traffic.
- **NAT Gateway** — lets private-subnet things make *outbound* connections to the internet without being reachable from it. Costs ~$32/mo + data.
- **Route table** — a list of "to reach X, send to Y" rules attached to subnets.
- **Security Group (SG)** — stateful firewall on an instance. Default-deny inbound, allow-all outbound.
- **Network ACL (NACL)** — stateless firewall on a subnet. Rarely tuned by beginners.
- **VPC Endpoint** — private route to AWS services (S3, DynamoDB, Bedrock) that bypasses the public internet.

**5–7 most common settings.**
1. **CIDR sizing** — `/16` is the sweet spot for most accounts.
2. **AZ count** — always ≥2 for production.
3. **Public-IP auto-assign** — on for public subnets, off for private.
4. **Security group rules** — port + source (IP, IP range, or another SG).
5. **SG source = another SG** — the "only my API can reach my DB" pattern.
6. **Route table per subnet group** — one for public (→ IGW), one for private (no IGW route).
7. **VPC Flow Logs** — debug "why can't X reach Y?" — flip on in prod.

**Beginner mistakes.**
- Putting databases in the public subnet.
- Opening SSH (22) to `0.0.0.0/0`. Always restrict to your IP.
- Forgetting to update the SG when your home IP changes.
- Creating overlapping CIDR ranges (blocks future VPC peering).

**Docs.**
- https://docs.aws.amazon.com/vpc/latest/userguide/what-is-amazon-vpc.html
- https://docs.aws.amazon.com/vpc/latest/userguide/vpc-security-best-practices.html
- https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/security-group-rules.html

---

### S3 — Simple Storage Service

**One-line definition.** Virtually unlimited, durable object storage accessed by URL.

**Use it when…**
- You need to store files: documents, images, model weights, build artifacts.
- You want to host a static website cheaply.
- You need a "data lake" for analytics or ML training data.

**Don't use it for…**
- Random low-latency reads of small structured records (use DynamoDB).
- Append-heavy logs accessed live (use CloudWatch Logs or Kinesis).

**Key terms.**
- **Bucket** — top-level container with a globally unique name.
- **Object** — a file (≤5 TB) and metadata.
- **Key** — the object's path inside the bucket.
- **Storage class** — Standard (hot), Standard-IA (warm), Intelligent-Tiering (auto), Glacier (cold).
- **Versioning** — keep every overwrite so you can recover.
- **Lifecycle policy** — auto-move or delete objects after N days.
- **Pre-signed URL** — a time-limited URL that grants access to a private object without IAM.
- **Server-side encryption** — SSE-S3 (default), SSE-KMS (your KMS key), SSE-C (your key, you mail it in).

**5–7 most common settings.**
1. **Block Public Access** — default ON. Only turn off for genuine public-facing buckets.
2. **Versioning** — on for important buckets; off for logs/temp.
3. **Encryption** — leave SSE-S3 on; upgrade to SSE-KMS for compliance.
4. **Static website hosting** — on for the website bucket; pair with CloudFront for HTTPS + CDN.
5. **Bucket policy** — JSON, similar to IAM, controls who reads / writes.
6. **CORS** — required if a browser app on `https://app.example.com` reads from your bucket.
7. **Lifecycle rules** — automate cost reduction (move to Glacier after 90 days, delete after 365).

**Beginner mistakes.**
- Accidentally making a bucket public.
- Putting the bucket in the wrong region (S3 names are global; regions are not).
- Forgetting to empty before delete (bucket-with-objects can't be deleted).
- Using S3 for low-latency record reads (slow vs DynamoDB).

**Docs.**
- https://docs.aws.amazon.com/AmazonS3/latest/userguide/Welcome.html
- https://docs.aws.amazon.com/AmazonS3/latest/userguide/security-best-practices.html
- https://docs.aws.amazon.com/AmazonS3/latest/userguide/storage-class-intro.html

---

### EC2 — Elastic Compute Cloud

**One-line definition.** Rent virtual machines (Linux or Windows) by the second.

**Use it when…**
- You need a long-running server: web backend, model server, data processor.
- You need full OS control (kernel modules, custom drivers).

**Don't use it for…**
- Sporadic per-request workloads (use Lambda).
- Containerized services at scale (use ECS / EKS / App Runner).

**Key terms.**
- **AMI** — Amazon Machine Image (the OS + pre-installed software).
- **Instance type** — `<family><gen>.<size>`. Family: `t` (burstable), `m` (balanced), `c` (CPU), `r` (RAM), `g/p` (GPU). Gen: 3,4,5,7. Size: micro → 48xlarge.
- **Key pair** — SSH key. AWS keeps the public half; you keep the private `.pem`.
- **Instance profile** — wraps an IAM role for the instance.
- **User data** — a script that runs once at first boot.
- **EBS volume** — the disk attached to the instance. Survives stop, deleted on terminate (by default).
- **Elastic IP** — a static public IP you can attach to instances. Free if attached, charged if reserved-and-unused.

**5–7 most common settings.**
1. **Instance type** — match to workload; start small.
2. **AMI** — Amazon Linux 2023 is the default for most beginners.
3. **VPC + subnet** — pick the right network *before* launching.
4. **Security group** — pick existing or create new; lock SSH to your IP.
5. **Key pair** — create or reuse; you can't SSH without it.
6. **IAM role** — give the instance only the permissions it needs.
7. **Storage** — 8 GB gp3 is enough for most workshops; bump for ML.

**Beginner mistakes.**
- Forgetting to stop/terminate ($$$).
- Losing the `.pem` file (no recovery — you have to swap key pairs or rebuild).
- Opening SSH to the world.
- Hard-coding AWS keys in the user-data script instead of using a role.

**Docs.**
- https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/concepts.html
- https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/instance-types.html
- https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/iam-roles-for-amazon-ec2.html

---

### RDS — Relational Database Service

**One-line definition.** Managed Postgres / MySQL / MariaDB / Oracle / SQL Server / Aurora.

**Use it when…**
- You need ACID transactions, joins, secondary indexes, SQL.
- You're storing relational data (users, orders, embeddings via pgvector).

**Don't use it for…**
- Multi-million writes/sec single-row workloads (DynamoDB or Aurora).
- File blobs (S3).

**Key terms.**
- **Engine + version** — Postgres 16 in our case.
- **Instance class** — same sizing scheme as EC2 (`db.t3.micro`).
- **Storage** — gp3 SSD or io2; auto-scaling optional.
- **Multi-AZ** — synchronous standby in a 2nd AZ; automatic failover. Doubles cost.
- **Read replica** — async copy in same or different region; can promote.
- **DB subnet group** — the set of (private) subnets RDS picks from.
- **Parameter group** — config knobs (e.g. enabling pgvector, work_mem).
- **Option group** — engine-specific extras (Oracle/SQL Server).
- **Automated backup** — daily snapshot + 5-min point-in-time recovery during the retention window.

**5–7 most common settings.**
1. **Engine + version** — start latest minor; older causes pain.
2. **Instance class** — match to workload; Postgres loves RAM.
3. **Storage type + size** — gp3 is the default sweet spot.
4. **Public access** — almost always **No** for app DBs.
5. **VPC SG** — restrict to the API's SG.
6. **Backup retention** — 7-day default in prod; 1 day for workshop.
7. **Encryption at rest** — on, default KMS key is fine.

**Beginner mistakes.**
- Public access on by accident.
- Picking too-small storage and getting "InsufficientStorage" later (turn on autoscaling).
- Forgetting the master password (no recovery — only reset).
- Skipping the final snapshot on delete and losing all data.

**Docs.**
- https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/Welcome.html
- https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/CHAP_PostgreSQL.html
- https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_VPC.html

---

### DynamoDB

**One-line definition.** Fully managed, single-digit-millisecond key-value & document database.

**Use it when…**
- You access records by a known key (`user_id`, `session_id`).
- You need massive write/read throughput with no ops.
- Items are small (≤400 KB) and access is predictable.

**Don't use it for…**
- Complex joins, ad-hoc analytics.
- Large blobs.

**Key terms.**
- **Table** — top container; no schema enforcement beyond the keys.
- **Partition key** — required; determines data distribution.
- **Sort key** — optional; orders items within a partition.
- **Item** — a row; up to 400 KB.
- **Attribute** — a field on an item; schemaless.
- **Capacity mode** — On-demand (pay-per-request) vs Provisioned (WCU/RCU).
- **GSI / LSI** — Global / Local Secondary Index — query by an attribute other than the primary key.
- **TTL** — auto-delete items after a timestamp.
- **Streams** — change-data-capture stream you can hook a Lambda to.

**5–7 most common settings.**
1. **Partition key choice** — high cardinality, even distribution. Avoid hotspots.
2. **Capacity mode** — On-demand for unpredictable workloads; provisioned (with auto-scaling) for steady traffic.
3. **GSI** — adds an alternate access pattern; costs extra storage + writes.
4. **TTL** — turn on for sessions, caches.
5. **Point-in-time recovery (PITR)** — 35-day continuous backups; on for prod.
6. **Encryption** — on by default; pick AWS-owned or your KMS key.
7. **Streams** — required for "react to DB change with Lambda" patterns.

**Beginner mistakes.**
- Hot partition key (e.g. `country = "US"` for 90% of users).
- Trying to SQL-style join (just denormalize).
- Forgetting that **scans are expensive** — design queries around the keys.
- Storing huge blobs inside items (put in S3, link from item).

**Docs.**
- https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/Introduction.html
- https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/best-practices.html
- https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/HowItWorks.CoreComponents.html

---

### SageMaker (AI)

**One-line definition.** End-to-end platform for training, tuning, and hosting any ML model.

**Use it when…**
- You need a custom model (your data, your task).
- You want to fine-tune an open-source LLM.
- You want to serve a non-Bedrock model behind an HTTPS endpoint.

**Don't use it for…**
- Off-the-shelf Claude/Llama/Titan — that's Bedrock.

**Key terms.**
- **Studio** — Jupyter-based IDE.
- **Training job** — managed run that provisions GPUs, runs your code, saves the model to S3.
- **Endpoint** — always-on hosted model, scaled by configurable autoscaling.
- **Batch transform** — one-off inference over a large dataset.
- **JumpStart** — pre-built popular models you can deploy in clicks.
- **Pipelines** — orchestrate train → evaluate → register → deploy.
- **Model registry** — versioned catalogue of your trained models.

**5–7 most common settings.**
1. **Instance type** — `ml.t2.medium` (cheap dev), `ml.g5.xlarge` (GPU inference).
2. **Endpoint autoscaling** — invocations-per-minute target.
3. **Model artifact in S3** — every endpoint loads from a `model.tar.gz`.
4. **Multi-model endpoints** — host many models on one instance.
5. **Async endpoints** — for inputs that take seconds-to-minutes.
6. **Serverless endpoints** — scale to zero between bursts.
7. **Real-time vs batch** — pick based on latency vs cost.

**Beginner mistakes.**
- Leaving an endpoint running and getting billed all month.
- Spinning up GPU instances "to test" without budget alarms.
- Forgetting to delete the Studio domain (storage costs accrue).

**Docs.**
- https://docs.aws.amazon.com/sagemaker/latest/dg/whatis.html
- https://docs.aws.amazon.com/sagemaker/latest/dg/jumpstart.html
- https://docs.aws.amazon.com/sagemaker/latest/dg/realtime-endpoints.html

---

### Bedrock

**One-line definition.** Managed catalogue of foundation models from Anthropic, Amazon, Meta, Mistral, Cohere, AI21 — one API, many models.

**Use it when…**
- You want to call an LLM or embedding model without running infrastructure.
- You want to swap models easily as new ones launch.
- You want IAM-based access, VPC endpoints, and pay-per-token billing.

**Don't use it for…**
- Custom-fine-tuned, low-cost embedding models you control end-to-end (SageMaker).

**Key terms.**
- **Model ID** — unique string like `amazon.titan-embed-text-v2:0` or `anthropic.claude-3-5-sonnet-20241022-v2:0`.
- **Model access request** — per-account opt-in (free).
- **Converse API** — unified multi-turn chat API across models.
- **InvokeModel** — raw single-request API.
- **Knowledge Bases** — managed RAG over S3.
- **Agents** — multi-step LLM orchestration with tool use.
- **Guardrails** — content filters and topic blocks layered over any model.
- **Provisioned throughput** — reserved capacity at a discount.
- **Cross-region inference** — `us.anthropic...` routes to the least-loaded region.

**5–7 most common settings.**
1. **Region + model** — not all models exist in all regions; `us-east-1` is broadest.
2. **`maxTokens`** — output cap; default is small.
3. **`temperature` / `topP`** — randomness controls; 0.2 for factual answers.
4. **System prompt** — anchors persona/format (e.g. "You are Athena...").
5. **Stop sequences** — make output halt at a keyword.
6. **Streaming** — `converse_stream` for typing-style UX.
7. **Guardrails** — attach to the model call to filter PII or block topics.

**Beginner mistakes.**
- Forgetting to request model access (gets `AccessDeniedException`).
- Hard-coding region in client; Bedrock isn't in every region.
- Massive prompts (you pay per input token).
- No retries on throttling — Bedrock returns `ThrottlingException` under load.

**Docs.**
- https://docs.aws.amazon.com/bedrock/latest/userguide/what-is-bedrock.html
- https://docs.aws.amazon.com/bedrock/latest/userguide/conversation-inference.html
- https://docs.aws.amazon.com/bedrock/latest/userguide/model-ids.html

---

## Comparison table: S3 vs RDS vs DynamoDB

| Dimension | **S3** | **RDS (Postgres)** | **DynamoDB** |
|---|---|---|---|
| Data shape | Files (any) | Tables, rows, columns | Items (key + JSON-ish) |
| Best for | Documents, model weights, images, static site | Relational data, complex SQL, pgvector | Lookups by key at scale, sessions, leaderboards |
| Access pattern | Read/write by key (URL) | SQL `SELECT … JOIN …` | `GetItem`, `Query`, `Scan` |
| Latency | 10s–100s of ms | 1–10 ms | < 10 ms |
| Throughput | Effectively unlimited | Bound by instance class | Auto-scales to ~millions of req/s |
| Schema | None | Strict | Flexible per item |
| Joins | No | Yes | No |
| Transactions | Single object | Full ACID | Per-item / limited cross-item |
| Pricing | $/GB/month + $ per request | $/hour for instance + $/GB storage | $/request (on-demand) or $/WCU/RCU |
| Athena's use | Raw docs + frontend | Vector store + relational metadata | Chat history + sessions |

**Rule of thumb.** Files → S3. SQL → RDS. Key-value at scale → DynamoDB.

---

## Athena architecture cheat sheet (one page)

```
                  ┌──────────────────────────── VPC athena-vpc ────────────────────────────┐
                  │                                                                        │
[User browser] ──>│ S3 athena-web (static HTML/JS chat UI)                                 │
       │          │                                                                        │
       │ HTTPS    │ Public Subnet                                                          │
       └─────────>│ EC2 athena-api-server (FastAPI)                                        │
                  │      │   IAM: athena-ec2-role                                          │
                  │      │                                                                 │
                  │      ├──> Bedrock                                                      │
                  │      │       Titan Embeddings V2 (1024-dim)                            │
                  │      │       Claude 3.5 Sonnet  (answer generation)                    │
                  │      │                                                                 │
                  │      ├──> S3 athena-docs (PDF/MD/JSON corpus)                          │
                  │      │                                                                 │
                  │      ├──> DynamoDB athena-chat-history (session_id, timestamp)         │
                  │      │                                                                 │
                  │      └──> Private Subnets                                              │
                  │              RDS athena-pg (Postgres 16 + pgvector)                    │
                  │                                                                        │
                  │      [Stretch] SageMaker endpoint (custom embed / reranker)            │
                  └────────────────────────────────────────────────────────────────────────┘
```

### Request flow (question → answer)

1. **Browser** loads `index.html` from `athena-web` S3 bucket.
2. User types a question; JS POSTs to `http://<EC2-public-dns>/ask`.
3. **EC2 FastAPI** receives the question.
4. Backend calls **Bedrock Titan** → embeds the question → 1024-float vector.
5. Backend runs `SELECT chunk, source FROM documents ORDER BY embedding <-> $1 LIMIT 5;` on **RDS pgvector** → top-5 paragraphs.
6. Backend calls **Bedrock Claude** with system prompt + retrieved paragraphs + user question.
7. Claude returns answer; backend writes turn to **DynamoDB athena-chat-history**.
8. Response returned to browser; UI renders answer with source citations linking back to **S3 athena-docs**.

### Service-to-permission map

| Service | What it does for Athena | IAM permission needed by EC2 |
|---|---|---|
| S3 `athena-docs` | Raw corpus | `s3:GetObject`, `s3:ListBucket` |
| S3 `athena-web` | Frontend | (none — public bucket) |
| RDS `athena-pg` | Vector store | Network access via SG, DB user/password |
| DynamoDB `athena-chat-history` | Conversation log | `dynamodb:PutItem`, `dynamodb:Query` |
| Bedrock Titan + Claude | Embeddings + generation | `bedrock:InvokeModel` on both model ARNs |

### Region & naming reference

- **Region:** `us-east-1` everywhere.
- **Naming prefix:** `athena-` everywhere.
- **Bedrock model IDs:**
  - Embeddings: `amazon.titan-embed-text-v2:0`
  - Generation: `anthropic.claude-3-5-sonnet-20241022-v2:0`
- **VPC CIDR:** `10.0.0.0/16`
  - Public:  `10.0.1.0/24` (us-east-1a)
  - Private: `10.0.2.0/24` (us-east-1a), `10.0.3.0/24` (us-east-1b)
- **Security groups:** `athena-api-sg` (HTTP 80 ←0.0.0.0/0, SSH 22 ← my IP), `athena-db-sg` (5432 ← athena-api-sg)

Keep this page near your keyboard during Session 2.
