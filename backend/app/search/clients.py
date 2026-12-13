from __future__ import annotations

import time

import httpx

from app.ingestion.base import USER_AGENT
from app.ingestion.text import (
    clean_excerpt,
    clean_title,
    normalize_published_at,
)
from app.providers.base import sanitize_message
from app.search.base import (
    SearchRunResult,
    is_http_url,
    normalize_include_domains,
    search_url,
    url_matches_domains,
)

_MAX_SNIPPET_CHARS = 1200


def _error_message(status_code: int, provider: str) -> str:
    if status_code in {401, 403}:
        return "检索服务认证失败，请检查 API Key。"
    if status_code == 429:
        return "检索服务触发限流，请稍后重试。"
    return f"检索服务返回 HTTP {status_code}（{provider}）。"


def _normalize_items(
    provider: str,
    rows: object,
    include_domains: list[str],
    max_results: int,
) -> list[dict]:
    if not isinstance(rows, list):
        return []
    items: list[dict] = []
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        url = str(row.get("url") or "").strip()
        if not is_http_url(url) or url in seen:
            continue
        if not url_matches_domains(url, include_domains):
            continue
        title = clean_title(str(row.get("title") or ""))[:300]
        snippet = clean_excerpt(
            str(
                row.get("content")
                or row.get("snippet")
                or row.get("description")
                or ""
            )
        )[:_MAX_SNIPPET_CHARS]
        if not title:
            title = url
        if not snippet:
            snippet = title
        published = normalize_published_at(
            str(
                row.get("published_date")
                or row.get("publishedDate")
                or row.get("published_at")
                or ""
            )
        )
        seen.add(url)
        items.append(
            {
                "title": title,
                "url": url,
                "snippet": snippet,
                "published_at": published,
                "source_type": (
                    "arxiv"
                    if "arxiv.org" in url.lower()
                    else "web"
                ),
                "provider": provider,
            }
        )
        if len(items) >= max_results:
            break
    return items


def _degraded(
    provider: str,
    started: float,
    message: str,
    api_key: str | None,
) -> SearchRunResult:
    return SearchRunResult(
        provider=provider,
        items=[],
        degraded=True,
        error_message=sanitize_message(message, api_key),
        latency_ms=int((time.monotonic() - started) * 1000),
    )


async def run_search(
    *,
    provider_type: str,
    endpoint: str,
    api_key: str | None,
    query: str,
    max_results: int,
    include_domains: list[str] | None,
    timeout_sec: float,
) -> SearchRunResult:
    """Run one search against a configured provider.

    Every failure is represented as a degraded result: callers (Atlas tool
    loop and Workflow 1) must still be able to continue. Response bodies are
    never echoed because they may contain provider diagnostics.
    """
    started = time.monotonic()
    provider = provider_type.lower()
    domains = normalize_include_domains(include_domains)
    limit = max(1, min(int(max_results), 10))
    headers = {"User-Agent": USER_AGENT}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    try:
        async with httpx.AsyncClient(
            timeout=timeout_sec,
            follow_redirects=False,
            headers=headers,
        ) as client:
            if provider_type == "TAVILY":
                payload: dict = {
                    "query": query,
                    "max_results": limit,
                    "search_depth": "basic",
                    "include_answer": False,
                    "include_raw_content": False,
                }
                if domains:
                    payload["include_domains"] = domains
                response = await client.post(
                    search_url(endpoint), json=payload
                )
            elif provider_type == "SEARXNG":
                response = await client.get(
                    search_url(endpoint),
                    params={
                        "q": query,
                        "format": "json",
                        "language": "all",
                        "safesearch": 0,
                    },
                )
            else:
                return _degraded(
                    provider,
                    started,
                    f"不支持的检索工具类型：{provider_type}",
                    api_key,
                )
    except httpx.TimeoutException:
        return _degraded(
            provider, started, "检索服务请求超时。", api_key
        )
    except httpx.HTTPError as exc:
        return _degraded(
            provider,
            started,
            f"检索服务请求失败：{exc.__class__.__name__}",
            api_key,
        )

    if response.status_code >= 400:
        return _degraded(
            provider,
            started,
            _error_message(response.status_code, provider),
            api_key,
        )
    try:
        body = response.json()
    except ValueError:
        return _degraded(
            provider,
            started,
            "检索服务返回的不是有效 JSON；SearXNG 需启用 JSON 输出。",
            api_key,
        )
    if not isinstance(body, dict) or not isinstance(
        body.get("results"), list
    ):
        return _degraded(
            provider,
            started,
            "检索服务响应缺少 results 字段。",
            api_key,
        )

    items = _normalize_items(
        provider, body["results"], domains, limit
    )
    return SearchRunResult(
        provider=provider,
        items=items,
        degraded=False,
        error_message=None,
        latency_ms=int((time.monotonic() - started) * 1000),
    )
