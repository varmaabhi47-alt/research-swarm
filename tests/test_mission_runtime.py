import json
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from research_swarm.mission_runtime import MissionConflict, MissionStore
from research_swarm.persistence import D1CheckpointSaver


@pytest.fixture
def store():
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
    yield MissionStore(db)
    connection.close()


def test_claim_is_atomic_and_only_one_worker_wins(store):
    store.create_mission("m1", {"task": "research"}, now=100)
    with ThreadPoolExecutor(max_workers=12) as pool:
        claims = list(pool.map(lambda i: store.claim_next(f"worker-{i}", now=101), range(12)))
    winners = [claim for claim in claims if claim]
    assert len(winners) == 1
    assert winners[0]["lease_owner"].startswith("worker-")


def test_expired_lease_can_be_reclaimed_and_old_owner_fenced(store):
    store.create_mission("m1", {"task": "test"}, now=100)
    first = store.claim_next("worker-a", lease_seconds=10, now=101)
    second = store.claim_next("worker-a", lease_seconds=10, now=111)
    assert first["lease_owner"] == "worker-a"
    assert second["lease_owner"] == "worker-a"
    assert first["lease_token"] != second["lease_token"]
    with pytest.raises(MissionConflict, match="current live lease"):
        store.finish_mission("m1", "worker-a", first["lease_token"], {}, now=112)
    assert store.finish_mission(
        "m1", "worker-a", second["lease_token"], {"ok": True}, now=112
    )["status"] == "completed"


def test_lease_renewal_requires_live_owner(store):
    store.create_mission("m1", {"task": "test"}, now=100)
    claim = store.claim_next("worker-a", lease_seconds=10, now=101)
    renewed = store.renew_lease(
        "m1", "worker-a", claim["lease_token"], lease_seconds=30, now=105
    )
    assert renewed["lease_expires_at"] == 135
    with pytest.raises(MissionConflict, match="Lease is expired"):
        store.renew_lease("m1", "worker-b", claim["lease_token"], now=106)
    with pytest.raises(MissionConflict, match="Lease is expired"):
        store.renew_lease("m1", "worker-a", claim["lease_token"], now=135)


def test_approval_is_exact_action_bound_and_single_use(store):
    store.create_mission("m1", {"task": "test"}, now=100)
    action = {"kind": "publish", "target": "repo", "content": "hello"}
    store.request_approval("m1", "a1", "publish-1", action, now=101)
    store.decide_approval("m1", "publish-1", approved=True, decided_by="human", now=102)
    with pytest.raises(MissionConflict, match="exact unconsumed approval"):
        store.claim_effect("m1", "effect-1", "publish", approval_key="publish-1",
                           requested_action={"kind": "publish", "target": "other"}, now=103)
    claimed = store.claim_effect("m1", "effect-1", "publish", approval_key="publish-1",
                                 requested_action=action, now=103)
    assert claimed["claimed"] is True
    with pytest.raises(MissionConflict, match="exact unconsumed approval"):
        store.claim_effect("m1", "effect-2", "publish", approval_key="publish-1",
                           requested_action=action, now=104)


def test_idempotency_prevents_replay_and_returns_completed_result(store):
    store.create_mission("m1", {"task": "test"}, now=100)
    claim = store.claim_effect("m1", "key-1", "send_email", now=101)
    assert claim["claimed"] is True
    store.complete_effect("key-1", {"message_id": "provider-123"}, now=102)
    replay = store.claim_effect("m1", "key-1", "send_email", now=103)
    assert replay == {"claimed": False, "status": "completed",
                      "result": {"message_id": "provider-123"}}
    with pytest.raises(MissionConflict, match="different operation"):
        store.claim_effect("m1", "key-1", "delete_resource", now=104)


def test_ambiguous_started_effect_fails_closed(store):
    store.create_mission("m1", {"task": "test"}, now=100)
    store.claim_effect("m1", "key-1", "charge_card", now=101)
    with pytest.raises(MissionConflict, match="reconcile before retrying"):
        store.claim_effect("m1", "key-1", "charge_card", now=102)


def test_events_have_monotonic_sequence_for_each_transition(store):
    store.create_mission("m1", {"task": "test"}, now=100)
    claim = store.claim_next("worker-a", now=101)
    store.renew_lease("m1", "worker-a", claim["lease_token"], now=102)
    store.finish_mission("m1", "worker-a", claim["lease_token"], {"ok": True}, now=103)
    events = store.db._query(
        "SELECT sequence,event_type,payload_json FROM swarm_mission_events "
        "WHERE mission_id=? ORDER BY sequence", ("m1",)
    )
    assert [row["sequence"] for row in events] == list(range(1, len(events) + 1))
    assert [row["event_type"] for row in events] == [
        "mission_created", "mission_updated", "mission_updated", "mission_updated"
    ]
    payload = json.loads(events[-1]["payload_json"])
    assert payload["status"] == "completed"


def test_approval_decision_is_one_shot(store):
    store.create_mission("m1", {"task": "test"}, now=100)
    store.request_approval("m1", "a1", "k", {"action": "deploy"}, now=101)
    store.decide_approval("m1", "k", approved=False, decided_by="human", now=102)
    with pytest.raises(MissionConflict, match="already been decided"):
        store.decide_approval("m1", "k", approved=True, decided_by="human", now=103)


def test_failure_transition_requires_current_fencing_token(store):
    store.create_mission("m1", {"task": "test"}, now=100)
    claim = store.claim_next("worker-a", lease_seconds=10, now=101)
    with pytest.raises(MissionConflict, match="current live lease"):
        store.fail_mission("m1", "worker-a", "wrong-token", "oops", now=102)
    failed = store.fail_mission("m1", "worker-a", claim["lease_token"], "oops", now=102)
    assert failed["status"] == "failed"
    assert failed["lease_token"] is None


def test_targeted_claim_does_not_consume_another_queued_mission(store):
    store.create_mission("older", {"task": "older"}, now=100)
    store.create_mission("target", {"task": "target"}, now=101)
    claim = store.claim_mission("target", "smoke-worker", now=102)
    assert claim["mission_id"] == "target"
    assert store.get_mission("older")["status"] == "queued"


def test_claim_race_uses_independent_database_connections(tmp_path):
    database_path = tmp_path / "mission-race.sqlite"
    setup = sqlite3.connect(database_path)
    setup.executescript(Path("migrations/0001_runtime.sql").read_text(encoding="utf-8"))
    setup.executescript(Path("migrations/0002_mission_runtime.sql").read_text(encoding="utf-8"))
    setup.close()

    local = threading.local()
    connections = []
    connections_lock = threading.Lock()

    def query(sql, params=()):
        connection = getattr(local, "connection", None)
        if connection is None:
            connection = sqlite3.connect(database_path, timeout=15, isolation_level=None, check_same_thread=False)
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA busy_timeout=15000")
            local.connection = connection
            with connections_lock:
                connections.append(connection)
        cursor = connection.execute(sql, tuple(params))
        return [dict(row) for row in cursor.fetchall()] if cursor.description else []

    stores = []
    for _ in range(16):
        db = D1CheckpointSaver("token", "account", "database")
        db._query = query
        stores.append(MissionStore(db))

    stores[0].create_mission("raced", {"task": "one"}, now=100)
    try:
        with ThreadPoolExecutor(max_workers=16) as pool:
            claims = list(pool.map(
                lambda item: item[1].claim_next(f"worker-{item[0]}", now=101),
                enumerate(stores),
            ))
        assert sum(claim is not None for claim in claims) == 1
    finally:
        for connection in connections:
            connection.close()


def test_claim_next_quarantines_malformed_records_and_claims_next_valid(store):
    store.create_mission("bad-missing", {"kind": "smoke"}, now=100)
    store.create_mission("bad-empty", {"task": "   "}, now=101)
    store.create_mission("good", {"task": "valid research"}, now=102)

    claim = store.claim_next("worker-a", now=103)

    assert claim["mission_id"] == "good"
    assert store.get_mission("bad-missing")["status"] == "failed"
    assert store.get_mission("bad-empty")["status"] == "failed"
    assert "Quarantined" in store.get_mission("bad-missing")["error"]
    assert store.get_mission("good")["status"] == "running"


def test_claim_next_quarantines_invalid_json_without_sql_error(store):
    store.db._query(
        "INSERT INTO swarm_missions "
        "(mission_id,status,input_json,created_at,updated_at) "
        "VALUES (?,'queued',?,?,?)",
        ("bad-json", "{not-json", 100, 100),
    )
    store.create_mission("good", {"task": "continue"}, now=101)

    claim = store.claim_next("worker-a", now=102)

    assert claim["mission_id"] == "good"
    assert store.get_mission("bad-json")["status"] == "failed"


def test_targeted_claim_rejects_malformed_payload(store):
    store.create_mission("bad", {"task": ""}, now=100)
    with pytest.raises(MissionConflict, match="not queued"):
        store.claim_mission("bad", "worker-a", now=101)
    assert store.get_mission("bad")["status"] == "queued"
