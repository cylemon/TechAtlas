from __future__ import annotations

import re
import unicodedata

# 纯社交/寒暄输入：整句只由问候、感谢、确认、告别或自我介绍等问题组成。
# 命中后本轮不向模型暴露任何工具，避免把“你好”当成系统状态查询。
_SOCIAL_UNITS = (
    "早上好|上午好|中午好|下午好|晚上好|晚安|早安|"
    "你好|您好|嗨|哈喽|哈啰|hello|hi|hey|there|atlas|"
    "在吗|在不在|"
    "谢谢|多谢|感谢|"
    "好的|好滴|好|嗯|哦|噢|okay|ok|收到|明白|了解|知道了|"
    "再见|拜拜|bye|"
    "你是谁|你叫什么名字|你叫什么|你能做什么|你会做什么|你能干什么|"
    "你可以做什么|介绍一下你自己|介绍下你自己|自我介绍|有什么功能|怎么用"
)
_SOCIAL_PARTICLES = "呀啊呢哈啦吧哦嘛呗咯"
_SOCIAL_RE = re.compile(
    rf"^(?:(?:{_SOCIAL_UNITS})[{_SOCIAL_PARTICLES}]*)+$"
)
_TRIM_RE = re.compile(
    r"[\s!！。.?？,，;；:：、~～\-—…·\"'“”‘’()（）\[\]【】]+"
)

MAX_SOCIAL_LENGTH = 40


def is_social_message(text: str) -> bool:
    """判断整条输入是否只是问候/寒暄/确认等无需系统能力的社交内容。

    只有整句都由社交用语组成时返回 True；带任务内容的句子（如
    “你好，帮我查一下 GRPO”）不会被拦截，仍交给模型按意图路由处理。
    """

    normalized = unicodedata.normalize("NFKC", text).strip().lower()
    if not normalized or len(normalized) > MAX_SOCIAL_LENGTH:
        return False
    compact = _TRIM_RE.sub("", normalized)
    if not compact:
        return False
    return _SOCIAL_RE.fullmatch(compact) is not None
