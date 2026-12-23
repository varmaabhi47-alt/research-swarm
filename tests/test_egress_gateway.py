from research_swarm.egress_gateway import EgressGateway


def test_squid_policy_allows_only_exact_domains_and_denies_private_destinations():
    config = EgressGateway._config(("example.com", "docs.example.org"))
    assert "acl allowed_domains dstdomain .example.com\nexample.com" in config
    assert "http_access deny blocked_destinations" in config
    assert "http_access allow allowed_domains" in config
    assert config.index("http_access deny blocked_destinations") < config.index(
        "http_access allow allowed_domains"
    )
    assert config.rstrip().endswith("http_access deny all")


def test_squid_policy_rejects_wildcard_and_invalid_domains():
    import pytest

    with pytest.raises(ValueError):
        EgressGateway._config(("*.example.com",))
    with pytest.raises(ValueError):
        EgressGateway._config(("127.0.0.1",))
