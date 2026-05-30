"""
Shared helpers for provision.py / teardown.py.
"""
from __future__ import annotations

import json
import sys
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

import boto3
from botocore.exceptions import ClientError

# All resources get this tag so a stray teardown won't touch anything else.
PROJECT_TAG = {"Key": "Project", "Value": "Athena"}
MANAGED_TAG = {"Key": "ManagedBy", "Value": "athena-app/infra"}
TAG_SET = [PROJECT_TAG, MANAGED_TAG]

STATE_FILE = Path(__file__).parent / "state.json"


def make_session(access_key: str, secret_key: str, region: str) -> boto3.Session:
    """Build a boto3 Session pinned to the given credentials and region."""
    return boto3.Session(
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name=region,
    )


def load_state() -> dict[str, Any]:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    return {"resources": {}}


def save_state(state: dict[str, Any]) -> None:
    STATE_FILE.write_text(json.dumps(state, indent=2, sort_keys=True))


def clear_state() -> None:
    if STATE_FILE.exists():
        STATE_FILE.unlink()


def detect_public_ip() -> str:
    """Auto-detect the caller's public IPv4 for the SSH ingress rule."""
    try:
        with urllib.request.urlopen("https://checkip.amazonaws.com", timeout=5) as r:
            return r.read().decode().strip()
    except Exception as e:
        raise SystemExit(
            f"Could not auto-detect public IP ({e}). "
            "Pass --my-ip <X.X.X.X> explicitly."
        )


# ---------- pretty logging ----------

def info(msg: str) -> None:
    print(f"  • {msg}")


def ok(msg: str) -> None:
    print(f"  ✅  {msg}")


def warn(msg: str) -> None:
    print(f"  ⚠️   {msg}")


def err(msg: str) -> None:
    print(f"  ❌  {msg}", file=sys.stderr)


@contextmanager
def step(title: str) -> Iterator[None]:
    print(f"\n→ {title}")
    yield


# ---------- error tolerance ----------

def is_not_found(e: ClientError) -> bool:
    code = e.response.get("Error", {}).get("Code", "")
    return code in {
        "NoSuchEntity", "NoSuchBucket", "NoSuchKey",
        "InvalidVpcID.NotFound", "InvalidSubnetID.NotFound",
        "InvalidGroup.NotFound", "InvalidKeyPair.NotFound",
        "InvalidInstanceID.NotFound", "InvalidRouteTableID.NotFound",
        "InvalidInternetGatewayID.NotFound", "InvalidParameterValue",
        "ResourceNotFoundException", "DBInstanceNotFound",
        "DBSubnetGroupNotFoundFault", "ResourceNotFoundFault",
    }


def is_already_exists(e: ClientError) -> bool:
    code = e.response.get("Error", {}).get("Code", "")
    return code in {
        "EntityAlreadyExists", "InvalidGroup.Duplicate",
        "InvalidKeyPair.Duplicate", "BucketAlreadyOwnedByYou",
        "BucketAlreadyExists", "ResourceInUseException",
        "DBInstanceAlreadyExists", "DBSubnetGroupAlreadyExists",
    }


def safe_call(label: str, fn, *args, **kwargs):
    """Run a delete-style call, tolerating "already gone" errors."""
    try:
        result = fn(*args, **kwargs)
        ok(label)
        return result
    except ClientError as e:
        if is_not_found(e):
            info(f"{label}: already gone")
            return None
        raise


# ---------- waiters ----------

def wait_until(predicate, *, label: str, timeout: int = 600, interval: int = 5) -> None:
    """Poll until predicate() is truthy or timeout."""
    start = time.time()
    while time.time() - start < timeout:
        try:
            if predicate():
                ok(f"{label}: ready")
                return
        except ClientError as e:
            if not is_not_found(e):
                raise
        time.sleep(interval)
    raise TimeoutError(f"Timed out waiting for: {label}")
