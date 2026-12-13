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


class OpenAICompatibleProvider(BaseLLMProvider):
    """Minimal OpenAI-compatible client used for connection testing.

    Chat/structured-output/tool-calling methods will be layered onto this
    class when the Atlas workflows land; the base URL and auth handling are
    already shared here.
    """

    def __init__(
        self,
        *,
        endpoint: str,
        api_key: str | None,
        timeout_sec: float = 10.0,
        probe_model: str | None = None,
    ) -> None:
        self._endpoint = endpoint.rstrip("/")
        self._api_key = api_key
        self._timeout = timeout_sec
        self._probe_model = probe_model
        self._async_client: httpx.AsyncClient | None = None

    def _client(self) -> httpx.AsyncClient:
        if self._async_client is None:
            self._async_client = httpx.AsyncClient(timeout=self._timeout)
        return self._async_client

    async def aclose(self) -> None:
        if self._async_client is not None:
            await self._async_client.aclose()
            self._async_client = None

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    async def health_check(self) -> HealthCheckResult:
        start = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.get(
                    f"{self._endpoint}/models",
                    headers=self._headers(),
                )
                if 200 <= response.status_code < 300:
                    return self._result(
                        start,
                        True,
                        "连接成功",
                        remote_models=self._model_ids(response),
                    )

                if response.status_code in (401, 403):
                    return self._result(
                        start,
                        False,
                        self._http_error_message(response),
                    )

                if response.status_code in (404, 405) and self._probe_model:
                    # Some compatible gateways do not expose /models. A
                    # one-token chat request is the documented fallback. It
                    # proves connectivity but not the model name, so the
                    # model catalog stays unavailable.
                    response = await client.post(
                        f"{self._endpoint}/chat/completions",
                        headers={**self._headers(), "Content-Type": "application/json"},
                        json={
                            "model": self._probe_model,
                            "messages": [{"role": "user", "content": "ping"}],
                            "max_tokens": 1,
                            "temperature": 0,
                        },
                    )
                    if 200 <= response.status_code < 300:
                        return self._result(start, True, "连接成功")
                    if response.status_code in (404, 405):
                        return self._result(
                            start,
                            False,
                            "服务端点不可达或接口路径错误（HTTP "
                            f"{response.status_code}），请检查服务端点。",
                        )
                    return self._result(
                        start,
                        False,
                        self._http_error_message(response),
                    )

                return self._result(
                    start,
                    False,
                    self._http_error_message(response),
                )
        except httpx.TimeoutException:
            return self._result(start, False, "连接超时，请检查网络或服务端点。")
        except httpx.ConnectError:
            return self._result(start, False, "无法连接到服务端点，请检查地址与网络。")
        except httpx.HTTPError as exc:
            return self._result(
                start,
                False,
                sanitize_message(f"连接失败：{exc}", self._api_key),
            )

    async def list_models(self) -> list[str] | None:
        """Fetch the model catalog without inference (zero tokens).

        Returns ``None`` when the gateway does not expose ``GET /models``.
        """
        try:
            response = await self._client().get(
                f"{self._endpoint}/models",
                headers=self._headers(),
            )
        except httpx.TimeoutException as exc:
            raise ProviderCallError("获取模型列表超时，请稍后重试。") from exc
        except httpx.HTTPError as exc:
            raise ProviderCallError(
                sanitize_message(f"获取模型列表失败：{exc}", self._api_key)
            ) from exc
        if response.status_code in (404, 405):
            return None
        if not response.is_success:
            raise ProviderCallError(self._http_error_message(response))
        return self._model_ids(response)

    @classmethod
    def _model_ids(cls, response: httpx.Response) -> list[str] | None:
        try:
            payload = response.json()
        except ValueError:
            return None
        return cls.parse_model_ids(payload)

    @staticmethod
    def parse_model_ids(payload: Any) -> list[str]:
        """Extract model ids from common OpenAI-compatible list shapes."""
        if isinstance(payload, dict):
            items = payload.get("data")
            if items is None:
                items = payload.get("models")
        elif isinstance(payload, list):
            items = payload
        else:
            items = None
        if not isinstance(items, list):
            return []
        found: set[str] = set()
        for item in items:
            value: Any = None
            if isinstance(item, str):
                value = item
            elif isinstance(item, dict):
                value = item.get("id") or item.get("model") or item.get("name")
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
        vectors, _usage = await self.embed_with_usage(
            model=model,
            texts=texts,
            timeout_sec=timeout_sec,
        )
        return vectors

    async def embed_with_usage(
        self,
        *,
        model: str,
        texts: list[str],
        timeout_sec: float | None = None,
    ) -> tuple[list[list[float]], dict | None]:
        if not texts:
            return [], None
        try:
            response = await self._client().post(
                f"{self._endpoint}/embeddings",
                headers={
                    **self._headers(),
                    "Content-Type": "application/json",
                },
                json={"model": model, "input": texts},
                timeout=timeout_sec or self._timeout,
            )
        except httpx.TimeoutException as exc:
            raise ProviderCallError("向量模型响应超时，请稍后重试。") from exc
        except httpx.HTTPError as exc:
            raise ProviderCallError(
                sanitize_message(
                    f"向量模型调用失败：{exc}", self._api_key
                )
            ) from exc
        if not response.is_success:
            raise ProviderCallError(self._http_error_message(response))
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderCallError("供应商返回了非 JSON 响应。") from exc

        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, list) or len(data) != len(texts):
            raise ProviderCallError("供应商返回的向量数据结构异常。")
        ordered = sorted(
            data,
            key=lambda item: (
                item.get("index", 0)
                if isinstance(item, dict)
                and isinstance(item.get("index"), int)
                else 0
            ),
        )
        vectors: list[list[float]] = []
        dimensions: set[int] = set()
        for item in ordered:
            raw = item.get("embedding") if isinstance(item, dict) else None
            if not isinstance(raw, list) or not raw:
                raise ProviderCallError(
                    "供应商返回的向量数据结构异常。"
                )
            try:
                vector = [float(value) for value in raw]
            except (TypeError, ValueError) as exc:
                raise ProviderCallError(
                    "供应商返回的向量包含非数值。"
                ) from exc
            dimensions.add(len(vector))
            vectors.append(vector)
        if len(dimensions) > 1:
            raise ProviderCallError("供应商返回的向量维度不一致。")
        usage = (
            payload.get("usage")
            if isinstance(payload, dict)
            and isinstance(payload.get("usage"), dict)
            else None
        )
        return vectors, usage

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
            "temperature": temperature,
            "stream": stream,
        }
        if tools:
            payload["tools"] = tools
        if stream:
            # OpenAI-compatible providers only return token usage for
            # streamed responses when this option is present.
            payload["stream_options"] = {"include_usage": True}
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
                f"{self._endpoint}/chat/completions",
                headers={**self._headers(), "Content-Type": "application/json"},
                json=self._payload(
                    model=model,
                    messages=messages,
                    tools=tools,
                    temperature=temperature,
                    stream=False,
                ),
            )
        except httpx.TimeoutException as exc:
            raise ProviderCallError("模型响应超时，请稍后重试。") from exc
        except httpx.HTTPError as exc:
            raise ProviderCallError(
                sanitize_message(f"模型调用失败：{exc}", self._api_key)
            ) from exc
        if not response.is_success:
            raise ProviderCallError(self._http_error_message(response))
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderCallError("供应商返回了非 JSON 响应。") from exc
        choice = (payload.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        return {
            "content": message.get("content") or "",
            "tool_calls": self._normalize_tool_calls(message.get("tool_calls")),
            "finish_reason": choice.get("finish_reason"),
            "usage": payload.get("usage"),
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
        fragments: dict[int, dict] = {}
        finish_reason: str | None = None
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
                f"{self._endpoint}/chat/completions",
                headers={**self._headers(), "Content-Type": "application/json"},
                json=payload,
            ) as response:
                if not response.is_success:
                    body = (await response.aread()).decode("utf-8", "ignore")
                    raise ProviderCallError(
                        sanitize_message(
                            f"模型调用失败（HTTP {response.status_code}）：{body}",
                            self._api_key,
                        )
                    )
                async for line in response.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if not data:
                        continue
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                    except ValueError:
                        continue
                    if chunk.get("usage"):
                        usage = chunk["usage"]
                    for choice in chunk.get("choices") or []:
                        delta = choice.get("delta") or {}
                        text = delta.get("content")
                        if text:
                            content_parts.append(str(text))
                            yield {"type": "text_delta", "text": str(text)}
                        for tool_delta in delta.get("tool_calls") or []:
                            index = int(tool_delta.get("index", 0))
                            fragment = fragments.setdefault(
                                index,
                                {"id": None, "name": None, "arguments": ""},
                            )
                            if tool_delta.get("id"):
                                fragment["id"] = tool_delta["id"]
                            function = tool_delta.get("function") or {}
                            if function.get("name"):
                                fragment["name"] = function["name"]
                            if function.get("arguments"):
                                fragment["arguments"] += str(
                                    function["arguments"]
                                )
                        if choice.get("finish_reason"):
                            finish_reason = choice["finish_reason"]
        except httpx.TimeoutException as exc:
            raise ProviderCallError("模型响应超时，请稍后重试。") from exc
        except httpx.HTTPError as exc:
            raise ProviderCallError(
                sanitize_message(f"模型调用失败：{exc}", self._api_key)
            ) from exc
        except ProviderCallError as exc:
            # Some OpenAI-compatible endpoints reject unknown fields.
            # Fall back to a non-streaming call without usage options so
            # chat still works, at the cost of one-chunk delivery.
            lowered = exc.message.lower()
            if not payload.get("stream_options") or not any(
                marker in lowered
                for marker in ("stream_options", "include_usage")
            ):
                raise
            result = await self.chat_with_tools(
                model=model,
                messages=messages,
                tools=tools,
                temperature=temperature,
                selection=selection,
            )
            content = str(result.get("content") or "")
            if content:
                yield {"type": "text_delta", "text": content}
            yield {
                "type": "done",
                "content": content,
                "tool_calls": result.get("tool_calls") or [],
                "finish_reason": result.get("finish_reason"),
                "usage": result.get("usage"),
            }
            return

        tool_calls = [
            {
                "id": fragments[index]["id"] or f"call_{index}",
                "name": fragments[index]["name"] or "",
                "arguments": self._parse_arguments(
                    fragments[index]["arguments"]
                ),
            }
            for index in sorted(fragments)
        ]
        yield {
            "type": "done",
            "content": "".join(content_parts),
            "tool_calls": tool_calls,
            "finish_reason": finish_reason,
            "usage": usage,
        }

    def _result(
        self,
        start: float,
        ok: bool,
        message: str,
        remote_models: list[str] | None = None,
    ) -> HealthCheckResult:
        return HealthCheckResult(
            ok=ok,
            latency_ms=max(0, int((time.perf_counter() - start) * 1000)),
            message=sanitize_message(message, self._api_key),
            remote_models=remote_models,
        )

    def _http_error_message(self, response: httpx.Response) -> str:
        status = response.status_code
        if status == 401:
            return "API 密钥无效或未授权（HTTP 401）。"
        if status == 403:
            return "API 密钥无访问权限（HTTP 403）。"
        if status == 404:
            return "服务端点不可达或接口路径错误（HTTP 404）。"
        if status == 429:
            return "请求过于频繁，请稍后重试（HTTP 429）。"
        if status >= 500:
            return f"供应商服务异常（HTTP {status}）。"
        detail = ""
        try:
            payload = response.json()
            if isinstance(payload, dict):
                error = payload.get("error")
                if isinstance(error, dict):
                    detail = str(error.get("message") or "")
                elif error:
                    detail = str(error)
                if not detail:
                    detail = str(payload.get("message") or "")
        except ValueError:
            detail = ""
        if detail:
            return sanitize_message(
                f"连接失败（HTTP {status}）：{detail}",
                self._api_key,
            )
        return f"连接失败（HTTP {status}）。"
