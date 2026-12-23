"""Exercise the upstream OpenHands DockerWorkspace on an isolated network."""
from __future__ import annotations

import os
import tempfile
import uuid
from pathlib import Path

import pytest

docker = pytest.importorskip("docker")
pytest.importorskip("openhands.workspace")

from openhands.workspace import DockerWorkspace
from research_swarm.egress_gateway import EgressGateway


@pytest.mark.integration
def test_openhands_docker_workspace_executes_and_has_no_network_or_host_bypass():
    docker = pytest.importorskip("docker")
    pytest.importorskip("openhands.workspace")
    from openhands.workspace import DockerWorkspace

    image = os.environ.get("RS_OPENHANDS_TEST_IMAGE")
    if not image:
        pytest.skip("Set RS_OPENHANDS_TEST_IMAGE to an immutable Agent Server digest")
    client = docker.from_env()
    client.ping()
    network = client.networks.create(
        name="rs-openhands-test-" + uuid.uuid4().hex[:10],
        driver="bridge",
        internal=True,
        enable_ipv6=False,
        labels={"research-swarm.test": "openhands-workspace"},
    )
    network.reload()
    subnet = network.attrs["IPAM"]["Config"][0]["Subnet"]
    bridge = "br-" + network.id[:12]
    EgressGateway._install_host_firewall(bridge, subnet)
    try:
        with tempfile.TemporaryDirectory(prefix="rs-openhands-test-") as directory:
            workspace_path = Path(directory)
            workspace_path.chmod(0o777)
            with DockerWorkspace(
                server_image=image,
                network=network.name,
                volumes=[f"{workspace_path}:/workspace"],
                detach_logs=False,
                health_check_timeout=150,
            ) as workspace:
                written = workspace.execute_command(
                    "printf 'openhands-docker-ok' > /workspace/worker-result.txt"
                )
                assert written.exit_code == 0
                assert (workspace_path / "worker-result.txt").read_text() == "openhands-docker-ok"
                outbound = workspace.execute_command(
                    "python -c \"import urllib.request; urllib.request.urlopen('https://1.1.1.1', timeout=3)\"",
                    timeout=8,
                )
                assert outbound.exit_code != 0
    finally:
        EgressGateway._remove_host_firewall(bridge, subnet)
        network.remove()
        client.close()
