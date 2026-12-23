"""Browser Use worker with Chromium launched through the enforced Squid proxy."""
from __future__ import annotations

import json
import logging
import os
import socket
import time
from collections.abc import Callable
from typing import Any

from research_swarm.runtime_policy import browser_grant, validate_browser_url


def create_browser_agent(
    task: str, start_url: str, allowed_domains: tuple[str, ...]
) -> tuple[Any, Any, Any]:
    """Create Browser Use agent plus the Playwright-owned proxied Chromium process."""
    if not task.strip() or len(task) > 8000:
        raise ValueError("Browser task must contain 1-8000 non-whitespace characters")
    grant = browser_grant(allowed_domains)
    validate_browser_url(start_url, grant.allowed_domains)
    proxy_url = os.getenv("RS_EGRESS_PROXY")
    if proxy_url != "http://egress-proxy:3128":
        raise RuntimeError("Browser Use requires the enforced per-assignment Squid proxy")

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
        raise RuntimeError("NVIDIA/OpenHands model credentials are required")

    try:
        from browser_use import Agent, Browser, ChatOpenAI
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError(
            "Install the pinned Browser Use and Playwright dependencies in the browser image."
        ) from exc

    llm = ChatOpenAI(model=model, api_key=api_key, base_url=base_url)
    playwright = sync_playwright().start()
    chromium = None
    try:
        # Browser Use 1.0 local Chromium has no proxy setting. Playwright owns
        # the browser process and applies the proxy; Browser Use attaches via CDP.
        chromium = playwright.chromium.launch(
            headless=True,
            proxy={"server": proxy_url},
            args=["--remote-debugging-port=9222", "--remote-allow-origins=*"],
        )
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", 9222), timeout=0.25):
                    break
            except OSError:
                time.sleep(0.1)
        else:
            raise RuntimeError("Chromium CDP endpoint did not become ready")
        browser = Browser(
            cdp_url="http://127.0.0.1:9222",
            allowed_domains=list(grant.allowed_domains),
            block_ip_addresses=True,
        )
        agent = Agent(
            task=f"Start at {start_url}. {task}",
            llm=llm,
            browser=browser,
        )
        return agent, chromium, playwright
    except Exception:
        if chromium is not None:
            chromium.close()
        playwright.stop()
        raise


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
    """Execute one browser task and forward Browser Use lifecycle progress."""
    agent, chromium, playwright = create_browser_agent(task, start_url, allowed_domains)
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
        if result.status != "completed" or result.success is not True:
            raise RuntimeError(
                f"Browser task did not complete successfully: {result.status}"
            )
        final = result.final_result()
        if not isinstance(final, str) or not final.strip():
            raise RuntimeError("Browser Use returned no final result")
        return final
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous_level)
        try:
            agent.close_sync()
        finally:
            try:
                chromium.close()
            finally:
                playwright.stop()
