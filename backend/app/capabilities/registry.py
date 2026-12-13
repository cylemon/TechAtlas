from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel
from pydantic import ValidationError as PydanticValidationError

from app.capabilities.base import Capability, CapabilityContext, CapabilitySpec

logger = logging.getLogger("techatlas.tool_usage")


@dataclass
class ToolExecutionResult:
    ok: bool
    data: Any
    degraded: bool = False
    error_message: str | None = None
    action_id: str | None = None


class CapabilityRegistry:
    def __init__(self) -> None:
        self._capabilities: dict[str, Capability] = {}

    def register(self, capability: Capability) -> None:
        name = capability.spec.name
        if name in self._capabilities:
            raise ValueError(f"重复注册的能力：{name}")
        self._capabilities[name] = capability

    def get(self, name: str) -> Capability | None:
        return self._capabilities.get(name)

    def all(self) -> list[Capability]:
        return list(self._capabilities.values())

    def agent_capabilities(self) -> list[Capability]:
        return [
            capability
            for capability in self._capabilities.values()
            if "AGENT" in capability.spec.triggers
            and capability.spec.effect in {"READ", "PROPOSE"}
        ]


UsageRecorder = Callable[..., Awaitable[None]]


class ToolRegistry:
    def __init__(
        self,
        capabilities: CapabilityRegistry,
        *,
        usage_recorder: UsageRecorder | None = None,
    ) -> None:
        self._capabilities = capabilities
        self._usage_recorder = usage_recorder

    def tool_schemas(self) -> list[dict]:
        schemas: list[dict] = []
        for capability in self._capabilities.agent_capabilities():
            spec = capability.spec
            schemas.append(
                {
                    "type": "function",
                    "function": {
                        "name": spec.name,
                        "description": spec.description,
                        "parameters": spec.input_model.model_json_schema(),
                    },
                }
            )
        return schemas

    @staticmethod
    def _serialize(value: Any) -> Any:
        if isinstance(value, BaseModel):
            return value.model_dump(mode="json")
        return value

    async def execute(
        self,
        name: str,
        arguments: Any,
        ctx: CapabilityContext,
    ) -> ToolExecutionResult:
        started = time.perf_counter()
        result = await self._execute(name, arguments, ctx)
        if self._usage_recorder is not None:
            try:
                await self._usage_recorder(
                    tool_name=name,
                    ok=result.ok,
                    degraded=result.degraded,
                    duration_ms=max(
                        0,
                        int(
                            (time.perf_counter() - started) * 1000
                        ),
                    ),
                    error_message=result.error_message,
                    session_id=ctx.session_id,
                )
            except Exception:
                logger.exception(
                    "工具使用指标写入失败 tool=%s", name
                )
        return result

    async def _execute(
        self,
        name: str,
        arguments: Any,
        ctx: CapabilityContext,
    ) -> ToolExecutionResult:
        capability = self._capabilities.get(name)
        if capability is None:
            return ToolExecutionResult(
                ok=False,
                data={"error": f"未知能力：{name}"},
                degraded=True,
                error_message=f"未知能力：{name}",
            )
        spec: CapabilitySpec = capability.spec
        if "AGENT" not in spec.triggers or spec.effect not in {
            "READ",
            "PROPOSE",
        }:
            return ToolExecutionResult(
                ok=False,
                data={"error": f"能力 {name} 不允许由 Atlas 调用。"},
                degraded=True,
                error_message=f"能力 {name} 不允许由 Atlas 调用。",
            )
        try:
            payload = spec.input_model.model_validate(arguments or {})
        except PydanticValidationError as exc:
            return ToolExecutionResult(
                ok=False,
                data={"error": "工具参数校验失败", "details": exc.errors()},
                degraded=True,
                error_message="工具参数校验失败。",
            )
        try:
            result = await asyncio.wait_for(
                capability.run(ctx, payload), timeout=spec.timeout_sec
            )
        except TimeoutError:
            return ToolExecutionResult(
                ok=False,
                data={"error": f"能力 {name} 执行超时。"},
                degraded=True,
                error_message=f"能力 {name} 执行超时。",
            )
        except Exception as exc:  # noqa: BLE001 - tool errors are data
            message = str(exc).strip()[:300] or exc.__class__.__name__
            return ToolExecutionResult(
                ok=False,
                data={"error": message},
                degraded=True,
                error_message=message,
            )

        data = self._serialize(result)
        degraded = bool(isinstance(data, dict) and data.get("degraded"))
        action_id = (
            data.get("action_id") if isinstance(data, dict) else None
        )
        return ToolExecutionResult(
            ok=True,
            data=data,
            degraded=degraded,
            action_id=action_id,
        )

    async def run_capability(
        self,
        name: str,
        payload: BaseModel,
        ctx: CapabilityContext,
    ) -> Any:
        capability = self._capabilities.get(name)
        if capability is None:
            raise ValueError(f"未知能力：{name}")
        return await capability.run(ctx, payload)
