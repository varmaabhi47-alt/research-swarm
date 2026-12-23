"""Real Docker network egress tests; requires a disposable Linux Docker host."""
from __future__ import annotations

import os

import pytest

docker = pytest.importorskip("docker")

from research_swarm.egress_gateway import EgressGateway
from research_swarm.runtime_supervisor import DockerWorkerSupervisor, WorkerSpec


class EventStore:
    def __init__(self):
        self.events = []

    def append_event(self, mission_id, event_type, payload, **lease):
        self.events.append((event_type, payload))
        return {"mission_id": mission_id}


def _run_probe(client, store, worker_image, squid_image, assignment_id, *, extra_hosts=None):
    token = "test-lease-token"
    gateway = EgressGateway(client, squid_image).open(
        assignment_id,
        ("example.com",),
        mission_id="egress-mission",
        lease_owner="egress-test-worker",
        lease_token=token,
        extra_hosts=extra_hosts,
    )
    supervisor = DockerWorkerSupervisor(
        store=store,
        docker_client=client,
        lease_owner="egress-test-worker",
        lease_token=token,
    )
    script = r'''
import json
import urllib.error
import urllib.request

proxy = "http://egress-proxy:3128"
proxied = urllib.request.build_opener(
    urllib.request.ProxyHandler({"http": proxy, "https": proxy})
)
direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))

def denied(opener, url):
    try:
        opener.open(url, timeout=5)
        return False
    except Exception:
        return True

direct_blocked = denied(direct, "https://1.1.1.1/")
disallowed_blocked = denied(proxied, "https://example.org/")
private_ip_blocked = denied(proxied, "https://127.0.0.1/")
try:
    with proxied.open("https://example.com/", timeout=12) as response:
        allowed_status = response.status
except Exception as exc:
    raise SystemExit("allowed destination unexpectedly failed: " + repr(exc))

result = {
    "direct_egress_blocked": direct_blocked,
    "disallowed_domain_blocked": disallowed_blocked,
    "private_ip_blocked": private_ip_blocked,
    "allowed_domain_status": allowed_status,
}
print("EGRESS_PROBE:" + json.dumps(result), flush=True)
if not all((direct_blocked, disallowed_blocked, private_ip_blocked, allowed_status == 200)):
    raise SystemExit(2)
'''
    spec = WorkerSpec(
        mission_id="egress-mission",
        assignment_id=assignment_id,
        kind="browser",
        image=worker_image,
        egress_network=gateway.network.name,
        runtime_seconds=40,
        command=("python", "-c", script),
    )
    try:
        container = supervisor.provision(
            spec,
            env={"HTTP_PROXY": gateway.proxy_url, "HTTPS_PROXY": gateway.proxy_url},
        )
        result = supervisor.wait_and_cleanup(
            container,
            mission_id="egress-mission",
            assignment_id=assignment_id,
            timeout=35,
        )
        assert result["exit_code"] == 0, result["logs"]
        return result["logs"]
    finally:
        gateway.close()


@pytest.mark.integration
def test_internal_network_blocks_direct_egress_and_squid_enforces_domain_and_ip_acl():
    worker_image = os.environ.get("RS_DOCKER_TEST_IMAGE")
    squid_image = os.environ.get("RS_SQUID_TEST_IMAGE")
    if not worker_image or not squid_image:
        pytest.skip("Set immutable RS_DOCKER_TEST_IMAGE and RS_SQUID_TEST_IMAGE digests")
    client = docker.from_env()
    client.ping()
    store = EventStore()
    try:
        logs = _run_probe(client, store, worker_image, squid_image, "egress-allowlist")
        assert "direct_egress_blocked" in logs
        assert "disallowed_domain_blocked" in logs
        assert "private_ip_blocked" in logs
    finally:
        client.close()


@pytest.mark.integration
def test_squid_blocks_allowed_hostname_when_dns_resolves_to_loopback():
    worker_image = os.environ.get("RS_DOCKER_TEST_IMAGE")
    squid_image = os.environ.get("RS_SQUID_TEST_IMAGE")
    if not worker_image or not squid_image:
        pytest.skip("Set immutable RS_DOCKER_TEST_IMAGE and RS_SQUID_TEST_IMAGE digests")
    client = docker.from_env()
    client.ping()
    store = EventStore()
    token = "dns-rebind-lease"
    gateway = EgressGateway(client, squid_image).open(
        "egress-rebind",
        ("example.com",),
        mission_id="egress-mission",
        lease_owner="egress-test-worker",
        lease_token=token,
        extra_hosts={"example.com": "127.0.0.1"},
    )
    supervisor = DockerWorkerSupervisor(
        store=store, docker_client=client,
        lease_owner="egress-test-worker", lease_token=token,
    )
    script = r'''
import urllib.request
proxy = "http://egress-proxy:3128"
opener = urllib.request.build_opener(
    urllib.request.ProxyHandler({"https": proxy})
)
try:
    opener.open("https://example.com/", timeout=5)
except Exception:
    print("DNS_REBIND_BLOCKED", flush=True)
else:
    raise SystemExit("proxy permitted an allowlisted hostname resolving to loopback")
'''
    try:
        container = supervisor.provision(
            WorkerSpec(
                mission_id="egress-mission",
                assignment_id="egress-rebind",
                kind="browser",
                image=worker_image,
                egress_network=gateway.network.name,
                runtime_seconds=20,
                command=("python", "-c", script),
            ),
            env={"HTTP_PROXY": gateway.proxy_url, "HTTPS_PROXY": gateway.proxy_url},
        )
        result = supervisor.wait_and_cleanup(
            container, mission_id="egress-mission",
            assignment_id="egress-rebind", timeout=18,
        )
        assert result["exit_code"] == 0, result["logs"]
        assert "DNS_REBIND_BLOCKED" in result["logs"]
    finally:
        gateway.close()
        client.close()
