from __future__ import annotations

import json

import respx
from httpx import Response

from app.providers.openai_compatible import OpenAICompatibleProvider

CHAT_URL = "https://api.deepseek.com/chat/completions"


async def test_openai_stream_assembles_text_and_tool_calls() -> None:
    provider = OpenAICompatibleProvider(
        endpoint="https://api.deepseek.com",
        api_key="sk-test-1234567890",
        timeout_sec=5,
    )
    body = "\n".join(
        [
            'data: {"choices":[{"delta":{"content":"查询"}}]}',
            "data: "
            + json.dumps(
                {
                    "choices": [
                        {
                            "delta": {
                                "tool_calls": [
                                    {
                                        "index": 0,
                                        "id": "call_1",
                                        "function": {
                                            "name": "search_graph",
                                            "arguments": '{"query":',
                                        },
                                    }
                                ]
                            }
                        }
                    ]
                },
                ensure_ascii=False,
            ),
            "data: "
            + json.dumps(
                {
                    "choices": [
                        {
                            "delta": {
                                "tool_calls": [
                                    {
                                        "index": 0,
                                        "function": {
                                            "arguments": '"GRPO"}',
                                        },
                                    }
                                ]
                            },
                            "finish_reason": "tool_calls",
                        }
                    ]
                },
                ensure_ascii=False,
            ),
            "data: [DONE]",
            "",
        ]
    )
    try:
        with respx.mock(assert_all_called=True) as mock:
            mock.post(CHAT_URL).mock(
                return_value=Response(200, text=body)
            )
            events = [
                event
                async for event in provider.stream_chat_with_tools(
                    model="deepseek-chat",
                    messages=[{"role": "user", "content": "GRPO"}],
                    tools=[],
                )
            ]
    finally:
        await provider.aclose()

    deltas = [
        event["text"] for event in events if event["type"] == "text_delta"
    ]
    assert deltas == ["查询"]
    done = events[-1]
    assert done["type"] == "done"
    assert done["content"] == "查询"
    assert done["tool_calls"] == [
        {
            "id": "call_1",
            "name": "search_graph",
            "arguments": {"query": "GRPO"},
        }
    ]
