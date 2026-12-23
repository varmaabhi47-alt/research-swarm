import json
import sqlite3
import threading
import time
from pathlib import Path

from research_swarm.mission_runtime import MissionStore
from research_swarm.mission_worker import MissionWorker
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


class FakeGraph:
    def __init__(self, status="completed", delay=0):
        self.status = status
        self.delay = delay
        self.calls = []

    def invoke(self, mission_id, task):
        self.calls.append((mission_id, task))
        if self.delay:
            time.sleep(self.delay)
        if self.status == "failed":
            return {"status": "failed", "error": "specialist failed"}
        return {"status": "completed", "result": {"answer": "done"}}


def test_worker_claims_runs_and_finishes_mission():
    store, connection = build_store()
    try:
        store.create_mission("m1", {"task": "research batteries"})
        graph = FakeGraph()
        result = MissionWorker(
            store=store, graph=graph, worker_id="worker-a"
        ).run_once()
        assert result["status"] == "completed"
        assert graph.calls == [("m1", "research batteries")]
        assert store.get_mission("m1")["status"] == "completed"
    finally:
        connection.close()


def test_worker_renews_lease_during_long_model_call():
    store, connection = build_store()
    try:
        store.create_mission("m1", {"task": "long research"})
        graph = FakeGraph(delay=0.12)
        result = MissionWorker(
            store=store, graph=graph, worker_id="worker-a",
            lease_seconds=3, heartbeat_interval=0.02,
        ).run_once()
        assert result["status"] == "completed"
        events = store.db._query(
            "SELECT sequence FROM swarm_mission_events WHERE mission_id='m1'"
        )
        assert len(events) >= 3  # create, claim, and at least one renewal
    finally:
        connection.close()


def test_worker_marks_graph_failure_failed():
    store, connection = build_store()
    try:
        store.create_mission("m1", {"task": "research"})
        result = MissionWorker(
            store=store, graph=FakeGraph(status="failed"), worker_id="worker-a"
        ).run_once()
        assert result["status"] == "failed"
        assert "specialist failed" in result["error"]
    finally:
        connection.close()


def test_worker_rejects_invalid_mission_payload():
    store, connection = build_store()
    try:
        store.create_mission("m1", {"not_task": "missing"})
        result = MissionWorker(
            store=store, graph=FakeGraph(), worker_id="worker-a"
        ).run_once()
        assert result["status"] == "failed"
        assert "non-empty 'task'" in result["error"]
    finally:
        connection.close()


def test_worker_does_not_claim_when_queue_empty():
    store, connection = build_store()
    try:
        worker = MissionWorker(
            store=store, graph=FakeGraph(), worker_id="worker-a"
        )
        assert worker.run_once() is None
    finally:
        connection.close()
