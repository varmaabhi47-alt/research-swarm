from contextlib import contextmanager
from types import SimpleNamespace

from research_swarm import checkpoint_lease_smoke


class FakeSaver:
    def __init__(self):
        self.active_lease = None
        self.current_token = None
        self.checkpoints = []
        self.pending_writes = []

    @contextmanager
    def lease_context(self, mission_id, worker_id, lease_token):
        previous = self.active_lease
        self.active_lease = (mission_id, worker_id, lease_token)
        try:
            yield
        finally:
            self.active_lease = previous

    def put(self, config, checkpoint, metadata, new_versions):
        self.checkpoints.append(checkpoint)
        if self.active_lease[2] != self.current_token:
            raise RuntimeError("Checkpoint rejected: mission lease is no longer current.")
        return {
            "configurable": {
                "thread_id": config["configurable"]["thread_id"],
                "checkpoint_id": checkpoint["id"],
            }
        }

    def put_writes(self, config, writes, task_id):
        if self.active_lease[2] != self.current_token:
            raise RuntimeError("Checkpoint writes rejected: mission lease is no longer current.")
        self.pending_writes.extend(
            (task_id, channel, value) for channel, value in writes
        )

    def _query(self, sql, params=()):
        return []

    def get_tuple(self, config):
        return SimpleNamespace(
            checkpoint=self.checkpoints[-1],
            pending_writes=self.pending_writes,
        )


class FakeStore:
    def __init__(self, saver):
        self.saver = saver
        self.claim_number = 0
        self.finished = None

    def create_mission(self, mission_id, input_data):
        self.created = (mission_id, input_data)

    def claim_mission(self, mission_id, worker_id, lease_seconds):
        self.claim_number += 1
        token = f"lease-{self.claim_number}"
        self.saver.current_token = token
        return {"lease_owner": worker_id, "lease_token": token}

    def finish_mission(self, mission_id, worker_id, lease_token, result):
        self.finished = (mission_id, worker_id, lease_token, result)


def test_checkpoint_smoke_uses_langgraph_checkpoint_shape_and_finishes(monkeypatch):
    saver = FakeSaver()
    store = FakeStore(saver)
    monkeypatch.setattr(checkpoint_lease_smoke, "D1CheckpointSaver", lambda: saver)
    monkeypatch.setattr(checkpoint_lease_smoke, "MissionStore", lambda db: store)

    checkpoint_lease_smoke.main()

    assert len(saver.checkpoints) == 3
    for checkpoint in saver.checkpoints:
        assert checkpoint["v"] == 2
        assert checkpoint["ts"]
        assert "channel_versions" in checkpoint
        assert "versions_seen" in checkpoint
        assert checkpoint["pending_sends"] == []
    assert store.created[1]["kind"] == "smoke"
    assert store.finished is not None
    assert store.finished[0] == store.created[0]
    assert store.finished[1] == "smoke-worker-b"
    assert store.finished[2] == "lease-2"
    assert store.finished[3] == {"smoke": "completed"}
