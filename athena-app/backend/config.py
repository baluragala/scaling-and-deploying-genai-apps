"""
Central config loader. Reads from environment variables (via .env in dev).
Importing this module triggers `load_dotenv()` so every other module sees the
same values.
"""
import os
from dotenv import load_dotenv

load_dotenv()  # no-op if .env is missing (e.g. on EC2 with systemd env vars)

AWS_REGION       = os.getenv("AWS_REGION", "us-east-1")

DOCS_BUCKET      = os.environ.get("DOCS_BUCKET")
WEB_BUCKET       = os.environ.get("WEB_BUCKET")

PGHOST           = os.environ.get("PGHOST")
PGPORT           = int(os.getenv("PGPORT", "5432"))
PGUSER           = os.environ.get("PGUSER", "athena_admin")
PGDATABASE       = os.environ.get("PGDATABASE", "athena")
PGPASSWORD       = os.environ.get("PGPASSWORD")

DDB_TABLE        = os.getenv("DDB_TABLE", "athena-chat-history")

EMBED_MODEL      = os.getenv("EMBED_MODEL", "amazon.titan-embed-text-v2:0")
CHAT_MODEL       = os.getenv("CHAT_MODEL",
                             "anthropic.claude-3-5-sonnet-20241022-v2:0")

API_HOST         = os.getenv("API_HOST", "0.0.0.0")
API_PORT         = int(os.getenv("API_PORT", "8000"))
ALLOWED_ORIGINS  = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "*").split(",")]


def require(*names: str) -> None:
    """Fail fast if a required env var is missing. Call from scripts."""
    missing = [n for n in names if not globals().get(n)]
    if missing:
        raise RuntimeError(
            f"Missing required env vars: {', '.join(missing)}. "
            "Copy .env.example to .env and fill it in."
        )
