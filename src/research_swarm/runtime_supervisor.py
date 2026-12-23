"""Trusted supervisor for disposable coding and browser worker containers.

Only this process receives Docker daemon access. Worker containers never receive
the Docker socket, coordinator secrets, or each other's workspaces. Browser
workers require a separately provisioned egress-filtered Docker network.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from research_swarm.mission_runtime import MissionStore

_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_SECRET_ASSIGNMENT = re.compile(r"(?i)\b(api[_-]?key|token|authorization|password)\b(\s*[:=]\s*|\s+)([^\s,;]+)")
_BEARER_SECRET = re.compile(r"(?i)\bBearer\s+[^\s,;]+")
_PROVIDER_SECRET = re.compile(r"\b(?:nvapi-|sk-)[A-Za-z0-9_-]{12,}\b")
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class WorkerSpec:
    mission_id: str
    assignment_id: str
    kind: str
    image: str
    workspace_path: str | None = None
    egress_network: str | None = None
    memory_limit: str = "2g"
    cpu_limit: float = 2.0
    pids_limit: int = 256
    runtime_seconds: int = 900
    command: tuple[str, ...] | None = None
    entrypoint: tuple[str, ...] | None = None

    def validate(self) -> None:
        for value, name in ((self.mission_id, "mission_id"),
                            (self.assignment_id, "assignment_id")):
            if not _SAFE_ID.fullmatch(value):
                raise ValueError(f"Invalid {name}")
        if self.kind not in {"coding", "browser"}:
            raise ValueError("Worker kind must be coding or browser")
        if not self.image or ("@sha256:" not in self.image and not self.image.startswith("sha256:")):
            raise ValueError("Worker images must be pinned by immutable sha256 digest")
        if not 0 < self.cpu_limit <= 4 or not 64 <= self.pids_limit <= 1024:
            raise ValueError("Worker resource limits are outside permitted bounds")
        if not 1 <= self.runtime_seconds <= 3600:
            raise ValueError("Worker runtime must be between 1 and 3600 seconds")
        if self.entrypoint is not None and (
            not self.entrypoint or any(not isinstance(part, str) or not part for part in self.entrypoint)
        ):
            raise ValueError("Worker entrypoint must be a non-empty tuple of non-empty strings")
        if self.command is not None and (
            not self.command or any(not isinstance(part, str) or not part for part in self.command)
        ):
            raise ValueError("Worker command must be a non-empty tuple of non-empty strings")
        if self.kind == "coding":
            if not self.workspace_path:
                raise ValueError("Coding worker requires an assigned workspace")
            path = Path(self.workspace_path).resolve(strict=True)
            if not path.is_dir():
                raise ValueError("Coding workspace must be an existing directory")
            if self.egress_network:
                raise ValueError("Coding workers must have networking disabled")
        else:
            if self.workspace_path:
                raise ValueError("Browser workers must not mount the coding workspace")
            if not self.egress_network:
                raise ValueError("Browser workers require an egress-filtered Docker network")


class DockerWorkerSupervisor:
    """Create, monitor, event, stop, and remove one container per assignment."""

    def __init__(
        self,
        *,
        store: MissionStore,
        docker_client: Any | None = None,
        event_sink: Callable[[str, dict[str, Any]], None] | None = None,
        lease_owner: str | None = None,
        lease_token: str | None = None,
    ) -> None:
        if (lease_owner is None) != (lease_token is None):
            raise ValueError("lease_owner and lease_token must be supplied together")
        self.store = store
        self._client = docker_client
        self.event_sink = event_sink
        self.lease_owner = lease_owner
        self.lease_token = lease_token

    def _docker(self) -> Any:
        if self._client is None:
            try:
                import docker
            except ImportError as exc:
                raise RuntimeError("Install the runtime-supervisor extra in the trusted host") from exc
            self._client = docker.from_env()
            self._client.ping()
        return self._client

    def _emit(self, mission_id: str, event_type: str, payload: dict[str, Any]) -> None:
        safe_payload = json.loads(json.dumps(payload, default=str)) 
        if self.lease_owner and self.lease_token:
            self.store.append_event(
                mission_id, event_type, safe_payload,
                worker_id=self.lease_owner, lease_token=self.lease_token,
            )
        else:
            self.store.append_event(mission_id, event_type, safe_payload)
        if self.event_sink:
            self.event_sink(mission_id, {"type": event_type, **safe_payload})

    def provision(self, spec: WorkerSpec, *, env: dict[str, str] | None = None) -> Any:
        """Provision a hardened disposable container; no secrets are inherited."""
        spec.validate()
        if env and any(key.upper().startswith(("CLOUDFLARE_", "GITHUB_", "AWS_", "SSH_"))
                       for key in env):
            raise ValueError("Coordinator and infrastructure credentials cannot enter workers")
        labels = {
            "research-swarm.managed": "true",
            "research-swarm.mission": spec.mission_id,
            "research-swarm.assignment": spec.assignment_id,
            "research-swarm.kind": spec.kind,
        }
        if self.lease_owner and self.lease_token:
            labels["research-swarm.lease-owner"] = self.lease_owner
            labels["research-swarm.lease-token-sha256"] = hashlib.sha256(
                self.lease_token.encode()
            ).hexdigest()
        kwargs: dict[str, Any] = {
            "image": spec.image,
            "detach": True,
            "init": True,
            "read_only": True,
            "user": "1000:1000",
            "cap_drop": ["ALL"],
            "security_opt": ["no-new-privileges:true"],
            "mem_limit": spec.memory_limit,
            "nano_cpus": int(spec.cpu_limit * 1_000_000_000),
            "pids_limit": spec.pids_limit,
            "network_mode": spec.egress_network if spec.kind == "browser" else "none",
            "environment": dict(env or {}),
            "labels": labels,
            "tmpfs": {"/tmp": "rw,noexec,nosuid,size=256m"},
        }
        if spec.kind == "coding":
            kwargs["volumes"] = {
                str(Path(spec.workspace_path).resolve(strict=True)): {
                    "bind": "/workspace", "mode": "rw"
                }
            }
        if spec.entrypoint is not None:
            kwargs["entrypoint"] = list(spec.entrypoint)
        if spec.command is not None:
            kwargs["command"] = list(spec.command)
        client = self._docker()
        if spec.kind == "browser":
            network = client.networks.get(spec.egress_network)
            network.reload()
            if not network.attrs.get("Internal"):
                raise ValueError("Browser workers may only join a Docker internal network")
            gateway_ids = {
                item.id for item in client.containers.list(
                    all=True,
                    filters={"label": [
                        f"research-swarm.assignment={spec.assignment_id}",
                        "research-swarm.kind=egress-network-gateway",
                    ]},
                )
            }
            attached = set((network.attrs.get("Containers") or {}).keys())
            if not gateway_ids.intersection(attached):
                raise ValueError("Browser worker network has no attached managed egress gateway")
            if not env or env.get("HTTP_PROXY") != "http://egress-proxy:3128":
                raise ValueError("Browser workers must use the enforced egress proxy")
        container = client.containers.run(**kwargs)
        try:
            self._emit(spec.mission_id, "worker_provisioned", {
                "assignment_id": spec.assignment_id, "worker_id": container.id,
                "kind": spec.kind, "image": spec.image,
                "runtime_seconds": spec.runtime_seconds,
            })
        except Exception:
            container.stop(timeout=2)
            container.remove(force=True)
            raise
        return container

    def record_event(self, mission_id: str, assignment_id: str, worker_id: str,
                     event: dict[str, Any]) -> None:
        """Persist a bounded worker event without trusting its supplied identity."""
        if not _SAFE_ID.fullmatch(assignment_id):
            raise ValueError("Invalid assignment_id")
        kind = str(event.get("kind") or event.get("type") or "worker_event")[:80]
        message = str(event.get("message") or event.get("content") or "")[:4000]
        message = _SECRET_ASSIGNMENT.sub(r"\1\2[REDACTED]", message)
        message = _BEARER_SECRET.sub("Bearer [REDACTED]", message)
        message = _PROVIDER_SECRET.sub("[REDACTED]", message)
        payload = {
            "assignment_id": assignment_id,
            "worker_id": worker_id[:128],
            "kind": kind,
            "message": message,
            "timestamp": int(time.time()),
        }
        self._emit(mission_id, "worker_activity", payload)

    def stream_worker_events(
        self, *, mission_id: str, assignment_id: str, worker_id: str,
        container: Any, stop_event: threading.Event, max_events: int = 10_000,
    ) -> int:
        """Stream structured Browser Use stdout events into lease-fenced D1 events."""
        count = 0
        try:
            for raw in container.logs(stdout=True, stderr=False, stream=True, follow=True):
                if stop_event.is_set() or count >= max_events:
                    break
                line = raw.decode("utf-8", errors="replace").strip()
                prefix = "RESEARCH_SWARM_EVENT:"
                if not line.startswith(prefix):
                    continue
                try:
                    event = json.loads(line[len(prefix):])
                except json.JSONDecodeError:
                    continue
                if isinstance(event, dict):
                    self.record_event(mission_id, assignment_id, worker_id, event)
                    count += 1
        except Exception:
            if not stop_event.is_set():
                raise
        return count

    def stream_agent_server_events(
        self, *, mission_id: str, assignment_id: str, worker_id: str,
        websocket_url: str, api_key: str, stop_event: threading.Event,
        max_events: int = 10_000,
    ) -> int:
        """Relay OpenHands Agent Server WebSocket events into durable mission events."""
        if not websocket_url.startswith("ws://127.0.0.1:") and not websocket_url.startswith("wss://"):
            raise ValueError("Agent Server stream must use loopback or TLS")
        try:
            import websocket
        except ImportError as exc:
            raise RuntimeError("Install websocket-client in the trusted supervisor") from exc
        ws = websocket.create_connection(
            websocket_url, header=[f"X-Session-API-Key: {api_key}"], timeout=2,
            enable_multithread=False,
        )
        count = 0
        try:
            while not stop_event.is_set() and count < max_events:
                try:
                    raw = ws.recv()
                except websocket.WebSocketTimeoutException:
                    continue
                if not raw:
                    break
                try:
                    event = json.loads(raw)
                except (TypeError, json.JSONDecodeError):
                    event = {"kind": "unparsed_event", "message": str(raw)}
                if not isinstance(event, dict):
                    event = {"kind": "worker_event", "message": str(event)}
                self.record_event(mission_id, assignment_id, worker_id, event)
                count += 1
        finally:
            ws.close()
        return count

    def wait_and_cleanup(
        self, container: Any, *, mission_id: str, assignment_id: str, timeout: int,
        event_thread: threading.Thread | None = None,
        event_stop_event: threading.Event | None = None,
    ) -> dict[str, Any]:
        """Wait, drain the worker event stream, capture status, then always remove."""
        started = time.monotonic()
        try:
            try:
                result = container.wait(timeout=timeout)
            except Exception as exc:
                if time.monotonic() - started >= timeout - 0.25:
                    self._emit(mission_id, "worker_timeout", {
                        "assignment_id": assignment_id, "worker_id": container.id,
                        "timeout_seconds": timeout,
                    })
                    raise TimeoutError(f"Worker exceeded {timeout} seconds") from exc
                raise
            if event_thread is not None:
                event_thread.join(timeout=5)
                if event_thread.is_alive() and event_stop_event is not None:
                    event_stop_event.set()
                    event_thread.join(timeout=2)
            logs = container.logs(stdout=True, stderr=True, tail=200)
            log_text = logs.decode("utf-8", errors="replace")
            try:
                container.reload()
            except Exception as exc:  # noqa: BLE001
                logger.debug("Unable to refresh worker state before cleanup: %s", exc)
            status = container.attrs.get("State", {}).get("Status", "unknown")
            exit_code = result.get("StatusCode") if isinstance(result, dict) else None
            self._emit(mission_id, "worker_exited", {
                "assignment_id": assignment_id, "worker_id": container.id,
                "status": status, "exit_code": exit_code,
            })
            return {"status": status, "exit_code": exit_code, "logs": log_text}
        finally:
            if event_thread is not None and event_thread.is_alive():
                if event_stop_event is not None:
                    event_stop_event.set()
                event_thread.join(timeout=2)
            try:
                container.stop(timeout=3)
            except Exception as exc:  # noqa: BLE001
                logger.debug("Worker graceful stop failed; forcing removal: %s", exc)
            try:
                container.remove(force=True, v=True)
            except Exception as exc:  # noqa: BLE001
                logger.debug("Worker force removal failed: %s", exc)
            try:
                self._emit(mission_id, "worker_cleaned", {
                    "assignment_id": assignment_id, "worker_id": container.id,
                })
            except Exception as exc:  # noqa: BLE001
                logger.debug("Worker cleanup event could not be persisted: %s", exc)


    def reconcile_orphans(self, *, now: int | None = None) -> list[str]:
        """Remove managed containers whose D1 mission lease is no longer live.

        A container is retained only when its mission is running, its lease is
        unexpired, and its owner/token fingerprint matches the current D1 row.
        Containers without verifiable lease labels are treated as stale.
        """
        timestamp = int(time.time()) if now is None else int(now)
        removed: list[str] = []
        client = self._docker()
        # SDK-managed OpenHands containers are attached to a mission-labelled
        # internal network; reclaim the network and every attached container
        # when its D1 lease is no longer live.
        for network in client.networks.list(filters={"label": "research-swarm.managed=true"}):
            labels = network.attrs.get("Labels") or {}
            if labels.get("research-swarm.kind", "").startswith("coordinator-egress"):
                continue
            mission_id = labels.get("research-swarm.mission")
            if not mission_id:
                continue
            mission = self.store.get_mission(mission_id)
            expected_hash = (
                hashlib.sha256(str(mission.get("lease_token", "")).encode()).hexdigest()
                if mission else ""
            )
            live = bool(
                mission
                and mission.get("status") == "running"
                and int(mission.get("lease_expires_at") or 0) > timestamp
                and mission.get("lease_owner") == labels.get("research-swarm.lease-owner")
                and expected_hash == labels.get("research-swarm.lease-token-sha256")
            )
            if live:
                continue
            network.reload()
            if labels.get("research-swarm.kind") in {"egress-network", "openhands-network", "openhands-egress-network"}:
                try:
                    from research_swarm.egress_gateway import EgressGateway
                    ipam = network.attrs.get("IPAM", {}).get("Config", [])
                    if ipam and ipam[0].get("Subnet"):
                        EgressGateway._remove_host_firewall(
                            "br-" + network.id[:12], ipam[0]["Subnet"]
                        )
                except Exception as exc:  # noqa: BLE001
                    logger.debug("Stale network firewall cleanup failed: %s", exc)
            for container_id in (network.attrs.get("Containers") or {}):
                try:
                    orphan = client.containers.get(container_id)
                    orphan.remove(force=True, v=True)
                    removed.append(container_id)
                except Exception as exc:  # noqa: BLE001
                    logger.debug("Failed to remove orphaned worker %s: %s", container_id, exc)
            try:
                network.remove()
            except Exception as exc:  # noqa: BLE001
                logger.debug("Failed to remove orphaned network %s: %s", network.name, exc)
        containers = client.containers.list(
            all=True, filters={"label": "research-swarm.managed=true"}
        )
        for container in containers:
            labels = container.labels or {}
            if labels.get("research-swarm.kind", "").startswith("coordinator-egress"):
                continue
            mission_id = labels.get("research-swarm.mission")
            if not mission_id:
                continue
            mission = self.store.get_mission(mission_id)
            expected_hash = (
                hashlib.sha256(str(mission.get("lease_token", "")).encode()).hexdigest()
                if mission else ""
            )
            live = bool(
                mission
                and mission.get("status") == "running"
                and int(mission.get("lease_expires_at") or 0) > timestamp
                and mission.get("lease_owner") == labels.get("research-swarm.lease-owner")
                and expected_hash == labels.get("research-swarm.lease-token-sha256")
            )
            if live:
                continue
            try:
                container.stop(timeout=2)
            except Exception as exc:  # noqa: BLE001
                # Force removal below handles an unresponsive worker.
                logger.debug("Orphan stop failed; forcing removal: %s", exc)
            try:
                container.remove(force=True, v=True)
                removed.append(container.id)
            except Exception as exc:  # noqa: BLE001
                logger.debug("Orphan removal failed: %s", exc)
        return removed

    def cancel(self, container: Any, *, mission_id: str, assignment_id: str) -> None:
        """Terminate a worker and remove its container and anonymous volumes."""
        try:
            container.stop(timeout=2)
        finally:
            container.remove(force=True, v=True)
            self._emit(mission_id, "worker_cancelled", {
                "assignment_id": assignment_id, "worker_id": container.id,
            })
