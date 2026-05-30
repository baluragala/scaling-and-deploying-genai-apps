# Security Group rules (workshop reference)

Two SGs, exactly as designed in Session 1 + 2.

## `athena-api-sg` — for the EC2 backend

| Direction | Protocol | Port | Source         | Why |
|-----------|----------|------|----------------|-----|
| Inbound   | TCP      | 22   | `My IP`        | SSH from your laptop only |
| Inbound   | TCP      | 80   | `0.0.0.0/0`    | (Reserved for future ALB) |
| Inbound   | TCP      | 8000 | `0.0.0.0/0`    | FastAPI (workshop only — restrict in prod) |
| Outbound  | All      | All  | `0.0.0.0/0`    | Default — needed for Bedrock, DynamoDB, S3 |

## `athena-db-sg` — for the RDS instance

| Direction | Protocol | Port | Source              | Why |
|-----------|----------|------|---------------------|-----|
| Inbound   | TCP      | 5432 | `athena-api-sg` (SG)| Only the API box can reach Postgres |
| Outbound  | All      | All  | `0.0.0.0/0`         | Default |

⚠️ **Production hardening** (not part of the workshop):
- Replace `0.0.0.0/0` on port 8000 with `athena-alb-sg` (the ALB's own SG).
- Use Session Manager instead of SSH (port 22 closed entirely).
- Add VPC Flow Logs to debug "X can't reach Y" issues.
