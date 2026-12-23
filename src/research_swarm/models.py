"""NVIDIA model configuration using the official LangChain integration.

No credentials are stored in this package. Supply NVIDIA_API_KEY through the
runtime environment or a secret manager. Model construction does not make a
network request; inference occurs only when the returned model is invoked.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


DEFAULT_NVIDIA_MODEL = "nvidia/nemotron-3.5-lightning-30b-a3b"


@dataclass(frozen=True)
class NVIDIASettings:
    """Non-secret model connection settings plus an optional API credential."""

    api_key: str | None
    model: str
    base_url: str | None
    temperature: float


def load_nvidia_settings() -> NVIDIASettings:
    """Read NVIDIA configuration from environment variables.

    NVIDIA_API_KEY is never printed or included in error messages.
    """

    raw_temperature = os.getenv("NVIDIA_TEMPERATURE", "0.1")
    try:
        temperature = float(raw_temperature)
    except ValueError as exc:
        raise ValueError("NVIDIA_TEMPERATURE must be a number from 0 to 2.") from exc

    if not 0 <= temperature <= 2:
        raise ValueError("NVIDIA_TEMPERATURE must be between 0 and 2.")

    return NVIDIASettings(
        api_key=os.getenv("NVIDIA_API_KEY") or None,
        model=os.getenv("NVIDIA_MODEL", DEFAULT_NVIDIA_MODEL),
        base_url=os.getenv("NVIDIA_BASE_URL") or None,
        temperature=temperature,
    )


def create_nvidia_chat_model():
    """Create ChatNVIDIA without sending a prompt or making an inference call."""

    settings = load_nvidia_settings()
    if not settings.api_key and not settings.base_url:
        raise RuntimeError(
            "NVIDIA credentials are not configured. Add NVIDIA_API_KEY as a "
            "repository/runtime secret, or configure NVIDIA_BASE_URL for an "
            "appropriately secured self-hosted endpoint."
        )

    from langchain_nvidia_ai_endpoints import ChatNVIDIA

    options = {
        "model": settings.model,
        "temperature": settings.temperature,
    }
    if settings.api_key:
        options["api_key"] = settings.api_key
    if settings.base_url:
        options["base_url"] = settings.base_url

    return ChatNVIDIA(**options)
