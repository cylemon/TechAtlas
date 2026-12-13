from __future__ import annotations

import logging
from xml.etree import ElementTree

import httpx

from app.ingestion.base import (
    USER_AGENT,
    AdapterError,
    BaseSourceAdapter,
    RawItem,
    compute_content_hash,
)
from app.ingestion.configs import ArxivConfig
from app.ingestion.text import (
    clean_excerpt,
    clean_title,
    normalize_published_at,
)

logger = logging.getLogger("techatlas.ingestion.arxiv")

ARXIV_API_URL = "https://export.arxiv.org/api/query"
_ATOM_NS = "http://www.w3.org/2005/Atom"


def _entry_text(entry: ElementTree.Element, name: str) -> str | None:
    element = entry.find(f"{{{_ATOM_NS}}}{name}")
    if element is None:
        return None
    return "".join(element.itertext())


def _entry_link(entry: ElementTree.Element) -> str | None:
    fallback: str | None = None
    for link in entry.findall(f"{{{_ATOM_NS}}}link"):
        href = (link.get("href") or "").strip()
        if not href:
            continue
        relation = link.get("rel")
        if relation in (None, "alternate"):
            return href
        if fallback is None:
            fallback = href
    return fallback


class ArxivAdapter(BaseSourceAdapter):
    adapter_type = "ARXIV"

    async def fetch(
        self,
        *,
        endpoint_or_query: str,
        adapter_config: dict,
        limit: int | None = None,
    ) -> list[RawItem]:
        config = ArxivConfig.model_validate(adapter_config or {})
        max_results = config.max_results
        if limit is not None:
            max_results = max(1, min(max_results, limit))

        query = endpoint_or_query.strip()
        if config.categories:
            category_query = " OR ".join(
                f"cat:{category}" for category in config.categories
            )
            query = f"({query}) AND ({category_query})"

        params = {
            "search_query": query,
            "start": 0,
            "max_results": max_results,
            "sortBy": config.sort_by,
            "sortOrder": "descending",
        }
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout_sec,
                follow_redirects=True,
                headers={"User-Agent": USER_AGENT},
            ) as client:
                response = await client.get(ARXIV_API_URL, params=params)
        except httpx.HTTPError as exc:
            raise AdapterError(f"arXiv 请求失败：{exc.__class__.__name__}") from exc

        if response.status_code >= 400:
            raise AdapterError(f"arXiv 返回 HTTP {response.status_code}。")

        try:
            root = ElementTree.fromstring(response.content)
        except ElementTree.ParseError as exc:
            raise AdapterError("arXiv 返回内容不是有效的 Atom XML。") from exc

        if root.tag.rsplit("}", 1)[-1] != "feed":
            raise AdapterError("arXiv 返回内容不是有效的 Atom Feed。")

        items: list[RawItem] = []
        for entry in root.findall(f"{{{_ATOM_NS}}}entry"):
            try:
                title = clean_title(_entry_text(entry, "title"))
                excerpt = clean_excerpt(
                    _entry_text(entry, "summary")
                ) or clean_excerpt(_entry_text(entry, "content"))
                if not title:
                    title = excerpt[:120]
                if not title and not excerpt:
                    continue
                external_id = (_entry_text(entry, "id") or "").strip() or None
                published = normalize_published_at(
                    _entry_text(entry, "published")
                    or _entry_text(entry, "updated")
                )
                items.append(
                    RawItem(
                        title=title,
                        raw_excerpt=excerpt,
                        raw_content_hash=compute_content_hash(title, excerpt),
                        external_id=external_id,
                        url=_entry_link(entry) or external_id,
                        published_at=published,
                    )
                )
            except Exception:  # noqa: BLE001 - skip malformed items
                logger.warning("跳过无法解析的 arXiv 条目", exc_info=True)
        return items
