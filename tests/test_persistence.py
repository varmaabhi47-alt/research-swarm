import pytest

from research_swarm.persistence import D1CheckpointSaver, _settings


def test_settings_fail_closed(monkeypatch):
    for key in ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID", "D1_DATABASE_ID"):
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(RuntimeError, match="Missing required Cloudflare settings"):
        _settings()


def test_settings_read_cloudflare_environment(monkeypatch):
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "test-token")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "account")
    monkeypatch.setenv("D1_DATABASE_ID", "database")
    assert _settings() == ("test-token", "account", "database")


def test_saver_uses_configured_d1_endpoint():
    saver = D1CheckpointSaver("token", "account", "database")
    assert saver.endpoint.endswith("/accounts/account/d1/database/database/query")
    assert saver.token == "token"


def test_saver_requires_configuration(monkeypatch):
    for key in ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID", "D1_DATABASE_ID"):
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(RuntimeError, match="Missing required Cloudflare settings"):
        D1CheckpointSaver()


def test_checkpoint_blob_round_trip():
    value = ("json", b'{"ok":true}')
    kind, blob = D1CheckpointSaver._blob(value)
    assert D1CheckpointSaver._unblob(kind, blob) == value
