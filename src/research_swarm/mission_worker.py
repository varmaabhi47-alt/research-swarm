"""Lease-managed execution bridge between MissionStore and LangGraph.

The worker renews its D1 lease while synchronous model/tool calls are running.
A lost lease fences mission completion/failure; a reclaimed mission resumes from
its LangGraph thread checkpoint. When the graph exposes a lease-aware checkpointer,
checkpoint and pending-write persistence are fenced by the active lease token.
"""
from __future__ import annotations

import json
import threading
from collections.abc import Callable
from contextlib import nullcontext
from typing import Any

from research_swarm.mission_runtime import MissionConflict, MissionStore


class MissionWorker:
    """Claim, execute/resume, heartbeat, and finalize one durable mission."""

    def __init__(
        self,
        *,
        store: MissionStore,
        graph: Any,
        worker_id: str,
        lease_seconds: int = 90,
        heartbeat_interval: float | None = None,
        on_heartbeat_error: Callable[[Exception], None] | None = None,
    ) -> None:
        if not worker_id:
            raise ValueError("worker_id is required")
        if lease_seconds < 3:
            raise ValueError("lease_seconds must be at least 3")
        interval = heartbeat_interval or lease_seconds / 3
        if interval <= 0 or interval >= lease_seconds:
            raise ValueError("heartbeat_interval must be positive and shorter than the lease")
        self.store = store
        self.graph = graph
        self.worker_id = worker_id
        self.lease_seconds = lease_seconds
        self.heartbeat_interval = interval
        self.on_heartbeat_error = on_heartbeat_error

    def run_once(self) -> dict[str, Any] | None:
        claim = self.store.claim_next(self.worker_id, lease_seconds=self.lease_seconds)
        if claim is None:
            return None

        mission_id = claim["mission_id"]
        lease_token = claim["lease_token"]
        lost_lease = threading.Event()
        stop_heartbeat = threading.Event()

        def heartbeat() -> None:
            while not stop_heartbeat.wait(self.heartbeat_interval):
                try:
                    self.store.renew_lease(
                        mission_id, self.worker_id, lease_token,
                        lease_seconds=self.lease_seconds,
                    )
                except Exception as exc:  # noqa: BLE001 - any renewal failure fences this worker
                    lost_lease.set()
                    if self.on_heartbeat_error is not None:
                        self.on_heartbeat_error(exc)
                    return

        thread = threading.Thread(
            target=heartbeat,
            name=f"mission-heartbeat-{mission_id}",
            daemon=True,
        )
        thread.start()
        try:
            payload = json.loads(claim["input_json"])
            task = payload.get("task") if isinstance(payload, dict) else None
            if not isinstance(task, str) or not task.strip():
                raise ValueError("Mission input_json must contain a non-empty 'task'.")
            checkpointer = getattr(self.graph, "checkpointer", None)
            lease_context = (
                checkpointer.lease_context(mission_id, self.worker_id, lease_token)
                if checkpointer is not None and hasattr(checkpointer, "lease_context")
                else nullcontext()
            )
            dispatcher = getattr(self.graph, "_assignment_dispatcher", None)
            if dispatcher is not None and hasattr(dispatcher, "bind_lease"):
                dispatcher.bind_lease(mission_id, self.worker_id, lease_token)
            try:
                with lease_context:
                    result = self.graph.invoke(mission_id, task)
            finally:
                if dispatcher is not None and hasattr(dispatcher, "unbind_lease"):
                    dispatcher.unbind_lease()
            if lost_lease.is_set():
                raise MissionConflict("Lease was lost during graph execution; result not committed.")
            if result.get("status") != "completed":
                error = result.get("error") or "Mission graph did not complete successfully."
                return self.store.fail_mission(
                    mission_id, self.worker_id, lease_token, str(error)
                )
            return self.store.finish_mission(
                mission_id, self.worker_id, lease_token, result
            )
        except Exception as exc:
            if lost_lease.is_set():
                raise MissionConflict(
                    "Worker lost its lease; a newer worker may reclaim this mission."
                ) from exc
            return self.store.fail_mission(
                mission_id, self.worker_id, lease_token,
                f"{type(exc).__name__}: {str(exc)[:1000]}",
            )
        finally:
            stop_heartbeat.set()
            thread.join(timeout=max(1.0, self.heartbeat_interval * 2))
