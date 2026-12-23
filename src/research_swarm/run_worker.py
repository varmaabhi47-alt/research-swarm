"""Run a bounded batch of queued missions in an ephemeral GitHub Actions runner."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from typing import Any
from urllib.parse import urlsplit

from research_swarm.assignment_dispatcher import DockerAssignmentDispatcher
from research_swarm.mission_runtime import MissionStore
from research_swarm.mission_worker import MissionWorker
from research_swarm.nvidia_agents import create_nvidia_mission_graph
from research_swarm.persistence import D1CheckpointSaver
from research_swarm.runtime_supervisor import DockerWorkerSupervisor
from research_swarm.specialist_catalog import SPECIALISTS


def _verify_coordinator_egress_guard() -> None:
    if os.geteuid() == 0:
        raise RuntimeError("The isolated coordinator must run unprivileged")
    if os.getenv("RS_COORDINATOR_EGRESS_ENFORCED") != "1":
        raise RuntimeError("Isolated mode must be launched through launch_worker")
    proxy = urlsplit(os.getenv("HTTPS_PROXY", ""))
    if proxy.scheme != "http" or proxy.hostname != "127.0.0.1" or not proxy.port:
        raise RuntimeError("Coordinator must use the loopback-only Squid proxy")
    for key in ("HTTP_PROXY", "http_proxy", "https_proxy"):
        candidate = urlsplit(os.getenv(key, ""))
        if (
            candidate.scheme != "http"
            or candidate.hostname != "127.0.0.1"
            or candidate.port != proxy.port
        ):
            raise RuntimeError(f"Coordinator {key} must use the same loopback Squid proxy")
    for binary in ("iptables", "ip6tables"):
        executable = shutil.which(binary)
        sudo = shutil.which("sudo")
        if not executable or not sudo:
            raise RuntimeError("iptables, ip6tables and sudo are required")
        rule = ("-m", "owner", "--uid-owner", str(os.geteuid()), "!", "-o", "lo", "-j", "REJECT")
        checked = subprocess.run([sudo, executable, "-C", "OUTPUT", *rule], check=False, capture_output=True, text=True, timeout=5)
        if checked.returncode != 0:
            raise RuntimeError("Coordinator egress firewall rule is not installed")

def build_worker() -> MissionWorker:
    """Construct the coordinator using only D1 and the configured NVIDIA API."""
    saver = D1CheckpointSaver()
    store = MissionStore(saver)
    mode = os.getenv("RS_WORKER_MODE", "local").strip().lower()
    if mode not in {"local", "isolated"}:
        raise ValueError("RS_WORKER_MODE must be 'local' or 'isolated'")
    dispatcher = None
    if mode == "isolated":
        _verify_coordinator_egress_guard()
        required = {
            "RS_BROWSER_WORKER_IMAGE": os.getenv("RS_BROWSER_WORKER_IMAGE"),
            "RS_SQUID_IMAGE": os.getenv("RS_SQUID_IMAGE"),
            "OPENHANDS_AGENT_SERVER_IMAGE": os.getenv("OPENHANDS_AGENT_SERVER_IMAGE"),
        }
        missing = [key for key, value in required.items() if not value]
        if missing:
            raise RuntimeError(
                "Isolated worker mode is missing pinned image settings: " + ", ".join(missing)
            )
        try:
            import docker
        except ImportError as exc:
            raise RuntimeError("Install the runtime-supervisor extra for isolated mode") from exc
        client = docker.from_env()
        client.ping()
        supervisor = DockerWorkerSupervisor(store=store, docker_client=client)
        supervisor.reconcile_orphans()
        dispatcher = DockerAssignmentDispatcher(
            supervisor=supervisor,
            browser_image=required["RS_BROWSER_WORKER_IMAGE"],
            squid_image=required["RS_SQUID_IMAGE"],
            openhands_server_image=required["OPENHANDS_AGENT_SERVER_IMAGE"],
            workspace_root=os.getenv(
                "RS_WORKSPACE_ROOT", "/tmp/research-swarm-workspaces"
            ),
        )
    graph = create_nvidia_mission_graph(
        specialist_names=list(SPECIALISTS),
        checkpointer=saver,
        max_assignments=8,
        max_task_chars=12_000,
        use_deep_agents=False,
        assignment_dispatcher=dispatcher,
    )
    worker_id = (
        f"gha-{os.getenv('GITHUB_RUN_ID', 'local')}-"
        f"{os.getenv('GITHUB_RUN_ATTEMPT', '1')}-{socket.gethostname()}"
    )[:120]
    return MissionWorker(
        store=store,
        graph=graph,
        worker_id=worker_id,
        lease_seconds=180,
        heartbeat_interval=45,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-missions", type=int, default=1)
    args = parser.parse_args(argv)
    if not 1 <= args.max_missions <= 3:
        parser.error("--max-missions must be between 1 and 3")

    worker = build_worker()
    outcomes: list[dict[str, Any]] = []
    for _ in range(args.max_missions):
        started = time.monotonic()
        result = worker.run_once()
        if result is None:
            print(json.dumps({"status": "idle", "processed": len(outcomes)}), flush=True)
            return 0
        summary = {
            "mission_id": result.get("mission_id"),
            "status": result.get("status"),
            "error": result.get("error"),
            "elapsed_seconds": round(time.monotonic() - started, 2),
        }
        outcomes.append(summary)
        print(json.dumps(summary, sort_keys=True), flush=True)
        if result.get("status") != "completed":
            print(
                json.dumps(
                    {
                        "status": "batch_failed",
                        "processed": len(outcomes),
                        "failed_mission_id": result.get("mission_id"),
                    },
                    sort_keys=True,
                ),
                flush=True,
            )
            return 1
    print(json.dumps({"status": "batch_finished", "processed": len(outcomes)}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
