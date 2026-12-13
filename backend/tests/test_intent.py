from __future__ import annotations

import pytest

from app.workflows.intent import is_social_message


@pytest.mark.parametrize(
    "text",
    [
        "你好",
        "您好！",
        "你好，Atlas",
        "你好呀",
        "hello",
        "Hi there!",
        "嗨，在吗？",
        "谢谢",
        "好的，谢谢",
        "你是谁",
        "你能做什么",
        "早上好",
        "OK",
        "拜拜",
    ],
)
def test_detects_social_messages(text: str) -> None:
    assert is_social_message(text) is True


@pytest.mark.parametrize(
    "text",
    [
        "你好，帮我查一下 GRPO",
        "现在系统里有什么",
        "把 GRPO 记入图谱",
        "讲一下 Transformer 和 RNN 的区别",
        "图谱里有哪些实体",
        "谢谢，然后帮我分析一下这个实体",
        "https://arxiv.org/abs/2402.03300",
        "hello, can you search the graph",
    ],
)
def test_does_not_block_messages_with_task_intent(text: str) -> None:
    assert is_social_message(text) is False
