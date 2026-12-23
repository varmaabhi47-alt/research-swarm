"""Fail-closed capability policy for isolated coding and browser workers.

This policy is defense in depth, not a substitute for container isolation or
network egress controls. Prompts never grant capabilities.
"""
from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from enum import StrEnum
from urllib.parse import urlsplit


class RuntimeAction(StrEnum):
    """Actions that require a human approval checkpoint."""

    PUBLISH = "publish"
    MERGE = "merge"
    DEPLOY = "deploy"
    SEND_MESSAGE = "send_message"
    SUBMIT_FORM = "submit_form"
    PURCHASE = "purchase"
    AUTHENTICATED_ACCOUNT_CHANGE = "authenticated_account_change"
    DELETE_REMOTE_DATA = "delete_remote_data"
    CHANGE_PERMISSIONS = "change_permissions"
    ACTIVE_EXTERNAL_SECURITY_TEST = "active_external_security_test"


@dataclass(frozen=True)
class RuntimeGrant:
    """Immutable capabilities for one ephemeral worker invocation."""

    workspace_write: bool = False
    shell: bool = False
    browser: bool = False
    allowed_domains: tuple[str, ...] = ()
    max_runtime_seconds: int = 900
    network_profile: str = "disabled"

    def __post_init__(self) -> None:
        if not 1 <= self.max_runtime_seconds <= 3600:
            raise ValueError("max_runtime_seconds must be between 1 and 3600")
        if self.browser and not self.allowed_domains:
            raise ValueError("Browser access requires an explicit domain allowlist")
        if self.network_profile not in {"disabled", "restricted"}:
            raise ValueError("network_profile must be disabled or restricted")
        if self.network_profile == "disabled" and self.browser:
            raise ValueError("Browser access requires a restricted network profile")
        if any(not _valid_domain_pattern(domain) for domain in self.allowed_domains):
            raise ValueError("Invalid browser domain allowlist entry")


def _valid_domain_pattern(pattern: str) -> bool:
    if not pattern or len(pattern) > 253 or "/" in pattern or ":" in pattern:
        return False
    candidate = pattern[2:] if pattern.startswith("*.") else pattern
    if candidate == "*":
        return False
    try:
        ipaddress.ip_address(candidate)
        return False
    except ValueError:
        pass
    return all(
        label and len(label) <= 63 and label[0] != "-" and label[-1] != "-"
        and all(char.isalnum() or char == "-" for char in label)
        for label in candidate.rstrip(".").split(".")
    )


def validate_browser_url(url: str, allowed_domains: tuple[str, ...]) -> str:
    """Reject unsafe URL forms and hosts outside the invocation allowlist."""
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("Only absolute HTTPS browser URLs are permitted")
    if parsed.username or parsed.password or parsed.port not in (None, 443):
        raise ValueError("Browser URL credentials and non-standard ports are blocked")
    host = parsed.hostname.rstrip(".").lower()
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValueError("IP-literal browser destinations are blocked")
    if host in {"localhost", "localhost.localdomain"} or host.endswith(".localhost"):
        raise ValueError("Local browser destinations are blocked")
    allowed = any(
        host == pattern.lower()
        or (pattern.startswith("*.") and host.endswith("." + pattern[2:].lower()))
        for pattern in allowed_domains
    )
    if not allowed:
        raise ValueError("Browser destination is outside the mission allowlist")
    return url


def approval_required(action: RuntimeAction) -> bool:
    """All listed external or irreversible actions require explicit approval."""
    return action in RuntimeAction


def coding_grant() -> RuntimeGrant:
    """Coding agents may edit and run tests only in a disposable workspace."""
    return RuntimeGrant(
        workspace_write=True,
        shell=True,
        browser=False,
        max_runtime_seconds=900,
        network_profile="disabled",
    )


def browser_grant(allowed_domains: tuple[str, ...]) -> RuntimeGrant:
    """Browser agents receive a separate, domain-restricted browser runtime."""
    return RuntimeGrant(
        browser=True,
        allowed_domains=allowed_domains,
        max_runtime_seconds=600,
        network_profile="restricted",
    )
