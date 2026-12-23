"""Opt-in OpenHands coding agent adapter.

The coordinator remains Python 3.11. This adapter is imported only by a
separate Python 3.12+ worker and requires an isolated Docker Agent Server.
Never point this worker at a developer's host filesystem or Docker socket.
"""
from __future__ import annotations

import os
from typing import Any

from research_swarm.runtime_policy import coding_grant


def create_coding_agent() -> Any:
    """Build an OpenHands coding agent with shell and file editing tools.

    The caller must supply a disposable DockerWorkspace, a short-lived,
    least-privilege model credential, and a network-disabled sandbox. This
    function deliberately does not create a workspace or start a container.
    """
    grant = coding_grant()
    if not grant.workspace_write or not grant.shell or grant.network_profile != "disabled":
        raise RuntimeError("Coding runtime policy is not safely configured")

    api_key = os.getenv("OPENHANDS_API_KEY") or os.getenv("NVIDIA_API_KEY")
    model = (
        os.getenv("OPENHANDS_MODEL")
        or os.getenv("NVIDIA_MODEL")
        or "nvidia/nemotron-3.5-lightning-30b-a3b"
    )
    base_url = (
        os.getenv("OPENHANDS_BASE_URL")
        or os.getenv("NVIDIA_BASE_URL")
        or "https://integrate.api.nvidia.com/v1"
    )
    if not api_key or not model:
        raise RuntimeError("OPENHANDS_API_KEY and OPENHANDS_MODEL are required")

    try:
        from openhands.sdk import LLM, Agent
        from openhands.sdk.tool import Tool
        from openhands.tools.file_editor import FileEditorTool
        from openhands.tools.terminal import TerminalTool
        from pydantic import SecretStr
    except ImportError as exc:
        raise RuntimeError(
            "Install the isolated Python 3.12 worker dependencies; "
            "do not install them in the Python 3.11 coordinator."
        ) from exc

    options: dict[str, Any] = {
        "usage_id": "research-swarm-coding",
        "model": model,
        "api_key": SecretStr(api_key),
    }
    if base_url:
        options["base_url"] = base_url
    llm = LLM(**options)
    return Agent(
        llm=llm,
        tools=[Tool(name=TerminalTool.name), Tool(name=FileEditorTool.name)],
    )
