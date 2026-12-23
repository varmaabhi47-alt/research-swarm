"""Separate opt-in Browser Use worker; never shares a coding workspace.

Browser domain restrictions are navigation guards, not network isolation.
Deploy this worker in its own disposable container with an outbound firewall
that permits only the mission's approved domains and required DNS.
"""
from __future__ import annotations

import os
from typing import Any

from research_swarm.runtime_policy import browser_grant, validate_browser_url


def create_browser_agent(task: str, start_url: str, allowed_domains: tuple[str, ...]) -> Any:
    """Run one bounded local Chromium browser task on an isolated worker."""
    if not task.strip() or len(task) > 8000:
        raise ValueError("Browser task must contain 1-8000 non-whitespace characters")
    grant = browser_grant(allowed_domains)
    validate_browser_url(start_url, grant.allowed_domains)

    api_key = os.getenv("OPENHANDS_API_KEY") or os.getenv("NVIDIA_API_KEY")
    model = os.getenv("OPENHANDS_MODEL")
    base_url = os.getenv("OPENHANDS_BASE_URL") or os.getenv("NVIDIA_BASE_URL")
    if not api_key or not model:
        raise RuntimeError("OPENHANDS_API_KEY and OPENHANDS_MODEL are required")

    try:
        from browser_use import Agent, Browser
        from browser_use.llm import ChatOpenAI
    except ImportError as exc:
        raise RuntimeError(
            "Install the pinned browser worker dependencies in the separate browser image."
        ) from exc

    llm_options: dict[str, Any] = {"model": model, "api_key": api_key}
    if base_url:
        llm_options["base_url"] = base_url
    llm = ChatOpenAI(**llm_options)
    browser = Browser(
        headless=True,
        allowed_domains=list(grant.allowed_domains),
        chromium_sandbox=True,
    )
    return Agent(task=f"Start at {start_url}. {task}", llm=llm, browser=browser)


def run_browser_task(task: str, start_url: str, allowed_domains: tuple[str, ...]) -> str:
    """Execute one browser task and always close its local browser session."""
    agent = create_browser_agent(task, start_url, allowed_domains)
    try:
        result = agent.run_sync()
        if not result.is_done() or result.is_successful() is False:
            raise RuntimeError("Browser task did not complete successfully")
        return str(result.final_result())
    finally:
        browser = getattr(agent, "browser", None)
        if browser is not None:
            browser.stop()
