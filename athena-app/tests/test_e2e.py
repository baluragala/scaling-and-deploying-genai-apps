"""
End-to-end test against a live API. Set API_URL (default http://localhost:8000).

Expects the corpus to have been ingested (`make upload-docs ingest`).
"""
import os
import time
import uuid

import httpx
import pytest

API_URL = os.getenv("API_URL", "http://localhost:8000")

QUESTIONS = [
    # (question, substring that must appear in answer, expected source filename)
    ("How many vacation days do new hires get?",  "15",   "vacation.md"),
    ("How do I connect to the company VPN?",      "VPN",  "vpn-setup.md"),
    ("What's the standard ground shipping SLA?",  "3",    "shipping.md"),
    ("What should I do on my first day?",         "ID",   "onboarding.md"),
    ("How do I submit an expense report?",        "Portal", "expenses.md"),
]


@pytest.fixture(scope="module")
def client():
    with httpx.Client(base_url=API_URL, timeout=60.0) as c:
        # health check first so we fail fast if the server isn't up
        r = c.get("/health")
        assert r.status_code == 200, f"API not reachable at {API_URL}"
        yield c


def test_health(client):
    r = client.get("/health")
    body = r.json()
    assert body["status"] == "ok"
    assert "model" in body


@pytest.mark.parametrize("question,must_include,expected_source", QUESTIONS)
def test_ask_returns_grounded_answer(client, question, must_include, expected_source):
    session = "s-" + uuid.uuid4().hex[:8]
    r = client.post("/ask", json={"session_id": session, "question": question})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["session_id"] == session
    assert isinstance(data["answer"], str) and len(data["answer"]) > 0
    assert must_include.lower() in data["answer"].lower(), \
        f"answer missing expected substring '{must_include}': {data['answer']!r}"
    assert any(expected_source in s for s in data["sources"]), \
        f"expected {expected_source} in sources, got {data['sources']}"


def test_history_roundtrip(client):
    session = "s-hist-" + uuid.uuid4().hex[:6]
    client.post("/ask", json={"session_id": session, "question": "How many vacation days?"})
    time.sleep(0.2)
    r = client.get("/history", params={"session_id": session})
    assert r.status_code == 200
    items = r.json()["items"]
    assert len(items) >= 1
    assert items[-1]["question"].startswith("How many")
