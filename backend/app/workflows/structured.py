from __future__ import annotations

import json
import re
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

SchemaT = TypeVar("SchemaT", bound=BaseModel)

_FENCE_RE = re.compile(
    r"```(?:json)?\s*(.*?)```", re.IGNORECASE | re.DOTALL
)


class StructuredOutputError(Exception):
    """The model did not return JSON matching the requested schema."""


def extract_json(text: str) -> Any | None:
    """Extract the first JSON object/array from model output.

    Handles plain JSON, fenced JSON and prose wrappers. Returns ``None`` when
    no decodable JSON value is found.
    """
    if not text:
        return None
    candidates = [text.strip()]
    fenced = _FENCE_RE.search(text)
    if fenced:
        candidates.insert(0, fenced.group(1).strip())
    for candidate in candidates:
        try:
            return json.loads(candidate)
        except (TypeError, ValueError):
            pass
        for marker in ("{", "["):
            index = candidate.find(marker)
            if index < 0:
                continue
            try:
                value, _ = json.JSONDecoder().raw_decode(
                    candidate[index:]
                )
                return value
            except ValueError:
                continue
    return None


async def generate_structured(
    router: Any,
    *,
    messages: list[dict],
    schema: type[SchemaT],
    temperature: float = 0.1,
    selection: dict[str, str] | None = None,
    max_retries: int = 1,
) -> SchemaT:
    """Call the model and validate its output against ``schema``.

    Providers without native structured-output support are handled by
    extracting JSON from the text response. Invalid output is retried with
    the validation error appended as a correction prompt.
    """
    conversation = list(messages)
    last_error: Exception | None = None

    for attempt in range(max_retries + 1):
        result = await router.chat_with_tools(
            messages=conversation,
            tools=[],
            temperature=temperature,
            selection=selection,
        )
        content = str(result.get("content") or "")
        tool_calls = result.get("tool_calls") or []
        parsed = extract_json(content) if content.strip() else None
        if parsed is None and tool_calls:
            arguments = tool_calls[0].get("arguments")
            if isinstance(arguments, dict):
                parsed = arguments
        if parsed is not None:
            try:
                return schema.model_validate(parsed)
            except ValidationError as exc:
                last_error = exc
        else:
            last_error = StructuredOutputError(
                "模型未返回可解析的 JSON。"
            )

        if attempt >= max_retries:
            break
        correction = (
            "上一条输出不符合要求的 JSON Schema。"
            "请严格只输出符合 Schema 的 JSON，不要输出 Markdown、解释或额外文本。"
            f"校验错误摘要：{str(last_error)[:600]}"
        )
        conversation = conversation + [
            {"role": "assistant", "content": content[:4000]},
            {"role": "user", "content": correction},
        ]

    raise StructuredOutputError(
        "模型未返回符合契约的结构化输出。"
    ) from last_error
