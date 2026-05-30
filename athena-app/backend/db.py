"""
Postgres connection helpers. Each call to `connect()` returns a fresh
connection with the pgvector type adapter registered, so Python lists of
floats can be passed directly to vector columns.
"""
import psycopg2
from psycopg2.extras import RealDictCursor
from pgvector.psycopg2 import register_vector

from backend import config


def connect(dict_rows: bool = True):
    """Open a connection to RDS. Caller closes."""
    conn = psycopg2.connect(
        host=config.PGHOST,
        port=config.PGPORT,
        user=config.PGUSER,
        dbname=config.PGDATABASE,
        password=config.PGPASSWORD,
        cursor_factory=RealDictCursor if dict_rows else None,
        connect_timeout=10,
    )
    register_vector(conn)
    return conn
