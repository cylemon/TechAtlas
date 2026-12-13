from __future__ import annotations

import re
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

_TITLE_LIMIT = 1000
_EXCERPT_LIMIT = 4000


class _HTMLTextExtractor(HTMLParser):
    _BLOCK_TAGS = frozenset({
        "br",
        "p",
        "div",
        "li",
        "ul",
        "ol",
        "tr",
        "td",
        "section",
        "article",
        "header",
        "footer",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "blockquote",
        "pre",
    })

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        lowered = tag.lower()
        if lowered in {"script", "style"}:
            self._skip_depth += 1
        elif lowered in self._BLOCK_TAGS:
            self._parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        lowered = tag.lower()
        if lowered in {"script", "style"}:
            if self._skip_depth:
                self._skip_depth -= 1
        elif lowered in self._BLOCK_TAGS:
            self._parts.append(" ")

    def handle_data(self, data: str) -> None:
        if not self._skip_depth:
            self._parts.append(data)

    def text(self) -> str:
        return "".join(self._parts)


def collapse_whitespace(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def strip_html(value: str | None) -> str:
    if not value:
        return ""
    extractor = _HTMLTextExtractor()
    try:
        extractor.feed(value)
        extractor.close()
        text = extractor.text()
    except Exception:  # noqa: BLE001 - malformed HTML is common
        text = re.sub(r"<[^>]+>", " ", value)
    return collapse_whitespace(text)


def clean_title(value: str | None) -> str:
    return strip_html(value)[:_TITLE_LIMIT]


def clean_excerpt(value: str | None) -> str:
    text = strip_html(value)
    return text[:_EXCERPT_LIMIT].rstrip()


def sanitize_http_url(value: str | None) -> str | None:
    """Return the URL only when it is an absolute http(s) URL."""
    if not value:
        return None
    text = value.strip()
    if not text or any(char.isspace() for char in text):
        return None
    try:
        parsed = urlsplit(text)
    except ValueError:
        return None
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return None
    return text


def resolve_http_url(base_url: str, href: str | None) -> str | None:
    if not href:
        return None
    return sanitize_http_url(urljoin(base_url, href.strip()))


def normalize_published_at(value: str | None) -> str | None:
    """Return an ISO-8601 UTC timestamp with ``Z`` for valid dates."""
    if not value:
        return None
    text = value.strip()
    if not text:
        return None
    parsed: datetime | None = None
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        try:
            parsed = parsedate_to_datetime(text)
        except (TypeError, ValueError, OverflowError):
            parsed = None
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC).isoformat().replace("+00:00", "Z")


def parse_utc_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(UTC).replace(tzinfo=None)
    return parsed
