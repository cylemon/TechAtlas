from __future__ import annotations

from app.providers.base import BaseLLMProvider
from app.providers.ollama import OllamaProvider
from app.providers.openai_compatible import OpenAICompatibleProvider
from app.providers.registry import ProviderSpec


def build_provider_client(
    *,
    spec: ProviderSpec,
    endpoint: str,
    api_key: str | None,
    probe_model: str | None,
    timeout_sec: float,
) -> BaseLLMProvider:
    if spec.provider_type == "ollama":
        return OllamaProvider(endpoint=endpoint, timeout_sec=timeout_sec)
    return OpenAICompatibleProvider(
        endpoint=endpoint,
        api_key=api_key,
        timeout_sec=timeout_sec,
        probe_model=probe_model,
    )
