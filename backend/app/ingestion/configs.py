from __future__ import annotations

import re
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from app.ingestion.base import AdapterNotAvailable

_CATEGORY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.\-]*$")
_S2_FIELD_RE = re.compile(r"^[A-Za-z][A-Za-z0-9.]{0,63}$")

DEFAULT_S2_FIELDS: tuple[str, ...] = (
    "title",
    "abstract",
    "url",
    "publicationDate",
    "externalIds",
)
MAX_WEB_ITEMS = 50


def _clean_keywords(values: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        if not isinstance(value, str):
            raise ValueError("关键词必须是字符串。")  # noqa: TRY004
        text = value.strip()
        if not text:
            continue
        if len(text) > 100:
            raise ValueError("单个关键词不能超过 100 个字符。")
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        result.append(text)
    return result


class ArxivConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    categories: list[str] = Field(default_factory=list)
    max_results: int = Field(50, ge=1, le=200)
    sort_by: Literal["submittedDate", "relevance"] = "submittedDate"

    @field_validator("categories")
    @classmethod
    def _clean_categories(cls, values: list[str]) -> list[str]:
        result: list[str] = []
        seen: set[str] = set()
        for value in values:
            if not isinstance(value, str):
                raise ValueError("分类必须是字符串。")  # noqa: TRY004
            text = value.strip()
            if not text:
                continue
            if len(text) > 64 or not _CATEGORY_RE.match(text):
                raise ValueError(f"分类格式无效：{text}")
            if text in seen:
                continue
            seen.add(text)
            result.append(text)
        if len(result) > 50:
            raise ValueError("分类最多 50 个。")
        return result


class RssConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    include_keywords: list[str] = Field(default_factory=list)
    exclude_keywords: list[str] = Field(default_factory=list)

    @field_validator("include_keywords", "exclude_keywords")
    @classmethod
    def _clean(cls, values: list[str]) -> list[str]:
        cleaned = _clean_keywords(values)
        if len(cleaned) > 100:
            raise ValueError("关键词最多 100 个。")
        return cleaned


class SemanticScholarConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fields: list[str] = Field(
        default_factory=lambda: list(DEFAULT_S2_FIELDS)
    )
    max_results: int = Field(50, ge=1, le=100)

    @field_validator("fields")
    @classmethod
    def _clean_fields(cls, values: list[str]) -> list[str]:
        result: list[str] = []
        seen: set[str] = set()
        for value in values:
            if not isinstance(value, str):
                raise ValueError("字段必须是字符串。")  # noqa: TRY004
            text = value.strip()
            if not text:
                continue
            if not _S2_FIELD_RE.match(text):
                raise ValueError(f"字段格式无效：{text}")
            key = text.lower()
            if key in seen:
                continue
            seen.add(key)
            result.append(text)
        if len(result) > 50:
            raise ValueError("字段最多 50 个。")
        return result or list(DEFAULT_S2_FIELDS)


GithubEvent = Literal["release", "commit", "issue"]


class GithubConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["repo", "topic"] = "repo"
    events: list[GithubEvent] = Field(
        default_factory=lambda: ["release"]
    )

    @field_validator("events")
    @classmethod
    def _clean_events(
        cls, values: list[GithubEvent]
    ) -> list[GithubEvent]:
        result: list[GithubEvent] = []
        for value in values:
            if value not in result:
                result.append(value)
        if not result:
            raise ValueError("至少选择一种 GitHub 事件类型。")
        return result

    @model_validator(mode="after")
    def _check_topic_events(self) -> GithubConfig:
        if self.kind == "topic" and any(
            event != "release" for event in self.events
        ):
            raise ValueError("Topic 模式首版仅支持 release 事件。")
        return self


def _clean_selector(value: str | None) -> str | None:
    if value is None:
        return None
    text = value.strip()
    return text or None


def _validate_selector(
    expression: str,
    selector_format: str,
    label: str,
) -> None:
    from cssselect import GenericTranslator, SelectorError
    from lxml import etree

    try:
        if selector_format == "css":
            GenericTranslator().css_to_xpath(expression)
        else:
            compiled = etree.XPath(expression)
            # Catch undefined namespace prefixes at save time.
            compiled(etree.Element("root"))
    except (SelectorError, etree.XPathError, ValueError) as exc:
        message = str(exc).splitlines()[0][:160]
        raise ValueError(f"{label}语法无效：{message}") from exc


class WebMonitorConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: Literal["css", "xpath"] = "css"
    item_selector: str = Field(..., min_length=1, max_length=500)
    title_selector: str | None = Field(None, max_length=500)
    link_selector: str | None = Field(None, max_length=500)
    content_selector: str | None = Field(None, max_length=500)
    include_keywords: list[str] = Field(default_factory=list)
    exclude_keywords: list[str] = Field(default_factory=list)

    @field_validator("item_selector")
    @classmethod
    def _strip_item_selector(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("条目选择器不能为空。")
        return text

    @field_validator("title_selector", "link_selector", "content_selector")
    @classmethod
    def _strip_selector(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _clean_selector(value)

    @field_validator("include_keywords", "exclude_keywords")
    @classmethod
    def _clean_keywords_field(cls, values: list[str]) -> list[str]:
        cleaned = _clean_keywords(values)
        if len(cleaned) > 100:
            raise ValueError("关键词最多 100 个。")
        return cleaned

    @model_validator(mode="after")
    def _validate_selectors(self) -> WebMonitorConfig:
        _validate_selector(self.item_selector, self.format, "条目选择器")
        for label, expression in (
            ("标题选择器", self.title_selector),
            ("链接选择器", self.link_selector),
            ("正文选择器", self.content_selector),
        ):
            if expression:
                _validate_selector(expression, self.format, label)
        return self


CONFIG_MODELS: dict[str, type[BaseModel]] = {
    "ARXIV": ArxivConfig,
    "SEMANTIC_SCHOLAR": SemanticScholarConfig,
    "RSS_ATOM": RssConfig,
    "GITHUB_TOPIC": GithubConfig,
    "WEB_MONITOR": WebMonitorConfig,
}

ALL_ADAPTER_TYPES: tuple[str, ...] = (
    "ARXIV",
    "SEMANTIC_SCHOLAR",
    "RSS_ATOM",
    "GITHUB_TOPIC",
    "WEB_MONITOR",
)
AVAILABLE_ADAPTER_TYPES: tuple[str, ...] = ALL_ADAPTER_TYPES


def normalize_adapter_config(adapter_type: str, raw_config: dict) -> dict:
    model = CONFIG_MODELS.get(adapter_type)
    if model is None:
        raise AdapterNotAvailable(
            f"适配器 {adapter_type} 将在后续版本开放。"
        )
    return model.model_validate(raw_config or {}).model_dump()
