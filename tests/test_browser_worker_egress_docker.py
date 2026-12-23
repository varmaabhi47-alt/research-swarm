"""Exercise the actual Browser Use worker image's Chromium proxy route in Docker."""
from __future__ import annotations

import os

import pytest

from research_swarm.egress_gateway import EgressGateway
from research_swarm.runtime_supervisor import DockerWorkerSupervisor, WorkerSpec

try:
    import docker
except ImportError:
    docker = None


pytestmark = pytest.mark.skipif(docker is None, reason="Docker SDK is optional")


class Store:
    def append_event(self, mission_id, event_type, payload, **lease):
        return {"mission_id": mission_id}


@pytest.mark.integration
def test_chromium_uses_squid_proxy_and_cannot_bypass_it():
    browser_image = os.environ.get("RS_BROWSER_WORKER_IMAGE")
    squid_image = os.environ.get("RS_SQUID_TEST_IMAGE")
    if not browser_image or not squid_image:
        pytest.skip("Set the locally built browser image ID and immutable Squid image digest")
    client = docker.from_env()
    client.ping()
    token = "browser-chromium-test-lease"
    gateway = EgressGateway(client, squid_image).open(
        "browser-chromium-proxy",
        ("example.com",),
        mission_id="browser-chromium-mission",
        lease_owner="browser-chromium-test",
        lease_token=token,
    )
    supervisor = DockerWorkerSupervisor(
        store=Store(), docker_client=client,
        lease_owner="browser-chromium-test", lease_token=token,
    )
    script = r'''
import json
import socket
from playwright.sync_api import sync_playwright

proxy = "http://egress-proxy:3128"
direct_blocked = True
try:
    socket.create_connection(("1.1.1.1", 443), timeout=2)
    direct_blocked = False
except OSError:
    pass

with sync_playwright() as playwright:
    browser = playwright.chromium.launch(
        headless=True,
        proxy={"server": proxy},
        args=["--remote-debugging-port=9222", "--remote-allow-origins=*"],
    )
    try:
        page = browser.new_page()
        response = page.goto("https://example.com/", wait_until="domcontentloaded", timeout=15000)
        allowed_status = response.status if response else 0
        disallowed_blocked = False
        try:
            page.goto("https://example.org/", wait_until="domcontentloaded", timeout=8000)
        except Exception:
            disallowed_blocked = True
        result = {
            "direct_egress_blocked": direct_blocked,
            "allowed_status": allowed_status,
            "disallowed_blocked": disallowed_blocked,
        }
        print("BROWSER_PROXY_PROBE:" + json.dumps(result), flush=True)
        if not (direct_blocked and allowed_status == 200 and disallowed_blocked):
            raise SystemExit(2)
    finally:
        browser.close()
'''
    try:
        container = supervisor.provision(
            WorkerSpec(
                mission_id="browser-chromium-mission",
                assignment_id="browser-chromium-proxy",
                kind="browser",
                image=browser_image,
                egress_network=gateway.network.name,
                runtime_seconds=50,
                entrypoint=("python",),
                command=("-c", script),
            ),
            env={
                "HTTP_PROXY": gateway.proxy_url,
                "HTTPS_PROXY": gateway.proxy_url,
                "RS_EGRESS_PROXY": gateway.proxy_url,
                "HOME": "/tmp",
            },
        )
        result = supervisor.wait_and_cleanup(
            container,
            mission_id="browser-chromium-mission",
            assignment_id="browser-chromium-proxy",
            timeout=45,
        )
        assert result["exit_code"] == 0, result["logs"]
        assert '"allowed_status": 200' in result["logs"]
        assert '"direct_egress_blocked": true' in result["logs"]
        assert '"disallowed_blocked": true' in result["logs"]
    finally:
        gateway.close()
        client.close()
