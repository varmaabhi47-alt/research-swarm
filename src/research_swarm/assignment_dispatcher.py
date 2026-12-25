"""Real per-assignment OpenHands and Browser Use runtime dispatcher."""
from __future__ import annotations

import json
import logging
import os
import re
import secrets
import shutil
import tempfile
import threading
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from research_swarm.egress_gateway import EgressGateway
from research_swarm.runtime_policy import validate_browser_url
from research_swarm.runtime_supervisor import DockerWorkerSupervisor, WorkerSpec

_SAFE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
logger = logging.getLogger(__name__)

_OPENHANDS_WORKSPACE_START_LOCK = threading.Lock()


def _without_docker_auto_remove(command: list[str]) -> list[str]:
    """Keep failed OpenHands containers available long enough to collect exit state and logs."""
    return [argument for argument in command if argument != "--rm"]


def _container_failure_details(container: Any, error: Exception) -> str:
    """Return bounded, credential-redacted diagnostics before the container is removed."""
    try:
        container.reload()
        state = container.attrs.get("State", {})
    except Exception:  # noqa: BLE001
        state = {}
    try:
        raw_logs = container.logs(stdout=True, stderr=True, tail=120)
        logs = (
            raw_logs.decode("utf-8", errors="replace")
            if isinstance(raw_logs, bytes)
            else str(raw_logs)
        )
    except Exception as log_error:  # noqa: BLE001
        logs = f"Container logs unavailable: {type(log_error).__name__}"
    logs = re.sub(r"(?i)\bBearer\s+[^\s,;]+", "Bearer [REDACTED]", logs)
    logs = re.sub(r"\bnvapi-[A-Za-z0-9_-]{12,}\b", "[REDACTED]", logs)
    logs = re.sub(r"\bsk-[A-Za-z0-9_-]{12,}\b", "[REDACTED]", logs)
    logs = logs[-4000:]
    status = str(state.get("Status", "unknown"))[:40]
    exit_code = state.get("ExitCode", "unknown")
    return (
        f"{type(error).__name__}: {str(error)[:500]}; "
        f"container_status={status}; exit_code={exit_code}; logs={logs}"
    )


def _event_text(event: Any) -> str:
    action = getattr(event, "action", None)
    for value in (
        getattr(action, "message", None),
        getattr(action, "final_thought", None),
        getattr(event, "message", None),
    ):
        if isinstance(value, str) and value.strip():
            return value[:4000]
    message = getattr(event, "llm_message", None)
    content = getattr(message, "content", None)
    if isinstance(content, str):
        return content[:4000]
    if isinstance(content, list):
        return " ".join(
            part.text for part in content if isinstance(getattr(part, "text", None), str)
        )[:4000]
    return type(event).__name__



def _openhands_session_key() -> str:
    """Export the session key DockerWorkspace passes through to its container."""
    key = (
        os.environ.get("OH_SESSION_API_KEYS_0")
        or os.environ.get("SESSION_API_KEY")
        or secrets.token_urlsafe(32)
    )
    os.environ["OH_SESSION_API_KEYS_0"] = key
    return key

def _openhands_workspace(
    server_image: str,
    network: str,
    workspace_path: Path,
    proxy_url: str,
    docker_client: Any,
):
    """Use upstream DockerWorkspace with a hardened container and explicit model proxy."""
    import importlib

    from openhands.workspace import DockerWorkspace

    docker_module = importlib.import_module("openhands.workspace.docker.workspace")
    proxy_values = {
        "HTTP_PROXY": proxy_url,
        "HTTPS_PROXY": proxy_url,
        "http_proxy": proxy_url,
        "https_proxy": proxy_url,
        "NO_PROXY": "localhost,127.0.0.1,::1",
        "no_proxy": "localhost,127.0.0.1,::1",
    }
    proxy_keys = (*proxy_values, "ALL_PROXY", "all_proxy")
    # DockerWorkspace exposes its launcher hooks as module/class globals.
    # Serialize only construction so concurrent assignments cannot wrap or
    # restore each other's hooks; conversations still run concurrently.
    with _OPENHANDS_WORKSPACE_START_LOCK:
        session_key_env = "OH_SESSION_API_KEYS_0"
        original_env: dict[str, str | None] = {
            key: os.environ.get(key) for key in (*proxy_keys, session_key_env)
        }
        original_run_docker = docker_module._run_docker
        original_wait_for_health = docker_module.DockerWorkspace._wait_for_health
        session_key_value: str | None = None

        def secure_run_docker(command, process_env):
            command = list(command)
            if command[:2] == ["docker", "run"]:
                # DockerWorkspace defaults to --rm. That destroys crash logs
                # before its health-check loop can inspect a failed Agent Server.
                command = _without_docker_auto_remove(command)
                # An internal-only bridge has no default gateway, so Docker's
                # published-port mapping is accepted but not reachable.
                # Connect from the coordinator to the worker's private IP.
                index = 0
                while index < len(command):
                    if command[index] == "-p":
                        del command[index:index + 2]
                    else:
                        index += 1
                image_index = command.index(server_image)
                security_and_proxy_flags = [
                    "--cap-drop=ALL",
                    "--security-opt=no-new-privileges:true",
                    "--pids-limit=256",
                    "--memory=2g",
                    "--cpus=2",
                ]
                for key, value in proxy_values.items():
                    security_and_proxy_flags.extend(["-e", f"{key}={value}"])
                command[image_index:image_index] = security_and_proxy_flags
            # Keep coordinator health/auth probes direct. Proxy settings are
            # injected only into the worker container.
            env = dict(process_env)
            for key in proxy_keys:
                env.pop(key, None)
            # OpenHands' SDK constructs a bare "-e OH_SESSION_API_KEYS_0"
            # entry. Its subprocess environment can be a snapshot that predates
            # our os.environ update, so explicitly hand the credential to the
            # Docker CLI process without putting it in command-line arguments.
            if session_key_value:
                env[session_key_env] = session_key_value
            return original_run_docker(command, env)

        def wait_for_internal_container(self, *, timeout):
            container = docker_client.containers.get(self._container_id)
            container.reload()
            network_config = (
                container.attrs.get("NetworkSettings", {})
                .get("Networks", {})
                .get(network, {})
            )
            container_ip = network_config.get("IPAddress")
            if not container_ip:
                raise RuntimeError(
                    "OpenHands container has no IPv4 address on its internal egress network"
                )
            object.__setattr__(self, "host", f"http://{container_ip}:8000")
            try:
                return original_wait_for_health(self, timeout=timeout)
            except Exception as exc:
                # Preserve the real startup failure before DockerWorkspace's
                # constructor unwinds and its temporary resources are cleaned.
                details = _container_failure_details(container, exc)
                try:
                    container.remove(force=True, v=True)
                except Exception as cleanup_error:  # noqa: BLE001
                    logger.debug("Failed to remove unhealthy OpenHands container: %s", cleanup_error)
                raise RuntimeError(
                    f"OpenHands Agent Server health check failed: {details}"
                ) from exc

        docker_module._run_docker = secure_run_docker
        docker_module.DockerWorkspace._wait_for_health = wait_for_internal_container
        for key in proxy_keys:
            os.environ.pop(key, None)

        # DockerWorkspace passes this variable to Docker as an inherited
        # environment entry. api_key= configures the coordinator client, but
        # without exporting this variable the Agent Server starts unauthenticated
        # and refuses its 0.0.0.0 bind.
        session_api_key = _openhands_session_key()
        session_key_value = session_api_key
        try:
            return DockerWorkspace(
                server_image=server_image,
                api_key=session_api_key,
                network=network,
                volumes=[f"{workspace_path}:/workspace"],
                forward_env=["DEBUG"],
                detach_logs=False,
            )
        finally:
            docker_module._run_docker = original_run_docker
            docker_module.DockerWorkspace._wait_for_health = original_wait_for_health
            for key, original in original_env.items():
                if original is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = original



class DockerAssignmentDispatcher:
    """One OpenHands DockerWorkspace or Browser Use container per graph assignment."""

    def __init__(
        self,
        *,
        supervisor: DockerWorkerSupervisor,
        browser_image: str,
        squid_image: str,
        openhands_server_image: str,
        workspace_root: str,
        browser_timeout: int = 600,
        openhands_timeout: int = 900,
    ) -> None:
        for image, name in (
            (browser_image, "Browser Use"),
            (squid_image, "Squid"),
            (openhands_server_image, "OpenHands Agent Server"),
        ):
            if not image or ("@sha256:" not in image and not image.startswith("sha256:")):
                raise ValueError(f"{name} image must be pinned by immutable digest")
        root = Path(workspace_root).resolve()
        root.mkdir(parents=True, exist_ok=True)
        self.workspace_root = root
        self.supervisor = supervisor
        self.browser_image = browser_image
        self.squid_image = squid_image
        self.openhands_server_image = openhands_server_image
        self.browser_timeout = browser_timeout
        self.openhands_timeout = openhands_timeout
        self._active_lease: tuple[str, str, str] | None = None

    def bind_lease(self, mission_id: str, worker_id: str, lease_token: str) -> None:
        self._active_lease = (mission_id, worker_id, lease_token)
        self.supervisor.lease_owner = worker_id
        self.supervisor.lease_token = lease_token

    def unbind_lease(self) -> None:
        self._active_lease = None
        self.supervisor.lease_owner = None
        self.supervisor.lease_token = None

    def __call__(
        self,
        mission_id: str,
        assignment_id: str,
        specialist: str,
        runtime: str,
        objective: str,
        assignment: dict[str, Any],
    ) -> dict[str, Any]:
        if not _SAFE.fullmatch(assignment_id):
            raise ValueError("Invalid assignment identifier")
        if not self._active_lease or self._active_lease[0] != mission_id:
            raise RuntimeError("Assignment dispatch requires the active mission lease")
        self.supervisor._emit(mission_id, "worker_starting", {
            "assignment_id": assignment_id,
            "specialist": specialist,
            "runtime": runtime,
        })
        if runtime == "openhands":
            return self._run_openhands(mission_id, assignment_id, objective)
        if runtime == "browser_use":
            return self._run_browser(mission_id, assignment_id, objective, assignment)
        raise ValueError(f"Unsupported worker runtime: {runtime}")

    def _run_openhands(
        self, mission_id: str, assignment_id: str, objective: str
    ) -> dict[str, Any]:
        try:
            from openhands.sdk import Conversation
        except ImportError as exc:
            raise RuntimeError(
                "OpenHands Docker dispatch requires the Python 3.12 coding-runtime extra"
            ) from exc
        from research_swarm.coding_runtime import create_coding_agent

        client = self.supervisor._docker()
        lease = self._active_lease
        if lease is None:
            raise RuntimeError("OpenHands worker has no active mission lease")
        model_base = (
            os.getenv("OPENHANDS_BASE_URL")
            or os.getenv("NVIDIA_BASE_URL")
            or "https://integrate.api.nvidia.com/v1"
        )
        parsed_model = urlsplit(model_base)
        if parsed_model.scheme != "https" or not parsed_model.hostname or parsed_model.port not in (None, 443):
            raise ValueError("OpenHands model endpoint must be HTTPS on port 443")
        session = EgressGateway(client, self.squid_image).open(
            assignment_id + "-openhands", (parsed_model.hostname.lower(),),
            mission_id=mission_id, lease_owner=lease[1], lease_token=lease[2],
            resource_kind="openhands-egress-network",
        )
        network = session.network
        try:
            workspace_path = Path(tempfile.mkdtemp(
                prefix=f"rs-{assignment_id[:10]}-", dir=self.workspace_root
            ))
            # OpenHands runs as UID 10001; this unique ephemeral mount is writable only for the worker lifetime.\n            workspace_path.chmod(0o777)
        except Exception:
            session.close()
            raise
        conversation = None
        workspace = None
        event_count = 0

        def on_event(event: Any) -> None:
            nonlocal event_count
            event_count += 1
            container_id = getattr(workspace, "_container_id", None) or assignment_id
            self.supervisor.record_event(
                mission_id,
                assignment_id,
                str(container_id),
                {"kind": "openhands_" + type(event).__name__, "message": _event_text(event)},
            )

        try:
            self.supervisor.record_event(
                mission_id, assignment_id, assignment_id,
                {"kind": "openhands_container_starting", "message": "Provisioning OpenHands DockerWorkspace"},
            )
            workspace = _openhands_workspace(
                self.openhands_server_image, network.name, workspace_path,
                "http://egress-proxy:3128", client,
            )
            with workspace:
                container_id = str(workspace._container_id or assignment_id)
                docker_container = client.containers.get(container_id)
                docker_container.update(
                    mem_limit="2g",
                    nano_cpus=2_000_000_000,
                    pids_limit=256,
                )
                docker_container.reload()
                host_config = docker_container.attrs.get("HostConfig", {})
                config = docker_container.attrs.get("Config", {})
                security = host_config.get("SecurityOpt") or []
                if (
                    host_config.get("NetworkMode") != network.name
                    or host_config.get("ReadonlyRootfs")
                    or "ALL" not in (host_config.get("CapDrop") or [])
                    or not any("no-new-privileges" in item for item in security)
                    or config.get("User") in (None, "", "0", "root")
                ):
                    raise RuntimeError("OpenHands Agent Server container failed its sandbox policy")
                self.supervisor.record_event(
                    mission_id, assignment_id, container_id,
                    {"kind": "openhands_container_started", "message": "OpenHands Agent Server is healthy"},
                )
                agent = create_coding_agent()
                conversation = Conversation(
                    agent=agent,
                    workspace=workspace,
                    callbacks=[on_event],
                    max_iteration_per_run=40,
                )
                conversation.send_message(
                    objective
                    + "\nReturn a concise final report. Separate observed evidence from "
                    + "assumptions; never invent citations or claim unperformed work."
                )
                run_errors: list[Exception] = []

                def run_conversation() -> None:
                    try:
                        conversation.run()
                    except Exception as exc:  # noqa: BLE001
                        run_errors.append(exc)

                runner = threading.Thread(
                    target=run_conversation,
                    name=f"openhands-run-{assignment_id}",
                    daemon=True,
                )
                runner.start()
                runner.join(timeout=self.openhands_timeout)
                if runner.is_alive():
                    try:
                        docker_container.kill()
                    finally:
                        runner.join(timeout=10)
                    self.supervisor.record_event(
                        mission_id, assignment_id, container_id,
                        {"kind": "openhands_timeout", "message": f"Exceeded {self.openhands_timeout}s"},
                    )
                    raise TimeoutError(f"OpenHands assignment exceeded {self.openhands_timeout} seconds")
                if run_errors:
                    raise RuntimeError("OpenHands Conversation execution failed") from run_errors[0]
                status = str(getattr(conversation.state.execution_status, "value", "unknown"))
                if status != "finished":
                    raise RuntimeError(f"OpenHands ended in non-success state: {status}")
                events = list(conversation.state.events)
                final_text = next(
                    (
                        _event_text(event)
                        for event in reversed(events)
                        if getattr(event, "source", None) == "agent"
                    ),
                    "",
                )
                if not final_text:
                    raise RuntimeError("OpenHands finished without a final agent response")
                try:
                    report = json.loads(final_text)
                except json.JSONDecodeError:
                    report = {
                        "summary": final_text,
                        "findings": [],
                        "evidence": [],
                        "uncertainties": ["Final report was not structured JSON."],
                    }
                if not isinstance(report, dict):
                    raise TypeError("OpenHands final report must be a JSON object")
                report.setdefault("summary", final_text[:4000])
                report.setdefault("findings", [])
                report.setdefault("evidence", [])
                report.setdefault("uncertainties", [])
                self.supervisor.record_event(
                    mission_id, assignment_id, str(workspace._container_id or assignment_id),
                    {"kind": "openhands_completed", "message": f"Completed with {event_count} lifecycle events"},
                )
                return report
        except Exception as exc:
            self.supervisor.record_event(
                mission_id, assignment_id, assignment_id,
                {"kind": "openhands_failed", "message": f"{type(exc).__name__}: {str(exc)[:800]}"},
            )
            raise
        finally:
            if conversation is not None:
                try:
                    conversation.close()
                except Exception as exc:  # noqa: BLE001
                    logger.debug("OpenHands conversation close failed: %s", exc)
            if workspace is not None:
                container_id = getattr(workspace, "_container_id", None)
                if container_id:
                    try:
                        client.containers.get(container_id).remove(force=True, v=True)
                    except Exception as exc:  # noqa: BLE001
                        # DockerWorkspace may already have removed the container.
                        logger.debug("OpenHands container cleanup failed: %s", exc)
            try:
                session.close()
            except Exception as exc:  # noqa: BLE001
                logger.debug("OpenHands egress session cleanup failed: %s", exc)
            try:
                self.supervisor.record_event(
                    mission_id, assignment_id, assignment_id,
                    {"kind": "openhands_cleaned", "message": "OpenHands workspace container and network cleaned"},
                )
            except Exception as exc:  # noqa: BLE001
                logger.debug("OpenHands cleanup event could not be persisted: %s", exc)
            if workspace_path.exists():
                for child in workspace_path.iterdir():
                    if child.is_file() or child.is_symlink():
                        child.unlink(missing_ok=True)
                    elif child.is_dir():
                        shutil.rmtree(child, ignore_errors=True)
                workspace_path.rmdir()

    def _run_browser(
        self,
        mission_id: str,
        assignment_id: str,
        objective: str,
        assignment: dict[str, Any],
    ) -> dict[str, Any]:
        start_url = assignment.get("start_url")
        domains = assignment.get("allowed_domains")
        if not isinstance(start_url, str) or not isinstance(domains, list) or not domains:
            raise ValueError("Browser assignments require start_url and allowed_domains")
        allowed_domains = tuple(str(domain) for domain in domains)
        validate_browser_url(start_url, allowed_domains)
        model_base = os.getenv("OPENHANDS_BASE_URL") or os.getenv("NVIDIA_BASE_URL")
        model_host = (
            urlsplit(model_base).hostname if model_base else "integrate.api.nvidia.com"
        )
        if not model_host:
            raise ValueError("The configured model API base URL has no valid hostname")
        proxy_domains = tuple(dict.fromkeys((*allowed_domains, model_host)))
        lease = self._active_lease
        if lease is None:
            raise RuntimeError("Browser worker has no active mission lease")
        session = EgressGateway(self.supervisor._docker(), self.squid_image).open(
            assignment_id, proxy_domains,
            mission_id=mission_id, lease_owner=lease[1], lease_token=lease[2],
        )
        container = None
        stop_events = threading.Event()
        event_thread: threading.Thread | None = None
        try:
            env = {
                "RS_EGRESS_PROXY": session.proxy_url,
                "RS_WORKER_PAYLOAD": json.dumps({
                    "task": objective,
                    "start_url": start_url,
                    "allowed_domains": allowed_domains,
                }, separators=(",", ":")),
                "HTTP_PROXY": session.proxy_url,
                "HTTPS_PROXY": session.proxy_url,
                "http_proxy": session.proxy_url,
                "https_proxy": session.proxy_url,
                "NO_PROXY": "egress-proxy,localhost,127.0.0.1",
                "no_proxy": "egress-proxy,localhost,127.0.0.1",
                "HOME": "/tmp",
            }
            for key in (
                "OPENHANDS_API_KEY", "NVIDIA_API_KEY", "OPENHANDS_MODEL",
                "OPENHANDS_BASE_URL", "NVIDIA_BASE_URL", "NVIDIA_MODEL",
            ):
                if os.getenv(key):
                    env[key] = os.environ[key]
            spec = WorkerSpec(
                mission_id=mission_id,
                assignment_id=assignment_id,
                kind="browser",
                image=self.browser_image,
                egress_network=session.network.name,
                runtime_seconds=self.browser_timeout,
                command=("python", "-m", "research_swarm.worker_entrypoint"),
            )
            container = self.supervisor.provision(spec, env=env)
            event_thread = threading.Thread(
                target=self.supervisor.stream_worker_events,
                kwargs={
                    "mission_id": mission_id,
                    "assignment_id": assignment_id,
                    "worker_id": container.id,
                    "container": container,
                    "stop_event": stop_events,
                },
                name=f"browser-events-{assignment_id}",
                daemon=True,
            )
            event_thread.start()
            result = self.supervisor.wait_and_cleanup(
                container, mission_id=mission_id,
                assignment_id=assignment_id, timeout=self.browser_timeout,
                event_thread=event_thread, event_stop_event=stop_events,
            )
            logs = result.get("logs", "")
            if result.get("exit_code") != 0:
                raise RuntimeError(
                    f"Browser Use worker failed (exit={result.get('exit_code')}): {logs[-2000:]}"
                )
            for line in logs.splitlines():
                if line.startswith("RESEARCH_SWARM_RESULT:"):
                    report = json.loads(line[len("RESEARCH_SWARM_RESULT:"):])
                    text = report.get("result")
                    if not isinstance(text, str) or not text.strip():
                        raise RuntimeError("Browser Use worker returned an empty result")
                    return {
                        "summary": text[:4000],
                        "findings": [text[:4000]],
                        "evidence": [],
                        "uncertainties": ["Browser output requires source-level verification."],
                    }
            raise RuntimeError("Browser Use worker exited without a structured result")
        finally:
            stop_events.set()
            if event_thread is not None:
                event_thread.join(timeout=5)
            session.close()
