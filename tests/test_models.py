from research_swarm.models import (
    DEFAULT_NVIDIA_MODEL,
    create_nvidia_chat_model,
    load_nvidia_settings,
)


def test_defaults_do_not_require_credentials(monkeypatch):
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    monkeypatch.delenv("NVIDIA_BASE_URL", raising=False)
    monkeypatch.delenv("NVIDIA_MODEL", raising=False)
    monkeypatch.delenv("NVIDIA_TEMPERATURE", raising=False)

    settings = load_nvidia_settings()

    assert settings.api_key is None
    assert settings.model == DEFAULT_NVIDIA_MODEL
    assert settings.base_url is None
    assert settings.temperature == 0.1


def test_model_creation_fails_closed_without_credentials(monkeypatch):
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    monkeypatch.delenv("NVIDIA_BASE_URL", raising=False)

    try:
        create_nvidia_chat_model()
    except RuntimeError as exc:
        assert "NVIDIA credentials are not configured" in str(exc)
    else:
        raise AssertionError("Model creation should fail without credentials.")


def test_temperature_is_validated(monkeypatch):
    monkeypatch.setenv("NVIDIA_TEMPERATURE", "2.1")

    try:
        load_nvidia_settings()
    except ValueError as exc:
        assert "between 0 and 2" in str(exc)
    else:
        raise AssertionError("Out-of-range temperature should be rejected.")
