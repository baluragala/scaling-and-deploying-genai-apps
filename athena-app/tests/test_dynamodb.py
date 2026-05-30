"""DynamoDB put/query roundtrip."""
import time

import boto3

from backend import config


def test_put_and_query_roundtrip():
    t = boto3.resource("dynamodb", region_name=config.AWS_REGION).Table(config.DDB_TABLE)
    sid = f"s-test-{int(time.time())}"
    ts  = int(time.time() * 1000)

    t.put_item(Item={
        "session_id": sid,
        "timestamp":  ts,
        "question":   "test?",
        "answer":     "yes",
        "sources":    ["unit-test"],
    })

    resp = t.query(
        KeyConditionExpression="session_id = :s",
        ExpressionAttributeValues={":s": sid},
    )
    items = resp["Items"]
    assert len(items) == 1
    assert items[0]["answer"] == "yes"
    assert items[0]["sources"] == ["unit-test"]

    # cleanup
    t.delete_item(Key={"session_id": sid, "timestamp": ts})
