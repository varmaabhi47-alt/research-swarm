"""Real-daemon integration tests; run only on a disposable Docker host."""
from __future__ import annotations

import os

import pytest

from research_swarm.runtime_supervisor import DockerWorkerSupervisor, WorkerSpec

try:
    import docker
except ImportError:
    docker = None


pytestmark = pytest.mark.skipif(docker is None, reason="Docker SDK is optional")


class Store:
    def __init__(self):
        self.events = []
        self.mission = None

    def append_event(self, mission_id, event_type, payload, **lease):
        self.events.append((mission_id, event_type, payload, lease))
        return {"mission_id": mission_id}

    def get_mission(self, mission_id):
        return self.mission


@pytest.fixture
def docker_runtime(tmp_path):
    image = os.environ.get("RS_DOCKER_TEST_IMAGE")
    if not image or "@sha256:" not in image:
        pytest.skip("Set RS_DOCKER_TEST_IMAGE to an immutable registry digest")
    client = docker.from_env()
    client.ping()
    store = Store()
    supervisor = DockerWorkerSupervisor(store=store, docker_client=client)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    workspace.chmod(0o777)
    yield client, store, supervisor, workspace, image
    for container in client.containers.list(
        all=True, filters={"label": "research-swarm.managed=true"}
    ):
        try:
            container.remove(force=True, v=True)
        except docker.errors.DockerException:
            pass
    client.close()


def make_spec(workspace, image, assignment, command):
    return WorkerSpec(
        mission_id="docker-ci-mission",
        assignment_id=assignment,
        kind="coding",
        image=image,
        workspace_path=str(workspace),
        runtime_seconds=30,
        command=command,
    )


def test_real_container_executes_command_and_is_removed(docker_runtime):
    _, store, supervisor, workspace, image = docker_runtime
    container = supervisor.provision(
        make_spec(workspace, image, "execute", ("python", "-c",
            "from pathlib import Path; Path('/workspace/result.txt').write_text('docker-ok')"))
    )
    result = supervisor.wait_and_cleanup(
        container, mission_id="docker-ci-mission", assignment_id="execute", timeout=20
    )
    assert result["exit_code"] == 0
    assert (workspace / "result.txt").read_text() == "docker-ok"
    with pytest.raises(docker.errors.NotFound):
        container.reload()
    assert any(event[1] == "worker_exited" for event in store.events)


def test_real_container_timeout_forces_cleanup(docker_runtime):
    _, _, supervisor, workspace, image = docker_runtime
    container = supervisor.provision(
        make_spec(workspace, image, "timeout", ("python", "-c", "import time; time.sleep(60)"))
    )
    with pytest.raises(TimeoutError):
        supervisor.wait_and_cleanup(
            container, mission_id="docker-ci-mission", assignment_id="timeout", timeout=1
        )
    with pytest.raises(docker.errors.NotFound):
        container.reload()


def test_real_container_orphan_is_reconciled_after_lease_loss(docker_runtime):
    _, store, supervisor, workspace, image = docker_runtime
    token = "expired-lease-token"
    client = supervisor._docker()
    supervisor = DockerWorkerSupervisor(
        store=store, docker_client=client,
        lease_owner="worker-old", lease_token=token,
    )
    container = supervisor.provision(
        make_spec(workspace, image, "orphan", ("python", "-c", "import time; time.sleep(60)"))
    )
    store.mission = {
        "status": "running",
        "lease_owner": "worker-new",
        "lease_token": "new-token",
        "lease_expires_at": 9999999999,
    }
    removed = supervisor.reconcile_orphans(now=1)
    assert container.id in removed
    with pytest.raises(docker.errors.NotFound):
        container.reload()
