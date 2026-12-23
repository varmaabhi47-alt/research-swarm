"""NVIDIA-backed adapters for the LangGraph mission runtime.

Uses the official langchain-nvidia-ai-endpoints integration already in the
project. Structured-output schemas are bound per role; model construction is
lazy with respect to network calls (inference occurs only during invocation).
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from research_swarm.models import create_nvidia_chat_model
from research_swarm.mission_graph import MissionGraph


def _assignment_schema(specialist_names: list[str], max_assignments: int) -> dict[str, Any]:
    return {
        "title": "MissionPlan",
        "type": "object",
        "properties": {
            "assignments": {
                "type": "array",
                "minItems": 1,
                "maxItems": max_assignments,
                "items": {
                    "type": "object",
                    "properties": {
                        "specialist": {"type": "string", "enum": specialist_names},
                        "objective": {"type": "string"},
                    },
                    "required": ["specialist", "objective"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["assignments"],
        "additionalProperties": False,
    }


SPECIALIST_RESULT_SCHEMA: dict[str, Any] = {
    "title": "SpecialistReport",
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "findings": {"type": "array", "items": {"type": "string"}},
        "evidence": {"type": "array", "items": {"type": "string"}},
        "uncertainties": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["summary", "findings", "evidence", "uncertainties"],
    "additionalProperties": False,
}

SYNTHESIS_SCHEMA: dict[str, Any] = {
    "title": "MissionSynthesis",
    "type": "object",
    "properties": {
        "answer": {"type": "string"},
        "key_findings": {"type": "array", "items": {"type": "string"}},
        "evidence_gaps": {"type": "array", "items": {"type": "string"}},
        "next_steps": {"type": "array", "items": {"type": "string"}},
        "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
    },
    "required": ["answer", "key_findings", "evidence_gaps", "next_steps", "confidence"],
    "additionalProperties": False,
}


def create_nvidia_mission_graph(
    *,
    specialist_names: list[str],
    checkpointer: Any,
    model: Any | None = None,
    max_assignments: int = 8,
    max_task_chars: int = 12_000,
) -> MissionGraph:
    """Create a model-backed planner, specialist set and evidence-aware synthesizer.

    `model` is injectable for tests or compatible NVIDIA-hosted/self-hosted
    endpoints. The default loads the project's secret-backed NVIDIA model.
    """
    names = list(dict.fromkeys(specialist_names))
    if not names or any(not isinstance(name, str) or not name.strip() for name in names):
        raise ValueError("specialist_names must contain non-empty names.")
    if max_assignments < 1 or max_assignments > 32:
        raise ValueError("max_assignments must be between 1 and 32.")

    chat = model if model is not None else create_nvidia_chat_model()
    planner_llm = chat.with_structured_output(_assignment_schema(names, max_assignments))
    specialist_llm = chat.with_structured_output(SPECIALIST_RESULT_SCHEMA)
    synthesis_llm = chat.with_structured_output(SYNTHESIS_SCHEMA)

    def planner(task: str) -> list[dict[str, str]]:
        response = planner_llm.invoke(
            "Create a concise research plan for this mission. Assign only the listed "
            "specialists. Give each a distinct, verifiable objective. Do not invent "
            "results or claim work has already been done.\n"
            f"Available specialists: {', '.join(names)}\nMission: {task}"
        )
        if not isinstance(response, dict) or not isinstance(response.get("assignments"), list):
            raise ValueError("NVIDIA planner returned an invalid structured plan.")
        return response["assignments"]

    specialists: dict[str, Callable[[str], dict[str, Any]]] = {}
    for name in names:
        def run_specialist(objective: str, *, role: str = name) -> dict[str, Any]:
            response = specialist_llm.invoke(
                f"You are the {role} specialist. Complete only this assigned objective. "
                "Separate evidence from interpretation. Put source identifiers or URLs "
                "in evidence; if no sources were consulted, return an empty evidence list. "
                "Never fabricate citations, data, experiments, or completed tool actions.\n"
                f"Objective: {objective}"
            )
            if not isinstance(response, dict):
                raise ValueError(f"NVIDIA specialist {role!r} returned invalid structured output.")
            return response
        specialists[name] = run_specialist

    def synthesizer(task: str, outputs: list[dict[str, Any]]) -> dict[str, Any]:
        response = synthesis_llm.invoke(
            "Synthesize the specialist reports for the mission. Distinguish verified "
            "evidence from claims and explicitly list evidence gaps. Do not upgrade "
            "confidence when the evidence list is empty.\n"
            f"Mission: {task}\nSpecialist reports: {outputs!r}"
        )
        if not isinstance(response, dict):
            raise ValueError("NVIDIA synthesizer returned invalid structured output.")
        if not any(
            item.get("result", {}).get("evidence")
            for item in outputs
            if isinstance(item.get("result"), dict)
        ):
            response = dict(response)
            response["confidence"] = "low"
            gaps = list(response.get("evidence_gaps", []))
            gaps.append("No specialist supplied source evidence; findings are unverified.")
            response["evidence_gaps"] = list(dict.fromkeys(gaps))
        return response

    return MissionGraph(
        planner=planner,
        specialists=specialists,
        synthesizer=synthesizer,
        checkpointer=checkpointer,
        max_assignments=max_assignments,
        max_task_chars=max_task_chars,
    )
