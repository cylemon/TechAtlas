from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass

from app.errors import NotFoundError
from app.providers.base import BaseLLMProvider, HealthCheckResult
from app.providers.clients import build_provider_client
from app.providers.registry import get_provider_spec
from app.providers.service import ProviderService, ResolvedRuntime
from app.services.execution_runs import (
    record_model_usage,
    track_execution_unit,
)


@dataclass
class _CacheEntry:
    client: BaseLLMProvider
    revision: str


class ProviderRouter:
    """Lazily creates and caches one client per provider.

    Model ids are per-call parameters, so they do not affect the cache key.
    Endpoint/key changes bump the runtime config revision (and are also
    actively invalidated by ProviderService), which rebuilds the client.
    """

    def __init__(self, provider_service: ProviderService) -> None:
        self._service = provider_service
        self._cache: dict[str, _CacheEntry] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def _lock(self, provider_id: str) -> asyncio.Lock:
        return self._locks.setdefault(provider_id, asyncio.Lock())

    async def resolve_runtime(
        self, selection: dict[str, str] | None
    ) -> ResolvedRuntime:
        return await self._service.resolve_runtime(selection)

    async def _client_for(self, runtime: ResolvedRuntime) -> BaseLLMProvider:
        cached = self._cache.get(runtime.provider_id)
        if cached is not None and cached.revision == runtime.config_revision:
            return cached.client

        async with self._lock(runtime.provider_id):
            cached = self._cache.get(runtime.provider_id)
            if cached is not None and cached.revision == runtime.config_revision:
                return cached.client

            spec = get_provider_spec(runtime.provider_id)
            if spec is None:
                raise NotFoundError(
                    f"未知的模型供应商：{runtime.provider_id}"
                )
            api_key = await self._service.get_api_key(runtime.provider_id)
            client = build_provider_client(
                spec=spec,
                endpoint=runtime.endpoint,
                api_key=api_key,
                probe_model=runtime.model_id,
                timeout_sec=runtime.timeout_sec,
            )
            previous = self._cache.get(runtime.provider_id)
            self._cache[runtime.provider_id] = _CacheEntry(
                client=client, revision=runtime.config_revision
            )
            if previous is not None:
                await previous.client.aclose()
            return client

    async def invalidate(self, provider_id: str) -> None:
        entry = self._cache.pop(provider_id, None)
        if entry is not None:
            await entry.client.aclose()

    async def aclose_all(self) -> None:
        entries = list(self._cache.values())
        self._cache.clear()
        for entry in entries:
            await entry.client.aclose()

    async def aclose(self) -> None:
        await self.aclose_all()

    async def health_check(
        self, *, selection: dict[str, str] | None = None
    ) -> HealthCheckResult:
        runtime = await self._service.resolve_runtime(selection)
        client = await self._client_for(runtime)
        return await client.health_check()

    async def resolve_embedding_runtime(
        self, provider_id: str, model_id: str
    ) -> ResolvedRuntime:
        return await self._service.resolve_embedding_runtime(
            provider_id, model_id
        )

    async def embed_texts(
        self,
        *,
        provider_id: str,
        model_id: str,
        texts: list[str],
        timeout_sec: float | None = None,
    ) -> list[list[float]]:
        runtime = await self._service.resolve_embedding_runtime(
            provider_id, model_id
        )
        client = await self._client_for(runtime)
        async with track_execution_unit(
            "embedding",
            trigger_source="EVENT",
            run_ref_type="EMBEDDING_CALL",
            run_ref_id=f"{provider_id}:{model_id}",
        ) as run:
            started = time.perf_counter()
            vectors, usage = await client.embed_with_usage(
                model=runtime.model_id,
                texts=texts,
                timeout_sec=timeout_sec,
            )
            duration_ms = int(
                (time.perf_counter() - started) * 1000
            )
            run.record_usage(
                usage,
                provider_id=provider_id,
                model_id=model_id,
                duration_ms=duration_ms,
            )
            return vectors

    async def chat_with_tools(
        self,
        *,
        messages: list[dict],
        tools: list[dict],
        temperature: float = 0.2,
        selection: dict[str, str] | None = None,
        model: str | None = None,
    ) -> dict:
        runtime = await self._service.resolve_runtime(selection)
        client = await self._client_for(runtime)
        started = time.perf_counter()
        result: dict | None = None
        try:
            result = await client.chat_with_tools(
                model=runtime.model_id,
                messages=messages,
                tools=tools,
                temperature=temperature,
                selection=selection,
            )
            return result
        finally:
            usage = (
                result.get("usage")
                if isinstance(result, dict)
                else None
            )
            record_model_usage(
                usage,
                provider_id=runtime.provider_id,
                model_id=runtime.model_id,
                duration_ms=max(
                    0,
                    int(
                        (time.perf_counter() - started) * 1000
                    ),
                ),
            )

    async def stream_chat_with_tools(
        self,
        *,
        messages: list[dict],
        tools: list[dict],
        temperature: float = 0.2,
        selection: dict[str, str] | None = None,
        model: str | None = None,
    ) -> AsyncIterator[dict]:
        runtime = await self._service.resolve_runtime(selection)
        client = await self._client_for(runtime)
        started = time.perf_counter()
        usage: dict | None = None
        try:
            async for event in client.stream_chat_with_tools(
                model=runtime.model_id,
                messages=messages,
                tools=tools,
                temperature=temperature,
                selection=selection,
            ):
                if event.get("type") == "done":
                    raw_usage = event.get("usage")
                    if isinstance(raw_usage, dict):
                        usage = raw_usage
                yield event
        finally:
            record_model_usage(
                usage,
                provider_id=runtime.provider_id,
                model_id=runtime.model_id,
                duration_ms=max(
                    0,
                    int(
                        (time.perf_counter() - started) * 1000
                    ),
                ),
            )
