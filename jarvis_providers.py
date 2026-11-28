"""Provider registry and configuration for JARVIS.

Supports multiple interchangeable intelligence providers.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from jarvis_llm import LLMClient, GroqClient


@dataclass(frozen=True)
class ProviderCapabilities:
    """What a provider supports."""
    tool_calls: bool = True
    vision: bool = True
    streaming: bool = True
    stt: bool = False
    tts: bool = False


class ProviderConfig:
    """Configuration for a provider instance."""

    def __init__(self, name: str, api_key: str | None = None, **kwargs):
        self.name = name
        self.api_key = api_key
        self.kwargs = kwargs

    @classmethod
    def from_env(cls, provider_name: str) -> ProviderConfig:
        """Load provider config from environment variables."""
        prefix = f"JARVIS_{provider_name.upper()}_"
        api_key = os.environ.get(f"{prefix}API_KEY", "").strip()
        if not api_key:
            # Fall back to main key for Groq
            if provider_name == "groq":
                api_key = os.environ.get("GROQ_API_KEY", "").strip()
        kwargs = {}
        for key, value in os.environ.items():
            if key.startswith(prefix) and key != f"{prefix}API_KEY":
                kwargs[key[len(prefix):].lower()] = value
        return cls(name=provider_name, api_key=api_key or None, **kwargs)


_PROVIDER_REGISTRY: dict[str, type] = {}
_PROVIDER_CAPABILITIES: dict[str, ProviderCapabilities] = {}
_DEFAULT_PROVIDER = "groq"


def register_provider(
    name: str,
    client_class: type,
    capabilities: ProviderCapabilities | None = None,
) -> None:
    """Register a provider implementation."""
    name = name.lower()
    if not issubclass(client_class, LLMClient):
        raise TypeError(f"{client_class} must implement LLMClient")
    _PROVIDER_REGISTRY[name] = client_class
    _PROVIDER_CAPABILITIES[name] = capabilities or ProviderCapabilities()


def get_provider_client(provider_name: str | None = None) -> LLMClient:
    """Get an LLM client for the named provider."""
    provider_name = (provider_name or os.environ.get("JARVIS_PROVIDER", _DEFAULT_PROVIDER)).lower()
    if provider_name not in _PROVIDER_REGISTRY:
        available = ", ".join(sorted(_PROVIDER_REGISTRY)) or "none"
        raise ValueError(f"Provider '{provider_name}' not registered. Available: {available}")
    config = ProviderConfig.from_env(provider_name)
    return _PROVIDER_REGISTRY[provider_name](api_key=config.api_key, **config.kwargs)


def get_provider_capabilities(provider_name: str | None = None) -> ProviderCapabilities:
    """Get declared capabilities for a provider."""
    provider_name = (provider_name or os.environ.get("JARVIS_PROVIDER", _DEFAULT_PROVIDER)).lower()
    return _PROVIDER_CAPABILITIES.get(provider_name, ProviderCapabilities())


def list_providers() -> list[str]:
    """List registered provider names."""
    return sorted(_PROVIDER_REGISTRY.keys())


# Register built-in providers
register_provider(
    "groq",
    GroqClient,
    ProviderCapabilities(
        tool_calls=True,
        vision=True,
        streaming=True,
        stt=True,
        tts=True,
    ),
)

# Anthropic placeholder - will be implemented in Phase 1
# from jarvis_llm_anthropic import AnthropicClient
# register_provider("anthropic", AnthropicClient, ...)