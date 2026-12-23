import sqlite3
import threading
import time
from pathlib import Path

from research_swarm.mission_graph import MissionGraph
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

    def query_batch(statements):
        with lock:
            results = []
            with connection:
                for sql, params in statements:
                    cursor = connection.execute(sql, tuple(params))
                    results.append(
                        [dict(row) for row in cursor.fetchall()]
                        if cursor.description is not None
                        else []
                    )
            return results

    db._query = query
    db._query_batch = query_batch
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
        assert result is None
        assert store.get_mission("m1")["status"] == "failed"
        assert "Quarantined" in store.get_mission("m1")["error"]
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



def test_worker_resumes_from_last_completed_graph_node_after_worker_crash():
    store, connection = build_store()
    try:
        saver = store.db
        planner_calls = []
        specialist_calls = []
        synthesis_calls = []

        def planner(task):
            planner_calls.append(task)
            return [{"specialist": "researcher", "objective": task}]

        def specialist(task):
            specialist_calls.append(task)
            return {"evidence": ["source-1"], "finding": "supported"}

        def synthesizer(task, outputs):
            synthesis_calls.append(task)
            if len(synthesis_calls) == 1:
                raise RuntimeError("simulated process interruption")
            return {"answer": "recovered"}

        graph = MissionGraph(
            planner=planner,
            specialists={"researcher": specialist},
            synthesizer=synthesizer,
            checkpointer=saver,
        )
        store.create_mission("recover-me", {"task": "study battery chemistry"})
        first = store.claim_mission(
            "recover-me", "worker-crashed", lease_seconds=1
        )
        try:
            with saver.lease_context(
                "recover-me", "worker-crashed", first["lease_token"]
            ):
                graph.invoke("recover-me", "study battery chemistry")
        except RuntimeError as exc:
            assert "simulated process interruption" in str(exc)
        else:
            raise AssertionError("simulated interruption did not occur")

        time.sleep(1.1)
        result = MissionWorker(
            store=store,
            graph=graph,
            worker_id="worker-recovered",
            lease_seconds=10,
            heartbeat_interval=0.1,
        ).run_once()

        assert result["status"] == "completed", result.get("error")
        assert planner_calls == ["study battery chemistry"]
        assert specialist_calls == ["study battery chemistry"]
        assert synthesis_calls == [
            "study battery chemistry", "study battery chemistry"
        ]
        assert store.get_mission("recover-me")["status"] == "completed"
    finally:
        connection.close()


def test_unprivileged_coordinator_receives_required_runtime_environment():
    workflow_path = Path(__file__).parents[1] / ".github" / "workflows" / "mission-worker.yml"
    workflow = workflow_path.read_text(encoding="utf-8")
    process_step = workflow.split(
        "      - name: Process bounded mission batch behind enforced model and D1 egress",
        1,
    )[1]

    assert "sudo -u rs-coordinator env" in process_step
    assert "sudo -E" not in process_step
    assert 'NVIDIA_BASE_URL="${NVIDIA_BASE_URL:-https://integrate.api.nvidia.com/v1}"' in process_step
    for variable in (
        "NVIDIA_API_KEY",
        "CLOUDFLARE_API_TOKEN",
        "CLOUDFLARE_ACCOUNT_ID",
        "D1_DATABASE_ID",
        "OPENHANDS_API_KEY",
        "OPENHANDS_MODEL",
        "OPENHANDS_BASE_URL",
        "RS_WORKER_MODE",
        "RS_WORKSPACE_ROOT",
        "RS_SQUID_IMAGE",
        "OPENHANDS_AGENT_SERVER_IMAGE",
        "RS_BROWSER_WORKER_IMAGE",
        "PYTHONUNBUFFERED",
    ):
        assert f'{variable}="${variable}"' in process_step


def test_worker_quarantines_bad_queue_entries_and_processes_next_valid_mission():
    store, connection = build_store()
    try:
        store.create_mission("legacy-poison", {"kind": "smoke"})
        store.create_mission("valid-next", {"task": "research battery recycling"})
        graph = FakeGraph()

        result = MissionWorker(
            store=store, graph=graph, worker_id="worker-a"
        ).run_once()

        assert result["mission_id"] == "valid-next"
        assert result["status"] == "completed"
        assert graph.calls == [("valid-next", "research battery recycling")]
        bad = store.get_mission("legacy-poison")
        assert bad["status"] == "failed"
        assert "Quarantined" in bad["error"]
        assert store.get_mission("valid-next")["status"] == "completed"
    finally:
        connection.close()


def test_worker_quarantines_expired_malformed_running_mission():
    store, connection = build_store()
    try:
        store.create_mission("expired-poison", {"task": "temporary valid task"})
        store.claim_mission("expired-poison", "old-worker", lease_seconds=1)
        store.db._query(
            "UPDATE swarm_missions SET input_json=?, lease_expires_at=0 WHERE mission_id=?",
            ('{"kind":"smoke"}', "expired-poison"),
        )
        store.create_mission("valid-next", {"task": "valid"})
        result = MissionWorker(
            store=store, graph=FakeGraph(), worker_id="worker-new"
        ).run_once()
        assert result["mission_id"] == "valid-next"
        assert store.get_mission("expired-poison")["status"] == "failed"
        assert store.get_mission("expired-poison")["lease_token"] is None
    finally:
        connection.close()
