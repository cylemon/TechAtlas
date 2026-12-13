from __future__ import annotations

import logging

import httpx
from cssselect import SelectorError
from lxml import etree, html

from app.ingestion.base import (
    USER_AGENT,
    AdapterError,
    BaseSourceAdapter,
    RawItem,
    compute_content_hash,
)
from app.ingestion.configs import MAX_WEB_ITEMS, WebMonitorConfig
from app.ingestion.text import (
    clean_excerpt,
    clean_title,
    resolve_http_url,
)

logger = logging.getLogger("techatlas.ingestion.web_monitor")

_HTML_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml",
}


class WebMonitorAdapter(BaseSourceAdapter):
    adapter_type = "WEB_MONITOR"

    async def fetch(
        self,
        *,
        endpoint_or_query: str,
        adapter_config: dict,
        limit: int | None = None,
    ) -> list[RawItem]:
        config = WebMonitorConfig.model_validate(adapter_config or {})
        page_url = endpoint_or_query.strip()
        if not page_url:
            raise AdapterError("网页监控地址不能为空。")

        try:
            async with httpx.AsyncClient(
                timeout=self._timeout_sec,
                follow_redirects=True,
                headers=_HTML_HEADERS,
            ) as client:
                response = await client.get(page_url)
        except httpx.HTTPError as exc:
            raise AdapterError(
                f"网页监控请求失败：{exc.__class__.__name__}"
            ) from exc

        if response.status_code >= 400:
            raise AdapterError(
                f"网页监控返回 HTTP {response.status_code}。"
            )
        try:
            document = html.fromstring(response.content)
        except (etree.ParserError, ValueError) as exc:
            raise AdapterError("网页监控返回内容不是有效的 HTML。") from exc

        try:
            selected = _select(
                document, config.item_selector, config.format
            )
        except (SelectorError, etree.XPathError, ValueError) as exc:
            raise AdapterError("网页监控条目选择器执行失败。") from exc
        elements = [
            element
            for element in selected
            if isinstance(element, html.HtmlElement)
        ]
        if selected and not elements:
            raise AdapterError(
                "网页监控条目选择器必须匹配 HTML 元素，"
                "不能直接返回文本或属性。"
            )

        for label, selector in (
            ("标题选择器", config.title_selector),
            ("链接选择器", config.link_selector),
            ("正文选择器", config.content_selector),
        ):
            if not selector:
                continue
            try:
                _select(document, selector, config.format)
            except (SelectorError, etree.XPathError, ValueError) as exc:
                raise AdapterError(
                    f"网页监控{label}执行失败。"
                ) from exc

        max_items = MAX_WEB_ITEMS
        if limit is not None:
            max_items = max(1, min(max_items, limit))

        base_url = str(response.url) if response.url else page_url
        include = [keyword.lower() for keyword in config.include_keywords]
        exclude = [keyword.lower() for keyword in config.exclude_keywords]

        items: list[RawItem] = []
        for element in elements:
            if len(items) >= max_items:
                break
            try:
                item = self._parse_item(
                    element, base_url, config, include, exclude
                )
            except Exception:  # malformed items are skipped per-item
                logger.warning(
                    "跳过无法解析的网页监控条目", exc_info=True
                )
                continue
            if item is not None:
                items.append(item)
        return items

    @staticmethod
    def _parse_item(
        element: html.HtmlElement,
        page_url: str,
        config: WebMonitorConfig,
        include: list[str],
        exclude: list[str],
    ) -> RawItem | None:
        title_source = _first_element(
            element, config.title_selector, config.format
        )
        if config.title_selector:
            title = clean_title(_text_of(title_source))
        else:
            title = clean_title(_fallback_title(element))

        content_source = _first_element(
            element, config.content_selector, config.format
        )
        content = clean_excerpt(
            _text_of(content_source)
            if config.content_selector
            else element.text_content()
        )
        if not title:
            title = content[:120]
        if not title and not content:
            return None

        href = _link_href(element, config)
        link = resolve_http_url(page_url, href)

        haystack = f"{title} {content}".lower()
        if include and not any(
            keyword in haystack for keyword in include
        ):
            return None
        if exclude and any(keyword in haystack for keyword in exclude):
            return None

        return RawItem(
            title=title,
            raw_excerpt=content,
            raw_content_hash=compute_content_hash(title, content),
            external_id=link,
            url=link,
            published_at=None,
        )


def _select(
    node: html.HtmlElement,
    selector: str,
    selector_format: str,
) -> list:
    if selector_format == "css":
        result = node.cssselect(selector)
    else:
        result = node.xpath(selector)
    if not isinstance(result, list):
        return [result]
    return result


def _first_element(
    node: html.HtmlElement,
    selector: str | None,
    selector_format: str,
) -> html.HtmlElement | str | None:
    if not selector:
        return None
    for candidate in _select(node, selector, selector_format):
        if isinstance(candidate, (html.HtmlElement, str)):
            return candidate
    return None


def _text_of(node: html.HtmlElement | str | None) -> str:
    if node is None:
        return ""
    if isinstance(node, str):
        return node
    return node.text_content()


def _fallback_title(element: html.HtmlElement) -> str:
    if element.tag == "a":
        text = element.text_content()
        if text.strip():
            return text
    for heading in element.xpath(".//h1|.//h2|.//h3|.//h4|.//h5|.//h6"):
        if isinstance(heading, html.HtmlElement):
            text = heading.text_content()
            if text.strip():
                return text
    for anchor in element.xpath(".//a"):
        if isinstance(anchor, html.HtmlElement):
            text = anchor.text_content()
            if text.strip():
                return text
    return ""


def _link_href(
    element: html.HtmlElement,
    config: WebMonitorConfig,
) -> str | None:
    if config.link_selector:
        node = _first_element(
            element, config.link_selector, config.format
        )
        if isinstance(node, str):
            return node.strip() or None
        if isinstance(node, html.HtmlElement):
            return (node.get("href") or "").strip() or None
        return None
    if element.tag == "a":
        href = (element.get("href") or "").strip()
        if href:
            return href
    for anchor in element.xpath(".//a[@href]"):
        if isinstance(anchor, html.HtmlElement):
            href = (anchor.get("href") or "").strip()
            if href:
                return href
    return None
