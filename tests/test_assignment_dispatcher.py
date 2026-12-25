"""Unit-test OpenHands callback lifecycle persistence into the mission event store."""
from __future__ import annotations

import json
import os
from types import SimpleNamespace

import pytest

from research_swarm.assignment_dispatcher import DockerAssignmentDispatcher
from research_swarm.egress_gateway import EgressGateway
from research_swarm.runtime_supervisor import DockerWorkerSupervisor


class Store:
    def __init__(self):
        self.events = []

    def append_event(self, mission_id, event_type, payload, **lease):
        self.events.append((mission_id, event_type, payload, lease))
        return {"mission_id": mission_id}


class Network:
    id = "a" * 64
    name = "rs-code-test"

    def __init__(self):
        self.attrs = {
            "Internal": True,
            "EnableIPv6": False,
            "IPAM": {"Config": [{"Subnet": "172.29.0.0/24"}]},
        }

    def reload(self):
        return None

    def remove(self):
        self.removed = True


class Networks:
    def __init__(self):
        self.created = []

    def create(self, **kwargs):
        self.created.append(kwargs)
        return Network()


class FakeContainer:
    def __init__(self):
        self.attrs = {
            "HostConfig": {
                "NetworkMode": "rs-code-test",
                "ReadonlyRootfs": False,
                "CapDrop": ["ALL"],
                "SecurityOpt": ["no-new-privileges:true"],
            },
            "Config": {"User": "10001:10001"},
        }

    def update(self, **kwargs):
        self.limits = kwargs

    def reload(self):
        return None

    def kill(self):
        return None


class Containers:
    def get(self, container_id):
        return FakeContainer()


class DockerClient:
    def __init__(self):
        self.networks = Networks()
        self.containers = Containers()


class AgentEvent:
    source = "agent"
    message = json.dumps({
        "summary": "Inspected the supplied code and found one issue.",
        "findings": ["The callback path executed."],
        "evidence": [],
        "uncertainties": [],
    })


class FakeWorkspace:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self._container_id = "openhands-container-123"

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None


class FakeConversation:
    def __init__(self, *, callbacks, **kwargs):
        self.callbacks = callbacks
        self.state = SimpleNamespace(
            execution_status=SimpleNamespace(value="finished"),
            events=[AgentEvent()],
        )
        self.closed = False

    def send_message(self, message):
        self.message = message

    def run(self):
        for callback in self.callbacks:
            callback(AgentEvent())

    def close(self):
        self.closed = True


def test_openhands_session_key_is_exported_for_docker(monkeypatch):
    from research_swarm.assignment_dispatcher import _openhands_session_key

    monkeypatch.delenv("OH_SESSION_API_KEYS_0", raising=False)
    monkeypatch.setenv("SESSION_API_KEY", "provided-session-secret")
    key = _openhands_session_key()
    assert key == "provided-session-secret"
    assert os.environ["OH_SESSION_API_KEYS_0"] == key

    monkeypatch.delenv("SESSION_API_KEY", raising=False)
    monkeypatch.setenv("OH_SESSION_API_KEYS_0", "existing-session-secret")
    key = _openhands_session_key()
    assert key == "existing-session-secret"
    assert os.environ["OH_SESSION_API_KEYS_0"] == key

    monkeypatch.delenv("OH_SESSION_API_KEYS_0")
    key = _openhands_session_key()
    assert len(key) >= 40
    assert os.environ["OH_SESSION_API_KEYS_0"] == key


def test_openhands_docker_subprocess_receives_session_key_even_with_stale_env(
    monkeypatch, tmp_path
):
    pytest.importorskip("openhands.workspace")
    import importlib
    import openhands.workspace

    docker_module = importlib.import_module("openhands.workspace.docker.workspace")
    captured = {}

    def capture_docker(command, process_env):
        captured["command"] = list(command)
        captured["env"] = dict(process_env)
        return None

    class FakeDockerWorkspace:
        def _wait_for_health(self, *, timeout):
            return None

        def __init__(self, **kwargs):
            # Simulate the SDK passing a process-environment snapshot that
            # does not contain the key exported moments earlier by the caller.
            docker_module._run_docker(
                ["docker", "run", "-d", "-e", "OH_SESSION_API_KEYS_0", kwargs["server_image"]],
                {"PATH": "/usr/bin"},
            )

    monkeypatch.setattr(docker_module, "_run_docker", capture_docker)
    monkeypatch.setattr(openhands.workspace, "DockerWorkspace", FakeDockerWorkspace)
    monkeypatch.delenv("OH_SESSION_API_KEYS_0", raising=False)
    monkeypatch.setenv("SESSION_API_KEY", "explicit-session-secret")

    from research_swarm.assignment_dispatcher import _openhands_workspace

    _openhands_workspace(
        "agent-server@sha256:" + "a" * 64,
        "rs-test-egress",
        tmp_path,
        "http://egress-proxy:3128",
        object(),
    )

    assert captured["env"]["OH_SESSION_API_KEYS_0"] == "explicit-session-secret"
    # Keep the secret out of argv and therefore out of process listings/logs.
    assert "explicit-session-secret" not in captured["command"]
    assert captured["command"].count("-e") >= 1


def test_openhands_docker_run_keeps_failed_container_for_diagnostics():
    from research_swarm.assignment_dispatcher import _without_docker_auto_remove

    command = ["docker", "run", "-d", "--rm", "--name", "agent-server", "image"]
    assert _without_docker_auto_remove(command) == [
        "docker", "run", "-d", "--name", "agent-server", "image"
    ]


def test_openhands_startup_diagnostics_capture_exit_state_and_redact_secrets():
    from research_swarm.assignment_dispatcher import _container_failure_details

    class FailedContainer:
        def __init__(self):
            self.attrs = {"State": {"Status": "exited", "ExitCode": 137}}

        def reload(self):
            return None

        def logs(self, **kwargs):
            return b"startup failed Bearer super-secret nvapi-123456789012345678"

    details = _container_failure_details(FailedContainer(), RuntimeError("health timeout"))
    assert "container_status=exited" in details
    assert "exit_code=137" in details
    assert "startup failed" in details
    assert "super-secret" not in details
    assert "nvapi-" not in details


def test_openhands_lifecycle_callbacks_are_persisted_with_active_d1_lease(
    monkeypatch, tmp_path
):
    pytest.importorskip("openhands.sdk")
    pytest.importorskip("openhands.workspace")
    import openhands.sdk
    import openhands.workspace

    import research_swarm.assignment_dispatcher
    import research_swarm.coding_runtime

    monkeypatch.setattr(openhands.sdk, "Conversation", FakeConversation)
    monkeypatch.setattr(
        research_swarm.assignment_dispatcher,
        "_openhands_workspace",
        lambda *args: FakeWorkspace(),
    )
    monkeypatch.setattr(research_swarm.coding_runtime, "create_coding_agent", lambda: object())
    fake_network = Network()
    fake_session = SimpleNamespace(network=fake_network, close=lambda: None)
    monkeypatch.setattr(EgressGateway, "open", lambda *args, **kwargs: fake_session)

    store = Store()
    client = DockerClient()
    supervisor = DockerWorkerSupervisor(store=store, docker_client=client)
    dispatcher = DockerAssignmentDispatcher(
        supervisor=supervisor,
        browser_image="sha256:" + "1" * 64,
        squid_image="sha256:" + "2" * 64,
        openhands_server_image="sha256:" + "3" * 64,
        workspace_root=str(tmp_path),
    )
    dispatcher.bind_lease("mission-openhands", "worker-17", "lease-secret")
    try:
        result = dispatcher(
            "mission-openhands",
            "assignment-01",
            "research",
            "openhands",
            "Inspect this repository",
            {"runtime": "openhands"},
        )
    finally:
        dispatcher.unbind_lease()

    assert result["summary"] == "Inspected the supplied code and found one issue."
    assert fake_network.attrs["Internal"] is True
    assert fake_network.attrs["EnableIPv6"] is False
    activity = [
        event for event in store.events
        if event[1] == "worker_activity"
        and event[2].get("kind") == "openhands_AgentEvent"
    ]
    assert len(activity) == 1
    assert activity[0][0] == "mission-openhands"
    assert activity[0][2]["worker_id"] == "openhands-container-123"
    assert activity[0][3]["worker_id"] == "worker-17"
    kinds = [event[2].get("kind") for event in store.events]
    assert "openhands_container_started" in kinds
    assert "openhands_completed" in kinds
    assert "openhands_cleaned" in kinds
