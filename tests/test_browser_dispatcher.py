"""Verify Browser Use dispatch automatically starts the D1 event stream."""
from __future__ import annotations

import json
import threading

from research_swarm import assignment_dispatcher as dispatcher_module
from research_swarm.assignment_dispatcher import DockerAssignmentDispatcher


class Store:
    def __init__(self):
        self.events = []

    def append_event(self, mission_id, event_type, payload, **lease):
        self.events.append((mission_id, event_type, payload, lease))
        return {"mission_id": mission_id}


class Session:
    proxy_url = "http://egress-proxy:3128"

    class Network:
        name = "rs-egress-test"

    network = Network()

    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


class FakeGateway:
    session = Session()

    def __init__(self, client, image):
        self.client = client
        self.image = image

    def open(self, assignment_id, domains, **kwargs):
        assert domains == ("example.com", "integrate.api.nvidia.com")
        assert kwargs["mission_id"] == "mission-browser"
        return self.session


class Container:
    id = "browser-worker-123"


class Supervisor:
    def __init__(self, store):
        self.store = store
        self.lease_owner = None
        self.lease_token = None
        self.provisioned = None
        self.stream_started = threading.Event()

    def _docker(self):
        return object()

    def _emit(self, mission_id, kind, event):
        self.store.append_event(mission_id, kind, event)

    def provision(self, spec, *, env):
        self.provisioned = (spec, env)
        return Container()

    def stream_worker_events(self, **kwargs):
        self.stream_started.set()
        self.record_event(
            kwargs["mission_id"], kwargs["assignment_id"], kwargs["worker_id"],
            {"kind": "browser_step", "message": "opened the allowed page"},
        )

    def record_event(self, mission_id, assignment_id, worker_id, event):
        payload = {
            "assignment_id": assignment_id,
            "worker_id": worker_id,
            "kind": event["kind"],
            "message": event.get("message", ""),
        }
        self._emit(mission_id, "worker_activity", payload)

    def wait_and_cleanup(self, container, **kwargs):
        self._emit(kwargs["mission_id"], "worker_exited", {
            "assignment_id": kwargs["assignment_id"], "worker_id": container.id,
        })
        self._emit(kwargs["mission_id"], "worker_cleaned", {
            "assignment_id": kwargs["assignment_id"], "worker_id": container.id,
        })
        return {
            "exit_code": 0,
            "logs": 'RESEARCH_SWARM_RESULT:' + json.dumps({"result": "Verified the public page."}),
        }


def test_browser_dispatch_provisions_proxy_worker_and_persists_streamed_events(
    monkeypatch, tmp_path
):
    store = Store()
    supervisor = Supervisor(store)
    FakeGateway.session = Session()
    monkeypatch.setattr(dispatcher_module, "EgressGateway", FakeGateway)
    runtime = DockerAssignmentDispatcher(
        supervisor=supervisor,
        browser_image="sha256:" + "1" * 64,
        squid_image="sha256:" + "2" * 64,
        openhands_server_image="sha256:" + "3" * 64,
        workspace_root=str(tmp_path),
    )
    runtime.bind_lease("mission-browser", "worker-browser", "lease-browser")
    try:
        result = runtime(
            "mission-browser",
            "assignment-browser",
            "research",
            "browser_use",
            "Read the documentation page",
            {
                "runtime": "browser_use",
                "start_url": "https://example.com",
                "allowed_domains": ["example.com"],
            },
        )
    finally:
        runtime.unbind_lease()

    spec, env = supervisor.provisioned
    assert spec.kind == "browser"
    assert spec.egress_network == "rs-egress-test"
    assert env["RS_EGRESS_PROXY"] == "http://egress-proxy:3128"
    assert result["summary"] == "Verified the public page."
    assert supervisor.stream_started.is_set()
    kinds = [event[2].get("kind") for event in store.events]
    event_types = [event[1] for event in store.events]
    assert "browser_step" in kinds
    assert "worker_exited" in event_types
    assert "worker_cleaned" in event_types
    assert FakeGateway.session.closed is True
