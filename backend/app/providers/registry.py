from __future__ import annotations

import re
from dataclasses import dataclass

MODEL_KIND_CHAT = "CHAT"
MODEL_KIND_EMBEDDING = "EMBEDDING"

# Remote model catalogs only expose ids, so imported embedding models are
# recognised by their official naming conventions. The list errs on the side
# of the common published ids (OpenAI, Qwen, BGE, Nomic, MXBAI, GTE, E5).
_EMBEDDING_ID_PATTERN = re.compile(
    r"embed|bge|nomic|mxbai|m3e|gte[-_]|e5[-_]|paraphrase",
    re.IGNORECASE,
)
_EMBEDDING_IDS = frozenset({"embo-01"})


def classify_model_kind(model_id: str) -> str:
    """Return ``CHAT`` or ``EMBEDDING`` for a provider model id."""
    normalized = model_id.strip().lower()
    if normalized in _EMBEDDING_IDS or _EMBEDDING_ID_PATTERN.search(normalized):
        return MODEL_KIND_EMBEDDING
    return MODEL_KIND_CHAT


@dataclass(frozen=True)
class ModelSpec:
    model_id: str
    display_name: str
    sort_order: int
    kind: str = MODEL_KIND_CHAT


@dataclass(frozen=True)
class ProviderSpec:
    provider_id: str
    name: str
    provider_type: str  # "openai_compatible" | "ollama"
    default_endpoint: str
    requires_key: bool
    apply_url: str
    apply_text: str
    models: tuple[ModelSpec, ...]

    def default_chat_model(self) -> ModelSpec | None:
        return next(
            (
                model
                for model in self.models
                if model.kind == MODEL_KIND_CHAT
            ),
            None,
        )


PROVIDER_SPECS: tuple[ProviderSpec, ...] = (
    ProviderSpec(
        provider_id="deepseek",
        name="DeepSeek",
        provider_type="openai_compatible",
        default_endpoint="https://api.deepseek.com",
        requires_key=True,
        apply_url="https://platform.deepseek.com/api_keys",
        apply_text="DeepSeek 开放平台",
        models=(
            ModelSpec("deepseek-chat", "deepseek-chat", 0),
            ModelSpec("deepseek-reasoner", "deepseek-reasoner", 1),
        ),
    ),
    ProviderSpec(
        provider_id="kimi",
        name="Kimi (Moonshot)",
        provider_type="openai_compatible",
        default_endpoint="https://api.moonshot.cn/v1",
        requires_key=True,
        apply_url="https://platform.moonshot.cn/console/api-keys",
        apply_text="Moonshot 开放平台",
        models=(
            ModelSpec("kimi-k2-0905-preview", "kimi-k2-0905-preview", 0),
            ModelSpec("kimi-k1.5", "kimi-k1.5", 1),
        ),
    ),
    ProviderSpec(
        provider_id="minimax",
        name="MiniMax",
        provider_type="openai_compatible",
        default_endpoint="https://api.minimax.chat/v1",
        requires_key=True,
        apply_url="https://platform.minimaxi.com/user-center/basic-information/interface-key",
        apply_text="MiniMax 开放平台",
        models=(
            ModelSpec("MiniMax-M2", "MiniMax-M2", 0),
            ModelSpec("abab6.5s-chat", "abab6.5s-chat", 1),
        ),
    ),
    ProviderSpec(
        provider_id="qwen",
        name="通义千问 (Qwen)",
        provider_type="openai_compatible",
        default_endpoint="https://dashscope.aliyuncs.com/compatible-mode/v1",
        requires_key=True,
        apply_url="https://bailian.console.aliyun.com/",
        apply_text="阿里云百炼",
        models=(
            ModelSpec("qwen-max", "qwen-max", 0),
            ModelSpec("qwen-plus", "qwen-plus", 1),
            ModelSpec(
                "text-embedding-v4",
                "text-embedding-v4",
                100,
                kind=MODEL_KIND_EMBEDDING,
            ),
            ModelSpec(
                "text-embedding-v3",
                "text-embedding-v3",
                101,
                kind=MODEL_KIND_EMBEDDING,
            ),
        ),
    ),
    ProviderSpec(
        provider_id="zai",
        name="智谱 GLM (Z.AI)",
        provider_type="openai_compatible",
        default_endpoint="https://open.bigmodel.cn/api/paas/v4",
        requires_key=True,
        apply_url="https://open.bigmodel.cn/usercenter/apikeys",
        apply_text="智谱开放平台",
        models=(
            ModelSpec("glm-4.6", "glm-4.6", 0),
            ModelSpec("glm-4.5-air", "glm-4.5-air", 1),
            ModelSpec(
                "embedding-3",
                "embedding-3",
                100,
                kind=MODEL_KIND_EMBEDDING,
            ),
            ModelSpec(
                "embedding-2",
                "embedding-2",
                101,
                kind=MODEL_KIND_EMBEDDING,
            ),
        ),
    ),
    ProviderSpec(
        provider_id="siliconflow",
        name="硅基流动 (SiliconFlow)",
        provider_type="openai_compatible",
        default_endpoint="https://api.siliconflow.cn/v1",
        requires_key=True,
        apply_url="https://cloud.siliconflow.cn/account/ak",
        apply_text="硅基流动控制台",
        models=(
            ModelSpec(
                "deepseek-ai/DeepSeek-V3.2",
                "deepseek-ai/DeepSeek-V3.2",
                0,
            ),
            ModelSpec("Qwen/Qwen3-8B", "Qwen/Qwen3-8B", 1),
            ModelSpec(
                "BAAI/bge-m3",
                "BAAI/bge-m3",
                100,
                kind=MODEL_KIND_EMBEDDING,
            ),
            ModelSpec(
                "BAAI/bge-large-zh-v1.5",
                "BAAI/bge-large-zh-v1.5",
                101,
                kind=MODEL_KIND_EMBEDDING,
            ),
            ModelSpec(
                "Qwen/Qwen3-Embedding-0.6B",
                "Qwen/Qwen3-Embedding-0.6B",
                102,
                kind=MODEL_KIND_EMBEDDING,
            ),
            ModelSpec(
                "Qwen/Qwen3-Embedding-8B",
                "Qwen/Qwen3-Embedding-8B",
                103,
                kind=MODEL_KIND_EMBEDDING,
            ),
        ),
    ),
    ProviderSpec(
        provider_id="ollama",
        name="Ollama",
        provider_type="ollama",
        default_endpoint="http://localhost:11434",
        requires_key=False,
        apply_url="https://ollama.com/download",
        apply_text="安装 Ollama",
        models=(
            ModelSpec("llama3.2", "llama3.2", 0),
            ModelSpec("qwen2.5", "qwen2.5", 1),
            ModelSpec(
                "nomic-embed-text",
                "nomic-embed-text",
                100,
                kind=MODEL_KIND_EMBEDDING,
            ),
            ModelSpec(
                "bge-m3",
                "bge-m3",
                101,
                kind=MODEL_KIND_EMBEDDING,
            ),
        ),
    ),
)

PROVIDER_SPEC_BY_ID: dict[str, ProviderSpec] = {
    spec.provider_id: spec for spec in PROVIDER_SPECS
}


def get_provider_spec(provider_id: str) -> ProviderSpec | None:
    return PROVIDER_SPEC_BY_ID.get(provider_id)
