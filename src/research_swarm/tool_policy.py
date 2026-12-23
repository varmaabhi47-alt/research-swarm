"""Runtime tool allowlists by specialist role.

Prompts describe responsibilities; this module determines which application
tools are actually passed to an agent. Adding a tool requires an explicit role
grant here and tests.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from research_swarm.web_research_tools import fetch_public_page

_TOOL_GRANTS: dict[str, frozenset[str]] = {
    "research": frozenset({"fetch_public_page"}),
    "web_research": frozenset({"fetch_public_page"}),
    "open_source_discovery": frozenset({"fetch_public_page"}),
    "systems_architect": frozenset({"fetch_public_page"}),
}


def tools_for_specialist(
    role: str,
    *,
    available_tools: dict[str, Callable[..., Any]] | None = None,
) -> list[Callable[..., Any]]:
    """Return only explicitly granted tools for a role; unknown roles get none."""
    registry = (
        available_tools
        if available_tools is not None
        else {"fetch_public_page": fetch_public_page}
    )
    allowed = _TOOL_GRANTS.get(role, frozenset())
    unknown = allowed.difference(registry)
    if unknown:
        raise ValueError(f"Granted tools are not registered: {sorted(unknown)}")
    return [registry[name] for name in sorted(allowed)]
