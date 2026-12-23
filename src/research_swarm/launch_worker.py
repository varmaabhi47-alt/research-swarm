"""Run the trusted coordinator behind a per-UID, loopback-only Squid egress boundary."""
from __future__ import annotations

import argparse
import os
import secrets
import shutil
import socket
import subprocess
import sys
from urllib.parse import urlsplit

from research_swarm.egress_gateway import EgressGateway


def _firewall(binary: str, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    command = [binary, *args]
    if os.geteuid() != 0:
        sudo = shutil.which("sudo")
        if not sudo:
            raise RuntimeError("Coordinator egress enforcement requires sudo")
        command.insert(0, sudo)
    return subprocess.run(command, check=check, capture_output=True, text=True, timeout=5)


def _install_uid_egress_block(uid: int) -> list[tuple[str, tuple[str, ...]]]:
    rules = []
    try:
        for binary in ("iptables", "ip6tables"):
            executable = shutil.which(binary)
            if not executable:
                raise RuntimeError(
                    f"{binary} is required; refusing unrestricted coordinator egress"
                )
            rule = ("-m", "owner", "--uid-owner", str(uid), "!", "-o", "lo", "-j", "REJECT")
            if _firewall(executable, "-C", "OUTPUT", *rule, check=False).returncode == 0:
                raise RuntimeError(
                    "Coordinator egress firewall rule already exists; refusing ambiguous cleanup"
                )
            _firewall(executable, "-I", "OUTPUT", "1", *rule)
            rules.append((executable, rule))
        return rules
    except Exception:
        _remove_uid_egress_block(rules)
        raise


def _remove_uid_egress_block(rules: list[tuple[str, tuple[str, ...]]]) -> None:
    for binary, rule in reversed(rules):
        _firewall(binary, "-D", "OUTPUT", *rule, check=False)


def _proxy_domains() -> tuple[str, ...]:
    model_base = (
        os.getenv("OPENHANDS_BASE_URL")
        or os.getenv("NVIDIA_BASE_URL")
        or "https://integrate.api.nvidia.com/v1"
    )
    parsed = urlsplit(model_base)
    if parsed.scheme != "https" or not parsed.hostname or parsed.port not in (None, 443):
        raise ValueError("The coordinator model endpoint must be HTTPS on port 443")
    return tuple(dict.fromkeys(("api.cloudflare.com", parsed.hostname.lower())))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-missions", type=int, default=1)
    args = parser.parse_args(argv)
    if not 1 <= args.max_missions <= 3:
        parser.error("--max-missions must be between 1 and 3")
    if os.geteuid() == 0:
        raise RuntimeError("Run the coordinator as its dedicated unprivileged OS user, not root")
    if not os.getenv("NVIDIA_API_KEY") or not os.getenv("CLOUDFLARE_API_TOKEN"):
        raise RuntimeError("NVIDIA and Cloudflare credentials are required")

    try:
        import docker
    except ImportError as exc:
        raise RuntimeError("Install the runtime-supervisor dependency before launching") from exc

    client = docker.from_env()
    client.ping()
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        proxy_port = probe.getsockname()[1]

    session = EgressGateway(
        client,
        os.environ["RS_SQUID_IMAGE"],
    ).open(
        "coordinator-egress",
        _proxy_domains(),
        mission_id="coordinator",
        lease_owner=f"uid-{os.geteuid()}",
        lease_token=secrets.token_urlsafe(32),
        host_port=proxy_port,
        resource_kind="coordinator-egress",
    )
    rules: list[tuple[str, tuple[str, ...]]] = []
    try:
        rules = _install_uid_egress_block(os.geteuid())
        environment = os.environ.copy()
        environment.update({
            "HTTP_PROXY": session.proxy_url,
            "HTTPS_PROXY": session.proxy_url,
            "http_proxy": session.proxy_url,
            "https_proxy": session.proxy_url,
            "NO_PROXY": "localhost,127.0.0.1,::1",
            "no_proxy": "localhost,127.0.0.1,::1",
            "RS_COORDINATOR_EGRESS_ENFORCED": "1",
        })
        return subprocess.run(
            [sys.executable, "-m", "research_swarm.run_worker",
             "--max-missions", str(args.max_missions)],
            env=environment,
            check=False,
        ).returncode
    finally:
        try:
            _remove_uid_egress_block(rules)
        finally:
            try:
                session.close()
            finally:
                client.close()


if __name__ == "__main__":
    raise SystemExit(main())
