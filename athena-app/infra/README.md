# `infra/` — AWS provisioning & teardown

Two Python scripts spin up (or tear down) every AWS resource Athena needs, in
the right order, idempotently. They never touch anything not tagged
`Project=Athena`, and they keep a state file so teardown knows exactly what to
delete.

```
infra/
├── provision.py          ← creates everything
├── teardown.py           ← reverse of provision.py
├── _aws.py               ← shared helpers (session, tagging, waiters)
├── state.json            ← auto-written by provision.py (DO NOT EDIT)
├── iam-policy.json       ← reference copy of the least-privilege policy
├── schema.sql            ← pgvector schema (applied by scripts/init-db.sh)
├── athena.service        ← systemd unit deployed to EC2
└── security-groups.md    ← human-readable SG rules
```

---

## 1. What gets created

All resources tagged `Project=Athena` + `ManagedBy=athena-app/infra`.

| AWS service | Resource | Notes |
|---|---|---|
| IAM | role `athena-ec2-role` | Trust = `ec2.amazonaws.com` |
| IAM | inline policy `athena-ec2-inline-policy` | Least-privilege, scoped to your bucket + 2 model ARNs + the DDB table |
| IAM | instance profile `athena-ec2-profile` | Wraps the role for EC2 |
| EC2 | VPC `athena-vpc` (10.0.0.0/16) | DNS hostnames + DNS support enabled |
| EC2 | IGW `athena-igw` | Attached to the VPC |
| EC2 | Subnets: public (10.0.1.0/24, AZ-a) + 2 private (10.0.2.0/24 AZ-a, 10.0.3.0/24 AZ-b) | Public has `MapPublicIpOnLaunch=True` |
| EC2 | Route table `athena-rtb-public` | 0.0.0.0/0 → IGW, associated with the public subnet |
| EC2 | Security group `athena-api-sg` | Inbound 22 (from auto-detected `<your-ip>/32`), 80 + 8000 (0.0.0.0/0) |
| EC2 | Security group `athena-db-sg` | Inbound 5432 (source = `athena-api-sg`) |
| EC2 | Key pair `athena-key` | Private half written to `--key-output` (default `./athena-key.pem`, mode 0600) |
| EC2 | Instance `athena-api-server` | `t3.micro`, latest Amazon Linux 2023, in public subnet, with the instance profile |
| RDS | DB subnet group `athena-db-subnets` | The two private subnets |
| RDS | Postgres 16 `athena-pg` (`db.t3.micro`, 20 GB gp3, single-AZ, private) | Encrypted, deletion-protection off |
| DDB | Table `athena-chat-history` | PK `session_id` (S) + SK `timestamp` (N), on-demand |
| S3 | `athena-docs-<suffix>` | Private, versioned, full Block Public Access |
| S3 | `athena-web-<suffix>` | Public, static-website hosting, `public-read` bucket policy |
| **App** | `.env` at the repo root | All endpoints + the generated DB password |

The scripts deliberately **do not** create:

- Bedrock model-access entitlements — Anthropic requires a manual use-case
  form. The script verifies access after provisioning and prints the URL if
  either model is not reachable.
- A NAT Gateway — not needed for the workshop and costs ~$32/mo.
- An ALB, CloudFront, or ACM certs — production hardening, out of scope.

---

## 2. Run it

### One-line setup

```bash
make install                    # installs boto3 etc.
make provision                  # prompts for keys, then runs infra/provision.py
```

Or directly, in case you want the flags:

```bash
./scripts/provision-aws.sh \
    --region us-east-1 \
    --my-ip $(curl -s checkip.amazonaws.com)/32 \
    --bucket-suffix $(aws sts get-caller-identity --query Account --output text) \
    --key-output ~/.ssh/athena-key.pem
```

⚠️ **Time to fully ready: 8–15 minutes** (the RDS DB is the slow part).
Pass `--no-wait-for-rds` to return as soon as EC2 is up; you'll then need to
wait separately before `make ingest`.

⚠️ Credentials options (most → least secure):

1. **Env vars** — `export AWS_ACCESS_KEY_ID=...; export AWS_SECRET_ACCESS_KEY=...`
2. **Prompt** — the wrappers ask if env vars aren't set (secret is read with `-s`).
3. **CLI flags** — `--access-key ... --secret-key ...` (will be in shell history!).

State (including the generated DB password) is written to `infra/state.json`.

### Teardown

```bash
make teardown
```

You'll be asked to type `delete` to confirm. The script:

- Reads `infra/state.json` to know exactly what to delete.
- Verifies the credentials are for the same AWS account that did the provision.
- Tears down in safe reverse order (EC2 → RDS → DDB → S3 → VPC → IAM).
- Tolerates "already gone" errors so partial states can be cleaned up by
  re-running.
- Removes `state.json` only when everything's gone.

---

## 3. Make targets

| Target | What it does |
|---|---|
| `make provision`              | Prompts for keys → runs `infra/provision.py` |
| `make provision-no-wait-rds`  | Same, but doesn't block on RDS coming up |
| `make teardown`               | Reads state.json → safely deletes everything |
| `make state`                  | Pretty-prints `infra/state.json` (minus the password) |

---

## 4. State file shape

`infra/state.json` looks like:

```json
{
  "region": "us-east-1",
  "account_id": "123456789012",
  "bucket_suffix": "123456789012",
  "my_ip": "1.2.3.4",
  "db_password": "<generated>",
  "resources": {
    "iam_role_name":              "athena-ec2-role",
    "iam_role_arn":               "arn:aws:iam::...:role/athena-ec2-role",
    "iam_instance_profile_name":  "athena-ec2-profile",
    "iam_policy_name":            "athena-ec2-inline-policy",
    "vpc_id":                     "vpc-...",
    "igw_id":                     "igw-...",
    "public_subnet_id":           "subnet-...",
    "private_subnet_1_id":        "subnet-...",
    "private_subnet_2_id":        "subnet-...",
    "public_rt_id":               "rtb-...",
    "public_rt_assoc_id":         "rtbassoc-...",
    "api_sg_id":                  "sg-...",
    "db_sg_id":                   "sg-...",
    "key_pair_name":              "athena-key",
    "key_path":                   "./athena-key.pem",
    "instance_id":                "i-...",
    "instance_public_dns":        "ec2-....compute-1.amazonaws.com",
    "docs_bucket":                "athena-docs-123456789012",
    "web_bucket":                 "athena-web-123456789012",
    "web_url":                    "http://athena-web-...s3-website-us-east-1.amazonaws.com",
    "db_subnet_group_name":       "athena-db-subnets",
    "rds_id":                     "athena-pg",
    "rds_endpoint":               "athena-pg....rds.amazonaws.com",
    "rds_port":                   5432,
    "ddb_table_name":             "athena-chat-history"
  }
}
```

⚠️ `state.json` contains a generated master DB password. Add it to `.gitignore`
(already done) and never commit it.

---

## 5. Required IAM permissions for the provisioning user

The user whose access key you pass needs to be allowed to create everything
above. For the workshop, attaching the AWS-managed `AdministratorAccess`
policy is the simplest path. In a tighter setup you'd carve out:

- `iam:Create/Delete/PutRolePolicy/AddRoleToInstanceProfile/...`
- `ec2:RunInstances`, `ec2:Create*`/`Delete*`/`Describe*` for VPC/subnet/SG/IGW/route-table/key-pair
- `ec2:TerminateInstances`
- `s3:CreateBucket`, `PutBucketPolicy`, `PutBucketTagging`, `PutBucketVersioning`,
  `PutPublicAccessBlock`, `PutBucketWebsite`, `Delete*`, `List*`, `Get*`
- `rds:CreateDBInstance`, `Delete*`, `CreateDBSubnetGroup`, `Describe*`
- `dynamodb:CreateTable`, `DeleteTable`, `DescribeTable`
- `bedrock:InvokeModel` (for the verification call)
- `bedrock-runtime:InvokeModel`, `Converse`
- `sts:GetCallerIdentity`
- `ssm:GetParameter` (for the latest AL2023 AMI lookup)

---

## 6. Common scenarios

**Re-run after a partial failure.** Just re-run `make provision`. It reads
`state.json` and skips anything already tracked.

**The script created some things but I want to start over.** Run
`make teardown` (deletes everything in `state.json`), then `make provision`.

**I lost `state.json`.** Manually delete the resources tagged `Project=Athena`
in the AWS Console. Then `make provision` from scratch.

**I want to recreate just the EC2.** Edit `state.json`, remove
`instance_id` / `instance_public_dns`, then `make provision`.

**I want to keep RDS but recreate everything else.** Edit `state.json`, leave
`rds_*` / `db_subnet_group_name` in place, remove others, run `make
teardown` (which will skip what's not in the file) then `make provision`.

---

## 7. Cost while idle

| Resource | Cost while running idle (`us-east-1`, post-Free-Tier) |
|---|---|
| EC2 `t3.micro` | ~$0.0104/h (~$7.50/mo) — **stop the instance** in the console to pay $0 |
| RDS `db.t3.micro` | ~$0.018/h (~$13/mo) for compute + ~$2.30/mo for 20 GB storage |
| DynamoDB on-demand | $0 idle |
| S3 (sample corpus) | < $0.01/mo |
| VPC + SG + IGW + subnets | $0 (no NAT Gateway in this design) |
| Bedrock | $0 idle; only billed per call |

If you'll be idle more than a day, `make teardown` and re-provision later —
the script takes a single command and ~10 minutes.
