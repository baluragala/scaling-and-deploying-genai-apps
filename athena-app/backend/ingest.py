"""
Ingest: walk every object in the docs bucket, chunk it, embed each chunk with
Titan v2, and bulk-insert into the `documents` table.

Idempotent: TRUNCATEs the table on each run so you can re-ingest after edits.

  python -m backend.ingest          # uses .env / shell env for config
"""
import logging
import re
import sys
from typing import Iterable, List

import boto3
from psycopg2.extras import execute_values

from backend import bedrock, config
from backend.db import connect

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("athena.ingest")

CHUNK_SIZE = 500   # characters per chunk
CHUNK_OVER = 80    # character overlap between consecutive chunks

_s3 = boto3.client("s3", region_name=config.AWS_REGION)


def chunk_text(text: str, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVER) -> List[str]:
    """Naive char-based chunker. Good enough for short workshop docs."""
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return []
    chunks, i = [], 0
    step = max(1, size - overlap)
    while i < len(text):
        chunks.append(text[i : i + size])
        i += step
    return chunks


def list_docs(bucket: str) -> Iterable[str]:
    """Yield every object key in the bucket."""
    paginator = _s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket):
        for obj in page.get("Contents", []):
            yield obj["Key"]


def fetch(bucket: str, key: str) -> str:
    body = _s3.get_object(Bucket=bucket, Key=key)["Body"].read()
    return body.decode("utf-8", "ignore")


def main() -> int:
    config.require("DOCS_BUCKET", "PGHOST", "PGPASSWORD")

    rows = []
    docs_seen = 0
    for key in list_docs(config.DOCS_BUCKET):
        docs_seen += 1
        text = fetch(config.DOCS_BUCKET, key)
        for idx, c in enumerate(chunk_text(text)):
            vec = bedrock.embed(c)
            rows.append((key, idx, c, vec))
            log.info("  embedded %s chunk %d (%d dims)", key, idx, len(vec))

    if not rows:
        log.warning("No documents in s3://%s/. Nothing to ingest.", config.DOCS_BUCKET)
        return 0

    with connect() as conn, conn.cursor() as cur:
        cur.execute("TRUNCATE documents;")
        execute_values(
            cur,
            "INSERT INTO documents "
            "(source_key, chunk_index, chunk_text, embedding) VALUES %s",
            rows,
        )
        conn.commit()

    log.info("Inserted %d chunks from %d files into documents.", len(rows), docs_seen)
    return 0


if __name__ == "__main__":
    sys.exit(main())
