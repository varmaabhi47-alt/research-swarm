"""Prove worker callbacks reach the lease-fenced D1 event INSERT."""
from research_swarm.mission_runtime import MissionStore
from research_swarm.runtime_supervisor import DockerWorkerSupervisor


class D1QueryRecorder:
    def __init__(self):
        self.calls = []

    def _query(self, sql, params=()):
        self.calls.append((sql, params))
        return [{
            "mission_id": params[0],
            "sequence": 1,
            "event_type": params[2],
            "payload_json": params[3],
        }]


def test_worker_lifecycle_event_reaches_d1_with_live_lease_fence():
    d1 = D1QueryRecorder()
    store = MissionStore(db=d1)
    supervisor = DockerWorkerSupervisor(
        store=store,
        docker_client=object(),
        lease_owner="worker-17",
        lease_token="lease-secret",
    )

    supervisor.record_event(
        "mission-42",
        "assignment-7",
        "container-abc",
        {
            "kind": "openhands_progress",
            "message": "api_key=nvapi-123456789012345678 progress",
        },
    )

    assert len(d1.calls) == 1
    sql, params = d1.calls[0]
    assert "INSERT INTO swarm_mission_events" in sql
    assert "status='running'" in sql
    assert "lease_owner=?" in sql
    assert "lease_token=?" in sql
    assert params[0] == "mission-42"
    assert params[-3:-1] == ("worker-17", "lease-secret")
    assert isinstance(params[-1], int)
    assert "[REDACTED]" in params[3]
    assert "nvapi-" not in params[3]
