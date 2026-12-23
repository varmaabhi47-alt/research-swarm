"""LangGraph checkpoint saver backed by Cloudflare D1's SQL API.

Configure CLOUDFLARE_API_TOKEN, CLOUDFLARE_ACCOUNT_ID and D1_DATABASE_ID
as server-side environment variables. No database password is involved.
"""

from __future__ import annotations

import asyncio
import contextvars
import time
from contextlib import contextmanager
import base64
import json
import os
import urllib.error
import urllib.request
from collections.abc import AsyncIterator, Iterator, Sequence
from typing import Any

from langgraph.checkpoint.base import (
    WRITES_IDX_MAP,
    BaseCheckpointSaver,
    CheckpointTuple,
)


def _settings() -> tuple[str, str, str]:
    token = os.getenv("CLOUDFLARE_API_TOKEN")
    account_id = os.getenv("CLOUDFLARE_ACCOUNT_ID")
    database_id = os.getenv("D1_DATABASE_ID")
    missing = [
        name for name, value in (
            ("CLOUDFLARE_API_TOKEN", token),
            ("CLOUDFLARE_ACCOUNT_ID", account_id),
            ("D1_DATABASE_ID", database_id),
        ) if not value
    ]
    if missing:
        raise RuntimeError("Missing required Cloudflare settings: " + ", ".join(missing))
    return token, account_id, database_id


class D1CheckpointSaver(BaseCheckpointSaver):
    """D1 checkpoint saver. Multi-statement writes use D1's atomic batch API."""

    def __init__(
        self,
        token: str | None = None,
        account_id: str | None = None,
        database_id: str | None = None,
        *,
        serde=None,
    ):
        super().__init__(serde=serde)
        env_token, env_account, env_database = _settings() if not all(
            (token, account_id, database_id)
        ) else ("", "", "")
        self.token = token or env_token
        self.account_id = account_id or env_account
        self.database_id = database_id or env_database
        self.endpoint = (
            "https://api.cloudflare.com/client/v4/accounts/"
            f"{self.account_id}/d1/database/{self.database_id}/query"
        )

        self._lease_context = contextvars.ContextVar(
            f"d1_lease_{id(self)}", default=None
        )

    @contextmanager
    def lease_context(self, mission_id: str, worker_id: str, lease_token: str):
        """Require all checkpoint writes to match the current live mission lease."""
        if not mission_id or not worker_id or not lease_token:
            raise ValueError("mission_id, worker_id and lease_token are required")
        token = self._lease_context.set((mission_id, worker_id, lease_token))
        try:
            yield
        finally:
            self._lease_context.reset(token)

    def _lease_guard(self, thread_id: str):
        lease = self._lease_context.get()
        if lease is None:
            return None
        mission_id, worker_id, lease_token = lease
        if mission_id != thread_id:
            raise RuntimeError("Checkpoint thread does not match active mission lease.")
        return (
            "EXISTS (SELECT 1 FROM swarm_missions WHERE mission_id=? "
            "AND status='running' AND lease_owner=? AND lease_token=? "
            "AND lease_expires_at>?)",
            (mission_id, worker_id, lease_token, int(time.time())),
        )

    def _request(self, body: dict[str, Any]) -> list[dict[str, Any]]:
        request = urllib.request.Request(
            self.endpoint,
            data=json.dumps(body).encode(),
            method="POST",
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                payload = json.loads(response.read())
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise RuntimeError("Cloudflare D1 request failed.") from exc
        if not payload.get("success"):
            errors = payload.get("errors", [])
            message = errors[0].get("message", "unknown D1 error") if errors else "unknown D1 error"
            raise RuntimeError(f"Cloudflare D1 query failed: {message}")
        return payload.get("result") or []

    def _query(self, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        results = self._request({"sql": sql, "params": [str(p) for p in params]})
        return results[0].get("results", []) if results else []

    def _query_batch(
        self, statements: Sequence[tuple[str, Sequence[Any]]]
    ) -> list[list[dict[str, Any]]]:
        """Execute statements as one D1 transaction; all changes commit or none do."""
        if not statements:
            return []
        batch = [
            {"sql": sql, "params": [str(value) for value in params]}
            for sql, params in statements
        ]
        results = self._request({"batch": batch})
        if len(results) != len(statements):
            raise RuntimeError("Cloudflare D1 returned an incomplete batch result.")
        return [result.get("results", []) for result in results]

    @staticmethod
    def _blob(value: Any) -> tuple[str, str]:
        kind, data = value
        return kind, base64.b64encode(data).decode("ascii")

    @staticmethod
    def _unblob(kind: str, data: str) -> Any:
        return kind, base64.b64decode(data.encode("ascii"))

    def get_tuple(self, config: dict) -> CheckpointTuple | None:
        configurable = config["configurable"]
        thread_id = configurable["thread_id"]
        checkpoint_ns = configurable.get("checkpoint_ns", "")
        checkpoint_id = configurable.get("checkpoint_id")
        if checkpoint_id:
            rows = self._query(
                "SELECT * FROM swarm_checkpoints WHERE thread_id=? AND checkpoint_ns=? "
                "AND checkpoint_id=? LIMIT 1",
                (thread_id, checkpoint_ns, checkpoint_id),
            )
        else:
            rows = self._query(
                "SELECT * FROM swarm_checkpoints WHERE thread_id=? AND checkpoint_ns=? "
                "ORDER BY checkpoint_id DESC LIMIT 1",
                (thread_id, checkpoint_ns),
            )
        if not rows:
            return None
        row = rows[0]
        writes = self._query(
            "SELECT task_id, channel, type, value FROM swarm_checkpoint_writes "
            "WHERE thread_id=? AND checkpoint_ns=? AND checkpoint_id=? "
            "ORDER BY task_path, task_id, idx",
            (thread_id, checkpoint_ns, row["checkpoint_id"]),
        )
        pending = [
            (
                write["task_id"],
                write["channel"],
                self.serde.loads_typed(self._unblob(write["type"], write["value"])),
            )
            for write in writes
        ]
        result_config = {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": checkpoint_ns,
                "checkpoint_id": row["checkpoint_id"],
            }
        }
        parent = None
        if row["parent_checkpoint_id"]:
            parent = {
                "configurable": {
                    "thread_id": thread_id,
                    "checkpoint_ns": checkpoint_ns,
                    "checkpoint_id": row["parent_checkpoint_id"],
                }
            }
        return CheckpointTuple(
            result_config,
            self.serde.loads_typed(self._unblob(row["type"], row["checkpoint"])),
            json.loads(row["metadata"]),
            parent,
            pending,
        )

    def list(
        self,
        config: dict | None,
        *,
        filter: dict | None = None,
        before: dict | None = None,
        limit: int | None = None,
    ) -> Iterator[CheckpointTuple]:
        if limit is not None and limit < 0:
            raise ValueError("limit must be non-negative")
        if limit == 0:
            return
        clauses: list[str] = []
        params: list[str] = []
        if config:
            current = config["configurable"]
            clauses.extend(["thread_id=?", "checkpoint_ns=?"])
            params.extend([current["thread_id"], current.get("checkpoint_ns", "")])
        if before:
            cursor = before["configurable"]
            cursor_thread = cursor["thread_id"]
            cursor_ns = cursor.get("checkpoint_ns", "")
            if config and (
                cursor_thread != current["thread_id"]
                or cursor_ns != current.get("checkpoint_ns", "")
            ):
                return
            if not config:
                clauses.extend(["thread_id=?", "checkpoint_ns=?"])
                params.extend([cursor_thread, cursor_ns])
            clauses.append("checkpoint_id < ?")
            params.append(cursor["checkpoint_id"])
        sql = "SELECT * FROM swarm_checkpoints"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY checkpoint_id DESC"
        emitted = 0
        # Apply metadata filtering before limit so sparse matches are not truncated.
        for row in self._query(sql, params):
            metadata = json.loads(row["metadata"])
            if filter and any(metadata.get(key) != value for key, value in filter.items()):
                continue
            cfg = {
                "configurable": {
                    "thread_id": row["thread_id"],
                    "checkpoint_ns": row["checkpoint_ns"],
                    "checkpoint_id": row["checkpoint_id"],
                }
            }
            item = self.get_tuple(cfg)
            if item is not None:
                yield item
                emitted += 1
                if limit is not None and emitted >= limit:
                    break

    def put(self, config: dict, checkpoint: dict, metadata: dict, new_versions: dict) -> dict:
        configurable = config["configurable"]
        thread_id = configurable["thread_id"]
        checkpoint_ns = configurable.get("checkpoint_ns", "")
        kind, blob = self._blob(self.serde.dumps_typed(checkpoint))
        checkpoint_id = checkpoint["id"]
        values = (
            thread_id, checkpoint_ns, checkpoint_id, configurable.get("checkpoint_id"),
            kind, blob, json.dumps(metadata, separators=(",", ":")),
        )
        guard = self._lease_guard(thread_id)
        if guard is None:
            self._query(
                "INSERT INTO swarm_checkpoints "
                "(thread_id, checkpoint_ns, checkpoint_id, parent_checkpoint_id, type, checkpoint, metadata) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(thread_id, checkpoint_ns, checkpoint_id) DO UPDATE SET "
                "parent_checkpoint_id=excluded.parent_checkpoint_id, type=excluded.type, "
                "checkpoint=excluded.checkpoint, metadata=excluded.metadata",
                values,
            )
        else:
            predicate, lease_params = guard
            sql = (
                "INSERT INTO swarm_checkpoints "
                "(thread_id, checkpoint_ns, checkpoint_id, parent_checkpoint_id, type, checkpoint, metadata) "
                "SELECT ?, ?, ?, ?, ?, ?, ? WHERE " + predicate +
                " ON CONFLICT(thread_id, checkpoint_ns, checkpoint_id) DO UPDATE SET "
                "parent_checkpoint_id=excluded.parent_checkpoint_id, type=excluded.type, "
                "checkpoint=excluded.checkpoint, metadata=excluded.metadata WHERE " + predicate +
                " RETURNING checkpoint_id"
            )
            if not self._query(sql, (*values, *lease_params, *lease_params)):
                raise RuntimeError("Checkpoint rejected: mission lease is no longer current.")
        return {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": checkpoint_ns,
                "checkpoint_id": checkpoint_id,
            }
        }

    def put_writes(
        self,
        config: dict,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        configurable = config["configurable"]
        configurable = config["configurable"]
        if not writes:
            return
        thread_id = configurable["thread_id"]
        guard = self._lease_guard(thread_id)
        statements = []
        expected = 0
        for index, (channel, value) in enumerate(writes):
            kind, blob = self._blob(self.serde.dumps_typed(value))
            row = (
                thread_id, configurable.get("checkpoint_ns", ""),
                configurable["checkpoint_id"], task_id, task_path,
                WRITES_IDX_MAP.get(channel, index), channel, kind, blob,
            )
            if guard is None:
                sql = (
                    "INSERT INTO swarm_checkpoint_writes "
                    "(thread_id, checkpoint_ns, checkpoint_id, task_id, task_path, idx, channel, type, value) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(thread_id, checkpoint_ns, checkpoint_id, task_id, idx) DO UPDATE SET "
                    "channel=excluded.channel, type=excluded.type, value=excluded.value"
                )
                params = row
            else:
                predicate, lease_params = guard
                sql = (
                    "INSERT INTO swarm_checkpoint_writes "
                    "(thread_id, checkpoint_ns, checkpoint_id, task_id, task_path, idx, channel, type, value) "
                    "SELECT ?, ?, ?, ?, ?, ?, ?, ?, ? WHERE " + predicate +
                    " ON CONFLICT(thread_id, checkpoint_ns, checkpoint_id, task_id, idx) DO UPDATE SET "
                    "channel=excluded.channel, type=excluded.type, value=excluded.value WHERE " + predicate +
                    " RETURNING idx"
                )
                params = (*row, *lease_params, *lease_params)
            statements.append((sql, params))
            expected += 1
        results = self._query_batch(statements)
        if guard is not None and sum(len(rows) for rows in results) != expected:
            raise RuntimeError("Checkpoint writes rejected: mission lease is no longer current.")

    def delete_thread(self, thread_id: str) -> None:
        self._query_batch(
            [
                ("DELETE FROM swarm_checkpoint_writes WHERE thread_id=?", (thread_id,)),
                ("DELETE FROM swarm_checkpoints WHERE thread_id=?", (thread_id,)),
            ]
        )

    async def aget_tuple(self, config: dict) -> CheckpointTuple | None:
        return await asyncio.to_thread(self.get_tuple, config)

    async def aput(
        self, config: dict, checkpoint: dict, metadata: dict, new_versions: dict
    ) -> dict:
        return await asyncio.to_thread(self.put, config, checkpoint, metadata, new_versions)

    async def aput_writes(
        self,
        config: dict,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        await asyncio.to_thread(self.put_writes, config, writes, task_id, task_path)

    async def alist(
        self,
        config: dict | None,
        *,
        filter: dict | None = None,
        before: dict | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[CheckpointTuple]:
        items = await asyncio.to_thread(
            lambda: list(self.list(config, filter=filter, before=before, limit=limit))
        )
        for item in items:
            yield item

    async def adelete_thread(self, thread_id: str) -> None:
        await asyncio.to_thread(self.delete_thread, thread_id)

    def get_next_version(self, current: int | str | None, channel: None = None) -> int:
        return (int(current) + 1) if current is not None else 1
