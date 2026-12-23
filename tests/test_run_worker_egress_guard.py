"""Coordinator must prove network enforcement before starting isolated missions."""
import pytest

from research_swarm import run_worker


def test_isolated_mode_refuses_to_start_without_launcher_guard(monkeypatch):
    monkeypatch.setattr(run_worker.os, "geteuid", lambda: 1001)
    monkeypatch.delenv("RS_COORDINATOR_EGRESS_ENFORCED", raising=False)
    with pytest.raises(RuntimeError, match="launch_worker"):
        run_worker._verify_coordinator_egress_guard()


def test_isolated_mode_refuses_non_loopback_proxy(monkeypatch):
    monkeypatch.setattr(run_worker.os, "geteuid", lambda: 1001)
    monkeypatch.setenv("RS_COORDINATOR_EGRESS_ENFORCED", "1")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example.com:3128")
    with pytest.raises(RuntimeError, match="loopback-only"):
        run_worker._verify_coordinator_egress_guard()


def test_isolated_mode_requires_firewall_tools(monkeypatch):
    monkeypatch.setattr(run_worker.os, "geteuid", lambda: 1001)
    monkeypatch.setenv("RS_COORDINATOR_EGRESS_ENFORCED", "1")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:3128")
    monkeypatch.setattr(run_worker.shutil, "which", lambda name: None)
    with pytest.raises(RuntimeError, match="iptables"):
        run_worker._verify_coordinator_egress_guard()
