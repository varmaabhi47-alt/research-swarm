from research_swarm import mission_runtime_smoke


def test_runtime_smoke_creates_mission_with_required_task(monkeypatch):
    class FakeDB:
        def _query(self, sql, params=()):
            return [{"sequence": 1}, {"sequence": 2}]

    class FakeStore:
        def __init__(self):
            self.db = FakeDB()
            self.created = None

        def create_mission(self, mission_id, input_data):
            self.created = (mission_id, input_data)

        def claim_mission(self, mission_id, worker_id, lease_seconds):
            return {"lease_owner": worker_id, "lease_token": "lease"}

        def request_approval(self, *args):
            return {}

        def decide_approval(self, *args, **kwargs):
            return {}

        def claim_effect(self, *args, **kwargs):
            return {"claimed": True}

        def complete_effect(self, *args, **kwargs):
            return {}

        def finish_mission(self, *args, **kwargs):
            return {}

    store = FakeStore()
    monkeypatch.setattr(mission_runtime_smoke, "MissionStore", lambda: store)

    mission_runtime_smoke.main()

    assert store.created is not None
    mission_id, payload = store.created
    assert mission_id.startswith("runtime-smoke-")
    assert isinstance(payload.get("task"), str)
    assert payload["task"].strip()
