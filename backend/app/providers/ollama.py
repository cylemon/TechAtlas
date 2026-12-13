from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.errors import ProviderCallError
from app.providers.base import (
    BaseLLMProvider,
    HealthCheckResult,
    sanitize_message,
)


class OllamaProvider(BaseLLMProvider):
    def __init__(self, *, endpoint: str, timeout_sec: float = 10.0) -> None:
        self._endpoint = endpoint.rstrip("/")
        self._timeout = timeout_sec
        self._async_client: httpx.AsyncClient | None = None

    def _client(self) -> httpx.AsyncClient:
        if self._async_client is None:
            self._async_client = httpx.AsyncClient(timeout=self._timeout)
        return self._async_client

    async def aclose(self) -> None:
        if self._async_client is not None:
            await self._async_client.aclose()
            self._async_client = None

    async def health_check(self) -> HealthCheckResult:
        start = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.get(f"{self._endpoint}/api/tags")
            if 200 <= response.status_code < 300:
                return self._result(
                    start,
                    True,
                    "连接成功",
                    remote_models=self._tag_names(response),
                )
            return self._result(
                start,
                False,
                f"Ollama 服务返回 HTTP {response.status_code}，请检查服务地址。",
            )
        except httpx.TimeoutException:
            return self._result(start, False, "连接超时，请确认 Ollama 已启动。")
        except httpx.ConnectError:
            return self._result(
                start,
                False,
                "无法连接到 Ollama，请确认本机服务已启动。",
            )
        except httpx.HTTPError as exc:
            return self._result(start, False, sanitize_message(f"连接失败：{exc}"))

    async def list_models(self) -> list[str]:
        """List locally installed models from ``/api/tags`` (zero tokens)."""
        try:
            response = await self._client().get(
                f"{self._endpoint}/api/tags"
            )
        except httpx.TimeoutException as exc:
            raise ProviderCallError("获取模型列表超时，请稍后重试。") from exc
        except httpx.HTTPError as exc:
            raise ProviderCallError(
                sanitize_message(f"获取模型列表失败：{exc}")
            ) from exc
        if not response.is_success:
            raise ProviderCallError(
                f"Ollama 服务返回 HTTP {response.status_code}，请检查服务地址。"
            )
        return self._tag_names(response) or []

    @staticmethod
    def _tag_names(response: httpx.Response) -> list[str] | None:
        try:
            payload = response.json()
        except ValueError:
            return None
        items = payload.get("models") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            return []
        found: set[str] = set()
        for item in items:
            value: Any = None
            if isinstance(item, str):
                value = item
            elif isinstance(item, dict):
                value = item.get("name") or item.get("model")
            if isinstance(value, str) and value.strip():
                found.add(value.strip())
        return sorted(found)

    async def embed(
        self,
        *,
        model: str,
        texts: list[str],
        timeout_sec: float | None = None,
    ) -> list[list[float]]:
        if not texts:
            return []
        timeout = timeout_sec or self._timeout
        try:
            response = await self._client().post(
                f"{self._endpoint}/api/embed",
                json={"model": model, "input": texts},
                timeout=timeout,
            )
        except httpx.TimeoutException as exc:
            raise ProviderCallError("Ollama 向量响应超时，请稍后重试。") from exc
        except httpx.HTTPError as exc:
            raise ProviderCallError(
                sanitize_message(f"Ollama 向量调用失败：{exc}")
            ) from exc

        if response.status_code == 404:
            return await self._embed_legacy(model, texts, timeout)
        if not response.is_success:
            raise ProviderCallError(
                sanitize_message(
                    f"Ollama 向量调用失败（HTTP {response.status_code}）："
                    f"{response.text}"
                )
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderCallError(
                "Ollama 返回了非 JSON 响应。"
            ) from exc
        embeddings = (
            payload.get("embeddings")
            if isinstance(payload, dict)
            else None
        )
        if (
            not isinstance(embeddings, list)
            or len(embeddings) != len(texts)
        ):
            raise ProviderCallError("Ollama 返回的向量数据结构异常。")
        return self._validate_vectors(embeddings)

    async def _embed_legacy(
        self,
        model: str,
        texts: list[str],
        timeout: float,
    ) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            try:
                response = await self._client().post(
                    f"{self._endpoint}/api/embeddings",
                    json={"model": model, "prompt": text},
                    timeout=timeout,
                )
            except httpx.TimeoutException as exc:
                raise ProviderCallError(
                    "Ollama 向量响应超时，请稍后重试。"
                ) from exc
            except httpx.HTTPError as exc:
                raise ProviderCallError(
                    sanitize_message(f"Ollama 向量调用失败：{exc}")
                ) from exc
            if response.status_code == 404:
                raise ProviderCallError(
                    "Ollama 不支持向量接口，请升级 Ollama 后重试。"
                )
            if not response.is_success:
                raise ProviderCallError(
                    sanitize_message(
                        "Ollama 向量调用失败"
                        f"（HTTP {response.status_code}）：{response.text}"
                    )
                )
            try:
                payload = response.json()
            except ValueError as exc:
                raise ProviderCallError(
                    "Ollama 返回了非 JSON 响应。"
                ) from exc
            embedding = (
                payload.get("embedding")
                if isinstance(payload, dict)
                else None
            )
            if not isinstance(embedding, list) or not embedding:
                raise ProviderCallError(
                    "Ollama 返回的向量数据结构异常。"
                )
            vectors.append(embedding)
        return self._validate_vectors(vectors)

    @staticmethod
    def _validate_vectors(raw_vectors: list) -> list[list[float]]:
        vectors: list[list[float]] = []
        dimensions: set[int] = set()
        for raw in raw_vectors:
            if not isinstance(raw, list) or not raw:
                raise ProviderCallError(
                    "Ollama 返回的向量数据结构异常。"
                )
            try:
                vector = [float(value) for value in raw]
            except (TypeError, ValueError) as exc:
                raise ProviderCallError(
                    "Ollama 返回的向量包含非数值。"
                ) from exc
            dimensions.add(len(vector))
            vectors.append(vector)
        if len(dimensions) > 1:
            raise ProviderCallError("Ollama 返回的向量维度不一致。")
        return vectors

    def _payload(
        self,
        *,
        model: str,
        messages: list[dict],
        tools: list[dict],
        temperature: float,
        stream: bool,
    ) -> dict:
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": stream,
            "options": {"temperature": temperature},
        }
        if tools:
            payload["tools"] = tools
        return payload

    @staticmethod
    def _parse_arguments(raw: Any) -> dict:
        if isinstance(raw, dict):
            return raw
        if not raw:
            return {}
        try:
            value = json.loads(raw)
        except (TypeError, ValueError):
            return {"__raw_arguments": str(raw)}
        return value if isinstance(value, dict) else {"value": value}

    @classmethod
    def _normalize_tool_calls(cls, raw_calls: Any) -> list[dict]:
        calls: list[dict] = []
        for index, item in enumerate(raw_calls or []):
            if not isinstance(item, dict):
                continue
            function = item.get("function") or {}
            calls.append(
                {
                    "id": item.get("id") or f"call_{index}",
                    "name": str(function.get("name") or ""),
                    "arguments": cls._parse_arguments(function.get("arguments")),
                }
            )
        return calls

    @staticmethod
    def _usage(data: dict) -> dict | None:
        prompt_tokens = data.get("prompt_eval_count")
        completion_tokens = data.get("eval_count")
        if prompt_tokens is None and completion_tokens is None:
            return None
        return {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
        }

    async def chat_with_tools(
        self,
        *,
        model: str,
        messages: list[dict],
        tools: list[dict],
        temperature: float = 0.2,
        selection: Any = None,
    ) -> dict:
        try:
            response = await self._client().post(
                f"{self._endpoint}/api/chat",
                headers={"Content-Type": "application/json"},
                json=self._payload(
                    model=model,
                    messages=messages,
                    tools=tools,
                    temperature=temperature,
                    stream=False,
                ),
            )
        except httpx.TimeoutException as exc:
            raise ProviderCallError("Ollama 响应超时，请稍后重试。") from exc
        except httpx.HTTPError as exc:
            raise ProviderCallError(
                sanitize_message(f"Ollama 调用失败：{exc}")
            ) from exc
        if not response.is_success:
            raise ProviderCallError(
                sanitize_message(
                    f"Ollama 调用失败（HTTP {response.status_code}）："
                    f"{response.text}"
                )
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderCallError("Ollama 返回了非 JSON 响应。") from exc
        message = payload.get("message") or {}
        return {
            "content": message.get("content") or "",
            "tool_calls": self._normalize_tool_calls(message.get("tool_calls")),
            "finish_reason": "stop" if payload.get("done", True) else None,
            "usage": self._usage(payload),
        }

    async def stream_chat_with_tools(
        self,
        *,
        model: str,
        messages: list[dict],
        tools: list[dict],
        temperature: float = 0.2,
        selection: Any = None,
    ) -> AsyncIterator[dict]:
        content_parts: list[str] = []
        tool_calls: list[dict] = []
        usage: dict | None = None
        payload = self._payload(
            model=model,
            messages=messages,
            tools=tools,
            temperature=temperature,
            stream=True,
        )
        try:
            async with self._client().stream(
                "POST",
                f"{self._endpoint}/api/chat",
                headers={"Content-Type": "application/json"},
                json=payload,
            ) as response:
                if not response.is_success:
                    body = (await response.aread()).decode("utf-8", "ignore")
                    raise ProviderCallError(
                        sanitize_message(
                            f"Ollama 调用失败（HTTP {response.status_code}）："
                            f"{body}"
                        )
                    )
                async for line in response.aiter_lines():
                    if not line.strip():
                        continue
                    try:
                        chunk = json.loads(line)
                    except ValueError:
                        continue
                    message = chunk.get("message") or {}
                    text = message.get("content")
                    if text:
                        content_parts.append(str(text))
                        yield {"type": "text_delta", "text": str(text)}
                    calls = self._normalize_tool_calls(
                        message.get("tool_calls")
                    )
                    if calls:
                        tool_calls.extend(calls)
                    if chunk.get("prompt_eval_count") is not None or chunk.get(
                        "eval_count"
                    ) is not None:
                        usage = self._usage(chunk)
                    if chunk.get("done"):
                        break
        except httpx.TimeoutException as exc:
            raise ProviderCallError("Ollama 响应超时，请稍后重试。") from exc
        except httpx.HTTPError as exc:
            raise ProviderCallError(
                sanitize_message(f"Ollama 调用失败：{exc}")
            ) from exc

        yield {
            "type": "done",
            "content": "".join(content_parts),
            "tool_calls": tool_calls,
            "finish_reason": "stop",
            "usage": usage,
        }

    @staticmethod
    def _result(
        start: float,
        ok: bool,
        message: str,
        remote_models: list[str] | None = None,
    ) -> HealthCheckResult:
        return HealthCheckResult(
            ok=ok,
            latency_ms=max(0, int((time.perf_counter() - start) * 1000)),
            message=sanitize_message(message),
            remote_models=remote_models,
        )
