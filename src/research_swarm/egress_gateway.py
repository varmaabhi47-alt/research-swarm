"""Per-assignment Squid egress gateway on an internal-only Docker network."""
from __future__ import annotations

import hashlib
import logging
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from research_swarm.runtime_policy import _valid_domain_pattern

logger = logging.getLogger(__name__)


@dataclass
class EgressSession:
    network: Any
    gateway: Any
    config_path: Path
    proxy_url: str
    bridge_interface: str
    subnet: str

    def close(self) -> None:
        EgressGateway._remove_host_firewall(self.bridge_interface, self.subnet)
        try:
            self.gateway.remove(force=True, v=True)
        finally:
            try:
                self.network.remove()
            finally:
                self.config_path.unlink(missing_ok=True)


class EgressGateway:
    """Create and tear down a one-assignment isolated network and Squid proxy."""

    def __init__(self, docker_client: Any, image: str) -> None:
        if not image or ("@sha256:" not in image and not image.startswith("sha256:")):
            raise ValueError("Squid gateway image must be pinned by immutable digest")
        self.client = docker_client
        self.image = image

    @staticmethod
    def _iptables(*args: str, check: bool = True) -> subprocess.CompletedProcess:
        binary = shutil.which("iptables")
        if not binary:
            raise RuntimeError("iptables is required for enforced worker egress isolation")
        command = [binary, *args]
        if hasattr(os, "geteuid") and os.geteuid() != 0:
            sudo = shutil.which("sudo")
            if not sudo:
                raise RuntimeError("Root or passwordless sudo is required for egress firewall rules")
            command.insert(0, sudo)
        return subprocess.run(command, check=check, capture_output=True, text=True, timeout=5)

    @classmethod
    def _install_host_firewall(cls, bridge_interface: str, subnet: str) -> None:
        input_drop = ["-i", bridge_interface, "-s", subnet, "-j", "DROP"]
        input_established = [
            "-i", bridge_interface, "-s", subnet,
            "-m", "conntrack", "--ctstate", "ESTABLISHED,RELATED", "-j", "ACCEPT",
        ]
        forward_rule = [
            "-i", bridge_interface, "-s", subnet, "!", "-d", subnet, "-j", "DROP"
        ]
        forward_established = [
            "-i", bridge_interface, "-s", subnet,
            "-m", "conntrack", "--ctstate", "ESTABLISHED,RELATED", "-j", "ACCEPT",
        ]
        for chain, rule in (("INPUT", input_drop), ("DOCKER-USER", forward_rule)):
            exists = cls._iptables("-C", chain, *rule, check=False)
            if exists.returncode != 0:
                cls._iptables("-I", chain, "1", *rule)
        # Allow only return traffic for host-initiated connections (e.g. the
        # OpenHands Agent Server health/API port published on loopback). New
        # connections from a worker to host services remain blocked below.
        for chain, rule in (
            ("INPUT", input_established),
            ("DOCKER-USER", forward_established),
        ):
            exists = cls._iptables("-C", chain, *rule, check=False)
            if exists.returncode != 0:
                cls._iptables("-I", chain, "1", *rule)

    @classmethod
    def _remove_host_firewall(cls, bridge_interface: str, subnet: str) -> None:
        input_drop = ["-i", bridge_interface, "-s", subnet, "-j", "DROP"]
        input_established = [
            "-i", bridge_interface, "-s", subnet,
            "-m", "conntrack", "--ctstate", "ESTABLISHED,RELATED", "-j", "ACCEPT",
        ]
        forward_rule = [
            "-i", bridge_interface, "-s", subnet, "!", "-d", subnet, "-j", "DROP"
        ]
        forward_established = [
            "-i", bridge_interface, "-s", subnet,
            "-m", "conntrack", "--ctstate", "ESTABLISHED,RELATED", "-j", "ACCEPT",
        ]
        for chain, rule in (
            ("INPUT", input_established),
            ("INPUT", input_drop),
            ("DOCKER-USER", forward_established),
            ("DOCKER-USER", forward_rule),
        ):
            try:
                cls._iptables("-D", chain, *rule, check=False)
            except (OSError, subprocess.SubprocessError, RuntimeError):
                continue

    @staticmethod
    def _config(domains: tuple[str, ...]) -> str:
        if not domains or len(domains) > 40:
            raise ValueError("Browser allowlist must contain 1-40 domains")
        normalized = tuple(dict.fromkeys(domain.lower().rstrip(".") for domain in domains))
        if any(not _valid_domain_pattern(domain) or domain.startswith("*.") for domain in normalized):
            raise ValueError("Only exact DNS domain names are accepted by the egress gateway")
        entries = " ".join(normalized)
        return f"""http_port 3128
pid_filename /tmp/squid.pid
acl Safe_ports port 443
acl SSL_ports port 443
acl CONNECT method CONNECT
acl allowed_domains dstdomain {entries}
acl blocked_destinations dst 0.0.0.0/8 10.0.0.0/8 100.64.0.0/10 127.0.0.0/8 169.254.0.0/16 172.16.0.0/12 192.0.0.0/24 192.0.2.0/24 192.168.0.0/16 198.18.0.0/15 198.51.100.0/24 203.0.113.0/24 224.0.0.0/4 240.0.0.0/4 ::/128 ::1/128 fc00::/7 fe80::/10
http_access deny !Safe_ports
http_access deny CONNECT !SSL_ports
http_access deny blocked_destinations
http_access allow allowed_domains
http_access deny all
cache deny all
access_log stdio:/dev/stdout
cache_log /dev/stderr
forwarded_for delete
via off
"""

    def open(
        self,
        assignment_id: str,
        domains: tuple[str, ...],
        *,
        mission_id: str,
        lease_owner: str,
        lease_token: str,
        extra_hosts: dict[str, str] | None = None,
        host_port: int | None = None,
        resource_kind: str = "egress-network",
    ) -> EgressSession:
        path: Path | None = None
        network = None
        gateway = None
        bridge_interface: str | None = None
        subnet: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", prefix="research-swarm-squid-", suffix=".conf", delete=False
            ) as config:
                path = Path(config.name)
                config.write(self._config(domains))
            os.chmod(path, 0o644)
            network = self.client.networks.create(
                name=f"rs-egress-{assignment_id[:12]}",
                driver="bridge",
                internal=True,
                enable_ipv6=False,
                labels={
                    "research-swarm.managed": "true",
                    "research-swarm.assignment": assignment_id,
                    "research-swarm.mission": mission_id,
                    "research-swarm.lease-owner": lease_owner,
                    "research-swarm.lease-token-sha256": hashlib.sha256(
                        lease_token.encode()
                    ).hexdigest(),
                    "research-swarm.kind": resource_kind,
                },
            )
            bridge_interface = "br-" + network.id[:12]
            network.reload()
            ipam = network.attrs.get("IPAM", {}).get("Config", [])
            subnet = ipam[0].get("Subnet") if ipam else None
            if not subnet or network.attrs.get("EnableIPv6"):
                raise RuntimeError("Egress network must use one IPv4 subnet with IPv6 disabled")
            self._install_host_firewall(bridge_interface, subnet)
            gateway = self.client.containers.run(
                image=self.image,
                entrypoint=["/usr/sbin/squid"],
                command=["-N", "-f", "/etc/squid/squid.conf"],
                detach=True,
                network="bridge",
                ports={"3128/tcp": ("127.0.0.1", host_port)} if host_port else None,
                extra_hosts=extra_hosts or {},
                read_only=True,
                cap_drop=["ALL"],
                security_opt=["no-new-privileges:true"],
                user="13:13",
                tmpfs={
                    "/var/spool/squid": "rw,noexec,nosuid,size=64m,uid=13,gid=13",
                    "/var/log/squid": "rw,noexec,nosuid,size=16m,uid=13,gid=13",
                    "/tmp": "rw,noexec,nosuid,size=16m,uid=13,gid=13",
                    "/var/cache/squid": "rw,noexec,nosuid,size=32m,uid=13,gid=13",
                },
                volumes={str(path): {"bind": "/etc/squid/squid.conf", "mode": "ro"}},
                labels={
                    "research-swarm.managed": "true",
                    "research-swarm.assignment": assignment_id,
                    "research-swarm.mission": mission_id,
                    "research-swarm.kind": resource_kind + "-gateway",
                },
            )
            network.connect(gateway, aliases=["egress-proxy"])
            network.reload()
            gateway.reload()
            if gateway.status != "running":
                try:
                    details = gateway.logs(stdout=True, stderr=True, tail=80).decode(
                        "utf-8", errors="replace"
                    )[-4000:]
                except (OSError, RuntimeError, AttributeError):
                    details = "Container logs unavailable"
                state = gateway.attrs.get("State", {})
                raise RuntimeError(
                    "Squid egress gateway failed to start "
                    f"(exit={state.get('ExitCode')}, error={state.get('Error')}): {details}"
                )
            if not network.attrs.get("Internal"):
                raise RuntimeError("Docker did not create an internal-only worker network")
            return EgressSession(
                network, gateway, path,
                f"http://127.0.0.1:{host_port}" if host_port else "http://egress-proxy:3128",
                bridge_interface, subnet,
            )
        except Exception:
            if gateway is not None:
                try:
                    gateway.remove(force=True, v=True)
                except Exception as exc:  # noqa: BLE001
                    logger.debug("Failed to remove a partially created Squid gateway: %s", exc)
            if bridge_interface and subnet:
                self._remove_host_firewall(bridge_interface, subnet)
            if network is not None:
                try:
                    network.remove()
                except Exception as exc:  # noqa: BLE001
                    logger.debug("Failed to remove a partially created egress network: %s", exc)
            if path is not None:
                path.unlink(missing_ok=True)
            raise
