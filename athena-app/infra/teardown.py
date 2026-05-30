"""
Tear down every AWS resource provision.py created, in safe reverse order.

  python infra/teardown.py \\
         --access-key AKIA... --secret-key wJ... [--region us-east-1] [--yes]

Reads infra/state.json (created by provision.py). After a successful teardown
the state file is removed. Any "already gone" errors are tolerated so
partial states can be cleaned up by re-running.

Order (reverse of create, to satisfy dependencies):
  1.  EC2 instance     terminate + wait
  2.  RDS DB instance  delete (skip final snapshot) + wait
  3.  DB subnet group  delete
  4.  DynamoDB table   delete
  5.  S3 buckets       empty (incl. all versions) + delete
  6.  Security groups  remove cross-ref rule, then delete
  7.  Route table      disassociate + delete
  8.  Subnets          delete
  9.  IGW              detach + delete
  10. VPC              delete
  11. Key pair         delete
  12. Instance profile remove role + delete
  13. IAM role         delete inline policy + delete role
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

from botocore.exceptions import ClientError

sys.path.insert(0, str(Path(__file__).parent))
from _aws import (  # noqa: E402
    info, ok, warn, err, step,
    load_state, save_state, clear_state, make_session,
    is_not_found, safe_call,
)


def teardown_ec2(session, res):
    if "instance_id" not in res:
        return
    ec2 = session.client("ec2")
    with step(f"EC2  terminate {res['instance_id']}"):
        try:
            ec2.terminate_instances(InstanceIds=[res["instance_id"]])
            info("waiting for full termination (≤2 min)…")
            ec2.get_waiter("instance_terminated").wait(InstanceIds=[res["instance_id"]])
            ok("terminated")
        except ClientError as e:
            if is_not_found(e):
                info("already gone")
            else:
                raise
    res.pop("instance_id", None)
    res.pop("instance_public_dns", None)
    res.pop("instance_public_ip", None)


def teardown_rds(session, res):
    if "rds_id" not in res:
        return
    rds = session.client("rds")
    with step(f"RDS  delete {res['rds_id']}"):
        try:
            rds.delete_db_instance(
                DBInstanceIdentifier=res["rds_id"],
                SkipFinalSnapshot=True,
                DeleteAutomatedBackups=True,
            )
            info("waiting for full deletion (5–10 min)…")
            rds.get_waiter("db_instance_deleted").wait(
                DBInstanceIdentifier=res["rds_id"],
                WaiterConfig={"Delay": 15, "MaxAttempts": 80},
            )
            ok("deleted")
        except ClientError as e:
            if is_not_found(e):
                info("already gone")
            else:
                raise
    res.pop("rds_id", None)
    res.pop("rds_endpoint", None)
    res.pop("rds_port", None)

    if "db_subnet_group_name" in res:
        with step(f"RDS subnet group  delete {res['db_subnet_group_name']}"):
            safe_call("subnet group deleted",
                      rds.delete_db_subnet_group,
                      DBSubnetGroupName=res["db_subnet_group_name"])
        res.pop("db_subnet_group_name", None)


def teardown_dynamo(session, res):
    if "ddb_table_name" not in res:
        return
    ddb = session.client("dynamodb")
    with step(f"DynamoDB  delete {res['ddb_table_name']}"):
        try:
            ddb.delete_table(TableName=res["ddb_table_name"])
            ddb.get_waiter("table_not_exists").wait(TableName=res["ddb_table_name"])
            ok("deleted")
        except ClientError as e:
            if is_not_found(e):
                info("already gone")
            else:
                raise
    res.pop("ddb_table_name", None)


def _empty_bucket(session, bucket: str) -> None:
    """Delete every object + every version of every object."""
    s3 = session.resource("s3")
    b  = s3.Bucket(bucket)
    try:
        b.object_versions.delete()    # works even on un-versioned buckets
        b.objects.delete()
    except ClientError as e:
        if not is_not_found(e):
            raise


def teardown_s3(session, res):
    s3 = session.client("s3")
    for key in ("docs_bucket", "web_bucket"):
        bucket = res.get(key)
        if not bucket:
            continue
        with step(f"S3  empty + delete {bucket}"):
            try:
                _empty_bucket(session, bucket)
                s3.delete_bucket(Bucket=bucket)
                ok("deleted")
            except ClientError as e:
                if is_not_found(e):
                    info("already gone")
                else:
                    raise
        res.pop(key, None)
    res.pop("web_url", None)


def teardown_vpc(session, res):
    ec2 = session.client("ec2")

    # 1. Strip the cross-reference rule first so SGs can be deleted independently.
    if "db_sg_id" in res and "api_sg_id" in res:
        with step("SG  remove cross-reference rule"):
            try:
                ec2.revoke_security_group_ingress(
                    GroupId=res["db_sg_id"],
                    IpPermissions=[{
                        "IpProtocol": "tcp", "FromPort": 5432, "ToPort": 5432,
                        "UserIdGroupPairs": [{"GroupId": res["api_sg_id"]}],
                    }],
                )
                ok("revoked")
            except ClientError as e:
                if is_not_found(e) or e.response["Error"]["Code"] == "InvalidPermission.NotFound":
                    info("not present")
                else:
                    raise

    # 2. Delete SGs.
    for key, label in (("db_sg_id", "athena-db-sg"), ("api_sg_id", "athena-api-sg")):
        sg = res.get(key)
        if not sg:
            continue
        with step(f"SG  delete {label} ({sg})"):
            safe_call(f"{label} deleted", ec2.delete_security_group, GroupId=sg)
        res.pop(key, None)

    # 3. Route table — disassociate and delete (skip if it's the main RT).
    if "public_rt_assoc_id" in res:
        with step("Route table  disassociate"):
            safe_call("disassociated", ec2.disassociate_route_table,
                      AssociationId=res["public_rt_assoc_id"])
        res.pop("public_rt_assoc_id", None)
    if "public_rt_id" in res:
        with step(f"Route table  delete {res['public_rt_id']}"):
            safe_call("deleted", ec2.delete_route_table, RouteTableId=res["public_rt_id"])
        res.pop("public_rt_id", None)

    # 4. Subnets.
    for key in ("public_subnet_id", "private_subnet_1_id", "private_subnet_2_id"):
        sn = res.get(key)
        if not sn:
            continue
        with step(f"Subnet  delete {sn}"):
            safe_call("deleted", ec2.delete_subnet, SubnetId=sn)
        res.pop(key, None)

    # 5. IGW — detach then delete.
    if "igw_id" in res and "vpc_id" in res:
        with step(f"IGW  detach + delete {res['igw_id']}"):
            try:
                ec2.detach_internet_gateway(InternetGatewayId=res["igw_id"], VpcId=res["vpc_id"])
            except ClientError as e:
                if not (is_not_found(e) or "not attached" in str(e).lower()):
                    raise
            safe_call("deleted", ec2.delete_internet_gateway, InternetGatewayId=res["igw_id"])
        res.pop("igw_id", None)

    # 6. VPC.
    if "vpc_id" in res:
        with step(f"VPC  delete {res['vpc_id']}"):
            safe_call("deleted", ec2.delete_vpc, VpcId=res["vpc_id"])
        res.pop("vpc_id", None)


def teardown_keypair(session, res):
    if "key_pair_name" not in res:
        return
    ec2 = session.client("ec2")
    with step(f"Key pair  delete {res['key_pair_name']}"):
        safe_call("deleted", ec2.delete_key_pair, KeyName=res["key_pair_name"])
    # Leave the local .pem alone — user may want to keep it. They can delete manually.
    if "key_path" in res and Path(res["key_path"]).exists():
        info(f"local key file remains at {res['key_path']}; delete manually if you like")
    res.pop("key_pair_name", None)


def teardown_iam(session, res):
    iam = session.client("iam")

    if "iam_instance_profile_name" in res and "iam_role_name" in res:
        with step(f"Instance profile  remove role + delete {res['iam_instance_profile_name']}"):
            try:
                iam.remove_role_from_instance_profile(
                    InstanceProfileName=res["iam_instance_profile_name"],
                    RoleName=res["iam_role_name"],
                )
            except ClientError as e:
                if not is_not_found(e):
                    pass
            safe_call("instance profile deleted",
                      iam.delete_instance_profile,
                      InstanceProfileName=res["iam_instance_profile_name"])
        res.pop("iam_instance_profile_name", None)

    if "iam_role_name" in res:
        with step(f"IAM role  delete {res['iam_role_name']}"):
            try:
                iam.delete_role_policy(
                    RoleName=res["iam_role_name"],
                    PolicyName=res.get("iam_policy_name", "athena-ec2-inline-policy"),
                )
            except ClientError as e:
                if not is_not_found(e):
                    pass
            safe_call("role deleted", iam.delete_role, RoleName=res["iam_role_name"])
        res.pop("iam_role_name", None)
        res.pop("iam_role_arn", None)
        res.pop("iam_policy_name", None)


# ───────────────────────── main ─────────────────────────

def parse_args():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--access-key", default=os.environ.get("AWS_ACCESS_KEY_ID"))
    p.add_argument("--secret-key", default=os.environ.get("AWS_SECRET_ACCESS_KEY"))
    p.add_argument("--region", default=None,
                   help="Override region (default: read from state.json)")
    p.add_argument("--yes", action="store_true",
                   help="Skip the confirmation prompt")
    return p.parse_args()


def main():
    args = parse_args()
    if not args.access_key or not args.secret_key:
        err("--access-key and --secret-key required (or AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY)")
        sys.exit(2)

    state = load_state()
    res   = state.get("resources", {})
    region = args.region or state.get("region")
    if not region:
        err("Cannot find region. Pass --region or restore infra/state.json.")
        sys.exit(2)
    if not res:
        warn("state.json has no tracked resources. Nothing to do.")
        return

    session = make_session(args.access_key, args.secret_key, region)
    try:
        ident = session.client("sts").get_caller_identity()
    except ClientError as e:
        err(f"credentials rejected by STS: {e}")
        sys.exit(2)

    if state.get("account_id") and ident["Account"] != state["account_id"]:
        err(f"Credentials are for account {ident['Account']} but state.json was "
            f"written by account {state['account_id']}. Refusing to proceed.")
        sys.exit(2)

    print(f"\nTeardown plan ({len(res)} tracked resources) in {region}:")
    for k, v in res.items():
        print(f"  - {k:30}  {v}")
    print(f"\nCaller: {ident['Arn']}")
    if not args.yes:
        try:
            confirm = input("\nType 'delete' to proceed: ").strip()
            if confirm != "delete":
                print("Aborted.")
                sys.exit(1)
        except KeyboardInterrupt:
            print("\nAborted.")
            sys.exit(1)

    try:
        teardown_ec2(session, res);     save_state(state)
        teardown_rds(session, res);     save_state(state)
        teardown_dynamo(session, res);  save_state(state)
        teardown_s3(session, res);      save_state(state)
        teardown_vpc(session, res);     save_state(state)
        teardown_keypair(session, res); save_state(state)
        teardown_iam(session, res);     save_state(state)
    except ClientError as e:
        err(str(e))
        err("Partial state remains in infra/state.json. Re-run teardown.py to retry.")
        sys.exit(1)

    if not res:
        clear_state()
        ok("\nAll tracked resources deleted; infra/state.json removed.")
    else:
        warn(f"\n{len(res)} resources remain in state.json:")
        for k, v in res.items():
            warn(f"  - {k}: {v}")
        warn("Re-run teardown.py to retry, or inspect the resources in the AWS Console.")


if __name__ == "__main__":
    main()
