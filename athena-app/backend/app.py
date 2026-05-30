"""
HTTP entrypoint. FastAPI app exposing /ask, /history, /health.

Run locally:   uvicorn backend.app:app --host 0.0.0.0 --port 8000
Run on EC2:    handled by infra/athena.service (systemd)
"""
import logging
from typing import List

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from backend import config, rag

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)

app = FastAPI(title="Athena", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.ALLOWED_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)


class AskRequest(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=64)
    question:   str = Field(..., min_length=1, max_length=2000)


class AskResponse(BaseModel):
    session_id: str
    answer:     str
    sources:    List[str]


@app.get("/health")
def health():
    return {"status": "ok", "model": config.CHAT_MODEL}


@app.post("/ask", response_model=AskResponse)
def ask(req: AskRequest):
    return rag.answer(req.session_id, req.question)


@app.get("/history")
def history(session_id: str, limit: int = 50):
    return {"session_id": session_id, "items": rag.history(session_id, limit)}
