from __future__ import annotations

import logging

import httpx

from app.ingestion.base import (
    USER_AGENT,
    AdapterError,
    BaseSourceAdapter,
    RawItem,
    compute_content_hash,
)
from app.ingestion.configs import SemanticScholarConfig
from app.ingestion.text import (
    clean_excerpt,
    clean_title,
    normalize_published_at,
    sanitize_http_url,
)

logger = logging.getLogger("techatlas.ingestion.semantic_scholar")

SEMANTIC_SCHOLAR_API_URL = (
    "https://api.semanticscholar.org/graph/v1/paper/search"
)


class SemanticScholarAdapter(BaseSourceAdapter):
    adapter_type = "SEMANTIC_SCHOLAR"

    async def fetch(
        self,
        *,
        endpoint_or_query: str,
        adapter_config: dict,
        limit: int | None = None,
    ) -> list[RawItem]:
        config = SemanticScholarConfig.model_validate(adapter_config or {})
        max_results = config.max_results
        if limit is not None:
            max_results = max(1, min(max_results, limit))

        query = endpoint_or_query.strip()
        if not query:
            raise AdapterError("Semantic Scholar 检索词不能为空。")

        params = {
            "query": query,
            "limit": max_results,
            "fields": ",".join(config.fields),
        }
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout_sec,
                follow_redirects=True,
                headers={"User-Agent": USER_AGENT},
            ) as client:
                response = await client.get(
                    SEMANTIC_SCHOLAR_API_URL, params=params
                )
        except httpx.HTTPError as exc:
            raise AdapterError(
                "Semantic Scholar 请求失败："
                f"{exc.__class__.__name__}"
            ) from exc

        if response.status_code == 429:
            raise AdapterError(
                "Semantic Scholar 公共接口限流（HTTP 429），请稍后重试。"
            )
        if response.status_code >= 400:
            raise AdapterError(
                f"Semantic Scholar 返回 HTTP {response.status_code}。"
            )

        try:
            payload = response.json()
        except ValueError as exc:
            raise AdapterError(
                "Semantic Scholar 返回内容不是有效 JSON。"
            ) from exc
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, list):
            raise AdapterError("Semantic Scholar 返回数据结构异常。")

        items: list[RawItem] = []
        for paper in data:
            if not isinstance(paper, dict):
                continue
            try:
                title = clean_title(_text(paper.get("title")))
                excerpt = clean_excerpt(_text(paper.get("abstract")))
                if not title:
                    title = excerpt[:120]
                if not title and not excerpt:
                    continue
                paper_id = _text(paper.get("paperId")).strip() or None
                url = sanitize_http_url(_text(paper.get("url")))
                if url is None and paper_id:
                    url = sanitize_http_url(
                        "https://www.semanticscholar.org/paper/"
                        f"{paper_id}"
                    )
                items.append(
                    RawItem(
                        title=title,
                        raw_excerpt=excerpt,
                        raw_content_hash=compute_content_hash(
                            title, excerpt
                        ),
                        external_id=paper_id,
                        url=url,
                        published_at=normalize_published_at(
                            _text(paper.get("publicationDate"))
                        ),
                    )
                )
            except Exception:  # malformed items are skipped per-item
                logger.warning(
                    "跳过无法解析的 Semantic Scholar 条目",
                    exc_info=True,
                )
        return items


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""
