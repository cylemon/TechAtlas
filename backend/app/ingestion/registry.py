from __future__ import annotations

import re
from urllib.parse import urlsplit

from pydantic import ValidationError as PydanticValidationError

from app.ingestion.arxiv import ArxivAdapter
from app.ingestion.base import (
    AdapterNotAvailable,
    BaseSourceAdapter,
    InvalidAdapterConfig,
)
from app.ingestion.configs import (
    ALL_ADAPTER_TYPES,
    AVAILABLE_ADAPTER_TYPES,
    normalize_adapter_config,
)
from app.ingestion.github import GithubAdapter
from app.ingestion.rss import RssAdapter
from app.ingestion.semantic_scholar import SemanticScholarAdapter
from app.ingestion.web_monitor import WebMonitorAdapter

__all__ = [
    "ALL_ADAPTER_TYPES",
    "AVAILABLE_ADAPTER_TYPES",
    "AdapterNotAvailable",
    "BaseSourceAdapter",
    "InvalidAdapterConfig",
    "build_adapter",
    "validate_source",
]

_ADAPTERS: dict[str, type[BaseSourceAdapter]] = {
    "ARXIV": ArxivAdapter,
    "SEMANTIC_SCHOLAR": SemanticScholarAdapter,
    "RSS_ATOM": RssAdapter,
    "GITHUB_TOPIC": GithubAdapter,
    "WEB_MONITOR": WebMonitorAdapter,
}

_REPO_RE = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}/[A-Za-z0-9_.-]{1,100}$"
)
_TOPIC_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,49}$")


def _first_config_error(exc: PydanticValidationError) -> str:
    errors = exc.errors()
    if not errors:
        return "适配器配置无效。"
    first = errors[0]
    location = ".".join(str(part) for part in first.get("loc", ()))
    message = first.get("msg", "配置值无效")
    return f"{location}：{message}" if location else message


def validate_source(
    adapter_type: str,
    endpoint_or_query: str,
    raw_config: dict,
) -> tuple[str, dict]:
    """Validate and canonicalize a source's endpoint and adapter config."""
    if adapter_type not in AVAILABLE_ADAPTER_TYPES:
        raise AdapterNotAvailable(
            f"适配器 {adapter_type} 将在后续版本开放。"
        )

    try:
        config = normalize_adapter_config(adapter_type, raw_config)
    except AdapterNotAvailable:
        raise
    except PydanticValidationError as exc:
        raise InvalidAdapterConfig(
            f"适配器配置无效：{_first_config_error(exc)}"
        ) from exc

    endpoint = endpoint_or_query.strip()
    _validate_endpoint(adapter_type, endpoint, config)
    return endpoint, config


def _validate_endpoint(
    adapter_type: str,
    endpoint: str,
    config: dict,
) -> None:
    if adapter_type == "ARXIV":
        if endpoint.lower().startswith(("http://", "https://")):
            raise InvalidAdapterConfig(
                "arXiv 请填写 search_query 表达式（如 cat:cs.AI），"
                "不要填写完整 API URL。"
            )
    elif adapter_type == "SEMANTIC_SCHOLAR":
        if endpoint.lower().startswith(("http://", "https://")):
            raise InvalidAdapterConfig(
                "Semantic Scholar 请填写检索查询词，"
                "不要填写完整 API URL。"
            )
    elif adapter_type == "RSS_ATOM":
        parsed = urlsplit(endpoint)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
            raise InvalidAdapterConfig(
                "RSS / Atom 订阅源需要填写合法的 http(s) URL。"
            )
    elif adapter_type == "GITHUB_TOPIC":
        if config.get("kind") == "topic":
            if not _TOPIC_RE.match(endpoint):
                raise InvalidAdapterConfig(
                    "GitHub Topic 请填写合法的 Topic 名"
                    "（字母、数字、点、下划线或连字符）。"
                )
            return
        if not _REPO_RE.match(endpoint):
            raise InvalidAdapterConfig(
                "GitHub 仓库请填写 owner/repo 格式，"
                "如 octocat/Hello-World。"
            )
        owner, repo = endpoint.split("/", 1)
        if owner in {".", ".."} or repo in {".", ".."}:
            raise InvalidAdapterConfig(
                "GitHub 仓库请填写 owner/repo 格式，"
                "如 octocat/Hello-World。"
            )
    elif adapter_type == "WEB_MONITOR":
        parsed = urlsplit(endpoint)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
            raise InvalidAdapterConfig(
                "网页监控需要填写合法的 http(s) 页面 URL。"
            )


def build_adapter(
    adapter_type: str,
    timeout_sec: float = 30.0,
) -> BaseSourceAdapter:
    adapter_cls = _ADAPTERS.get(adapter_type)
    if adapter_cls is None:
        raise AdapterNotAvailable(
            f"适配器 {adapter_type} 将在后续版本开放。"
        )
    return adapter_cls(timeout_sec=timeout_sec)
