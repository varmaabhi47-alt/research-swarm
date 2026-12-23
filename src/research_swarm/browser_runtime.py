"""Separate opt-in Browser Use worker; never shares a coding workspace.

Browser domain restrictions are navigation guards, not network isolation.
Deploy this worker in its own disposable container with an outbound firewall
that permits only the mission's approved domains and required DNS.
"""
from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable
from typing import Any

from research_swarm.runtime_policy import browser_grant, validate_browser_url


def create_browser_agent(task: str, start_url: str, allowed_domains: tuple[str, ...]) -> Any:
    """Run one bounded local Chromium browser task on an isolated worker."""
    if not task.strip() or len(task) > 8000:
        raise ValueError("Browser task must contain 1-8000 non-whitespace characters")
    grant = browser_grant(allowed_domains)
    validate_browser_url(start_url, grant.allowed_domains)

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
        from browser_use import Agent, Browser, ChatOpenAI
    except ImportError as exc:
        raise RuntimeError(
            "Install the pinned browser worker dependencies in the separate browser image."
        ) from exc

    llm_options: dict[str, Any] = {"model": model, "api_key": api_key}
    if base_url:
        llm_options["base_url"] = base_url
    llm = ChatOpenAI(**llm_options)
    browser = Browser(
        "chromium",
        headless=True,
        allowed_domains=list(grant.allowed_domains),
        block_ip_addresses=True,
    )
    return Agent(
        task=f"Start at {start_url}. {task}",
        llm=llm,
        browser=browser,
    )


class _ProgressHandler(logging.Handler):
    """Forward Browser Use 1.0 progress log records as bounded structured events."""

    def __init__(self, callback: Callable[[dict[str, Any]], None]) -> None:
        super().__init__(level=logging.INFO)
        self.callback = callback

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.callback({
                "kind": "browser_step",
                "message": self.format(record)[:1000],
                "timestamp": int(record.created),
            })
        except (TypeError, ValueError, OSError):
            self.handleError(record)


def run_browser_task(
    task: str,
    start_url: str,
    allowed_domains: tuple[str, ...],
    *,
    event_callback: Callable[[dict[str, Any]], None] | None = None,
) -> str:
    """Execute one browser task and forward Browser Use 1.0 progress events."""
    agent = create_browser_agent(task, start_url, allowed_domains)
    logger = logging.getLogger("browser_use")
    callback = event_callback or (
        lambda event: print("RESEARCH_SWARM_EVENT:" + json.dumps(event), flush=True)
    )
    handler = _ProgressHandler(callback)
    logger.addHandler(handler)
    previous_level = logger.level
    logger.setLevel(min(previous_level, logging.INFO) if previous_level else logging.INFO)
    try:
        result = agent.run_sync(max_steps=20, timeout=300)
        if not result.success:
            raise RuntimeError("Browser task did not complete successfully")
        return str(result.final_result())
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous_level)
        agent.close_sync()
