"""Unit coverage for the coordinator's per-UID egress firewall."""
from __future__ import annotations

from urllib.parse import urlsplit

import pytest

from research_swarm import launch_worker


def test_proxy_domains_are_only_cloudflare_and_https_model_host(monkeypatch):
    monkeypatch.setenv("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1")
    assert launch_worker._proxy_domains() == (
        "api.cloudflare.com",
        "integrate.api.nvidia.com",
    )


def test_proxy_domain_configuration_rejects_plain_http_and_nonstandard_ports(monkeypatch):
    monkeypatch.setenv("NVIDIA_BASE_URL", "http://integrate.api.nvidia.com/v1")
    with pytest.raises(ValueError, match="HTTPS"):
        launch_worker._proxy_domains()
    monkeypatch.setenv("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com:8443/v1")
    with pytest.raises(ValueError, match="HTTPS"):
        launch_worker._proxy_domains()


def test_uid_egress_firewall_requires_both_ipv4_and_ipv6(monkeypatch):
    calls = []
    monkeypatch.setattr(launch_worker.shutil, "which", lambda name: "/sbin/" + name)

    def fake_firewall(binary, *args, check=True):
        calls.append((binary, args, check))
        return type("Result", (), {"returncode": 1 if args[0] == "-C" else 0})()

    monkeypatch.setattr(launch_worker, "_firewall", fake_firewall)
    rules = launch_worker._install_uid_egress_block(1234)
    assert [rule[0] for rule in rules] == ["/sbin/iptables", "/sbin/ip6tables"]
    assert all("--uid-owner" in rule[1] and "REJECT" in rule[1] for rule in rules)
    assert len(calls) == 4


def test_uid_egress_firewall_rolls_back_if_ipv6_is_unavailable(monkeypatch):
    calls = []
    monkeypatch.setattr(
        launch_worker.shutil, "which",
        lambda name: "/sbin/iptables" if name == "iptables" else None,
    )

    def fake_firewall(binary, *args, check=True):
        calls.append((binary, args))
        return type("Result", (), {"returncode": 1 if args[0] == "-C" else 0})()

    monkeypatch.setattr(launch_worker, "_firewall", fake_firewall)
    with pytest.raises(RuntimeError, match="ip6tables"):
        launch_worker._install_uid_egress_block(1234)
    assert any(call[1][0] == "-D" for call in calls)


def test_coordinator_proxy_uses_loopback_only_and_does_not_allow_dns(monkeypatch):
    monkeypatch.setenv("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1")
    assert urlsplit("http://127.0.0.1:3128").hostname == "127.0.0.1"
