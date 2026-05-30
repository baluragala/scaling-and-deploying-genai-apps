# Session 1 — Cloud Building Blocks for Athena

> **The story so far:** Northwind Logistics employees burn hours searching HR policies, IT runbooks, and product docs. We're going to build **Athena**, an internal AI Knowledge Assistant they can ask in plain English. Today we learn the cloud pieces we'll need. Next session we wire them into the live app.

---

## Prerequisites

- **AWS account** with billing enabled and Free Tier eligible (an account < 12 months old). If yours is older, you'll still complete the workshop but a few resources cost cents-per-hour.
- **Browser** (Chrome / Edge / Firefox) — we work entirely in the AWS Console today.
- **Region (FIXED for both sessions):** **US East (N. Virginia) — `us-east-1`**. Pick this from the top-right region selector before you do *anything*. If you create resources in another region, you won't see them later.
- **Naming convention (FIXED):** every resource we make starts with `athena-`. This makes cleanup trivial — anything that doesn't start with `athena-` we leave alone.
- **A credit card on the AWS account.** Free Tier still requires one. We will explicitly call out anything that may cost money with ⚠️.
- **A text editor** (VS Code, Sublime, Notepad++) to keep notes of the IDs / ARNs / endpoints you create. Make a `athena-notes.txt` now.

---

## 0. Welcome, Live Demo, and Cloud 101 (20 min)

### 0.1 What we're building (5 min)

> **Demo:** instructor opens the finished Athena app, types *"How many vacation days do new hires get?"* and the app replies with a cited answer pulled from a sample HR PDF.

That answer didn't come from a model that "knows" Northwind. It came from a pattern called **RAG — Retrieval-Augmented Generation**:

1. Employee asks a question.
2. The app turns the question into a vector (an "embedding") and searches our document store for the most similar paragraphs.
3. Those paragraphs + the question are stuffed into a prompt and sent to a large language model (LLM).
4. The LLM writes a natural-language answer grounded in our docs.

Every box in the diagram below is one AWS service we're going to meet today.

```
   [Browser] ──> [S3 static site] ──> [EC2 backend API] ──┬──> [Bedrock: embeddings + LLM]
                                                          ├──> [RDS Postgres + pgvector]   (semantic search)
                                                          ├──> [DynamoDB]                  (chat history)
                                                          └──> [S3 docs bucket]            (raw PDFs)
                                                  (all inside a [VPC], talking via [IAM] roles)
```

### 0.2 What "cloud" actually means (5 min)

- **Old way:** buy a physical server, plug it into a rack, hope the disk doesn't die.
- **Cloud way:** AWS owns warehouses full of servers. You rent slices by the second through a web Console or API. When you don't need it, you turn it off and the bill stops.
- **Three superpowers this unlocks for Gen AI:**
  1. **Elasticity** — go from one user to a million without buying hardware.
  2. **Managed services** — AWS runs the database / model / network for you so you focus on the app.
  3. **Pay-per-use** — a prototype costs cents; the same architecture scales to enterprise without rewriting.

### 0.3 Console tour (5 min)

1. Go to `https://console.aws.amazon.com/` and sign in.
2. **Top-right:** confirm region says **`N. Virginia`**. If not, switch.
3. **Top-left "Services" menu:** every service we use today is in here. Pin the favorites by clicking the ☆ next to: IAM, VPC, S3, EC2, RDS, DynamoDB, SageMaker, Bedrock.
4. **Top search bar:** the fastest way around — type `s3`, hit enter.

### 0.4 Safety & cost guardrails (5 min)

⚠️ **This is the most important slide of the day.** A forgotten EC2 instance or RDS database can quietly burn $30–$100/month.

1. **Set a billing alarm:**
   - Search `Billing` → **Billing preferences** → tick **Receive Free Tier usage alerts** and **Receive billing alerts**.
   - Search `CloudWatch` → **Alarms** → **Create alarm** → **Select metric** → **Billing** → **Total Estimated Charge** → currency USD → next → threshold **Greater than 5** → next → create SNS topic → email yourself.
   - [screenshot placeholder: billing alarm at $5]
2. **Never share access keys.** We'll use the Console + IAM roles in this workshop. Don't paste keys into Slack or Git.
3. **End-of-session cleanup is mandatory.** Each section has a cleanup checklist. We do a master cleanup at the end of Session 2.

> *Right now Athena has no identity, no network, and nothing to store anything in. Let's give it an identity first.*

---

## 1. IAM — Identity & Access Management (18 min)

### WHY

In a cloud account, *everything* needs permission to talk to everything else. Before Athena can have an EC2 server read from S3, *something* has to grant that permission. **IAM** is AWS's permission system.

**Analogy:** IAM is the office key-card system. Every door (S3 bucket, database, model) has a lock. Every employee (or robot) carries a badge that lists which doors they may open.

**Why first?** If we create resources before IAM, we'll keep coming back to fix permissions. Identity first = fewer headaches.

### HOW

Three concepts, learn them once:

- **User** — a human (you) with a password to log in.
- **Role** — a badge assumed by a service (an EC2 instance, a Lambda function). Roles are how services prove who they are.
- **Policy** — a JSON document that says "allowed to do X on resource Y." Attach policies to users or roles.

Two things we'll create today: (a) a daily-use IAM user so we stop using the root account; (b) an EC2 role Athena's backend will wear in Session 2.

```
   [You] ── logs in as ──> [IAM user: athena-admin]
                                  │
                                  └── creates ──> [IAM role: athena-ec2-role]
                                                         │
                                                         └── attaches ──> [policy: S3 + Bedrock + DynamoDB read/write]
```

### WHAT

#### 1.1 Stop using the root account

⚠️ The very first account you made with your email is the **root** account. It can delete everything. Use it only for billing.

1. Search **IAM** in the top bar → open IAM console.
2. Left nav → **Users** → **Create user**.
3. User name: `athena-admin`. Tick **Provide user access to the AWS Management Console**.
4. Choose **I want to create an IAM user**. Auto-generate password. Tick **Users must create a new password at next sign-in**. Next.
5. **Set permissions** → **Attach policies directly** → search `AdministratorAccess` → tick it → Next → **Create user**.
6. On the success screen, **download the .csv** (sign-in URL + password). Sign out of root. Sign back in using the new URL as `athena-admin`.
7. [screenshot placeholder: IAM user created with sign-in URL]

> From now on you are using `athena-admin`, not root.

#### 1.2 Add MFA to athena-admin

1. IAM → Users → `athena-admin` → **Security credentials** tab → **Assign MFA device**.
2. Device name `athena-admin-phone` → **Authenticator app** → next.
3. Open your phone authenticator (Google Authenticator, Authy, 1Password). Scan the QR code. Enter two consecutive codes → **Add MFA**.
4. [screenshot placeholder: MFA enabled badge]

#### 1.3 Create the EC2 role Athena will wear

Athena's backend EC2 server will call Bedrock, read S3, write DynamoDB. We bundle those permissions into a **role**.

1. IAM → **Roles** → **Create role**.
2. Trusted entity type: **AWS service**. Use case: **EC2**. Next.
3. **Add permissions** — for now attach: `AmazonS3ReadOnlyAccess`, `AmazonBedrockFullAccess`, `AmazonDynamoDBFullAccess`. (Session 2 we'll tighten these.) Next.
4. Role name: `athena-ec2-role`. Description: `Role worn by Athena backend EC2 instance`. Create role.
5. [screenshot placeholder: athena-ec2-role created]

#### 1.4 Read one custom policy so JSON doesn't scare you

IAM → Policies → Create policy → **JSON** tab → paste:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "AllowAthenaDocsRead",
      "Effect": "Allow",
      "Action": ["s3:GetObject", "s3:ListBucket"],
      "Resource": [
        "arn:aws:s3:::athena-docs-REPLACE-ME",
        "arn:aws:s3:::athena-docs-REPLACE-ME/*"
      ]
    }
  ]
}
```

Read it line by line: `Effect: Allow` + `Action: s3:GetObject` + `Resource: this specific bucket`. That's the whole language. We'll save this for Session 2 — click **Cancel**, no need to create it yet.

### Scaling note
IAM scales for free — millions of users, roles, and policies per account. The pattern that matters at scale is **least privilege**: every role gets *only* the permissions it needs. We start broad today, tighten in Session 2.

### How Athena will use this in Session 2
Our EC2 backend will assume `athena-ec2-role` to call Bedrock and S3 without ever holding a password.

### Cleanup checklist (do at end of Session 2, not now)
- Delete `athena-ec2-role` and any custom policy you created.
- Keep `athena-admin` if you want to keep using AWS.

---

## 2. VPC — Virtual Private Cloud (22 min)

### WHY

Right now Athena has no network. If we put a database on the public internet, the entire planet can poke at it. We want our database **private** and only reachable from Athena's backend. **VPC** is the private network AWS gives every account.

**Analogy:** a VPC is a fenced corporate campus. Some buildings (subnets) face the street with a front door (public subnet, internet gateway). Other buildings sit behind the fence with no street access (private subnet — the database lives here). Security guards (security groups) check badges at every door.

### HOW

```
              ┌──────────────────────── VPC 10.0.0.0/16 ────────────────────────┐
              │                                                                 │
   Internet ──┼──> [Internet Gateway] ── [Public Subnet 10.0.1.0/24, AZ-a]      │
              │                                  │                              │
              │                                  └── [EC2 backend, Bastion]     │
              │                                                                 │
              │                          [Private Subnet 10.0.2.0/24, AZ-a]     │
              │                                  └── [RDS primary]              │
              │                          [Private Subnet 10.0.3.0/24, AZ-b]     │
              │                                  └── [RDS standby (HA later)]   │
              └─────────────────────────────────────────────────────────────────┘
```

Key terms:

- **CIDR block** — the range of private IPs the VPC owns. `10.0.0.0/16` = 65,536 addresses. Plenty.
- **Subnet** — a slice of the VPC tied to one **Availability Zone** (a physical data center).
- **Availability Zone (AZ)** — `us-east-1a`, `us-east-1b`, ... Independent data centers within the region. Putting things in 2 AZs is how you survive a fire in one of them.
- **Internet Gateway (IGW)** — a doorway the VPC opens to the public internet.
- **Route table** — a map: "to reach 0.0.0.0/0 (the world), go via the IGW." A subnet is "public" only if its route table sends 0.0.0.0/0 to an IGW.
- **Security Group (SG)** — a stateful firewall around an instance. "Allow SSH on port 22 from my laptop IP." Deny-by-default.

### WHAT

#### 2.1 Use the VPC wizard

⚠️ The default VPC AWS gave you works, but we'll build our own so you see the parts.

1. Search **VPC** → **Your VPCs** → **Create VPC**.
2. Resources to create: **VPC and more** (this runs the wizard that builds subnets/IGW/route tables in one shot).
3. Name auto-generation: `athena`.
4. IPv4 CIDR: `10.0.0.0/16`. IPv6: none.
5. Number of AZs: **2**. Public subnets: **1**. Private subnets: **2**. NAT gateways: **None** (saves money; we don't need outbound internet from private subnets today). VPC endpoints: **None**.
6. Click **Create VPC**. Wait ~30 seconds. You should see a green checkmark for VPC, 3 subnets, 1 IGW, route tables.
7. [screenshot placeholder: VPC resource map showing 1 public + 2 private subnets]

#### 2.2 Inspect what the wizard created

1. **Your VPCs** → click `athena-vpc` → confirm CIDR `10.0.0.0/16`.
2. **Subnets** (left nav) → you should see `athena-subnet-public1-us-east-1a`, `athena-subnet-private1-us-east-1a`, `athena-subnet-private2-us-east-1b`. Click the public one → confirm **Auto-assign public IPv4: Yes**.
3. **Internet Gateways** → confirm `athena-igw` is attached to `athena-vpc`.
4. **Route tables** → click `athena-rtb-public` → **Routes** tab → confirm there's a route `0.0.0.0/0 → athena-igw`.

#### 2.3 Create a security group we'll use later

1. VPC → **Security groups** → **Create security group**.
2. Name: `athena-api-sg`. Description: `Allows HTTP from anyone, SSH from my IP`. VPC: `athena-vpc`.
3. **Inbound rules** → add two:
   - Type: `HTTP`, Source: `Anywhere-IPv4` (0.0.0.0/0).
   - Type: `SSH`, Source: `My IP` (AWS auto-fills your current IP). ⚠️ Never use `Anywhere` for SSH.
4. Leave outbound rules as the default (allow all). Create.
5. [screenshot placeholder: athena-api-sg with 2 inbound rules]

Make a second SG for the DB so it only accepts traffic from the API:

1. Create security group → name `athena-db-sg`, VPC `athena-vpc`.
2. **Inbound** → Type `PostgreSQL` (port 5432), Source: pick **the `athena-api-sg`** (start typing to find it). This means: *only servers wearing the API SG can reach the DB.* No public access. Ever.
3. Create.

### Scaling note
A VPC supports millions of instances; you almost never outgrow one. What changes at scale is layering: production accounts add NAT gateways for private outbound traffic, VPC endpoints to reach AWS services without traversing the internet, and multi-region VPC peering for global failover.

### How Athena will use this in Session 2
The backend EC2 lives in the public subnet (so users can reach it). RDS lives in the private subnets (so nobody but EC2 can reach it). The two security groups enforce that boundary.

### Cleanup checklist (at end of Session 2)
- Delete `athena-db-sg`, then `athena-api-sg`.
- Delete the VPC (this also removes subnets, IGW, route tables in one shot).

---

## 3. S3 — Simple Storage Service (13 min)

### WHY

Athena has documents — PDFs, Markdown, Word — that need a home. We also need a place to host the static HTML/CSS/JS of the frontend. **S3** is AWS's object store: virtually unlimited disk space, accessed by URL.

**Analogy:** S3 is Dropbox for your applications. You put files ("objects") in folders ("buckets"). Each object gets a URL.

### HOW

- **Bucket** — top-level container, globally unique name (no two AWS accounts can have the same bucket name).
- **Object** — a file plus metadata. Size: 0 bytes to 5 TB.
- **Key** — the path inside the bucket: `policies/hr/vacation.pdf`.
- **Storage classes** — Standard (hot), Standard-IA (warm), Glacier (cold). We use Standard.
- **Versioning, lifecycle, encryption** — all turned on with a click.

```
   [Athena bucket: athena-docs-<account-id>]
        ├── policies/hr/vacation.pdf
        ├── runbooks/it/vpn-setup.md
        └── products/sku-1234.json

   [Athena bucket: athena-web-<account-id>]
        ├── index.html
        ├── chat.js
        └── styles.css
```

### WHAT

#### 3.1 Make the docs bucket

⚠️ S3 names are global. We append your AWS account ID to keep it unique. Find your account ID in the top-right of the Console → click your name → 12-digit number.

1. Search **S3** → **Create bucket**.
2. Bucket name: `athena-docs-<your-12-digit-account-id>` (lowercase, no spaces).
3. Region: **US East (N. Virginia)**.
4. Block all public access: **ON** (default). The docs are private.
5. Bucket versioning: **Enable** (so accidentally deleting `vacation.pdf` doesn't lose it).
6. Default encryption: leave **SSE-S3** on. Create bucket.
7. [screenshot placeholder: athena-docs bucket created]

#### 3.2 Upload a sample document

1. Open `athena-docs-...` → **Upload** → **Add files** → pick any PDF on your laptop (or save the snippet below as `vacation.txt`):

   ```
   Northwind Logistics — Time Off Policy
   New hires accrue 15 vacation days in their first year, increasing to 20 after year two.
   Sick leave is unlimited subject to manager approval.
   ```

2. Upload → confirm it appears in the object list. Click it → note the **Object URL** (it's a 403 if you click it — bucket is private, that's correct).

#### 3.3 Make the website bucket

1. Create bucket → name `athena-web-<account-id>` → region us-east-1.
2. **Untick** "Block all public access" → confirm the scary checkbox. ⚠️ This bucket *is* public (it's the website).
3. Create.
4. Open it → **Properties** tab → scroll to **Static website hosting** → **Edit** → **Enable** → Index document `index.html` → Save.
5. **Permissions** tab → **Bucket policy** → **Edit** → paste (replace bucket name):

   ```json
   {
     "Version": "2012-10-17",
     "Statement": [{
       "Sid": "PublicReadGetObject",
       "Effect": "Allow",
       "Principal": "*",
       "Action": "s3:GetObject",
       "Resource": "arn:aws:s3:::athena-web-<account-id>/*"
     }]
   }
   ```

   Save. The bucket now serves any file inside it to the world.

6. Upload a one-line `index.html`:

   ```html
   <!doctype html><html><body><h1>Hello from Athena's S3 site</h1></body></html>
   ```

7. **Properties** → copy the **Bucket website endpoint** (e.g. `http://athena-web-...s3-website-us-east-1.amazonaws.com`) → paste in your browser → see your Hello.
8. [screenshot placeholder: Hello from Athena's S3 site loaded in browser]

### Scaling note
S3 scales without you touching it. 11 nines of durability, virtually unlimited storage, $0.023/GB/month for Standard. At scale, you add Lifecycle Policies (auto-move old files to Glacier) and CloudFront (CDN in front of the website bucket).

### How Athena will use this in Session 2
`athena-docs-*` will store HR/IT/product PDFs we feed into the RAG pipeline. `athena-web-*` will serve the chat frontend.

### Cleanup checklist (at end of Session 2)
- Empty both buckets (Console → Empty), then **Delete**.

---

## 4. EC2 — Elastic Compute Cloud (18 min)

### WHY

Athena needs a server somewhere running its backend code — receiving questions, calling Bedrock, querying the database. **EC2** is "rent a Linux machine by the hour."

**Analogy:** EC2 is a laptop in AWS's data center. You pick the CPU/RAM (instance type), the OS (Amazon Machine Image), and AWS boots it up in 60 seconds.

### HOW

- **Instance** — the rented virtual machine.
- **Instance type** — size: `t3.micro` (1 vCPU, 1 GB RAM, Free Tier), `t3.medium` (2 vCPU, 4 GB), `c5.4xlarge` (16 vCPU). Pick by workload.
- **AMI** — the disk image. Amazon Linux 2023 is AWS's default.
- **Key pair** — an SSH keypair AWS generates; you keep the private half (`.pem` file) to log in.
- **Security group** — see VPC section. The firewall for this instance.
- **IAM instance profile** — the role the instance wears (we made `athena-ec2-role` already).
- **User data** — a shell script that runs once on first boot. Great for installing packages.

```
   [EC2 instance: athena-api-server]
        ├── IAM role: athena-ec2-role  (talks to Bedrock, S3, DynamoDB)
        ├── SG:        athena-api-sg   (HTTP 80 open, SSH 22 from me)
        ├── Subnet:    athena-subnet-public1
        └── AMI:       Amazon Linux 2023
```

### WHAT

#### 4.1 Launch the instance

1. Search **EC2** → **Launch instance**.
2. Name: `athena-api-server`.
3. AMI: **Amazon Linux 2023**, x86_64.
4. Instance type: **t3.micro** (Free Tier eligible — green checkmark).
5. **Key pair** → **Create new key pair**. Name `athena-key`. Type RSA, format `.pem` (Mac/Linux) or `.ppk` (Windows PuTTY). **Download it.** You only get one chance. Stash it in `~/.ssh/athena-key.pem`.

   On Mac/Linux: `chmod 400 ~/.ssh/athena-key.pem` (locks it so SSH will accept it).

6. **Network settings** → **Edit** → VPC `athena-vpc`, Subnet `athena-subnet-public1-us-east-1a`, Auto-assign public IP **Enable**. Firewall: **Select existing security group** → `athena-api-sg`.
7. **Advanced details** → scroll to **IAM instance profile** → pick `athena-ec2-role`.
8. **User data** (very bottom) — paste:

   ```bash
   #!/bin/bash
   dnf update -y
   dnf install -y python3.11 python3.11-pip git
   echo "Athena server ready" > /var/log/athena-init.log
   ```

9. **Launch instance**. Wait until **Status check** says 2/2 ✅ (~2 min).
10. [screenshot placeholder: athena-api-server running 2/2 checks]

#### 4.2 SSH in and look around

1. Select the instance → top-right **Connect** → **SSH client** tab → copy the example command.
2. From your terminal:

   ```bash
   ssh -i ~/.ssh/athena-key.pem ec2-user@<public-dns-name>
   ```

3. Once in: `cat /var/log/athena-init.log` → should print `Athena server ready`. `python3.11 --version`.
4. Sanity-check the IAM role works (no keys configured!):

   ```bash
   sudo dnf install -y awscli
   aws s3 ls
   ```

   You should see your buckets. That's the IAM role doing its job — no credentials in sight.

5. `exit` to leave.

#### 4.3 ⚠️ Stop the instance to save money

A `t3.micro` is free *for 750 hours/month* in your first year. To make sure you don't go over:

1. EC2 → Instances → select `athena-api-server` → **Instance state** → **Stop instance**.
2. Stopped instances cost $0 for compute. (You still pay ~pennies/month for the disk.)

### Scaling note
One EC2 instance doesn't scale. Three patterns do:
- **Auto Scaling Groups** add/remove instances based on CPU or queue depth.
- **Load Balancers** (ALB) distribute traffic across many instances.
- **Spot instances** are 70–90% cheaper than on-demand — perfect for batch embedding jobs.

### How Athena will use this in Session 2
We'll start this same instance, deploy the FastAPI backend (clone repo + run uvicorn), and point the frontend at its public DNS name.

### Cleanup checklist (at end of Session 2)
- EC2 → Instances → **Terminate** (not Stop) `athena-api-server`. Terminate = permanent.
- EC2 → Key pairs → delete `athena-key`. Delete the local `.pem` too.

---

## 5. RDS — Relational Database Service (13 min)

### WHY

Athena's RAG pipeline needs to do **semantic search**: "find the 5 paragraphs in our corpus most similar to this question." That means storing **vector embeddings** and finding nearest neighbors. **PostgreSQL** + the **pgvector** extension does this beautifully. **RDS** is "managed PostgreSQL" — AWS runs the database, you just use it.

**Analogy:** RDS is Postgres-as-a-service. Backups, patches, replicas — AWS handles them. You SQL, they ops.

### HOW

- **DB engine** — Postgres / MySQL / MariaDB / etc. We pick Postgres for pgvector.
- **DB instance class** — `db.t3.micro` (free tier), `db.t3.medium`, `db.r6g.xlarge`. Same idea as EC2 sizes.
- **Multi-AZ** — a synchronous standby replica in another AZ. Off today (costs ×2). On in prod.
- **Subnet group** — RDS needs subnets in ≥2 AZs (we already have 2 private ones).
- **Parameter group** — DB config; we use defaults.
- **Snapshot** — backup. Automatic daily, retained 7 days by default.

```
   [RDS: athena-pg]
        ├── Engine:        PostgreSQL 16
        ├── Subnets:       athena-subnet-private1, athena-subnet-private2
        ├── Security group: athena-db-sg  (only athena-api-sg can connect)
        └── Multi-AZ:       Off (cost saver for workshop)
```

### WHAT

#### 5.1 Create a DB subnet group

1. Search **RDS** → left nav **Subnet groups** → **Create DB subnet group**.
2. Name `athena-db-subnets`, description `Athena DB private subnets`, VPC `athena-vpc`.
3. Availability zones: tick `us-east-1a` and `us-east-1b`. Subnets: tick the two **private** subnets only.
4. Create.

#### 5.2 Create the database

⚠️ A running RDS instance costs even when idle — even the t3.micro burns through Free Tier. Stop it when you're done today.

1. RDS → **Databases** → **Create database**.
2. **Standard create**. Engine: **PostgreSQL**, version 16.x (latest minor).
3. Templates: **Free tier**.
4. DB instance identifier: `athena-pg`.
5. Master username: `athena_admin`. Master password: pick something strong, copy to your notes file. ⚠️ You cannot recover this — only reset.
6. Instance config: `db.t3.micro`.
7. Storage: 20 GB gp3. Tick **Enable storage autoscaling** (max 100 GB).
8. **Connectivity:**
   - VPC: `athena-vpc`
   - DB subnet group: `athena-db-subnets`
   - Public access: **No** (this is why we built the private subnets)
   - VPC security group: **Choose existing** → `athena-db-sg`
   - Availability zone: us-east-1a
9. **Additional configuration:** Initial database name: `athena`. Backup retention: 1 day (cheaper for workshop).
10. **Create database.** It takes 5–10 min. While it provisions, continue to DynamoDB.
11. [screenshot placeholder: athena-pg status = Available, endpoint visible]

#### 5.3 Note the endpoint

When it shows **Available**, click `athena-pg` → **Connectivity & security** → copy the **Endpoint** (looks like `athena-pg.cxyz.us-east-1.rds.amazonaws.com`). Paste in your notes file. You'll use it to connect from EC2 in Session 2.

### Scaling note
RDS scales vertically (resize instance) and horizontally with **read replicas** (up to 15 read-only copies for query traffic). For "I need 100,000 writes/sec" you graduate to **Aurora**, AWS's cloud-native Postgres that auto-scales storage to 128 TB.

### How Athena will use this in Session 2
We'll connect from EC2, `CREATE EXTENSION vector;`, build a `documents(id, chunk text, embedding vector(1024))` table, ingest embeddings of Northwind's docs, and run nearest-neighbor queries at retrieval time.

### Cleanup checklist (at end of Session 2)
- RDS → Databases → `athena-pg` → **Actions → Delete**.
- ⚠️ When asked, **untick** "Create final snapshot" and **tick** the acknowledgement. Otherwise you keep paying for the snapshot.

---

## 6. DynamoDB (12 min)

### WHY

Athena needs to remember a conversation: who asked what, when, and what answer was returned. Chat history is a perfect fit for **DynamoDB** — fast key-value reads with no schema rigidity. RDS would also work, but DynamoDB scales to massive write rates with zero ops.

**Analogy:** DynamoDB is a giant, infinitely-scaling Python `dict`. You write a record by key, read it by key, in milliseconds, at any scale.

### HOW

- **Table** — top-level container.
- **Partition key** (required) — the field DynamoDB uses to shard data. For chat: `session_id`.
- **Sort key** (optional) — secondary ordering within a partition. For chat: `timestamp`. Together (`session_id`, `timestamp`) uniquely identifies a message.
- **Capacity mode** — **On-demand** (pay per request, no planning) or **Provisioned** (pre-reserved capacity). On-demand for unpredictable workshop traffic.
- **Item** — a row. Each item is JSON-ish, can have different fields.

```
   [Table: athena-chat-history]
        Partition key: session_id  (string)
        Sort key:      timestamp   (number, epoch ms)
        Item: { session_id, timestamp, user_id, question, answer, sources }
```

### WHAT

#### 6.1 Create the table

1. Search **DynamoDB** → **Create table**.
2. Table name: `athena-chat-history`.
3. Partition key: `session_id` (String).
4. Sort key: `timestamp` (Number).
5. Table settings: **Customize settings**.
6. Capacity mode: **On-demand**. (Free tier covers 25 GB storage + 25 WCU/RCU forever, but on-demand is simpler to reason about.)
7. Leave encryption, TTL, deletion protection at defaults.
8. **Create table.** Ready in ~10 seconds.
9. [screenshot placeholder: athena-chat-history table Active]

#### 6.2 Put / get an item by hand

1. Open `athena-chat-history` → **Explore table items** → **Create item**.
2. Click **JSON view** (top right), toggle **Insert "value" structure** off, paste:

   ```json
   {
     "session_id": "s-demo-001",
     "timestamp": 1717000000000,
     "user_id": "u-alice",
     "question": "How many vacation days?",
     "answer": "15 in year one, 20 after year two.",
     "sources": ["s3://athena-docs/vacation.txt"]
   }
   ```

3. Create item.
4. **Scan** the table — you see your item.
5. Try **Query**: partition key value `s-demo-001` → run → your item comes back.

### Scaling note
DynamoDB scales to **tens of millions of requests per second** with single-digit-ms latency, with zero ops on your part. The only choice that matters at scale: pick a partition key with high cardinality so writes spread evenly.

### How Athena will use this in Session 2
Every Q&A turn writes a row; the chat UI reads recent rows by `session_id` to show conversation history.

### Cleanup checklist (at end of Session 2)
- DynamoDB → Tables → select `athena-chat-history` → **Delete**.

---

## 7. SageMaker (concept-first, 11 min)

### WHY

Bedrock gives us hosted foundation models out of the box. But sometimes you need a **custom** model: a smaller open-source embedding model that's cheaper, or a reranker fine-tuned on your domain. **SageMaker** is AWS's "train, tune, and host any ML model" service. We won't build a model today; we'll learn the mental model so we can drop one in as Athena's stretch goal.

**Analogy:** Bedrock = ordering a steak at the restaurant. SageMaker = renting a fully-stocked kitchen and a sous-chef.

### HOW

Three main capabilities:

- **SageMaker Studio** — Jupyter-style IDE for notebooks, training jobs.
- **Training jobs** — point at code + data, AWS spins up GPUs, runs training, saves the model to S3, tears the GPUs down.
- **Endpoints** — host a trained model behind an HTTPS URL. Caller sends JSON, gets predictions back. Auto-scales like EC2 ASG.

```
   [Your notebook] ──> [Training job on GPU] ──> [model.tar.gz in S3]
                                                       │
                                                       └──> [SageMaker Endpoint] ──> [your app calls it]
```

### WHAT

⚠️ SageMaker Studio costs money the moment you launch a session — **don't** start a Studio domain in this workshop unless your instructor says so. We just look.

1. Search **SageMaker AI** → land on the home page.
2. Left nav → **Studio** → see the "Set up for single user" / "Set up for organization" wizard. **Do not click setup today.** Just note it exists.
3. Left nav → **Inference** → **Models / Endpoints**. Empty for now. This is where a deployed reranker would appear.
4. Left nav → **JumpStart** → browse the model catalogue. Click a model (e.g. **all-MiniLM-L6-v2** sentence embedder). See the **Deploy** button → don't click → note the instance recommendation (e.g. `ml.t2.medium`).
5. [screenshot placeholder: SageMaker JumpStart catalogue]

### Scaling note
SageMaker Endpoints support **auto-scaling** by invocations-per-minute. For batch inference (re-embed 1M docs), use **Batch Transform** jobs — they pay for GPU only while running. **Multi-model endpoints** let you host hundreds of models on one instance.

### How Athena will use this in Session 2 (stretch)
We optionally deploy `all-MiniLM-L6-v2` as a SageMaker endpoint for cheaper embeddings (and/or a reranker model that re-orders pgvector results before prompting Claude).

### Cleanup checklist (at end of Session 2)
- If you deployed an endpoint: SageMaker → Inference → Endpoints → **Delete**. (Endpoints run 24/7 until deleted — easy to forget!)

---

## 8. Bedrock (15 min)

### WHY

This is the heart of Athena. **Bedrock** is AWS's hosted catalogue of foundation models: Anthropic's Claude, Meta's Llama, Amazon's Titan, Mistral, Cohere. One API, many models. We use it for **embeddings** (Titan) and **answer generation** (Claude).

**Analogy:** Bedrock is the Netflix of foundation models — pay per use, swap titles, no infrastructure to manage.

### HOW

- **Model access request** — per-account opt-in for each model. Free, but the first time may take seconds to hours.
- **Foundation model APIs** — `InvokeModel` (synchronous, single response) and `Converse` (multi-turn chat with tool use).
- **Embeddings API** — same `InvokeModel`, different model ID.
- **Knowledge Bases for Bedrock** — managed RAG (S3 → Bedrock indexes it → answers). We're building this ourselves to learn, but in production you'd consider it.
- **Bedrock Agents** — orchestrate multi-step LLM workflows. Out of scope today.

```
   [Your code] ──> bedrock-runtime.InvokeModel(modelId="amazon.titan-embed-text-v2:0", body=text)
                       └──> returns 1024-float vector

   [Your code] ──> bedrock-runtime.Converse(modelId="anthropic.claude-3-5-sonnet-...", messages=[...])
                       └──> returns natural-language answer
```

### WHAT

#### 8.1 Request model access

⚠️ Bedrock charges per token (in + out). Pricing is in tiny fractions of a cent, but a runaway loop can rack up dollars. Set a Bedrock-specific budget in AWS Budgets if worried.

1. Search **Bedrock** → if first visit, accept the welcome modal.
2. Left nav → **Model access** → **Modify model access** (or "Enable specific models").
3. Tick **Amazon → Titan Text Embeddings V2** and **Anthropic → Claude 3.5 Sonnet**. (Anthropic models require a short use-case form — say "internal knowledge assistant prototype.")
4. Submit. Most accounts get instant approval; some wait ≤24h.
5. [screenshot placeholder: Model access page showing both rows as "Access granted"]

#### 8.2 Test embeddings in the Playground

1. Bedrock → **Playgrounds → Text**.
2. Select model: **Amazon → Titan Text Embeddings V2**.
3. Enter text: `How many vacation days do new hires get?`
4. Run. You get back JSON with a 1024-length `embedding` array. That's what we'll store in pgvector.

#### 8.3 Test Claude in chat

1. Bedrock → **Playgrounds → Chat**.
2. Model: **Anthropic Claude 3.5 Sonnet**.
3. Prompt: "You are Athena, an HR assistant. Answer in 2 sentences. New hires get 15 vacation days the first year, 20 after year two. Q: How many vacation days do new hires get?"
4. Send. Confirm a sensible 2-sentence answer. This is Athena's "generation" step — minus the document retrieval, which comes from pgvector.

#### 8.4 The same call in code (preview only, run in Session 2)

```python
import boto3, json

br = boto3.client("bedrock-runtime", region_name="us-east-1")

# Embeddings
emb = br.invoke_model(
    modelId="amazon.titan-embed-text-v2:0",
    body=json.dumps({"inputText": "How many vacation days do new hires get?"}),
)
vector = json.loads(emb["body"].read())["embedding"]  # length 1024

# Generation via Converse API
resp = br.converse(
    modelId="anthropic.claude-3-5-sonnet-20241022-v2:0",
    messages=[{"role": "user", "content": [{"text": "Hello Athena"}]}],
    inferenceConfig={"maxTokens": 200, "temperature": 0.2},
)
print(resp["output"]["message"]["content"][0]["text"])
```

### Scaling note
Bedrock auto-scales for you — no instance management. For predictable high traffic, **Provisioned Throughput** reserves capacity at a lower per-token rate. For multi-tenant SaaS, **cross-region inference** (`us.anthropic.claude-...`) routes to the least-loaded region transparently.

### How Athena will use this in Session 2
Every document chunk is embedded by Titan and stored in pgvector. Every user question is embedded the same way, top-K nearest paragraphs are pulled, and Claude is asked to compose a cited answer.

### Cleanup checklist (at end of Session 2)
- Bedrock has no resources to delete. Optionally revoke model access in the Model Access page.

---

## 9. Recap & Preview of Session 2 (8 min)

### The Athena architecture diagram (now complete)

```
              ┌─────────────────────────────── VPC athena-vpc 10.0.0.0/16 ────────────────────────────────┐
              │                                                                                          │
   [Browser]──┼──> [S3 athena-web]                                                                       │
              │                                                                                          │
              │   [Internet]──>[IGW]──>[Public subnet 10.0.1.0/24]                                       │
              │                              │                                                           │
              │                              [EC2 athena-api-server]──(IAM athena-ec2-role)              │
              │                                    │      │      │       │                              │
              │                                    │      │      │       └──> [Bedrock Titan + Claude]   │
              │                                    │      │      └──> [S3 athena-docs]                   │
              │                                    │      └──> [DynamoDB athena-chat-history]            │
              │                                    │                                                     │
              │                              [Private subnets 10.0.2.0/24 + 10.0.3.0/24]                 │
              │                                    └──> [RDS athena-pg + pgvector]                       │
              │                                                                                          │
              └──────────────────────────────────────────────────────────────────────────────────────────┘
              (Stretch: [SageMaker endpoint] for custom embedding/reranker)
```

### What we did today

- Identity-first (IAM): `athena-admin` user, `athena-ec2-role`.
- Network (VPC): one public + two private subnets, two security groups.
- Storage (S3): docs bucket + website bucket.
- Compute (EC2): backend instance launched, stopped.
- Databases (RDS, DynamoDB): Postgres + key-value table.
- ML (SageMaker concept, Bedrock hands-on): models available.

### What's next session

1. Re-start the EC2 instance.
2. Connect from EC2 to RDS (the SG rule we set is what makes this work).
3. Run pgvector setup SQL, ingest sample docs through Titan embeddings.
4. Deploy FastAPI backend that orchestrates retrieve → augment → generate.
5. Wire the S3-hosted frontend to call the backend.
6. End-to-end test, then master cleanup.

### End-of-session-1 checklist before you close the tab

- [ ] EC2 `athena-api-server` is **Stopped** (not Terminated).
- [ ] RDS `athena-pg` exists and is **Available** (or stop it: Actions → Stop temporarily; RDS will auto-start after 7 days).
- [ ] No SageMaker Studio or Endpoint is running.
- [ ] Billing alarm at $5 is **In alarm? No** (or wherever it ought to be).
- [ ] Your `athena-notes.txt` has: account ID, RDS endpoint, master password, EC2 public DNS, both bucket names.

See you in Session 2. 🚀
