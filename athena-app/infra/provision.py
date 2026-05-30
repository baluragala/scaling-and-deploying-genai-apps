"""
Provision every AWS resource Athena needs, from a blank account.

  python infra/provision.py \\
         --access-key AKIA...     --secret-key wJalrXUt... \\
         [--region us-east-1]     [--my-ip 1.2.3.4]            \\
         [--bucket-suffix 1234]   [--db-password mypw]         \\
         [--key-output ./athena-key.pem]                       \\
         [--no-wait-for-rds]

Credentials can also come from env vars:  AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY.

What this creates (all tagged Project=Athena):

  IAM   athena-ec2-role + inline least-privilege policy + instance profile
  VPC   athena-vpc 10.0.0.0/16  +  IGW  +  1 public + 2 private subnets
        route table → IGW  +  athena-api-sg + athena-db-sg
  S3    athena-docs-<suffix>  (private)
        athena-web-<suffix>   (public, static-website hosted)
  EC2   athena-key  (.pem written to --key-output, mode 0600)
        athena-api-server  t3.micro Amazon Linux 2023 in the public subnet
  RDS   athena-pg  Postgres 16 db.t3.micro in the private subnets
  DDB   athena-chat-history  (on-demand, PK session_id S, SK timestamp N)

State for every resource ID is written to infra/state.json so teardown.py
knows exactly what to remove. Re-running provision.py is safe — it skips
anything already in the state file.

Bedrock model access cannot be fully automated (Anthropic requires a manual
use-case form). The script prints the URL and verifies access at the end
with a real test invocation.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import secrets
import stat
import sys
import time
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

# Ensure `_aws` resolves when run as `python infra/provision.py` from repo root
sys.path.insert(0, str(Path(__file__).parent))
from _aws import (  # noqa: E402
    TAG_SET, detect_public_ip, info, ok, warn, err, step,
    load_state, save_state, make_session, is_already_exists, wait_until,
)

# ───────────────────────── constants ─────────────────────────

VPC_CIDR              = "10.0.0.0/16"
PUBLIC_SUBNET_CIDR    = "10.0.1.0/24"
PRIVATE_SUBNET_1_CIDR = "10.0.2.0/24"
PRIVATE_SUBNET_2_CIDR = "10.0.3.0/24"

INSTANCE_TYPE         = "t3.micro"
DB_INSTANCE_CLASS     = "db.t3.micro"
DB_ENGINE_VERSION     = "16.3"
DB_NAME               = "athena"
DB_USER               = "athena_admin"
DB_STORAGE_GB         = 20

DDB_TABLE             = "athena-chat-history"

# Tag-as-list (for resources that take TagSpecifications) and tag-as-dict (for S3 / IAM tags arg).
EC2_TAG_SPEC = lambda kind, name: [{   # noqa: E731
    "ResourceType": kind,
    "Tags": TAG_SET + [{"Key": "Name", "Value": name}],
}]

USER_DATA = """#!/bin/bash
set -e
dnf update -y
dnf install -y python3.11 python3.11-pip git postgresql15 rsync
echo "athena-api-server initialized $(date -u)" > /var/log/athena-init.log
"""

# ───────────────────────── IAM ─────────────────────────

IAM_ROLE_NAME          = "athena-ec2-role"
IAM_PROFILE_NAME       = "athena-ec2-profile"
IAM_POLICY_NAME        = "athena-ec2-inline-policy"
TRUST_POLICY = {
    "Version": "2012-10-17",
    "Statement": [{
        "Effect": "Allow",
        "Principal": {"Service": "ec2.amazonaws.com"},
        "Action": "sts:AssumeRole",
    }],
}


def inline_policy(region: str, account: str, docs_bucket: str) -> dict:
    return {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Sid": "DocsReadOnly",
                "Effect": "Allow",
                "Action": ["s3:GetObject", "s3:ListBucket"],
                "Resource": [
                    f"arn:aws:s3:::{docs_bucket}",
                    f"arn:aws:s3:::{docs_bucket}/*",
                ],
            },
            {
                "Sid": "BedrockInvokeAthenaModels",
                "Effect": "Allow",
                "Action": ["bedrock:InvokeModel"],
                "Resource": [
                    f"arn:aws:bedrock:{region}::foundation-model/amazon.titan-embed-text-v2:0",
                    f"arn:aws:bedrock:{region}::foundation-model/anthropic.claude-3-5-sonnet-20241022-v2:0",
                ],
            },
            {
                "Sid": "DynamoDBChatHistory",
                "Effect": "Allow",
                "Action": ["dynamodb:PutItem", "dynamodb:GetItem", "dynamodb:Query"],
                "Resource": f"arn:aws:dynamodb:{region}:{account}:table/{DDB_TABLE}",
            },
        ],
    }


def provision_iam(session, state, region, account, docs_bucket) -> None:
    iam = session.client("iam")
    res = state["resources"]

    with step("IAM role + instance profile"):
        try:
            iam.create_role(
                RoleName=IAM_ROLE_NAME,
                AssumeRolePolicyDocument=json.dumps(TRUST_POLICY),
                Description="Role worn by the Athena backend EC2 instance",
                Tags=TAG_SET,
            )
            ok(f"role {IAM_ROLE_NAME} created")
        except ClientError as e:
            if not is_already_exists(e):
                raise
            info(f"role {IAM_ROLE_NAME} exists")

        iam.put_role_policy(
            RoleName=IAM_ROLE_NAME,
            PolicyName=IAM_POLICY_NAME,
            PolicyDocument=json.dumps(inline_policy(region, account, docs_bucket)),
        )
        ok(f"inline policy {IAM_POLICY_NAME} applied")

        try:
            iam.create_instance_profile(
                InstanceProfileName=IAM_PROFILE_NAME, Tags=TAG_SET,
            )
            ok(f"instance profile {IAM_PROFILE_NAME} created")
        except ClientError as e:
            if not is_already_exists(e):
                raise
            info(f"instance profile {IAM_PROFILE_NAME} exists")

        profile = iam.get_instance_profile(
            InstanceProfileName=IAM_PROFILE_NAME)["InstanceProfile"]
        attached = [r["RoleName"] for r in profile.get("Roles", [])]
        if IAM_ROLE_NAME in attached:
            info(f"role {IAM_ROLE_NAME} already attached to instance profile")
        else:
            # An instance profile can hold only one role; replace if needed.
            for stale in attached:
                iam.remove_role_from_instance_profile(
                    InstanceProfileName=IAM_PROFILE_NAME, RoleName=stale)
                info(f"removed stale role {stale} from instance profile")
            iam.add_role_to_instance_profile(
                InstanceProfileName=IAM_PROFILE_NAME, RoleName=IAM_ROLE_NAME)
            ok(f"role {IAM_ROLE_NAME} attached to instance profile")

        role_arn = iam.get_role(RoleName=IAM_ROLE_NAME)["Role"]["Arn"]
        res["iam_role_name"]              = IAM_ROLE_NAME
        res["iam_role_arn"]               = role_arn
        res["iam_instance_profile_name"]  = IAM_PROFILE_NAME
        res["iam_policy_name"]            = IAM_POLICY_NAME

        # IAM profile propagation can lag ~10s before EC2 sees it. Pause briefly.
        time.sleep(10)


# ───────────────────────── VPC ─────────────────────────

def _find_tagged(items, name_tag):
    for it in items:
        for t in it.get("Tags", []):
            if t["Key"] == "Name" and t["Value"] == name_tag:
                return it
    return None


def provision_vpc(session, state, my_ip: str) -> None:
    ec2 = session.client("ec2")
    res = state["resources"]

    with step("VPC + subnets + IGW + route table"):
        # VPC
        if "vpc_id" not in res:
            vpc = ec2.create_vpc(
                CidrBlock=VPC_CIDR,
                TagSpecifications=EC2_TAG_SPEC("vpc", "athena-vpc"),
            )["Vpc"]
            res["vpc_id"] = vpc["VpcId"]
            ec2.modify_vpc_attribute(VpcId=vpc["VpcId"], EnableDnsHostnames={"Value": True})
            ec2.modify_vpc_attribute(VpcId=vpc["VpcId"], EnableDnsSupport={"Value": True})
            ok(f"vpc {res['vpc_id']} created")
        else:
            info(f"vpc {res['vpc_id']} (from state)")

        vpc_id = res["vpc_id"]

        # IGW
        if "igw_id" not in res:
            igw = ec2.create_internet_gateway(
                TagSpecifications=EC2_TAG_SPEC("internet-gateway", "athena-igw"),
            )["InternetGateway"]
            res["igw_id"] = igw["InternetGatewayId"]
            ec2.attach_internet_gateway(InternetGatewayId=res["igw_id"], VpcId=vpc_id)
            ok(f"igw {res['igw_id']} attached")
        else:
            info(f"igw {res['igw_id']} (from state)")

        # Subnets
        zones = ec2.describe_availability_zones(
            Filters=[{"Name": "state", "Values": ["available"]}]
        )["AvailabilityZones"]
        az_a = zones[0]["ZoneName"]
        az_b = zones[1]["ZoneName"]

        def _ensure_subnet(key, cidr, az, name, public=False):
            if key in res:
                info(f"{name} {res[key]} (from state)"); return
            sn = ec2.create_subnet(
                VpcId=vpc_id, CidrBlock=cidr, AvailabilityZone=az,
                TagSpecifications=EC2_TAG_SPEC("subnet", name),
            )["Subnet"]
            res[key] = sn["SubnetId"]
            if public:
                ec2.modify_subnet_attribute(
                    SubnetId=sn["SubnetId"],
                    MapPublicIpOnLaunch={"Value": True},
                )
            ok(f"{name} {sn['SubnetId']} created in {az}")

        _ensure_subnet("public_subnet_id",   PUBLIC_SUBNET_CIDR,    az_a, "athena-subnet-public1",  public=True)
        _ensure_subnet("private_subnet_1_id", PRIVATE_SUBNET_1_CIDR, az_a, "athena-subnet-private1", public=False)
        _ensure_subnet("private_subnet_2_id", PRIVATE_SUBNET_2_CIDR, az_b, "athena-subnet-private2", public=False)

        # Public route table
        if "public_rt_id" not in res:
            rt = ec2.create_route_table(
                VpcId=vpc_id,
                TagSpecifications=EC2_TAG_SPEC("route-table", "athena-rtb-public"),
            )["RouteTable"]
            res["public_rt_id"] = rt["RouteTableId"]
            ec2.create_route(
                RouteTableId=rt["RouteTableId"],
                DestinationCidrBlock="0.0.0.0/0",
                GatewayId=res["igw_id"],
            )
            assoc = ec2.associate_route_table(
                RouteTableId=rt["RouteTableId"],
                SubnetId=res["public_subnet_id"],
            )
            res["public_rt_assoc_id"] = assoc["AssociationId"]
            ok(f"public route table {rt['RouteTableId']} → igw")
        else:
            info(f"public route table {res['public_rt_id']} (from state)")

    with step("Security groups"):
        # athena-api-sg
        if "api_sg_id" not in res:
            sg = ec2.create_security_group(
                GroupName="athena-api-sg",
                Description="Athena API backend ingress",
                VpcId=vpc_id,
                TagSpecifications=EC2_TAG_SPEC("security-group", "athena-api-sg"),
            )
            res["api_sg_id"] = sg["GroupId"]
            ec2.authorize_security_group_ingress(
                GroupId=sg["GroupId"],
                IpPermissions=[
                    {"IpProtocol": "tcp", "FromPort": 22,   "ToPort": 22,
                     "IpRanges": [{"CidrIp": f"{my_ip}/32", "Description": "SSH from provisioner IP"}]},
                    {"IpProtocol": "tcp", "FromPort": 80,   "ToPort": 80,
                     "IpRanges": [{"CidrIp": "0.0.0.0/0",   "Description": "HTTP (future ALB)"}]},
                    {"IpProtocol": "tcp", "FromPort": 8000, "ToPort": 8000,
                     "IpRanges": [{"CidrIp": "0.0.0.0/0",   "Description": "FastAPI"}]},
                ],
            )
            ok(f"athena-api-sg {sg['GroupId']} created (SSH from {my_ip}/32)")
        else:
            info(f"athena-api-sg {res['api_sg_id']} (from state)")

        # athena-db-sg
        if "db_sg_id" not in res:
            sg = ec2.create_security_group(
                GroupName="athena-db-sg",
                Description="Athena RDS ingress from API SG only",
                VpcId=vpc_id,
                TagSpecifications=EC2_TAG_SPEC("security-group", "athena-db-sg"),
            )
            res["db_sg_id"] = sg["GroupId"]
            ec2.authorize_security_group_ingress(
                GroupId=sg["GroupId"],
                IpPermissions=[{
                    "IpProtocol": "tcp", "FromPort": 5432, "ToPort": 5432,
                    "UserIdGroupPairs": [{
                        "GroupId": res["api_sg_id"],
                        "Description": "Postgres from athena-api-sg",
                    }],
                }],
            )
            ok(f"athena-db-sg {sg['GroupId']} created (5432 from api-sg)")
        else:
            info(f"athena-db-sg {res['db_sg_id']} (from state)")


# ───────────────────────── S3 ─────────────────────────

def provision_s3(session, state, region, bucket_suffix) -> None:
    s3   = session.client("s3")
    s3r  = session.resource("s3")
    res  = state["resources"]
    docs = f"athena-docs-{bucket_suffix}"
    web  = f"athena-web-{bucket_suffix}"

    def _create(bucket, public):
        try:
            kw = {"Bucket": bucket}
            if region != "us-east-1":
                kw["CreateBucketConfiguration"] = {"LocationConstraint": region}
            s3.create_bucket(**kw)
            ok(f"bucket {bucket} created")
        except ClientError as e:
            if not is_already_exists(e):
                raise
            info(f"bucket {bucket} exists")
        s3.put_bucket_tagging(Bucket=bucket, Tagging={"TagSet": TAG_SET})

        if not public:
            s3.put_public_access_block(
                Bucket=bucket,
                PublicAccessBlockConfiguration={
                    "BlockPublicAcls": True, "IgnorePublicAcls": True,
                    "BlockPublicPolicy": True, "RestrictPublicBuckets": True,
                },
            )
            s3.put_bucket_versioning(Bucket=bucket, VersioningConfiguration={"Status": "Enabled"})
        else:
            s3.put_public_access_block(
                Bucket=bucket,
                PublicAccessBlockConfiguration={
                    "BlockPublicAcls": False, "IgnorePublicAcls": False,
                    "BlockPublicPolicy": False, "RestrictPublicBuckets": False,
                },
            )
            s3.put_bucket_website(
                Bucket=bucket,
                WebsiteConfiguration={
                    "IndexDocument": {"Suffix": "index.html"},
                    "ErrorDocument": {"Key": "index.html"},
                },
            )
            policy = {
                "Version": "2012-10-17",
                "Statement": [{
                    "Sid": "PublicReadGetObject",
                    "Effect": "Allow",
                    "Principal": "*",
                    "Action": "s3:GetObject",
                    "Resource": f"arn:aws:s3:::{bucket}/*",
                }],
            }
            s3.put_bucket_policy(Bucket=bucket, Policy=json.dumps(policy))

    with step(f"S3 buckets ({docs}, {web})"):
        _create(docs, public=False)
        _create(web,  public=True)
        res["docs_bucket"] = docs
        res["web_bucket"]  = web
        res["web_url"]     = f"http://{web}.s3-website-{region}.amazonaws.com"
        ok(f"frontend will live at  {res['web_url']}")


# ───────────────────────── EC2 ─────────────────────────

KEY_PAIR_NAME = "athena-key"


def provision_keypair(session, state, key_output: Path) -> None:
    ec2 = session.client("ec2")
    res = state["resources"]

    with step("EC2 key pair"):
        if "key_pair_name" in res and key_output.exists():
            info(f"key pair {res['key_pair_name']} exists; .pem at {key_output}")
            return
        try:
            kp = ec2.create_key_pair(
                KeyName=KEY_PAIR_NAME, KeyType="rsa", KeyFormat="pem",
                TagSpecifications=EC2_TAG_SPEC("key-pair", KEY_PAIR_NAME),
            )
            key_output.write_text(kp["KeyMaterial"])
            os.chmod(key_output, stat.S_IRUSR | stat.S_IWUSR)  # 0600
            res["key_pair_name"] = KEY_PAIR_NAME
            res["key_path"]      = str(key_output)
            ok(f"key pair created, written to {key_output} (mode 0600)")
        except ClientError as e:
            if not is_already_exists(e):
                raise
            warn(f"key pair {KEY_PAIR_NAME} exists in AWS but no local .pem. "
                 f"Delete it in EC2 → Key Pairs or pass --key-output to a new path.")
            res["key_pair_name"] = KEY_PAIR_NAME


def _latest_al2023_ami(session) -> str:
    ssm = session.client("ssm")
    return ssm.get_parameter(
        Name="/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"
    )["Parameter"]["Value"]


def provision_ec2(session, state) -> None:
    ec2 = session.client("ec2")
    res = state["resources"]

    with step("EC2 instance"):
        if "instance_id" in res:
            info(f"instance {res['instance_id']} (from state)")
            return

        ami = _latest_al2023_ami(session)
        info(f"AMI: {ami}")

        run = ec2.run_instances(
            ImageId=ami,
            InstanceType=INSTANCE_TYPE,
            KeyName=res["key_pair_name"],
            MaxCount=1, MinCount=1,
            UserData=USER_DATA,
            IamInstanceProfile={"Name": res["iam_instance_profile_name"]},
            NetworkInterfaces=[{
                "DeviceIndex": 0,
                "SubnetId": res["public_subnet_id"],
                "Groups": [res["api_sg_id"]],
                "AssociatePublicIpAddress": True,
            }],
            TagSpecifications=EC2_TAG_SPEC("instance", "athena-api-server"),
        )
        iid = run["Instances"][0]["InstanceId"]
        res["instance_id"] = iid
        ok(f"instance {iid} launching")

        info("waiting for instance to be running (≤2 min)…")
        ec2.get_waiter("instance_running").wait(InstanceIds=[iid])

        desc = ec2.describe_instances(InstanceIds=[iid])["Reservations"][0]["Instances"][0]
        res["instance_public_dns"] = desc["PublicDnsName"]
        res["instance_public_ip"]  = desc.get("PublicIpAddress")
        ok(f"instance running at {res['instance_public_dns']}")


# ───────────────────────── RDS ─────────────────────────

DB_SUBNET_GROUP = "athena-db-subnets"
DB_INSTANCE_ID  = "athena-pg"


def provision_rds(session, state, password: str, wait: bool) -> None:
    rds = session.client("rds")
    res = state["resources"]

    with step("RDS Postgres"):
        # DB subnet group
        if "db_subnet_group_name" not in res:
            try:
                rds.create_db_subnet_group(
                    DBSubnetGroupName=DB_SUBNET_GROUP,
                    DBSubnetGroupDescription="Athena private subnets",
                    SubnetIds=[res["private_subnet_1_id"], res["private_subnet_2_id"]],
                    Tags=TAG_SET,
                )
                ok(f"db subnet group {DB_SUBNET_GROUP} created")
            except ClientError as e:
                if not is_already_exists(e):
                    raise
                info(f"db subnet group {DB_SUBNET_GROUP} exists")
            res["db_subnet_group_name"] = DB_SUBNET_GROUP

        # DB instance
        if "rds_id" not in res:
            try:
                rds.create_db_instance(
                    DBInstanceIdentifier=DB_INSTANCE_ID,
                    DBName=DB_NAME,
                    Engine="postgres",
                    EngineVersion=DB_ENGINE_VERSION,
                    DBInstanceClass=DB_INSTANCE_CLASS,
                    AllocatedStorage=DB_STORAGE_GB,
                    StorageType="gp3",
                    MasterUsername=DB_USER,
                    MasterUserPassword=password,
                    VpcSecurityGroupIds=[res["db_sg_id"]],
                    DBSubnetGroupName=DB_SUBNET_GROUP,
                    PubliclyAccessible=False,
                    MultiAZ=False,
                    BackupRetentionPeriod=1,
                    StorageEncrypted=True,
                    DeletionProtection=False,
                    Tags=TAG_SET,
                )
                ok(f"db {DB_INSTANCE_ID} provisioning (5–10 min)")
            except ClientError as e:
                if not is_already_exists(e):
                    raise
                info(f"db {DB_INSTANCE_ID} exists")
            res["rds_id"]    = DB_INSTANCE_ID
            res["db_name"]   = DB_NAME
            res["db_user"]   = DB_USER
        else:
            info(f"db {res['rds_id']} (from state)")

        if wait:
            info("waiting for DB to be available (this is the slow part)…")
            rds.get_waiter("db_instance_available").wait(
                DBInstanceIdentifier=res["rds_id"],
                WaiterConfig={"Delay": 15, "MaxAttempts": 80},  # up to 20 min
            )
            ep = rds.describe_db_instances(DBInstanceIdentifier=res["rds_id"]) \
                    ["DBInstances"][0]["Endpoint"]
            res["rds_endpoint"] = ep["Address"]
            res["rds_port"]     = ep["Port"]
            ok(f"db endpoint  {ep['Address']}:{ep['Port']}")
        else:
            warn("skipped waiting; check RDS console before running ingest")


# ───────────────────────── DynamoDB ─────────────────────────

def provision_dynamo(session, state) -> None:
    ddb = session.client("dynamodb")
    res = state["resources"]

    with step("DynamoDB chat-history table"):
        if "ddb_table_name" in res:
            info(f"table {res['ddb_table_name']} (from state)")
            return
        try:
            ddb.create_table(
                TableName=DDB_TABLE,
                AttributeDefinitions=[
                    {"AttributeName": "session_id", "AttributeType": "S"},
                    {"AttributeName": "timestamp",  "AttributeType": "N"},
                ],
                KeySchema=[
                    {"AttributeName": "session_id", "KeyType": "HASH"},
                    {"AttributeName": "timestamp",  "KeyType": "RANGE"},
                ],
                BillingMode="PAY_PER_REQUEST",
                Tags=TAG_SET,
            )
            ddb.get_waiter("table_exists").wait(TableName=DDB_TABLE)
            ok(f"table {DDB_TABLE} active")
        except ClientError as e:
            if not is_already_exists(e):
                raise
            info(f"table {DDB_TABLE} exists")
        res["ddb_table_name"] = DDB_TABLE


# ───────────────────────── Bedrock check ─────────────────────────

def verify_bedrock(session, region) -> bool:
    with step("Bedrock model access verification"):
        br = session.client("bedrock-runtime", region_name=region)
        try:
            br.invoke_model(
                modelId="amazon.titan-embed-text-v2:0",
                body=json.dumps({"inputText": "ok"}),
            )
            ok("Titan Embeddings v2 reachable")
        except ClientError as e:
            warn(f"Titan v2 NOT reachable: {e.response['Error']['Code']}. "
                 "Go to Bedrock → Model access and enable it.")
            return False

        try:
            br.converse(
                modelId="anthropic.claude-3-5-sonnet-20241022-v2:0",
                messages=[{"role": "user", "content": [{"text": "ok"}]}],
                inferenceConfig={"maxTokens": 5, "temperature": 0},
            )
            ok("Claude 3.5 Sonnet reachable")
        except ClientError as e:
            warn(f"Claude 3.5 Sonnet NOT reachable: {e.response['Error']['Code']}. "
                 f"Enable it at https://{region}.console.aws.amazon.com/bedrock/home?region={region}#/modelaccess")
            return False

        return True


# ───────────────────────── .env writer ─────────────────────────

def write_env_file(state, region, db_password) -> Path:
    """Write the app's .env so `make ingest / run-local` works immediately."""
    res = state["resources"]
    repo_root = Path(__file__).parent.parent
    env_path = repo_root / ".env"

    lines = [
        f"AWS_REGION={region}",
        f"DOCS_BUCKET={res.get('docs_bucket','')}",
        f"WEB_BUCKET={res.get('web_bucket','')}",
        f"PGHOST={res.get('rds_endpoint','SET_AFTER_RDS_READY')}",
        f"PGPORT={res.get('rds_port', 5432)}",
        f"PGUSER={res.get('db_user', DB_USER)}",
        f"PGDATABASE={res.get('db_name', DB_NAME)}",
        f"PGPASSWORD={db_password}",
        f"DDB_TABLE={res.get('ddb_table_name', DDB_TABLE)}",
        "EMBED_MODEL=amazon.titan-embed-text-v2:0",
        "CHAT_MODEL=anthropic.claude-3-5-sonnet-20241022-v2:0",
        "API_HOST=0.0.0.0",
        "API_PORT=8000",
        "ALLOWED_ORIGINS=*",
        f"EC2_HOST={res.get('instance_public_dns','')}",
        "EC2_USER=ec2-user",
        f"EC2_KEY={res.get('key_path','./athena-key.pem')}",
    ]
    env_path.write_text("\n".join(lines) + "\n")
    os.chmod(env_path, stat.S_IRUSR | stat.S_IWUSR)
    ok(f".env written to {env_path}")
    return env_path


# ───────────────────────── main ─────────────────────────

def parse_args():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--access-key", default=os.environ.get("AWS_ACCESS_KEY_ID"),
                   help="AWS access key id (or env AWS_ACCESS_KEY_ID)")
    p.add_argument("--secret-key", default=os.environ.get("AWS_SECRET_ACCESS_KEY"),
                   help="AWS secret access key (or env AWS_SECRET_ACCESS_KEY)")
    p.add_argument("--region", default="us-east-1")
    p.add_argument("--my-ip", default=None,
                   help="Your public IPv4 for SSH ingress (auto-detected if omitted)")
    p.add_argument("--bucket-suffix", default=None,
                   help="Suffix for S3 bucket names (default: AWS account id)")
    p.add_argument("--db-password", default=None,
                   help="Master DB password (default: generated, written to .env)")
    p.add_argument("--key-output", default="./athena-key.pem",
                   help="Local path to write the SSH .pem (mode 0600)")
    p.add_argument("--no-wait-for-rds", action="store_true",
                   help="Don't block waiting for RDS to come up")
    p.add_argument("--yes", action="store_true",
                   help="Skip the confirmation prompt")
    return p.parse_args()


def main():
    args = parse_args()
    if not args.access_key or not args.secret_key:
        err("--access-key and --secret-key required (or set AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY)")
        sys.exit(2)

    state = load_state()
    if state.get("resources"):
        warn(f"infra/state.json already has {len(state['resources'])} resources tracked. "
             "Re-running will skip whatever's there.")

    session = make_session(args.access_key, args.secret_key, args.region)
    sts = session.client("sts")
    try:
        ident = sts.get_caller_identity()
    except ClientError as e:
        err(f"credentials rejected by STS: {e}")
        sys.exit(2)

    account = ident["Account"]
    bucket_suffix = args.bucket_suffix or account
    my_ip   = args.my_ip or detect_public_ip()
    db_pw   = state.get("db_password") or args.db_password or secrets.token_urlsafe(24)

    state["region"]        = args.region
    state["account_id"]    = account
    state["bucket_suffix"] = bucket_suffix
    state["my_ip"]         = my_ip
    state["db_password"]   = db_pw            # NEVER printed; only in state.json + .env

    docs_bucket = f"athena-docs-{bucket_suffix}"

    print(f"\nProvisioning Athena infra for account {account} in {args.region}")
    print(f"  caller            : {ident['Arn']}")
    print(f"  SSH ingress IP    : {my_ip}/32")
    print(f"  docs bucket       : {docs_bucket}")
    print(f"  web  bucket       : athena-web-{bucket_suffix}")
    print(f"  ssh key written to: {args.key_output}")
    print(f"  state file        : infra/state.json")
    if not args.yes:
        try:
            if input("\nProceed? [y/N] ").strip().lower() not in {"y", "yes"}:
                print("Aborted.")
                sys.exit(1)
        except KeyboardInterrupt:
            print("\nAborted.")
            sys.exit(1)

    save_state(state)

    try:
        provision_iam(session, state, args.region, account, docs_bucket); save_state(state)
        provision_vpc(session, state, my_ip);                              save_state(state)
        provision_s3(session, state, args.region, bucket_suffix);          save_state(state)
        provision_keypair(session, state, Path(args.key_output));          save_state(state)
        provision_ec2(session, state);                                     save_state(state)
        provision_rds(session, state, db_pw, wait=not args.no_wait_for_rds); save_state(state)
        provision_dynamo(session, state);                                  save_state(state)
        bedrock_ok = verify_bedrock(session, args.region)
        env_path = write_env_file(state, args.region, db_pw)
    except ClientError as e:
        err(str(e))
        err("Partial state has been saved to infra/state.json. "
            "Re-run provision.py to resume, or run teardown.py to wipe.")
        sys.exit(1)

    res = state["resources"]
    print("\n" + "=" * 72)
    print("  Athena AWS infrastructure provisioned")
    print("=" * 72)
    print(f"  Region            {state['region']}")
    print(f"  Account           {state['account_id']}")
    print(f"  EC2 host          {res.get('instance_public_dns','(pending)')}")
    print(f"  SSH key           {res.get('key_path','(none)')}")
    print(f"  RDS endpoint      {res.get('rds_endpoint','(starting — check RDS console)')}")
    print(f"  Docs bucket       {res.get('docs_bucket')}")
    print(f"  Web bucket / URL  {res.get('web_bucket')}  →  {res.get('web_url')}")
    print(f"  DynamoDB table    {res.get('ddb_table_name')}")
    print(f"  State file        infra/state.json   (needed for teardown!)")
    print(f"  App .env          {env_path}")
    print("=" * 72)
    if not bedrock_ok:
        print("\n⚠️   Bedrock model access NOT verified for both models.")
        print(f"   Enable at: https://{args.region}.console.aws.amazon.com/"
              f"bedrock/home?region={args.region}#/modelaccess")
    print("\nNext steps:")
    print("  1.  make init-db upload-docs ingest")
    print("  2.  make deploy")
    print(f"  3.  make upload-frontend API=http://{res.get('instance_public_dns','<dns>')}:8000")
    print("  4.  open the web bucket URL above\n")


if __name__ == "__main__":
    main()
