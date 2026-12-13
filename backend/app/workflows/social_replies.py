from __future__ import annotations

import unicodedata
from typing import Literal

from app.workflows.intent import is_social_message

SocialIntent = Literal[
    "GREETING",
    "THANKS",
    "BYE",
    "ACK",
    "IDENTITY",
    "CAPABILITY",
]

# Order matters when a social message combines several units (for example
# "你好，谢谢"): acknowledgement-style replies should win over greetings.
_THANKS = ("谢谢", "多谢", "感谢", "thank")
_BYE = ("再见", "拜拜", "bye", "晚安")
_IDENTITY = (
    "你是谁",
    "你叫什么名字",
    "你叫什么",
    "介绍一下你自己",
    "介绍下你自己",
    "自我介绍",
)
_CAPABILITY = (
    "你能做什么",
    "你会做什么",
    "你能干什么",
    "你可以做什么",
    "有什么功能",
    "怎么用",
)
_ACK = (
    "好的",
    "好滴",
    "收到",
    "明白",
    "了解",
    "知道了",
    "okay",
    "ok",
    "嗯",
    "哦",
    "噢",
)
_GREETING = (
    "早上好",
    "上午好",
    "中午好",
    "下午好",
    "晚上好",
    "晚安",
    "早安",
    "你好",
    "您好",
    "嗨",
    "哈喽",
    "哈啰",
    "hello",
    "hi",
    "hey",
    "there",
    "atlas",
    "在吗",
    "在不在",
)


def _normalized(text: str) -> str:
    return unicodedata.normalize("NFKC", text).strip().lower()


def classify_social_message(text: str) -> SocialIntent | None:
    """Return the social intent of a whole-message greeting, or None.

    Only messages that are entirely social units are handled deterministically;
    a message such as "你好，帮我查一下 GRPO" keeps the normal Atlas path.
    """

    if not is_social_message(text):
        return None
    compact = _normalized(text)
    if any(unit in compact for unit in _THANKS):
        return "THANKS"
    if any(unit in compact for unit in _BYE):
        return "BYE"
    if any(unit in compact for unit in _IDENTITY):
        return "IDENTITY"
    if any(unit in compact for unit in _CAPABILITY):
        return "CAPABILITY"
    if compact.startswith("好") or any(
        unit in compact for unit in _ACK
    ):
        return "ACK"
    if any(unit in compact for unit in _GREETING):
        return "GREETING"
    # is_social_message() already validated the whole message; this is a
    # defensive fallback for future social units without a dedicated reply.
    return "GREETING"


def social_reply(intent: SocialIntent, original_text: str) -> str:
    """Short, deterministic reply with no unsolicited system business."""

    text = _normalized(original_text)
    if intent == "THANKS":
        return "不客气。"
    if intent == "BYE":
        if "晚安" in text:
            return "晚安。"
        return "再见。"
    if intent == "ACK":
        return "好的。"
    if intent == "IDENTITY":
        return "我是 Atlas，TechAtlas 的助手。"
    if intent == "CAPABILITY":
        return (
            "我可以陪你聊天，也可以在你需要时协助处理知识图谱、"
            "领域和情报相关任务。"
        )
    # GREETING
    if "早" in text and "晚安" not in text:
        return "早上好。"
    if "晚上好" in text:
        return "晚上好。"
    return "你好，我在。"
