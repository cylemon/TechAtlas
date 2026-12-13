from __future__ import annotations

import re
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

_SK_PATTERN = re.compile(r"\b(sk-[A-Za-z0-9_\-]{4,})\b")


@dataclass(frozen=True)
class HealthCheckResult:
    ok: bool
    latency_ms: int
    message: str
    # Metadata-only model catalog fetched during the check. ``None`` means the
    # endpoint does not expose a model list, so model names cannot be audited
    # without a billable inference request.
    remote_models: list[str] | None = None


def sanitize_message(message: str, secret: str | None = None) -> str:
    """Strip newlines, secrets and excessive provider error detail."""
    cleaned = " ".join(str(message).split())
    if secret:
        cleaned = cleaned.replace(secret, "***")
    cleaned = _SK_PATTERN.sub("sk-***", cleaned)
    return cleaned[:300]


class BaseLLMProvider:
    async def health_check(self) -> HealthCheckResult:
        raise NotImplementedError

    async def list_models(self) -> list[str] | None:
        """Return the provider's served model ids using metadata only.

        These requests never run inference, so they consume no tokens.
        ``None`` means the endpoint does not expose a model catalog.
        """
        raise NotImplementedError

    async def embed(
        self,
        *,
        model: str,
        texts: list[str],
        timeout_sec: float | None = None,
    ) -> list[list[float]]:
        """Return one embedding vector per input text.

        Embeddings must preserve input order. Implementations raise
        ``ProviderCallError`` with a sanitized message on failure.
        """
        raise NotImplementedError

    async def embed_with_usage(
        self,
        *,
        model: str,
        texts: list[str],
        timeout_sec: float | None = None,
    ) -> tuple[list[list[float]], dict | None]:
        """Return vectors plus provider usage when the endpoint reports it."""
        return (
            await self.embed(
                model=model,
                texts=texts,
                timeout_sec=timeout_sec,
            ),
            None,
        )

    async def chat_with_tools(
        self,
        *,
        model: str,
        messages: list[dict],
        tools: list[dict],
        temperature: float = 0.2,
        selection: Any = None,
    ) -> dict:
        """Return {content, tool_calls, finish_reason, usage}."""
        raise NotImplementedError

    async def stream_chat_with_tools(
        self,
        *,
        model: str,
        messages: list[dict],
        tools: list[dict],
        temperature: float = 0.2,
        selection: Any = None,
    ) -> AsyncIterator[dict]:
        """Yield text deltas, then a terminal {type: "done", ...} event."""
        raise NotImplementedError
        yield {}

    async def aclose(self) -> None:
        """Release any persistent HTTP connection pool."""
