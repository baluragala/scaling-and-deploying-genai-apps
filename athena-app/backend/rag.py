"""
The retrieve-augment-generate pipeline.

`answer(question)` is the function the HTTP layer calls. It runs the four
classic RAG steps and returns a structured response.
"""
import logging
import time
from typing import List, Dict

import boto3

from backend import bedrock, config
from backend.db import connect

log = logging.getLogger("athena.rag")

TOP_K        = 4
MAX_TOKENS   = 350
TEMPERATURE  = 0.2

SYSTEM_PROMPT = (
    "You are Athena, Northwind Logistics' internal knowledge assistant. "
    "Answer ONLY using the provided context. "
    "If the answer is not in the context, say you don't know. "
    "Cite sources inline as [1], [2], etc., matching the bracketed numbers "
    "of the context blocks. Keep answers under 4 sentences."
)


def retrieve(question_vec: List[float], k: int = TOP_K) -> List[Dict]:
    """Top-K nearest chunks by cosine distance."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT source_key, chunk_text "
            "FROM documents "
            "ORDER BY embedding <=> %s::vector "
            "LIMIT %s",
            (question_vec, k),
        )
        return cur.fetchall()


def build_prompt(question: str, contexts: List[Dict]) -> str:
    """Format the retrieved chunks into a numbered context block."""
    block = "\n\n".join(
        f"[{i+1}] (source: {c['source_key']})\n{c['chunk_text']}"
        for i, c in enumerate(contexts)
    )
    return f"Context:\n{block}\n\nQuestion: {question}"


_ddb_table = boto3.resource("dynamodb",
                            region_name=config.AWS_REGION).Table(config.DDB_TABLE)


def persist(session_id: str, question: str, answer: str, sources: List[str]) -> None:
    _ddb_table.put_item(Item={
        "session_id": session_id,
        "timestamp":  int(time.time() * 1000),
        "question":   question,
        "answer":     answer,
        "sources":    sources,
    })


def answer(session_id: str, question: str) -> Dict:
    """End-to-end RAG. Returns {answer, sources, session_id}."""
    t0 = time.perf_counter()
    q_vec = bedrock.embed(question)
    t_embed = time.perf_counter()

    contexts = retrieve(q_vec)
    t_retrieve = time.perf_counter()

    prompt = build_prompt(question, contexts)
    text, usage = bedrock.generate(
        SYSTEM_PROMPT, prompt,
        max_tokens=MAX_TOKENS,
        temperature=TEMPERATURE,
    )
    t_gen = time.perf_counter()

    sources = sorted({c["source_key"] for c in contexts})
    persist(session_id, question, text, sources)
    t_end = time.perf_counter()

    log.info(
        "qa session=%s embed=%dms retrieve=%dms generate=%dms persist=%dms "
        "tokens=%s/%s sources=%s",
        session_id,
        int((t_embed - t0) * 1000),
        int((t_retrieve - t_embed) * 1000),
        int((t_gen - t_retrieve) * 1000),
        int((t_end - t_gen) * 1000),
        usage.get("inputTokens"),
        usage.get("outputTokens"),
        sources,
    )

    return {"session_id": session_id, "answer": text, "sources": sources}


def history(session_id: str, limit: int = 50) -> List[Dict]:
    """Recent turns for one session, oldest first."""
    resp = _ddb_table.query(
        KeyConditionExpression="session_id = :s",
        ExpressionAttributeValues={":s": session_id},
        ScanIndexForward=True,
        Limit=limit,
    )
    return resp.get("Items", [])
