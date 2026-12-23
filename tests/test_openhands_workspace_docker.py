"""Exercise the hardened upstream OpenHands DockerWorkspace through Squid."""
from __future__ import annotations

import base64
import os

import pytest

from research_swarm.assignment_dispatcher import _openhands_workspace
from research_swarm.egress_gateway import EgressGateway


@pytest.mark.integration
def test_openhands_workspace_has_model_only_egress_and_hardened_container(tmp_path):
    docker = pytest.importorskip("docker")
    image = os.environ.get("RS_OPENHANDS_TEST_IMAGE")
    squid_image = os.environ.get("RS_SQUID_TEST_IMAGE")
    if not image or "@sha256:" not in image or not squid_image:
        pytest.skip("Set immutable OpenHands and Squid image digests")
    client = docker.from_env()
    client.ping()
    session = EgressGateway(client, squid_image).open(
        "openhands-workspace-egress",
        ("example.com",),
        mission_id="openhands-workspace-test",
        lease_owner="openhands-ci",
        lease_token="openhands-ci-lease",
        resource_kind="openhands-egress-network",
    )
    workspace_path = tmp_path / "workspace"
    workspace_path.mkdir()
    workspace_path.chmod(0o777)
    workspace = None
    # Keep a failed Agent Server container long enough to expose its startup logs.
    from openhands.workspace.docker import workspace as docker_workspace_module
    original_run_docker = docker_workspace_module._run_docker
    original_wait_for_health = docker_workspace_module.DockerWorkspace._wait_for_health
    original_probe_status = docker_workspace_module._probe_status

    def log_probe_status(url, headers):
        status = original_probe_status(url, headers)
        print(
            "OpenHands session-auth probe:",
            url.rsplit("/", 1)[-1],
            "with_key=" + str("X-Session-API-Key" in headers),
            "status=" + str(status),
            flush=True,
        )
        return status

    def keep_failed_container(command, process_env):
        command = [part for part in command if part != "--rm"]
        return original_run_docker(command, process_env)

    def wait_with_startup_logs(self, *, timeout):
        try:
            return original_wait_for_health(self, timeout=timeout)
        except Exception as exc:
            if self._container_id:
                try:
                    logs = client.containers.get(self._container_id).logs(
                        tail=200
                    ).decode("utf-8", errors="replace")
                except docker.errors.DockerException as log_error:
                    logs = f"Unable to read Agent Server logs: {log_error}"
                raise RuntimeError(
                    f"{exc}\\nOpenHands Agent Server startup logs:\\n{logs}"
                ) from exc
            raise

    docker_workspace_module._run_docker = keep_failed_container
    docker_workspace_module.DockerWorkspace._wait_for_health = wait_with_startup_logs
    docker_workspace_module._probe_status = log_probe_status
    try:
        workspace = _openhands_workspace(
            image, session.network.name, workspace_path, "http://egress-proxy:3128", client
        )
        with workspace:
            container = client.containers.get(workspace._container_id)
            container.reload()
            host = container.attrs["HostConfig"]
            config = container.attrs["Config"]
            assert host["NetworkMode"] == session.network.name
            # Internal-only networks do not reliably publish host ports; the
            # coordinator reaches the worker on its private bridge IP instead.
            assert not host.get("PortBindings")
            assert workspace.host.startswith("http://")
            # OpenHands Agent Server needs executable shared-library mappings;\n            # Docker read-only rootfs prevents libz.so.1 from loading in this image.\n            assert host["ReadonlyRootfs"] is False
            assert "ALL" in host["CapDrop"]
            assert any("no-new-privileges" in item for item in host["SecurityOpt"])
            assert config["User"] not in ("", "0", "root")

            probe = r'''
import json
import socket
import urllib.request

direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))
proxied = urllib.request.build_opener(
    urllib.request.ProxyHandler({"http": "http://egress-proxy:3128", "https": "http://egress-proxy:3128"})
)
def blocked(opener, url):
    try:
        opener.open(url, timeout=5)
        return False
    except Exception:
        return True

direct_blocked = blocked(direct, "https://1.1.1.1/")
allowed_status = proxied.open("https://example.com/", timeout=12).status
disallowed_blocked = blocked(proxied, "https://example.org/")
private_ip_blocked = blocked(proxied, "https://127.0.0.1/")
result = {
    "direct_blocked": direct_blocked,
    "allowed_status": allowed_status,
    "disallowed_blocked": disallowed_blocked,
    "private_ip_blocked": private_ip_blocked,
}
print(json.dumps(result), flush=True)
if not (direct_blocked and allowed_status == 200 and disallowed_blocked and private_ip_blocked):
    raise SystemExit(2)
'''
            encoded_probe = base64.b64encode(probe.encode("utf-8")).decode("ascii")
            executed = workspace.execute_command(
                f"python -c \"import base64; exec(base64.b64decode('{encoded_probe}'))\"",
                timeout=30,
            )
            assert executed.exit_code == 0, executed.stdout + executed.stderr
            assert '"allowed_status": 200' in executed.stdout
            assert '"direct_blocked": true' in executed.stdout
            assert '"disallowed_blocked": true' in executed.stdout
            assert '"private_ip_blocked": true' in executed.stdout
    finally:
        docker_workspace_module._run_docker = original_run_docker
        docker_workspace_module.DockerWorkspace._wait_for_health = original_wait_for_health
        docker_workspace_module._probe_status = original_probe_status
        if workspace is not None:
            workspace.cleanup()
        # Also remove a container whose DockerWorkspace constructor failed health checks.
        for orphan in client.containers.list(all=True, filters={"name": "agent-server-"}):
            try:
                orphan.remove(force=True, v=True)
            except docker.errors.DockerException:
                pass
        session.close()
        client.close()
