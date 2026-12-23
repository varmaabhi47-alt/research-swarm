from research_swarm.egress_gateway import EgressGateway


def test_squid_policy_allows_only_exact_domains_and_denies_private_destinations():
    config = EgressGateway._config(("example.com", "docs.example.org"))
    assert "acl allowed_domains dstdomain example.com docs.example.org" in config
    assert "http_access deny blocked_destinations" in config
    assert "http_access allow allowed_domains" in config
    assert config.index("http_access deny blocked_destinations") < config.index(
        "http_access allow allowed_domains"
    )
    assert "http_access deny all" in config
    assert "acl Safe_ports port 443" in config
    assert "acl Safe_ports port 80" not in config


def test_squid_policy_rejects_wildcard_and_invalid_domains():
    import pytest

    with pytest.raises(ValueError):
        EgressGateway._config(("*.example.com",))
    with pytest.raises(ValueError):
        EgressGateway._config(("127.0.0.1",))


def test_host_firewall_allows_established_replies_before_worker_drops(monkeypatch):
    from types import SimpleNamespace

    calls = []

    def fake_iptables(*args, check=True):
        calls.append(args)
        return SimpleNamespace(returncode=1 if args[0] == "-C" else 0)

    monkeypatch.setattr(EgressGateway, "_iptables", fake_iptables)
    EgressGateway._install_host_firewall("br-test", "172.20.0.0/24")

    input_insertions = [call for call in calls if call[0:2] == ("-I", "INPUT")]
    forward_insertions = [call for call in calls if call[0:2] == ("-I", "DOCKER-USER")]
    assert len(input_insertions) == 2
    assert len(forward_insertions) == 2
    for insertion in (input_insertions[-1], forward_insertions[-1]):
        assert "ESTABLISHED,RELATED" in insertion
        assert insertion.index("ESTABLISHED,RELATED") < insertion.index("-j")
        assert insertion[2] == "1"
    assert input_insertions[-2][2] == "1"
    assert forward_insertions[-2][2] == "1"

    calls.clear()
    EgressGateway._remove_host_firewall("br-test", "172.20.0.0/24")
    deletions = [call for call in calls if call[0] == "-D"]
    assert any(call[1] == "DOCKER-USER" and "ESTABLISHED,RELATED" in call for call in deletions)
    assert any(call[1] == "DOCKER-USER" and "!" in call for call in deletions)
