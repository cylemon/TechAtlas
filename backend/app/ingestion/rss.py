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
from app.ingestion.configs import RssConfig
from app.ingestion.text import (
    clean_excerpt,
    clean_title,
    normalize_published_at,
)

logger = logging.getLogger("techatlas.ingestion.rss")

_CONTENT_NS = "http://purl.org/rss/1.0/modules/content/"
_DC_NS = "http://purl.org/dc/elements/1.1/"


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child(element: ElementTree.Element, name: str) -> ElementTree.Element | None:
    for child in list(element):
        if _local_name(child.tag) == name:
            return child
    return None


def _child_text(
    element: ElementTree.Element,
    name: str,
    *,
    namespaced: tuple[str, ...] = (),
) -> str | None:
    child = _child(element, name)
    if child is None:
        for namespace in namespaced:
            child = element.find(f"{{{namespace}}}{name}")
            if child is not None:
                break
    if child is None:
        return None
    return "".join(child.itertext())


def _matches_keywords(
    title: str,
    excerpt: str,
    include: list[str],
    exclude: list[str],
) -> bool:
    haystack = f"{title} {excerpt}".lower()
    if include and not any(keyword in haystack for keyword in include):
        return False
    if exclude and any(keyword in haystack for keyword in exclude):
        return False
    return True


class RssAdapter(BaseSourceAdapter):
    adapter_type = "RSS_ATOM"

    async def fetch(
        self,
        *,
        endpoint_or_query: str,
        adapter_config: dict,
        limit: int | None = None,
    ) -> list[RawItem]:
        config = RssConfig.model_validate(adapter_config or {})
        include = [keyword.lower() for keyword in config.include_keywords]
        exclude = [keyword.lower() for keyword in config.exclude_keywords]

        try:
            async with httpx.AsyncClient(
                timeout=self._timeout_sec,
                follow_redirects=True,
                headers={"User-Agent": USER_AGENT},
            ) as client:
                response = await client.get(endpoint_or_query)
        except httpx.HTTPError as exc:
            raise AdapterError(
                f"订阅源请求失败：{exc.__class__.__name__}"
            ) from exc

        if response.status_code >= 400:
            raise AdapterError(f"订阅源返回 HTTP {response.status_code}。")

        try:
            root = ElementTree.fromstring(response.content)
        except ElementTree.ParseError as exc:
            raise AdapterError("订阅源内容不是有效的 RSS/Atom XML。") from exc

        root_name = _local_name(root.tag)
        if root_name == "feed":
            entries = [
                entry
                for entry in root.iter()
                if _local_name(entry.tag) == "entry"
            ]
            items = self._parse_atom_entries(entries)
        elif root_name == "rss":
            channel = _child(root, "channel")
            entries = (
                [
                    entry
                    for entry in channel.iter()
                    if _local_name(entry.tag) == "item"
                ]
                if channel is not None
                else []
            )
            items = self._parse_rss_items(entries)
        elif root_name == "RDF":
            entries = [
                entry
                for entry in root.iter()
                if _local_name(entry.tag) == "item"
            ]
            items = self._parse_rss_items(entries)
        else:
            raise AdapterError("订阅源既不是 RSS 也不是 Atom 格式。")

        if include or exclude:
            items = [
                item
                for item in items
                if _matches_keywords(
                    item.title,
                    item.raw_excerpt,
                    include,
                    exclude,
                )
            ]
        if limit is not None:
            items = items[:limit]
        return items

    @staticmethod
    def _parse_rss_items(
        entries: list[ElementTree.Element],
    ) -> list[RawItem]:
        items: list[RawItem] = []
        for entry in entries:
            try:
                title = clean_title(_child_text(entry, "title"))
                excerpt = clean_excerpt(
                    _child_text(entry, "description")
                ) or clean_excerpt(
                    _child_text(
                        entry, "encoded", namespaced=(_CONTENT_NS,)
                    )
                )
                if not title:
                    title = excerpt[:120]
                if not title and not excerpt:
                    continue
                link = (_child_text(entry, "link") or "").strip() or None
                guid = (_child_text(entry, "guid") or "").strip() or None
                if link is None and guid and guid.lower().startswith(
                    ("http://", "https://")
                ):
                    link = guid
                published = normalize_published_at(
                    _child_text(entry, "pubDate")
                    or _child_text(entry, "date", namespaced=(_DC_NS,))
                )
                items.append(
                    RawItem(
                        title=title,
                        raw_excerpt=excerpt,
                        raw_content_hash=compute_content_hash(
                            title, excerpt
                        ),
                        external_id=guid,
                        url=link,
                        published_at=published,
                    )
                )
            except Exception:  # noqa: BLE001 - skip malformed items
                logger.warning("跳过无法解析的 RSS 条目", exc_info=True)
        return items

    @staticmethod
    def _parse_atom_entries(
        entries: list[ElementTree.Element],
    ) -> list[RawItem]:
        items: list[RawItem] = []
        for entry in entries:
            try:
                title = clean_title(_child_text(entry, "title"))
                excerpt = clean_excerpt(
                    _child_text(entry, "summary")
                ) or clean_excerpt(_child_text(entry, "content"))
                if not title:
                    title = excerpt[:120]
                if not title and not excerpt:
                    continue
                link: str | None = None
                fallback: str | None = None
                for candidate in list(entry):
                    if _local_name(candidate.tag) != "link":
                        continue
                    href = (candidate.get("href") or "").strip()
                    if not href:
                        continue
                    if candidate.get("rel") in (None, "alternate"):
                        link = href
                        break
                    if fallback is None:
                        fallback = href
                external_id = (
                    _child_text(entry, "id") or ""
                ).strip() or None
                published = normalize_published_at(
                    _child_text(entry, "published")
                    or _child_text(entry, "updated")
                )
                items.append(
                    RawItem(
                        title=title,
                        raw_excerpt=excerpt,
                        raw_content_hash=compute_content_hash(
                            title, excerpt
                        ),
                        external_id=external_id,
                        url=link or fallback or external_id,
                        published_at=published,
                    )
                )
            except Exception:  # noqa: BLE001 - skip malformed items
                logger.warning("跳过无法解析的 Atom 条目", exc_info=True)
        return items
