"""Transactional mission lifecycle primitives for Cloudflare D1.

All state transitions are single SQL statements. SQLite/D1 serializes writes;
conditional UPDATE/INSERT predicates are the concurrency boundary. External
side effects remain at-least-once unless the downstream provider also honors
the supplied idempotency key.
"""
from __future__ import annotations

import json
import secrets
import time
from typing import Any

from research_swarm.persistence import D1CheckpointSaver


class MissionConflict(RuntimeError):
    """A requested state transition lost a race or violated an invariant."""


class MissionStore:
    """Durable mission, lease, approval and side-effect idempotency repository."""

    def __init__(self, db: D1CheckpointSaver | None = None):
        self.db = db or D1CheckpointSaver()

    @staticmethod
    def _now(now: int | None) -> int:
        return int(time.time()) if now is None else int(now)

    def create_mission(
        self, mission_id: str, input_data: dict[str, Any], *, now: int | None = None
    ) -> dict[str, Any]:
        timestamp = self._now(now)
        rows = self.db._query(
            "INSERT INTO swarm_missions "
            "(mission_id,status,input_json,created_at,updated_at) "
            "VALUES (?,'queued',?,?,?) ON CONFLICT(mission_id) DO NOTHING RETURNING *",
            (mission_id, json.dumps(input_data, separators=(",", ":")), timestamp, timestamp),
        )
        mission = rows[0] if rows else self.get_mission(mission_id)
        if mission is None:
            raise MissionConflict("Mission creation did not persist.")
        if mission["input_json"] != json.dumps(input_data, separators=(",", ":")):
            raise MissionConflict("Mission ID already exists with different input.")
        return mission

    def get_mission(self, mission_id: str) -> dict[str, Any] | None:
        rows = self.db._query(
            "SELECT * FROM swarm_missions WHERE mission_id=? LIMIT 1", (mission_id,)
        )
        return rows[0] if rows else None

    @staticmethod
    def _valid_task_predicate(column: str = "input_json") -> str:
        """Return a SQLite-safe predicate for an object with a non-empty task."""
        return (
            f"CASE WHEN json_valid({column}) THEN "
            f"CASE WHEN json_type({column})='object' THEN "
            f"CASE WHEN json_type({column}, '$.task')='text' THEN "
            f"length(trim(json_extract({column}, '$.task')))>0 ELSE 0 END "
            f"ELSE 0 END ELSE 0 END"
        )

    @staticmethod
    def _diagnostic_smoke_predicate(
        column: str = "input_json", mission_id_column: str = "mission_id"
    ) -> str:
        """Identify current and legacy diagnostic missions without tagging user work."""
        legacy_id = (
            f"({mission_id_column} LIKE 'checkpoint-lease-smoke-%' "
            f"OR {mission_id_column} LIKE 'runtime-smoke-%')"
        )
        legacy_task = (
            f"CASE WHEN json_valid({column}) THEN "
            f"CASE WHEN json_type({column})='object' THEN "
            f"CASE WHEN json_type({column}, '$.task')='text' THEN "
            f"lower(trim(json_extract({column}, '$.task'))) "
            "IN ('checkpoint lease smoke', 'runtime lifecycle smoke') "
            "ELSE 0 END ELSE 0 END ELSE 0 END"
        )
        tagged_kind = (
            f"CASE WHEN json_valid({column}) THEN "
            f"CASE WHEN json_type({column})='object' THEN "
            f"CASE WHEN json_type({column}, '$.kind')='text' "
            f"THEN json_extract({column}, '$.kind')='smoke' ELSE 0 END "
            f"ELSE 0 END ELSE 0 END"
        )
        return f"({legacy_id} OR ({legacy_task})=1 OR ({tagged_kind})=1)"

    def quarantine_malformed_missions(self, *, now: int | None = None) -> int:
        """Quarantine malformed and diagnostic-only queued/expired missions."""
        timestamp = self._now(now)
        valid_task = self._valid_task_predicate()
        diagnostic_smoke = self._diagnostic_smoke_predicate()
        rows = self.db._query(
            "UPDATE swarm_missions SET status='failed', "
            "error=CASE "
            f"WHEN ({valid_task})=1 AND ({diagnostic_smoke})=1 "
            "THEN 'Quarantined: diagnostic smoke missions are not eligible for normal queue processing.' "
            "ELSE 'Quarantined: input_json must contain a non-empty task string.' END, "
            "lease_owner=NULL, lease_token=NULL, lease_expires_at=NULL, "
            "version=version+1, updated_at=? "
            "WHERE (status='queued' OR (status='running' AND lease_expires_at<=?)) "
            f"AND (NOT ({valid_task}) OR ({diagnostic_smoke})=1) RETURNING mission_id",
            (timestamp, timestamp),
        )
        return len(rows)

    def claim_next(self, worker_id: str, *, lease_seconds: int = 60,
                   now: int | None = None) -> dict[str, Any] | None:
        if not worker_id or lease_seconds <= 0:
            raise ValueError("worker_id and a positive lease_seconds are required")
        timestamp = self._now(now)
        self.quarantine_malformed_missions(now=timestamp)
        lease_token = secrets.token_urlsafe(32)
        valid_task = self._valid_task_predicate()
        rows = self.db._query(
            "UPDATE swarm_missions SET status='running', lease_owner=?, lease_token=?, "
            "lease_expires_at=?, version=version+1, updated_at=? "
            "WHERE mission_id=(SELECT mission_id FROM swarm_missions "
            "WHERE (status='queued' OR (status='running' AND lease_expires_at<=?)) "
            f"AND ({valid_task})=1 "
            "ORDER BY created_at, mission_id LIMIT 1) "
            "AND (status='queued' OR (status='running' AND lease_expires_at<=?)) "
            f"AND ({valid_task})=1 RETURNING *",
            (worker_id, lease_token, timestamp + lease_seconds, timestamp,
             timestamp, timestamp),
        )
        return rows[0] if rows else None

    def claim_mission(self, mission_id: str, worker_id: str, *, lease_seconds: int = 60,
                     now: int | None = None) -> dict[str, Any]:
        """Claim one known mission without consuming an unrelated queue item."""
        if not worker_id or lease_seconds <= 0:
            raise ValueError("worker_id and a positive lease_seconds are required")
        timestamp = self._now(now)
        lease_token = secrets.token_urlsafe(32)
        valid_task = self._valid_task_predicate()
        rows = self.db._query(
            "UPDATE swarm_missions SET status='running', lease_owner=?, lease_token=?, "
            "lease_expires_at=?, version=version+1, updated_at=? "
            f"WHERE mission_id=? AND ({valid_task})=1 AND (status='queued' OR "
            "(status='running' AND lease_expires_at<=?)) RETURNING *",
            (worker_id, lease_token, timestamp + lease_seconds, timestamp, mission_id, timestamp),
        )
        if not rows:
            raise MissionConflict("Mission is not queued or its existing lease is still live.")
        return rows[0]

    def renew_lease(self, mission_id: str, worker_id: str, lease_token: str, *,
                    lease_seconds: int = 60, now: int | None = None) -> dict[str, Any]:
        if lease_seconds <= 0:
            raise ValueError("lease_seconds must be positive")
        timestamp = self._now(now)
        rows = self.db._query(
            "UPDATE swarm_missions SET lease_expires_at=?, version=version+1, updated_at=? "
            "WHERE mission_id=? AND status='running' AND lease_owner=? AND lease_token=? "
            "AND lease_expires_at>? RETURNING *",
            (timestamp + lease_seconds, timestamp, mission_id, worker_id, lease_token, timestamp),
        )
        if not rows:
            raise MissionConflict("Lease is expired, missing, or owned by another worker.")
        return rows[0]

    def finish_mission(self, mission_id: str, worker_id: str, lease_token: str, result: dict[str, Any], *,
                       now: int | None = None) -> dict[str, Any]:
        timestamp = self._now(now)
        rows = self.db._query(
            "UPDATE swarm_missions SET status='completed', result_json=?, "
            "lease_owner=NULL, lease_token=NULL, lease_expires_at=NULL, version=version+1, updated_at=? "
            "WHERE mission_id=? AND status='running' AND lease_owner=? AND lease_token=? "
            "AND lease_expires_at>? RETURNING *",
            (json.dumps(result, separators=(",", ":")), timestamp, mission_id, worker_id, lease_token, timestamp),
        )
        if not rows:
            raise MissionConflict("Cannot complete mission without the current live lease.")
        return rows[0]

    def fail_mission(self, mission_id: str, worker_id: str, lease_token: str, error: str, *,
                     now: int | None = None) -> dict[str, Any]:
        timestamp = self._now(now)
        rows = self.db._query(
            "UPDATE swarm_missions SET status='failed', error=?, lease_owner=NULL, lease_token=NULL, "
            "lease_expires_at=NULL, version=version+1, updated_at=? "
            "WHERE mission_id=? AND status='running' AND lease_owner=? AND lease_token=? "
            "AND lease_expires_at>? RETURNING *",
            (error[:4000], timestamp, mission_id, worker_id, lease_token, timestamp),
        )
        if not rows:
            raise MissionConflict("Cannot fail mission without the current live lease.")
        return rows[0]

    def request_approval(self, mission_id: str, approval_id: str, approval_key: str,
                         requested_action: dict[str, Any], *,
                         now: int | None = None) -> dict[str, Any]:
        timestamp = self._now(now)
        action_json = json.dumps(requested_action, sort_keys=True, separators=(",", ":"))
        rows = self.db._query(
            "INSERT INTO swarm_approvals "
            "(approval_id,mission_id,approval_key,status,requested_action_json,created_at) "
            "SELECT ?,?,?,'pending',?,? WHERE EXISTS "
            "(SELECT 1 FROM swarm_missions WHERE mission_id=? AND status IN ('queued','running')) "
            "ON CONFLICT(mission_id,approval_key) DO NOTHING RETURNING *",
            (approval_id, mission_id, approval_key, action_json, timestamp, mission_id),
        )
        if rows:
            return rows[0]
        existing = self.db._query(
            "SELECT * FROM swarm_approvals WHERE mission_id=? AND approval_key=?",
            (mission_id, approval_key),
        )
        if existing:
            row = existing[0]
            if row["requested_action_json"] != action_json:
                raise MissionConflict("Approval key already exists for a different action.")
            return row
        raise MissionConflict("Mission is missing or cannot request approval in its current state.")

    def decide_approval(self, mission_id: str, approval_key: str, *,
                        approved: bool, decided_by: str,
                        now: int | None = None) -> dict[str, Any]:
        timestamp = self._now(now)
        status = "approved" if approved else "rejected"
        rows = self.db._query(
            "UPDATE swarm_approvals SET status=?, decided_by=?, decided_at=? "
            "WHERE mission_id=? AND approval_key=? AND status='pending' "
            "AND consumed_at IS NULL RETURNING *",
            (status, decided_by, timestamp, mission_id, approval_key),
        )
        if not rows:
            raise MissionConflict("Approval is missing or has already been decided.")
        return rows[0]

    def claim_effect(self, mission_id: str, idempotency_key: str, operation: str, *,
                     approval_key: str | None = None,
                     requested_action: dict[str, Any] | None = None,
                     now: int | None = None) -> dict[str, Any]:
        """Claim one external effect; completed/ambiguous keys are never replayed.

        For sensitive actions, the exact approved action must match and its
        approval is consumed by a trigger in the same atomic INSERT statement.
        Pass idempotency_key to the downstream provider as well.
        """
        timestamp = self._now(now)
        if approval_key is None:
            rows = self.db._query(
                "INSERT INTO swarm_idempotency_keys "
                "(idempotency_key,mission_id,operation,status,created_at,updated_at) "
                "SELECT ?,?,?,'started',?,? WHERE EXISTS "
                "(SELECT 1 FROM swarm_missions WHERE mission_id=?) "
                "ON CONFLICT(idempotency_key) DO NOTHING RETURNING *",
                (idempotency_key, mission_id, operation, timestamp, timestamp, mission_id),
            )
        else:
            if requested_action is None:
                raise ValueError("requested_action is required when approval_key is supplied")
            action_json = json.dumps(requested_action, sort_keys=True, separators=(",", ":"))
            rows = self.db._query(
                "INSERT INTO swarm_idempotency_keys "
                "(idempotency_key,mission_id,operation,status,result_json,created_at,updated_at) "
                "SELECT ?,?,?,'started',json_object('approval_key',?),?,? WHERE EXISTS "
                "(SELECT 1 FROM swarm_approvals WHERE mission_id=? AND approval_key=? "
                "AND status='approved' AND consumed_at IS NULL AND requested_action_json=?) "
                "ON CONFLICT(idempotency_key) DO NOTHING RETURNING *",
                (idempotency_key, mission_id, operation, approval_key, timestamp, timestamp,
                 mission_id, approval_key, action_json),
            )
        if rows:
            return {"claimed": True, "status": "started", "record": rows[0]}
        existing = self.db._query(
            "SELECT * FROM swarm_idempotency_keys WHERE idempotency_key=?",
            (idempotency_key,),
        )
        if existing:
            record = existing[0]
            if record["mission_id"] != mission_id or record["operation"] != operation:
                raise MissionConflict("Idempotency key was reused for a different operation.")
            if record["status"] == "completed":
                return {"claimed": False, "status": "completed",
                        "result": json.loads(record["result_json"] or "null")}
            raise MissionConflict(
                "Operation is already started or failed; reconcile before retrying."
            )
        raise MissionConflict("Mission or exact unconsumed approval is missing.")

    def complete_effect(self, idempotency_key: str, result: dict[str, Any], *,
                        now: int | None = None) -> dict[str, Any]:
        timestamp = self._now(now)
        rows = self.db._query(
            "UPDATE swarm_idempotency_keys SET status='completed', result_json=?, updated_at=? "
            "WHERE idempotency_key=? AND status='started' RETURNING *",
            (json.dumps(result, separators=(",", ":")), timestamp, idempotency_key),
        )
        if not rows:
            raise MissionConflict("Only a started operation can be marked completed.")
        return rows[0]

    def fail_effect(self, idempotency_key: str, error: str, *,
                    now: int | None = None) -> dict[str, Any]:
        timestamp = self._now(now)
        rows = self.db._query(
            "UPDATE swarm_idempotency_keys SET status='failed', result_json=?, updated_at=? "
            "WHERE idempotency_key=? AND status='started' RETURNING *",
            (json.dumps({"error": error[:4000]}, separators=(",", ":")),
             timestamp, idempotency_key),
        )
        if not rows:
            raise MissionConflict("Only a started operation can be marked failed.")
        return rows[0]


    def append_event(self, mission_id: str, event_type: str,
                     payload: dict[str, Any], *, now: int | None = None,
                     worker_id: str | None = None,
                     lease_token: str | None = None) -> dict[str, Any]:
        """Append an ordered event; optionally fence it to the current live lease."""
        if not mission_id or not event_type or len(event_type) > 80:
            raise ValueError("mission_id and an event_type of at most 80 chars are required")
        if (worker_id is None) != (lease_token is None):
            raise ValueError("worker_id and lease_token must be supplied together")
        encoded = json.dumps(payload, separators=(",", ":"), default=str)
        if len(encoded) > 16_000:
            raise ValueError("Mission event payload exceeds 16 KiB")
        timestamp = self._now(now)
        predicate = "mission_id=?"
        params: tuple[Any, ...] = (mission_id,)
        if worker_id is not None:
            predicate += " AND status='running' AND lease_owner=? AND lease_token=? AND lease_expires_at>?"
            params += (worker_id, lease_token, timestamp)
        rows = self.db._query(
            "INSERT INTO swarm_mission_events "
            "(mission_id,sequence,event_type,payload_json,created_at) "
            "SELECT ?, COALESCE((SELECT MAX(sequence)+1 FROM swarm_mission_events "
            "WHERE mission_id=?),1), ?, ?, ? "
            "WHERE EXISTS (SELECT 1 FROM swarm_missions WHERE " + predicate + ") "
            "RETURNING *",
            (mission_id, mission_id, event_type, encoded, timestamp, *params),
        )
        if not rows:
            raise MissionConflict("Cannot append event: mission is missing or lease is no longer current.")
        return rows[0]
