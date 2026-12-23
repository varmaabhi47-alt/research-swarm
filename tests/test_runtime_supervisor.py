import pytest

from research_swarm.runtime_supervisor import DockerWorkerSupervisor, WorkerSpec


class FakeStore:
    def __init__(self):
        self.events = []

    def append_event(self, mission_id, event_type, payload, **lease):
        self.events.append((mission_id, event_type, payload, lease))
        return {"mission_id": mission_id}

    def get_mission(self, mission_id):
        return self.mission


class FakeContainer:
    id = "container-123"

    def __init__(self):
        self.attrs = {"State": {"Status": "exited"}}
        self.stopped = False
        self.removed = False
        self.labels = {}

    def stop(self, timeout=0):
        self.stopped = True

    def remove(self, force=False, v=False):
        self.removed = True


class FakeContainers:
    def __init__(self):
        self.kwargs = None
        self.container = FakeContainer()

    def run(self, **kwargs):
        self.kwargs = kwargs
        return self.container

    def list(self, **kwargs):
        label_filter = kwargs.get("filters", {}).get("label")
        if isinstance(label_filter, list):
            gateway = FakeContainer()
            gateway.id = "gateway-123"
            return [gateway]
        return [self.container]


class FakeNetwork:
    name = "research-swarm-egress-filtered"

    def __init__(self):
        self.attrs = {
            "Internal": True,
            "Containers": {"container-123": {}, "gateway-123": {}},
        }

    def reload(self):
        return None


class FakeNetworks:
    def get(self, name):
        return FakeNetwork()

    def list(self, **kwargs):
        return []


class FakeDocker:
    def __init__(self):
        self.containers = FakeContainers()
        self.networks = FakeNetworks()


def coding_spec(tmp_path):
    return WorkerSpec(
        mission_id="mission-1",
        assignment_id="assignment-1",
        kind="coding",
        image="registry.example/openhands@sha256:" + "a" * 64,
        workspace_path=str(tmp_path),
    )


def test_coding_worker_is_non_root_readonly_root_no_network_and_limited(tmp_path):
    store = FakeStore()
    docker = FakeDocker()
    supervisor = DockerWorkerSupervisor(store=store, docker_client=docker)

    container = supervisor.provision(coding_spec(tmp_path), env={"NVIDIA_API_KEY": "ephemeral"})

    options = docker.containers.kwargs
    assert options["network_mode"] == "none"
    assert options["read_only"] is True
    assert options["user"] == "1000:1000"
    assert options["cap_drop"] == ["ALL"]
    assert options["security_opt"] == ["no-new-privileges:true"]
    assert options["pids_limit"] == 256
    assert options["volumes"][str(tmp_path.resolve())]["bind"] == "/workspace"
    assert container is docker.containers.container
    assert store.events[0][1] == "worker_provisioned"


def test_browser_worker_requires_separate_egress_network_and_no_workspace():
    store = FakeStore()
    docker = FakeDocker()
    supervisor = DockerWorkerSupervisor(store=store, docker_client=docker)
    spec = WorkerSpec(
        mission_id="mission-1",
        assignment_id="browser-1",
        kind="browser",
        image="registry.example/browser@sha256:" + "b" * 64,
        egress_network="research-swarm-egress-filtered",
    )

    supervisor.provision(spec, env={"HTTP_PROXY": "http://egress-proxy:3128"})

    assert docker.containers.kwargs["network_mode"] == "research-swarm-egress-filtered"
    assert "volumes" not in docker.containers.kwargs


def test_browser_worker_fails_closed_without_egress_network():
    spec = WorkerSpec(
        mission_id="m", assignment_id="a", kind="browser",
        image="browser@sha256:" + "b" * 64,
    )
    with pytest.raises(ValueError, match="egress-filtered"):
        spec.validate()


def test_coding_worker_rejects_network_and_unpinned_image(tmp_path):
    with pytest.raises(ValueError, match="networking disabled"):
        WorkerSpec(
            mission_id="m", assignment_id="a", kind="coding",
            image="coding@sha256:" + "c" * 64,
            workspace_path=str(tmp_path), egress_network="bridge",
        ).validate()
    with pytest.raises(ValueError, match="sha256"):
        WorkerSpec(
            mission_id="m", assignment_id="a", kind="coding",
            image="coding:latest", workspace_path=str(tmp_path),
        ).validate()


def test_worker_rejects_infrastructure_secrets(tmp_path):
    supervisor = DockerWorkerSupervisor(store=FakeStore(), docker_client=FakeDocker())
    with pytest.raises(ValueError, match="credentials"):
        supervisor.provision(coding_spec(tmp_path), env={"GITHUB_TOKEN": "secret"})


def test_activity_events_are_persisted_with_server_assigned_identity():
    store = FakeStore()
    supervisor = DockerWorkerSupervisor(store=store, docker_client=FakeDocker())

    supervisor.record_event(
        "mission-1", "assignment-1", "container-123",
        {"kind": "browser_step", "message": "Opened public page"},
    )

    assert store.events[0][1] == "worker_activity"
    assert store.events[0][2]["worker_id"] == "container-123"
    assert store.events[0][2]["assignment_id"] == "assignment-1"


def test_cleanup_stops_and_removes_container():
    store = FakeStore()
    docker = FakeDocker()
    supervisor = DockerWorkerSupervisor(store=store, docker_client=docker)
    container = docker.containers.container

    supervisor.cancel(container, mission_id="mission-1", assignment_id="assignment-1")

    assert container.stopped is True
    assert container.removed is True
    assert store.events[-1][1] == "worker_cancelled"


def test_reconcile_orphan_removes_container_after_lease_changes():
    store = FakeStore()
    docker = FakeDocker()
    token = "old-lease-token"
    import hashlib

    docker.containers.container.labels = {
        "research-swarm.managed": "true",
        "research-swarm.mission": "mission-1",
        "research-swarm.lease-owner": "worker-old",
        "research-swarm.lease-token-sha256": hashlib.sha256(token.encode()).hexdigest(),
    }
    store.mission = {
        "status": "running",
        "lease_owner": "worker-new",
        "lease_token": "new-lease-token",
        "lease_expires_at": 500,
    }
    supervisor = DockerWorkerSupervisor(store=store, docker_client=docker)

    removed = supervisor.reconcile_orphans(now=400)

    assert removed == ["container-123"]
    assert docker.containers.container.stopped is True
    assert docker.containers.container.removed is True


def test_reconcile_keeps_container_with_matching_live_lease():
    store = FakeStore()
    docker = FakeDocker()
    token = "current-lease-token"
    import hashlib

    docker.containers.container.labels = {
        "research-swarm.managed": "true",
        "research-swarm.mission": "mission-1",
        "research-swarm.lease-owner": "worker-current",
        "research-swarm.lease-token-sha256": hashlib.sha256(token.encode()).hexdigest(),
    }
    store.mission = {
        "status": "running",
        "lease_owner": "worker-current",
        "lease_token": token,
        "lease_expires_at": 500,
    }
    supervisor = DockerWorkerSupervisor(store=store, docker_client=docker)

    assert supervisor.reconcile_orphans(now=400) == []
    assert docker.containers.container.removed is False



def test_worker_event_redacts_provider_and_bearer_secrets():
    store = FakeStore()
    supervisor = DockerWorkerSupervisor(
        store=store,
        docker_client=FakeDocker(),
        lease_owner="worker-1",
        lease_token="lease-1",
    )
    supervisor.record_event(
        "mission-1",
        "assignment-1",
        "container-1",
        {"kind": "progress", "message": "api_key=nvapi-123456789012345678 Bearer sk-abcdefghijklmnop"},
    )
    message = store.events[-1][2]["message"]
    assert "nvapi-" not in message
    assert "sk-abcdefghijklmnop" not in message
    assert "[REDACTED]" in message
