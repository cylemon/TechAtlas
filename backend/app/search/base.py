from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import urlsplit, urlunsplit


class InvalidSearchEndpoint(ValueError):
    """The configured search endpoint is not a safe HTTP(S) base URL."""


@dataclass(frozen=True)
class SearchRunResult:
    provider: str
    items: list[dict] = field(default_factory=list)
    degraded: bool = False
    error_message: str | None = None
    latency_ms: int = 0

    def as_dict(self) -> dict:
        return {
            "provider": self.provider,
            "items": self.items,
            "degraded": self.degraded,
            "error_message": self.error_message,
            "latency_ms": self.latency_ms,
        }


def is_http_url(value: str | None) -> bool:
    if not value:
        return False
    try:
        parsed = urlsplit(value.strip())
    except ValueError:
        return False
    return (
        parsed.scheme in {"http", "https"}
        and bool(parsed.netloc)
        and not parsed.username
        and not parsed.password
    )


def normalize_search_endpoint(raw: str) -> str:
    """Validate and canonicalise a search service base URL.

    Users may paste either ``https://api.tavily.com`` or the full
    ``.../search`` URL; both collapse to the base URL used by the client.
    """
    text = (raw or "").strip()
    if not text:
        raise InvalidSearchEndpoint("检索服务端点不能为空。")
    try:
        parsed = urlsplit(text)
    except ValueError as exc:
        raise InvalidSearchEndpoint("检索服务端点格式无效。") from exc
    if parsed.scheme not in {"http", "https"}:
        raise InvalidSearchEndpoint(
            "检索服务端点必须以 http:// 或 https:// 开头。"
        )
    if not parsed.netloc:
        raise InvalidSearchEndpoint("检索服务端点缺少主机名。")
    if parsed.username or parsed.password:
        raise InvalidSearchEndpoint(
            "检索服务端点不能包含用户名或密码，请使用 API Key 配置。"
        )
    try:
        _ = parsed.port
    except ValueError as exc:
        raise InvalidSearchEndpoint("检索服务端点端口无效。") from exc
    if parsed.query or parsed.fragment:
        raise InvalidSearchEndpoint(
            "检索服务端点不能包含查询参数或片段。"
        )
    path = parsed.path.rstrip("/")
    if path.endswith("/search"):
        path = path[: -len("/search")].rstrip("/")
    return urlunsplit(
        (parsed.scheme.lower(), parsed.netloc, path, "", "")
    )


def search_url(endpoint: str) -> str:
    return f"{endpoint.rstrip('/')}/search"


def normalize_include_domains(
    include_domains: list[str] | None,
) -> list[str]:
    domains: list[str] = []
    seen: set[str] = set()
    for raw in include_domains or []:
        value = str(raw).strip().lower()
        if not value or "/" in value or ":" in value or " " in value:
            continue
        value = value.lstrip(".")
        if value and value not in seen:
            seen.add(value)
            domains.append(value)
    return domains[:10]


def url_matches_domains(url: str, domains: list[str]) -> bool:
    if not domains:
        return True
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return False
    return any(
        host == domain or host.endswith(f".{domain}")
        for domain in domains
    )
