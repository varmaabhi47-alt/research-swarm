"""LangGraph checkpoint saver backed by Cloudflare D1's SQL API.

Configure CLOUDFLARE_API_TOKEN, CLOUDFLARE_ACCOUNT_ID and D1_DATABASE_ID
as server-side environment variables. No database password is involved.
"""

from __future__ import annotations

import asyncio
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
    """Synchronous D1 implementation with async wrappers for LangGraph.

    Every statement uses bound parameters. Checkpoint and write blobs are stored
    as base64 text because D1's SQL API accepts JSON string parameters. Async
    methods delegate blocking HTTP work to worker threads so they do not block
    LangGraph's event loop.
    """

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

    def _query(self, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        body = json.dumps({"sql": sql, "params": [str(p) for p in params]}).encode()
        request = urllib.request.Request(
            self.endpoint,
            data=body,
            method="POST",
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                payload = json.loads(response.read())
        except (urllib.error.URLError, TimeoutError) as exc:
            raise RuntimeError("Cloudflare D1 request failed.") from exc
        if not payload.get("success"):
            errors = payload.get("errors", [])
            message = errors[0].get("message", "unknown D1 error") if errors else "unknown D1 error"
            raise RuntimeError(f"Cloudflare D1 query failed: {message}")
        results = payload.get("result") or []
        return results[0].get("results", []) if results else []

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
                w["task_id"],
                w["channel"],
                self.serde.loads_typed(self._unblob(w["type"], w["value"])),
            )
            for w in writes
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
        clauses: list[str] = []
        params: list[str] = []
        if config:
            c = config["configurable"]
            clauses.extend(["thread_id=?", "checkpoint_ns=?"])
            params.extend([c["thread_id"], c.get("checkpoint_ns", "")])
        if before:
            clauses.append("checkpoint_id < ?")
            params.append(before["configurable"]["checkpoint_id"])
        sql = "SELECT * FROM swarm_checkpoints"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY checkpoint_id DESC"
        if limit is not None:
            sql += " LIMIT ?"
            params.append(str(limit))
        for row in self._query(sql, params):
            if filter and any(
                json.loads(row["metadata"]).get(k) != v for k, v in filter.items()
            ):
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

    def put(self, config: dict, checkpoint: dict, metadata: dict, new_versions: dict) -> dict:
        c = config["configurable"]
        thread_id, checkpoint_ns = c["thread_id"], c.get("checkpoint_ns", "")
        kind, blob = self._blob(self.serde.dumps_typed(checkpoint))
        checkpoint_id = checkpoint["id"]
        self._query(
            "INSERT INTO swarm_checkpoints "
            "(thread_id, checkpoint_ns, checkpoint_id, parent_checkpoint_id, type, checkpoint, metadata) "
            "VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(thread_id, checkpoint_ns, checkpoint_id) DO UPDATE SET "
            "parent_checkpoint_id=excluded.parent_checkpoint_id, type=excluded.type, "
            "checkpoint=excluded.checkpoint, metadata=excluded.metadata",
            (
                thread_id,
                checkpoint_ns,
                checkpoint_id,
                c.get("checkpoint_id"),
                kind,
                blob,
                json.dumps(metadata, separators=(",", ":")),
            ),
        )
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
        c = config["configurable"]
        rows = []
        for index, (channel, value) in enumerate(writes):
            kind, blob = self._blob(self.serde.dumps_typed(value))
            rows.append(
                (
                    c["thread_id"],
                    c.get("checkpoint_ns", ""),
                    c["checkpoint_id"],
                    task_id,
                    task_path,
                    WRITES_IDX_MAP.get(channel, index),
                    channel,
                    kind,
                    blob,
                )
            )
        for row in rows:
            self._query(
                "INSERT INTO swarm_checkpoint_writes "
                "(thread_id, checkpoint_ns, checkpoint_id, task_id, task_path, idx, channel, type, value) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(thread_id, checkpoint_ns, checkpoint_id, task_id, idx) DO UPDATE SET "
                "channel=excluded.channel, type=excluded.type, value=excluded.value",
                row,
            )

    def delete_thread(self, thread_id: str) -> None:
        self._query("DELETE FROM swarm_checkpoint_writes WHERE thread_id=?", (thread_id,))
        self._query("DELETE FROM swarm_checkpoints WHERE thread_id=?", (thread_id,))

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
