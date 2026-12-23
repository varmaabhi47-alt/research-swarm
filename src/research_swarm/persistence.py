"""Durable LangGraph checkpoint storage backed by the project's Supabase Postgres.

The database URL is supplied only by the worker environment (DATABASE_URL).
This module never logs or returns the connection string.
"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from typing import AsyncIterator
from urllib.parse import urlsplit

CHECKPOINT_SCHEMA = "swarm"


def _database_url(value: str | None = None) -> str:
    url = value or os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError(
            "DATABASE_URL is not configured. Add the Supabase connection string "
            "as a server-side GitHub Actions secret."
        )
    parsed = urlsplit(url)
    if parsed.scheme not in {"postgres", "postgresql"} or not parsed.hostname:
        raise ValueError("DATABASE_URL must be a valid PostgreSQL connection URI.")
    return url


@asynccontextmanager
async def open_checkpointer(
    database_url: str | None = None,
) -> AsyncIterator[object]:
    """Open an async Postgres checkpointer and ensure its tables exist.

    Call this inside the worker process and compile the LangGraph with the
    yielded saver. The connection uses a fixed private schema search path.
    """
    url = _database_url(database_url)

    # The LangGraph serializer must reject untrusted msgpack globals.
    os.environ.setdefault("LANGGRAPH_STRICT_MSGPACK", "true")

    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
    from psycopg import AsyncConnection
    from psycopg.rows import dict_row

    async with await AsyncConnection.connect(
        url,
        autocommit=True,
        row_factory=dict_row,
        options=f"-c search_path={CHECKPOINT_SCHEMA}",
    ) as connection:
        checkpointer = AsyncPostgresSaver(connection)
        await checkpointer.setup()
        yield checkpointer
