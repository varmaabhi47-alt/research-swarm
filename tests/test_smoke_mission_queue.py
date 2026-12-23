import sqlite3
import threading
from pathlib import Path

from research_swarm.mission_runtime import MissionStore
from research_swarm.persistence import D1CheckpointSaver


def build_store():
    connection = sqlite3.connect(":memory:", check_same_thread=False)
    connection.row_factory = sqlite3.Row
    lock = threading.Lock()
    connection.executescript(Path("migrations/0001_runtime.sql").read_text(encoding="utf-8"))
    connection.executescript(Path("migrations/0002_mission_runtime.sql").read_text(encoding="utf-8"))
    db = D1CheckpointSaver("token", "account", "database")

    def query(sql, params=()):
        with lock:
            cursor = connection.execute(sql, tuple(params))
            if cursor.description is None:
                connection.commit()
                return []
            return [dict(row) for row in cursor.fetchall()]

    db._query = query
    return MissionStore(db), connection


def test_normal_queue_quarantines_diagnostic_smoke_and_claims_real_task():
    store, connection = build_store()
    try:
        store.create_mission(
            "queued-diagnostic",
            {"task": "checkpoint lease smoke", "kind": "smoke"},
            now=100,
        )
        store.create_mission(
            "expired-diagnostic",
            {"task": "runtime lifecycle smoke", "kind": "smoke"},
            now=101,
        )
        store.claim_mission(
            "expired-diagnostic", "old-smoke-worker", lease_seconds=1, now=102
        )
        store.create_mission(
            "real-mission",
            {"task": "Investigate battery recycling methods", "kind": "research"},
            now=103,
        )

        claim = store.claim_next("normal-worker", now=104)

        assert claim["mission_id"] == "real-mission"
        for mission_id in ("queued-diagnostic", "expired-diagnostic"):
            quarantined = store.get_mission(mission_id)
            assert quarantined["status"] == "failed"
            assert "diagnostic smoke missions" in quarantined["error"]
            assert quarantined["lease_owner"] is None
            assert quarantined["lease_token"] is None
            assert quarantined["lease_expires_at"] is None
        assert store.get_mission("real-mission")["status"] == "running"
    finally:
        connection.close()


def test_targeted_smoke_claim_remains_available_to_smoke_workflow():
    store, connection = build_store()
    try:
        store.create_mission(
            "targeted-smoke",
            {"task": "checkpoint lease smoke", "kind": "smoke"},
            now=100,
        )
        claim = store.claim_mission("targeted-smoke", "smoke-worker", now=101)
        assert claim["mission_id"] == "targeted-smoke"
        assert claim["status"] == "running"
    finally:
        connection.close()


def test_normal_queue_quarantines_legacy_smoke_ids_and_task_signatures():
    store, connection = build_store()
    try:
        store.create_mission(
            "checkpoint-lease-smoke-legacy",
            {"task": "checkpoint lease smoke"},
            now=100,
        )
        store.create_mission(
            "legacy-diagnostic-custom-id",
            {"task": "  Runtime Lifecycle Smoke  "},
            now=101,
        )
        store.create_mission(
            "ordinary-user-task",
            {"task": "Research battery recycling methods"},
            now=102,
        )

        claim = store.claim_next("normal-worker", now=103)

        assert claim["mission_id"] == "ordinary-user-task"
        for mission_id in (
            "checkpoint-lease-smoke-legacy",
            "legacy-diagnostic-custom-id",
        ):
            quarantined = store.get_mission(mission_id)
            assert quarantined["status"] == "failed"
            assert "diagnostic smoke missions" in quarantined["error"]
            assert quarantined["lease_owner"] is None
            assert quarantined["lease_token"] is None
            assert quarantined["lease_expires_at"] is None
    finally:
        connection.close()


def test_expired_legacy_checkpoint_smoke_is_quarantined_before_claim():
    store, connection = build_store()
    try:
        store.create_mission(
            "checkpoint-lease-smoke-expired",
            {"task": "checkpoint lease smoke"},
            now=100,
        )
        store.claim_mission(
            "checkpoint-lease-smoke-expired", "old-worker", lease_seconds=1, now=101
        )
        store.create_mission(
            "valid-research",
            {"task": "Compare grid-scale storage chemistries"},
            now=102,
        )

        claim = store.claim_next("normal-worker", now=103)

        assert claim["mission_id"] == "valid-research"
        legacy = store.get_mission("checkpoint-lease-smoke-expired")
        assert legacy["status"] == "failed"
        assert "diagnostic smoke missions" in legacy["error"]
        assert legacy["lease_owner"] is None
    finally:
        connection.close()
