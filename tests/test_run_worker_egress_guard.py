"""Coordinator must prove network enforcement before starting isolated missions."""
import os
import shutil
import socket

import pytest

from research_swarm import launch_worker, run_worker


def test_isolated_mode_refuses_to_start_without_launcher_guard(monkeypatch):
    monkeypatch.setattr(run_worker.os, "geteuid", lambda: 1001)
    monkeypatch.delenv("RS_COORDINATOR_EGRESS_ENFORCED", raising=False)
    with pytest.raises(RuntimeError, match="launch_worker"):
        run_worker._verify_coordinator_egress_guard()


def test_isolated_mode_refuses_non_loopback_proxy(monkeypatch):
    monkeypatch.setattr(run_worker.os, "geteuid", lambda: 1001)
    monkeypatch.setenv("RS_COORDINATOR_EGRESS_ENFORCED", "1")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example.com:3128")
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.example.com:3128")
    with pytest.raises(RuntimeError, match="loopback-only"):
        run_worker._verify_coordinator_egress_guard()


def test_isolated_mode_requires_firewall_tools(monkeypatch):
    monkeypatch.setattr(run_worker.os, "geteuid", lambda: 1001)
    monkeypatch.setenv("RS_COORDINATOR_EGRESS_ENFORCED", "1")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:3128")
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:3128")
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:3128")
    monkeypatch.setenv("https_proxy", "http://127.0.0.1:3128")
    monkeypatch.setattr(run_worker.shutil, "which", lambda name: None)
    with pytest.raises(RuntimeError, match="iptables"):
        run_worker._verify_coordinator_egress_guard()


@pytest.mark.integration
def test_real_coordinator_uid_firewall_allows_loopback_and_blocks_direct_egress(monkeypatch):
    if not shutil.which("iptables") or not shutil.which("ip6tables") or not shutil.which("sudo"):
        pytest.skip("Host firewall tooling is unavailable")
    uid = os.geteuid()
    rules = launch_worker._install_uid_egress_block(uid)
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    try:
        monkeypatch.setenv("RS_COORDINATOR_EGRESS_ENFORCED", "1")
        for key in ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"):
            monkeypatch.setenv(key, "http://127.0.0.1:3128")
        run_worker._verify_coordinator_egress_guard()
        with socket.create_connection(server.getsockname(), timeout=2):
            pass
        direct = socket.socket()
        direct.settimeout(2)
        try:
            with pytest.raises(OSError):
                direct.connect(("1.1.1.1", 443))
        finally:
            direct.close()
    finally:
        server.close()
        launch_worker._remove_uid_egress_block(rules)
