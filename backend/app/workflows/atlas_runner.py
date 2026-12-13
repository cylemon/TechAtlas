from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from typing import Any

from app.capabilities.base import CapabilityContext
from app.capabilities.registry import ToolRegistry
from app.providers.router import ProviderRouter
from app.providers.usage import merge_usage


class AtlasRunner:
    def __init__(
        self,
        provider_router: ProviderRouter,
        tool_registry: ToolRegistry,
        *,
        max_steps: int = 6,
        max_tool_result_chars: int = 4000,
        max_total_tool_chars: int = 16000,
        max_seconds: float | None = None,
    ) -> None:
        self._provider_router = provider_router
        self._tool_registry = tool_registry
        self._max_steps = max_steps
        self._max_tool_result_chars = max_tool_result_chars
        self._max_total_tool_chars = max_total_tool_chars
        self._max_seconds = max_seconds

    @staticmethod
    def _truncate(value: Any, limit: int) -> str:
        text = json.dumps(value, ensure_ascii=False, default=str)
        if len(text) <= limit:
            return text
        return json.dumps(
            {"truncated": True, "preview": text[:limit]},
            ensure_ascii=False,
        )

    async def run(
        self,
        *,
        messages: list[dict],
        system_prompt: str,
        selection: dict[str, str] | None,
        ctx: CapabilityContext,
        allow_tools: bool = True,
    ) -> AsyncIterator[dict]:
        runtime = await self._provider_router.resolve_runtime(selection)
        conversation = [{"role": "system", "content": system_prompt}]
        conversation.extend(messages)
        tool_schemas = (
            self._tool_registry.tool_schemas() if allow_tools else []
        )
        total_tool_chars = 0
        last_content = ""
        total_usage: dict | None = None
        deadline = (
            time.monotonic() + self._max_seconds
            if self._max_seconds is not None
            else None
        )

        for step in range(self._max_steps):
            if deadline is not None and time.monotonic() > deadline:
                yield {
                    "type": "error",
                    "data": {
                        "code": 50400,
                        "message": "本次对话已超过时间限制，请稍后重试。",
                    },
                }
                return
            tools = [] if step == self._max_steps - 1 else tool_schemas
            content = ""
            tool_calls: list[dict] = []
            usage: dict | None = None
            async for event in self._provider_router.stream_chat_with_tools(
                messages=conversation,
                tools=tools,
                selection=selection,
            ):
                if event.get("type") == "text_delta":
                    text = str(event.get("text") or "")
                    if text:
                        content += text
                        yield {
                            "type": "answer.delta",
                            "data": {"text": text},
                        }
                elif event.get("type") == "done":
                    content = str(event.get("content") or content)
                    tool_calls = event.get("tool_calls") or []
                    usage = event.get("usage")
                    total_usage = merge_usage(total_usage, usage)

            last_content = content
            if not tool_calls or not allow_tools:
                # allow_tools=False 的轮次（如社交寒暄）即使厂商仍返回
                # tool_calls，也绝不执行能力，直接以文本收尾。
                yield {
                    "type": "final",
                    "data": {
                        "content": content,
                        "model_id": runtime.model_id,
                        "model_display_name": runtime.model_display_name,
                        "usage": total_usage,
                    },
                }
                return

            conversation.append(
                {
                    "role": "assistant",
                    "content": content or "",
                    "tool_calls": [
                        {
                            "id": call.get("id") or f"call_{index}",
                            "type": "function",
                            "function": {
                                "name": call.get("name") or "",
                                "arguments": json.dumps(
                                    call.get("arguments") or {},
                                    ensure_ascii=False,
                                ),
                            },
                        }
                        for index, call in enumerate(tool_calls)
                    ],
                }
            )

            for index, call in enumerate(tool_calls):
                call_id = call.get("id") or f"call_{index}"
                name = str(call.get("name") or "")
                arguments = call.get("arguments") or {}
                started = time.perf_counter()
                yield {
                    "type": "tool.start",
                    "data": {
                        "tool_call_id": call_id,
                        "tool_name": name,
                    },
                }
                result = await self._tool_registry.execute(name, arguments, ctx)
                if result.ok and result.action_id:
                    payload = (
                        result.data if isinstance(result.data, dict) else {}
                    )
                    yield {
                        "type": "action.proposed",
                        "data": payload,
                    }
                elif (
                    result.ok
                    and isinstance(result.data, dict)
                    and (
                        result.data.get("judgment_id")
                        or result.data.get("candidate_id")
                        or result.data.get("item_ids")
                    )
                ):
                    yield {
                        "type": "proposal.created",
                        "data": {
                            **result.data,
                            "tool_name": name,
                        },
                    }
                tool_content = self._truncate(
                    result.data, self._max_tool_result_chars
                )
                total_tool_chars += len(tool_content)
                if total_tool_chars > self._max_total_tool_chars:
                    tool_content = json.dumps(
                        {
                            "truncated": True,
                            "error": "本次请求的工具结果预算已耗尽。",
                        },
                        ensure_ascii=False,
                    )
                conversation.append(
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "content": tool_content,
                    }
                )
                yield {
                    "type": "tool.end",
                    "data": {
                        "tool_call_id": call_id,
                        "tool_name": name,
                        "status": "ok" if result.ok else "error",
                        "degraded": result.degraded,
                        "duration_ms": max(
                            0, int((time.perf_counter() - started) * 1000)
                        ),
                        "action_id": result.action_id,
                        "error_message": result.error_message,
                    },
                }

        yield {
            "type": "final",
            "data": {
                "content": last_content or "已达到最大步数，未能生成最终回答。",
                "model_id": runtime.model_id,
                "model_display_name": runtime.model_display_name,
                "usage": total_usage,
                "degraded": True,
            },
        }
