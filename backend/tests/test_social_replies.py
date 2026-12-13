from __future__ import annotations

import pytest

from app.workflows.social_replies import (
    classify_social_message,
    social_reply,
)


@pytest.mark.parametrize(
    ("text", "intent"),
    [
        ("你好", "GREETING"),
        ("哈喽", "GREETING"),
        ("hello", "GREETING"),
        ("谢谢", "THANKS"),
        ("再见", "BYE"),
        ("晚安", "BYE"),
        ("好的", "ACK"),
        ("好的呀", "ACK"),
        ("你是谁", "IDENTITY"),
        ("你能做什么", "CAPABILITY"),
    ],
)
def test_classify_social_message(text: str, intent: str) -> None:
    assert classify_social_message(text) == intent


def test_composite_message_is_not_social() -> None:
    assert classify_social_message("你好，帮我查一下 GRPO") is None
    assert classify_social_message("谢谢，顺便看看图谱") is None


def test_greeting_reply_has_no_business_terms() -> None:
    reply = social_reply("GREETING", "哈喽")
    for term in ("TechAtlas", "图谱", "领域", "信源", "查询", "整理", "系统"):
        assert term not in reply


def test_capability_reply_stays_short() -> None:
    reply = social_reply("CAPABILITY", "你能做什么")
    assert "聊天" in reply
    assert len(reply) <= 80
