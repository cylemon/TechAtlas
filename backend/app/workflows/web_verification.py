from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import re
import socket
import time
from collections.abc import Awaitable, Callable
from urllib.parse import urlsplit

import httpx

from app.config import Settings
from app.ingestion.base import USER_AGENT
from app.ingestion.text import strip_html
from app.normalization import normalize_text
from app.workflows.evidence import evidence_quote_hits

logger = logging.getLogger("techatlas.web_verification")

_MAX_SNIPPET_CHARS = 1200
_MAX_RESPONSE_BYTES = 1_500_000
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？!?；;])\s*")


class WebVerificationService:
    """Best-effort external context + verbatim evidence for proposals.

    The service never blocks a proposal: missing configuration, disabled
    tools, search failures and timeouts all become ``SKIPPED_*``/``FAILED``
    statuses. Only a verbatim quote that passes ``evidence_quote_hits`` is
    returned as an evidence candidate; everything else is a reference.
    """

    def __init__(
        self,
        search_service,
        settings: Settings,
        *,
        fetch_text: Callable[[str, float], Awaitable[str | None]]
        | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._search_service = search_service
        self._settings = settings
        self._fetch_text = fetch_text or self._default_fetch_text
        self._clock = clock or time.monotonic
        self._cache: dict[str, tuple[float, dict]] = {}

    async def verify(
        self,
        *,
        kind: str,
        name: str,
        target_domain_name: str | None = None,
        entity_type: str | None = None,
        relation: dict | None = None,
        aliases: list[str] | tuple[str, ...] = (),
        keywords: list[str] | tuple[str, ...] = (),
    ) -> dict:
        started = time.monotonic()
        proposal_kind = kind.upper()
        queries = self._build_queries(
            kind=proposal_kind,
            name=name,
            target_domain_name=target_domain_name,
            entity_type=entity_type,
            relation=relation,
            aliases=list(aliases),
            keywords=list(keywords),
        )[: max(1, int(self._settings.proposal_web_max_queries))]
        cache_key = json.dumps(
            {
                "kind": proposal_kind,
                "name": normalize_text(name),
                "domain": normalize_text(target_domain_name or ""),
                "queries": queries,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
        cached = self._read_cache(cache_key)
        if cached is not None:
            return cached

        skipped = await self._skip_status()
        if skipped is not None:
            return skipped

        deadline = started + max(
            1.0, float(self._settings.proposal_web_timeout_sec)
        )
        results: list[dict] = []
        search_error: str | None = None
        seen_urls: set[str] = set()
        for query in queries:
            remaining = deadline - time.monotonic()
            if remaining <= 0.2:
                search_error = "联网核验超时，已跳过。"
                break
            try:
                response = await asyncio.wait_for(
                    self._search_service.search(
                        query=query,
                        max_results=int(
                            self._settings.proposal_web_max_results
                        ),
                    ),
                    timeout=remaining,
                )
            except TimeoutError:
                search_error = "联网核验超时，已跳过。"
                break
            except Exception as exc:  # noqa: BLE001 - best effort
                search_error = "联网核验调用失败，已跳过。"
                logger.warning(
                    "提案联网核验失败：%s", type(exc).__name__
                )
                continue
            if response.get("degraded"):
                search_error = (
                    str(
                        response.get("error_message")
                        or "联网核验调用失败，已跳过。"
                    )[:300]
                )
                continue
            for item in response.get("items") or []:
                if not isinstance(item, dict):
                    continue
                url = str(item.get("url") or "").strip()
                if not url or url in seen_urls:
                    continue
                if not _is_safe_public_url(url):
                    continue
                seen_urls.add(url)
                results.append(
                    {
                        "title": str(
                            item.get("title") or url
                        )[:300],
                        "url": url,
                        "snippet": str(
                            item.get("snippet") or ""
                        )[:_MAX_SNIPPET_CHARS],
                        "published_at": item.get("published_at"),
                        "source_type": item.get(
                            "source_type", "web"
                        ),
                        "provider": item.get("provider"),
                    }
                )

        if not results:
            if search_error:
                return {
                    "status": "FAILED",
                    "queries": queries,
                    "results": [],
                    "evidence_candidates": [],
                    "fetched": [],
                    "error_message": search_error,
                    "latency_ms": _elapsed_ms(started),
                }
            outcome = {
                "status": "NO_RESULTS",
                "queries": queries,
                "results": [],
                "evidence_candidates": [],
                "fetched": [],
                "error_message": None,
                "latency_ms": _elapsed_ms(started),
            }
            self._write_cache(cache_key, outcome)
            return outcome

        fetched, page_texts = await self._fetch_pages(
            results, deadline
        )
        evidence_candidates = self._find_evidence(
            kind=proposal_kind,
            name=name,
            aliases=list(aliases),
            relation=relation,
            page_texts=page_texts,
            results=results,
        )
        status = (
            "EVIDENCE_FOUND"
            if evidence_candidates
            else "REFERENCES_ONLY"
        )
        outcome = {
            "status": status,
            "queries": queries,
            "results": results,
            "evidence_candidates": evidence_candidates,
            "fetched": fetched,
            "error_message": search_error,
            "latency_ms": _elapsed_ms(started),
        }
        self._write_cache(cache_key, outcome)
        return outcome

    # ------------------------------------------------------------- queries
    @staticmethod
    def _build_queries(
        *,
        kind: str,
        name: str,
        target_domain_name: str | None,
        entity_type: str | None,
        relation: dict | None,
        aliases: list[str],
        keywords: list[str],
    ) -> list[str]:
        name = " ".join(name.split()).strip()
        if not name:
            return []
        queries: list[str] = []
        if kind == "DOMAIN":
            keyword_text = " ".join(
                " ".join(str(item).split()).strip()
                for item in keywords[:3]
                if str(item).strip()
            )
            base = f'"{name}" 技术 领域 综述'
            if keyword_text:
                queries.append(f"{base} {keyword_text}")
            else:
                queries.append(base)
            if aliases:
                alias = " ".join(aliases[0].split()).strip()
                if alias and alias.casefold() != name.casefold():
                    queries.append(
                        f'"{alias}" {name} survey'
                    )
        elif kind == "ENTITY":
            parts = [f'"{name}"']
            if target_domain_name:
                parts.append(target_domain_name)
            if entity_type:
                parts.append(entity_type)
            queries.append(" ".join(parts))
        elif kind == "RELATION":
            relation = relation or {}
            source = str(
                relation.get("source_name") or ""
            ).strip()
            target = str(
                relation.get("target_name") or ""
            ).strip()
            relation_type = str(
                relation.get("relation_type") or ""
            ).strip()
            queries.append(
                " ".join(
                    part
                    for part in (
                        f'"{source}"' if source else "",
                        f'"{relation_type}"'
                        if relation_type
                        else "",
                        f'"{target}"' if target else "",
                        target_domain_name or "",
                    )
                    if part
                )
            )
            if source and target:
                queries.append(
                    " ".join(
                        part
                        for part in (
                            f'"{source}"',
                            f'"{target}"',
                            target_domain_name or "",
                        )
                        if part
                    )
                )
        return list(dict.fromkeys(queries))

    # ------------------------------------------------------------ fetching
    async def _fetch_pages(
        self,
        results: list[dict],
        deadline: float,
    ) -> tuple[list[dict], dict[str, str]]:
        limit = max(
            0, int(self._settings.proposal_web_fetch_pages)
        )
        targets: list[dict] = []
        for item in results:
            url = str(item.get("url") or "")
            if not _is_safe_public_url(url):
                continue
            targets.append(item)
            if len(targets) >= limit:
                break
        if not targets:
            return [], {}

        async def _one(
            item: dict,
        ) -> tuple[dict, str | None, str | None]:
            remaining = deadline - time.monotonic()
            if remaining <= 0.2:
                return (
                    {
                        "url": item["url"],
                        "ok": False,
                        "chars": 0,
                        "error": "timeout",
                    },
                    None,
                    None,
                )
            try:
                text = await asyncio.wait_for(
                    self._fetch_text(item["url"], remaining),
                    timeout=remaining,
                )
            except TimeoutError:
                return (
                    {
                        "url": item["url"],
                        "ok": False,
                        "chars": 0,
                        "error": "timeout",
                    },
                    None,
                    None,
                )
            except Exception as exc:  # noqa: BLE001 - best effort
                logger.info(
                    "提案核验抓页失败 url=%s error=%s",
                    item["url"],
                    type(exc).__name__,
                )
                return (
                    {
                        "url": item["url"],
                        "ok": False,
                        "chars": 0,
                        "error": "fetch_failed",
                    },
                    None,
                    None,
                )
            cleaned = (text or "").strip()
            if not cleaned:
                return (
                    {
                        "url": item["url"],
                        "ok": False,
                        "chars": 0,
                        "error": "empty",
                    },
                    None,
                    None,
                )
            capped = cleaned[
                : max(
                    500,
                    int(
                        self._settings
                        .proposal_web_max_page_chars
                    ),
                )
            ]
            return (
                {
                    "url": item["url"],
                    "ok": True,
                    "chars": len(capped),
                    "error": None,
                },
                item["url"],
                capped,
            )

        rows = await asyncio.gather(
            *(_one(item) for item in targets)
        )
        fetched: list[dict] = []
        page_texts: dict[str, str] = {}
        for row, url, text in rows:
            fetched.append(row)
            if url is not None and text is not None:
                page_texts[url] = text
        return fetched, page_texts

    async def _default_fetch_text(
        self, url: str, timeout: float
    ) -> str | None:
        if not _is_safe_public_url(url):
            return None
        if not await _hostname_resolves_public(url):
            return None
        async with httpx.AsyncClient(
            timeout=max(0.5, min(timeout, 8.0)),
            follow_redirects=False,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "text/html,application/xhtml+xml,text/plain",
            },
        ) as client:
            response = await client.get(url)
        if response.status_code >= 400:
            return None
        content_type = response.headers.get(
            "content-type", ""
        ).lower()
        if content_type and not any(
            item in content_type
            for item in ("text/html", "text/plain", "application/xhtml")
        ):
            return None
        body = response.content
        if len(body) > _MAX_RESPONSE_BYTES:
            body = body[: _MAX_RESPONSE_BYTES]
        encoding = response.encoding or "utf-8"
        try:
            raw = body.decode(encoding, errors="replace")
        except LookupError:
            raw = body.decode("utf-8", errors="replace")
        return strip_html(raw)

    # ------------------------------------------------------------ evidence
    @staticmethod
    def _find_evidence(
        *,
        kind: str,
        name: str,
        aliases: list[str],
        relation: dict | None,
        page_texts: dict[str, str],
        results: list[dict],
    ) -> list[dict]:
        if kind == "DOMAIN" or not page_texts:
            return []
        names = [
            item
            for item in [name, *aliases]
            if item and len(normalize_text(item)) >= 2
        ]
        if kind == "RELATION":
            relation = relation or {}
            names = [
                item
                for item in (
                    str(relation.get("source_name") or ""),
                    str(relation.get("target_name") or ""),
                )
                if item and len(normalize_text(item)) >= 2
            ]
            if len(names) != 2:
                return []
        if not names:
            return []

        by_url = {
            str(item.get("url") or ""): item
            for item in results
        }
        candidates: list[dict] = []
        seen_quotes: set[str] = set()
        for url, text in page_texts.items():
            normalized_names = [
                normalize_text(item) for item in names
            ]
            for sentence in _split_sentences(text):
                quote = " ".join(sentence.split()).strip()
                if len(quote) < 8 or quote in seen_quotes:
                    continue
                normalized_sentence = normalize_text(quote)
                if not all(
                    item in normalized_sentence
                    for item in normalized_names
                ):
                    continue
                if not evidence_quote_hits(quote, text):
                    continue
                seen_quotes.add(quote)
                reference = by_url.get(url, {})
                candidates.append(
                    {
                        "kind": "WEB",
                        "source_url": url,
                        "title": str(
                            reference.get("title") or url
                        )[:300],
                        "quote": quote[:_MAX_SNIPPET_CHARS],
                        "source_text": text,
                    }
                )
                if len(candidates) >= 3:
                    return candidates
        return candidates

    # --------------------------------------------------------------- cache
    def _read_cache(self, key: str) -> dict | None:
        entry = self._cache.get(key)
        if entry is None:
            return None
        expires_at, value = entry
        if self._clock() >= expires_at:
            self._cache.pop(key, None)
            return None
        return dict(value)

    def _write_cache(self, key: str, value: dict) -> None:
        ttl = max(
            0.0, float(self._settings.proposal_web_cache_ttl_sec)
        )
        if ttl <= 0:
            return
        self._cache[key] = (self._clock() + ttl, dict(value))

    async def _skip_status(self) -> dict | None:
        if self._search_service is None:
            return _skipped("SKIPPED_UNCONFIGURED")
        availability = getattr(
            self._search_service, "availability", None
        )
        if availability is None:
            return None
        try:
            status = await availability()
        except Exception:  # noqa: BLE001 - verification is best effort
            return _skipped(
                "FAILED",
                error_message="联网核验状态读取失败，已跳过。",
            )
        if not status.get("configured"):
            return _skipped("SKIPPED_UNCONFIGURED")
        if not status.get("connected"):
            return _skipped("SKIPPED_DISABLED")
        return None


def _skipped(status: str, *, error_message: str | None = None) -> dict:
    return {
        "status": status,
        "queries": [],
        "results": [],
        "evidence_candidates": [],
        "fetched": [],
        "error_message": error_message,
        "latency_ms": 0,
    }


def _split_sentences(text: str) -> list[str]:
    return [
        item
        for item in _SENTENCE_SPLIT_RE.split(text)
        if item.strip()
    ]


def _elapsed_ms(started: float) -> int:
    return max(0, int((time.monotonic() - started) * 1000))


def _is_safe_public_url(url: str) -> bool:
    try:
        parsed = urlsplit(url.strip())
    except ValueError:
        return False
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return False
    if parsed.username or parsed.password:
        return False
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return False
    if (
        host == "localhost"
        or host.endswith((".localhost", ".local"))
        or host in {"0.0.0.0", "::1"}
    ):
        return False
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return True
    return not (
        address.is_private
        or address.is_loopback
        or address.is_link_local
        or address.is_multicast
        or address.is_reserved
        or address.is_unspecified
    )


async def _hostname_resolves_public(url: str) -> bool:
    try:
        host = urlsplit(url).hostname
    except ValueError:
        return False
    if not host:
        return False
    try:
        infos = await asyncio.to_thread(
            socket.getaddrinfo, host, None
        )
    except OSError:
        return False
    for info in infos:
        try:
            address = ipaddress.ip_address(info[4][0])
        except ValueError:
            continue
        if (
            address.is_private
            or address.is_loopback
            or address.is_link_local
            or address.is_multicast
            or address.is_reserved
            or address.is_unspecified
        ):
            return False
    return bool(infos)
