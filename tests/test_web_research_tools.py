import socket

import pytest

from research_swarm.tool_policy import tools_for_specialist
from research_swarm.web_research_tools import _validate_public_https_url


def test_url_policy_accepts_public_https_host(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [(None, None, None, None, ("93.184.216.34", 443))],
    )
    assert _validate_public_https_url("https://example.com/article") == "https://example.com/article"


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com",
        "file:///etc/passwd",
        "https://localhost/",
        "https://127.0.0.1/",
        "https://user:pass@example.com/",
        "https://example.com:8443/",
    ],
)
def test_url_policy_rejects_unsafe_url_shapes(url):
    with pytest.raises(ValueError):
        _validate_public_https_url(url)


def test_url_policy_rejects_private_dns_result(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [(None, None, None, None, ("10.0.0.2", 443))],
    )
    with pytest.raises(ValueError, match="Private"):
        _validate_public_https_url("https://internal.example/")


def test_tool_allowlist_grants_only_research_roles():
    def fake():
        return None
    assert tools_for_specialist("research", available_tools={"fetch_public_page": fake}) == [fake]
    assert tools_for_specialist("coding", available_tools={"fetch_public_page": fake}) == []
    assert tools_for_specialist("unknown", available_tools={"fetch_public_page": fake}) == []


def test_tool_allowlist_fails_closed_if_granted_tool_missing():
    with pytest.raises(ValueError, match="not registered"):
        tools_for_specialist("research", available_tools={})
