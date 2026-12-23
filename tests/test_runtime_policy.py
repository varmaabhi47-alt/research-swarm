import pytest

from research_swarm.runtime_policy import (
    RuntimeAction,
    approval_required,
    browser_grant,
    coding_grant,
    validate_browser_url,
)


def test_coding_grant_is_ephemeral_write_and_shell_without_network():
    grant = coding_grant()
    assert grant.workspace_write is True
    assert grant.shell is True
    assert grant.browser is False
    assert grant.network_profile == "disabled"


def test_browser_grant_requires_explicit_domain_allowlist():
    with pytest.raises(ValueError, match="allowlist"):
        browser_grant(())


def test_browser_url_requires_allowlisted_https_domain():
    assert validate_browser_url(
        "https://docs.example.org/guide",
        ("*.example.org",),
    ) == "https://docs.example.org/guide"
    with pytest.raises(ValueError, match="outside"):
        validate_browser_url("https://evil.example.net/", ("*.example.org",))


@pytest.mark.parametrize(
    "url",
    [
        "http://docs.example.org/",
        "https://localhost/",
        "https://127.0.0.1/",
        "https://user:pass@docs.example.org/",
        "https://docs.example.org:8443/",
    ],
)
def test_browser_url_rejects_unsafe_shapes(url):
    with pytest.raises(ValueError):
        validate_browser_url(url, ("docs.example.org",))


def test_external_side_effects_require_approval():
    assert approval_required(RuntimeAction.SUBMIT_FORM)
    assert approval_required(RuntimeAction.PUBLISH)
    assert approval_required(RuntimeAction.PURCHASE)
