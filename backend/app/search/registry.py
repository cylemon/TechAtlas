from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SearchToolSpec:
    provider_type: str
    name: str
    default_endpoint: str
    requires_key: bool
    apply_url: str
    apply_text: str
    description: str
    endpoint_placeholder: str


SEARCH_TOOL_SPECS: tuple[SearchToolSpec, ...] = (
    SearchToolSpec(
        provider_type="TAVILY",
        name="Tavily",
        default_endpoint="https://api.tavily.com",
        requires_key=True,
        apply_url="https://app.tavily.com/home",
        apply_text="Tavily 控制台",
        description=(
            "面向 AI 应用的网页检索 API；返回标题、链接与摘要，"
            "用于事实核查与 Atlas 联网检索。"
        ),
        endpoint_placeholder="https://api.tavily.com",
    ),
    SearchToolSpec(
        provider_type="SEARXNG",
        name="SearXNG",
        default_endpoint="http://localhost:8080",
        requires_key=False,
        apply_url="https://docs.searxng.org/",
        apply_text="SearXNG 文档",
        description=(
            "可自托管的元搜索引擎；需在实例配置中启用 JSON 输出。"
            "API Key 可选，仅在实例启用鉴权时填写。"
        ),
        endpoint_placeholder="http://localhost:8080",
    ),
)

SEARCH_TOOL_SPEC_BY_TYPE: dict[str, SearchToolSpec] = {
    spec.provider_type: spec for spec in SEARCH_TOOL_SPECS
}


def get_search_tool_spec(
    provider_type: str,
) -> SearchToolSpec | None:
    return SEARCH_TOOL_SPEC_BY_TYPE.get(provider_type)
