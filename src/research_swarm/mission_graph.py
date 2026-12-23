"""LangGraph-backed mission orchestration using injected specialist adapters.

LangGraph owns graph execution and checkpoint boundaries. This module is deliberately
thin product glue: it validates plans, dispatches registered specialists, and
synthesizes their outputs. Provider/model and tool implementations remain replaceable.
"""
from __future__ import annotations

import hashlib
from collections.abc import Callable
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph


class MissionState(TypedDict, total=False):
    mission_id: str
    task: str
    plan: list[dict[str, str]]
    outputs: list[dict[str, Any]]
    result: dict[str, Any]
    status: str
    error: str


Planner = Callable[[str], list[dict[str, str]]]
Specialist = Callable[[str], dict[str, Any]]
AssignmentDispatcher = Callable[[str, str, str, str, str, dict[str, Any]], dict[str, Any]]
Synthesizer = Callable[[str, list[dict[str, Any]]], dict[str, Any]]


class MissionGraph:
    """Build and invoke a bounded, checkpointed research mission graph."""

    def __init__(
        self,
        *,
        planner: Planner,
        specialists: dict[str, Specialist],
        synthesizer: Synthesizer,
        checkpointer: Any,
        max_assignments: int = 8,
        max_task_chars: int = 12_000,
        assignment_dispatcher: AssignmentDispatcher | None = None,
    ) -> None:
        if not specialists:
            raise ValueError("At least one specialist must be registered.")
        if max_assignments < 1 or max_assignments > 32:
            raise ValueError("max_assignments must be between 1 and 32.")
        if max_task_chars < 1:
            raise ValueError("max_task_chars must be positive.")

        self._planner = planner
        self._specialists = dict(specialists)
        self._synthesizer = synthesizer
        self.checkpointer = checkpointer
        self._max_assignments = max_assignments
        self._max_task_chars = max_task_chars
        self._assignment_dispatcher = assignment_dispatcher

        graph = StateGraph(MissionState)
        graph.add_node("plan", self._plan)
        graph.add_node("execute", self._execute)
        graph.add_node("synthesize", self._synthesize)
        graph.add_edge(START, "plan")
        graph.add_edge("plan", "execute")
        graph.add_edge("execute", "synthesize")
        graph.add_edge("synthesize", END)
        self.graph = graph.compile(checkpointer=checkpointer)

    def _plan(self, state: MissionState) -> dict[str, Any]:
        task = state.get("task", "").strip()
        if not task or len(task) > self._max_task_chars:
            raise ValueError("Mission task is empty or exceeds the configured limit.")
        plan = self._planner(task)
        if not isinstance(plan, list) or not plan:
            raise ValueError("Planner must return a non-empty list of assignments.")
        if len(plan) > self._max_assignments:
            raise ValueError("Planner exceeded the assignment limit.")

        validated: list[dict[str, Any]] = []
        for item in plan:
            if not isinstance(item, dict):
                raise TypeError("Each assignment must be an object.")
            specialist = item.get("specialist")
            objective = item.get("objective")
            if specialist not in self._specialists:
                raise ValueError(f"Unregistered specialist: {specialist!r}")
            if not isinstance(objective, str) or not objective.strip():
                raise ValueError("Each assignment needs a non-empty objective.")
            if len(objective) > self._max_task_chars:
                raise ValueError("Specialist objective exceeds the configured limit.")
            runtime = item.get("runtime")
            if self._assignment_dispatcher is not None:
                if runtime not in {"openhands", "browser_use"}:
                    raise ValueError(
                        "Docker-dispatched assignments must explicitly select "
                        "'openhands' or 'browser_use'."
                    )
            elif runtime is not None and runtime not in {"local", "openhands", "browser_use"}:
                raise ValueError("Unsupported assignment runtime.")
            validated_item = {
                "specialist": specialist,
                "objective": objective.strip(),
                "runtime": runtime or "local",
            }
            if runtime == "browser_use":
                start_url = item.get("start_url")
                domains = item.get("allowed_domains")
                if (
                    not isinstance(start_url, str)
                    or not isinstance(domains, list)
                    or not domains
                    or any(not isinstance(domain, str) or not domain.strip() for domain in domains)
                ):
                    raise ValueError("Browser assignments require start_url and allowed_domains")
                validated_item["start_url"] = start_url
                validated_item["allowed_domains"] = domains
            validated.append(validated_item)

        return {"plan": validated, "outputs": [], "status": "planned"}

    def _execute(self, state: MissionState) -> dict[str, Any]:
        outputs: list[dict[str, Any]] = []
        for index, assignment in enumerate(state["plan"]):
            specialist_name = assignment["specialist"]
            try:
                assignment_id = hashlib.sha256(
                    f"{state['mission_id']}:{index}".encode()
                ).hexdigest()[:32]
                if self._assignment_dispatcher is not None:
                    result = self._assignment_dispatcher(
                        state["mission_id"],
                        assignment_id,
                        specialist_name,
                        assignment["runtime"],
                        assignment["objective"],
                        assignment,
                    )
                else:
                    result = self._specialists[specialist_name](assignment["objective"])
                if not isinstance(result, dict):
                    raise TypeError("Specialist result must be a dictionary.")
                outputs.append({
                    "index": index,
                    "specialist": specialist_name,
                    "objective": assignment["objective"],
                    "status": "completed",
                    "result": result,
                })
            except Exception as exc:  # noqa: BLE001 - isolate adapter failures per assignment
                outputs.append({
                    "index": index,
                    "specialist": specialist_name,
                    "objective": assignment["objective"],
                    "status": "failed",
                    "error": f"{type(exc).__name__}: {str(exc)[:1000]}",
                })
        failed = any(item["status"] != "completed" for item in outputs)
        return {"outputs": outputs, "status": "specialists_failed" if failed else "executed"}

    def _synthesize(self, state: MissionState) -> dict[str, Any]:
        outputs = state.get("outputs", [])
        failed = [item for item in outputs if item.get("status") != "completed"]
        if not outputs or failed:
            # Preserve bounded, actionable adapter diagnostics. Previously this
            # collapsed every specialist failure into one generic message, hiding
            # NVIDIA finish_reason/token metadata already attached by the adapter.
            import re

            details = []
            for item in failed:
                name = str(item.get("specialist", "unknown"))[:80]
                detail = str(item.get("error", "unspecified failure"))[:1200]
                detail = re.sub(
                    r"(?i)bearer\\s+[A-Za-z0-9._~+/=-]+",
                    "Bearer [REDACTED]",
                    detail,
                )
                detail = re.sub(
                    r"(?i)(nvapi-[A-Za-z0-9_-]{8,}|sk-[A-Za-z0-9_-]{8,})",
                    "[REDACTED_KEY]",
                    detail,
                )
                details.append(f"{name}: {detail}")
            suffix = " ".join(details)[:4000]
            error = "Synthesis blocked because one or more specialists failed."
            if suffix:
                error += f" Specialist diagnostics: {suffix}"
            return {"status": "failed", "error": error}
        result = self._synthesizer(state["task"], outputs)
        if not isinstance(result, dict):
            raise TypeError("Synthesizer result must be a dictionary.")
        return {"result": result, "status": "completed"}

    def invoke(self, mission_id: str, task: str) -> MissionState:
        """Run/resume a mission using mission_id as the LangGraph thread key."""
        if not mission_id or len(mission_id) > 200:
            raise ValueError("mission_id must contain 1 to 200 characters.")
        config = {"configurable": {"thread_id": mission_id}}
        # LangGraph does not implicitly resume an interrupted run when fresh input
        # is supplied. Resume with None when a prior checkpoint has pending nodes.
        snapshot = self.graph.get_state(config)
        if snapshot is not None and snapshot.next:
            return self.graph.invoke(None, config=config)
        return self.graph.invoke(
            {"mission_id": mission_id, "task": task},
            config=config,
        )
