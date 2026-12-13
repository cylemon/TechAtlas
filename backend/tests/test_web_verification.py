from __future__ import annotations

from pathlib import Path

import pytest

from app.config import Settings
from app.workflows.web_verification import WebVerificationService


class FakeSearchService:
    def __init__(
        self,
        *,
        configured: bool = True,
        connected: bool = True,
        items: list[dict] | None = None,
        degraded: bool = False,
    ) -> None:
        self.configured = configured
        self.connected = connected
        self.items = list(items or [])
        self.degraded = degraded
        self.calls: list[str] = []

    async def availability(self) -> dict:
        return {
            "configured": self.configured,
            "enabled": self.configured,
            "connected": self.connected,
        }

    async def search(
        self, *, query: str, max_results: int | None = None
    ) -> dict:
        self.calls.append(query)
        return {
            "provider": "fake",
            "items": list(self.items)[: max_results or 5],
            "degraded": self.degraded,
            "error_message": (
                "fake failure" if self.degraded else None
            ),
            "latency_ms": 1,
        }


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        db_path=tmp_path / "web.db",
        proposal_web_timeout_sec=2.0,
        proposal_web_fetch_timeout_sec=1.0,
        proposal_web_max_queries=2,
        proposal_web_max_results=5,
        proposal_web_fetch_pages=2,
        proposal_web_cache_ttl_sec=60,
        proposal_web_max_page_chars=2000,
    )


async def _fetch(
    pages: dict[str, str], url: str, _timeout: float
) -> str | None:
    return pages.get(url)


@pytest.mark.asyncio
async def test_unconfigured_search_is_skipped(tmp_path: Path):
    search = FakeSearchService(configured=False)
    service = WebVerificationService(
        search, _settings(tmp_path)
    )
    result = await service.verify(
        kind="ENTITY", name="Reranking", target_domain_name="RAG"
    )
    assert result["status"] == "SKIPPED_UNCONFIGURED"
    assert search.calls == []


@pytest.mark.asyncio
async def test_disabled_search_is_skipped(tmp_path: Path):
    search = FakeSearchService(connected=False)
    service = WebVerificationService(
        search, _settings(tmp_path)
    )
    result = await service.verify(
        kind="ENTITY", name="Reranking", target_domain_name="RAG"
    )
    assert result["status"] == "SKIPPED_DISABLED"
    assert search.calls == []


@pytest.mark.asyncio
async def test_references_only_when_page_has_no_quote(
    tmp_path: Path,
):
    search = FakeSearchService(
        items=[
            {
                "title": "Retrieval survey",
                "url": "https://example.com/survey",
                "snippet": "A survey of retrieval methods.",
            }
        ]
    )
    service = WebVerificationService(
        search,
        _settings(tmp_path),
        fetch_text=lambda url, timeout: _fetch(
            {
                "https://example.com/survey": (
                    "This page is about databases and storage."
                )
            },
            url,
            timeout,
        ),
    )
    result = await service.verify(
        kind="ENTITY",
        name="Reranking",
        target_domain_name="RAG",
    )
    assert result["status"] == "REFERENCES_ONLY"
    assert result["evidence_candidates"] == []
    assert len(result["results"]) == 1


@pytest.mark.asyncio
async def test_verbatim_quote_becomes_evidence(tmp_path: Path):
    search = FakeSearchService(
        items=[
            {
                "title": "Reranking paper",
                "url": "https://example.com/paper",
                "snippet": "Reranking improves retrieval.",
            }
        ]
    )
    page = (
        "Introduction. Reranking improves retrieval quality "
        "for RAG systems. Conclusion."
    )
    service = WebVerificationService(
        search,
        _settings(tmp_path),
        fetch_text=lambda url, timeout: _fetch(
            {"https://example.com/paper": page}, url, timeout
        ),
    )
    result = await service.verify(
        kind="ENTITY",
        name="Reranking",
        target_domain_name="RAG",
    )
    assert result["status"] == "EVIDENCE_FOUND"
    assert len(result["evidence_candidates"]) == 1
    candidate = result["evidence_candidates"][0]
    assert candidate["source_url"] == "https://example.com/paper"
    assert "Reranking improves retrieval quality" in candidate[
        "quote"
    ]


@pytest.mark.asyncio
async def test_relation_evidence_requires_both_endpoints(
    tmp_path: Path,
):
    search = FakeSearchService(
        items=[
            {
                "title": "Reranking paper",
                "url": "https://example.com/paper",
                "snippet": "Reranking improves retrieval.",
            }
        ]
    )
    service = WebVerificationService(
        search,
        _settings(tmp_path),
        fetch_text=lambda url, timeout: _fetch(
            {
                "https://example.com/paper": (
                    "Reranking improves retrieval quality."
                )
            },
            url,
            timeout,
        ),
    )
    result = await service.verify(
        kind="RELATION",
        name="Reranking",
        target_domain_name="RAG",
        relation={
            "source_name": "Reranking",
            "relation_type": "USES",
            "target_name": "RAG",
        },
    )
    assert result["status"] == "REFERENCES_ONLY"
    assert result["evidence_candidates"] == []


@pytest.mark.asyncio
async def test_relation_evidence_when_sentence_names_both(
    tmp_path: Path,
):
    search = FakeSearchService(
        items=[
            {
                "title": "Reranking paper",
                "url": "https://example.com/paper",
                "snippet": "Reranking and RAG.",
            }
        ]
    )
    service = WebVerificationService(
        search,
        _settings(tmp_path),
        fetch_text=lambda url, timeout: _fetch(
            {
                "https://example.com/paper": (
                    "Reranking is widely used by RAG systems."
                )
            },
            url,
            timeout,
        ),
    )
    result = await service.verify(
        kind="RELATION",
        name="Reranking",
        target_domain_name="RAG",
        relation={
            "source_name": "Reranking",
            "relation_type": "USES",
            "target_name": "RAG",
        },
    )
    assert result["status"] == "EVIDENCE_FOUND"
    assert "Reranking is widely used by RAG" in result[
        "evidence_candidates"
    ][0]["quote"]


@pytest.mark.asyncio
async def test_results_are_cached(tmp_path: Path):
    search = FakeSearchService(
        items=[
            {
                "title": "Reranking paper",
                "url": "https://example.com/paper",
                "snippet": "Reranking improves retrieval.",
            }
        ]
    )
    service = WebVerificationService(
        search,
        _settings(tmp_path),
        fetch_text=lambda url, timeout: _fetch(
            {
                "https://example.com/paper": (
                    "Reranking improves retrieval quality."
                )
            },
            url,
            timeout,
        ),
    )
    first = await service.verify(
        kind="ENTITY", name="Reranking", target_domain_name="RAG"
    )
    second = await service.verify(
        kind="ENTITY", name="Reranking", target_domain_name="RAG"
    )
    assert first["status"] == second["status"]
    assert len(search.calls) == 1


@pytest.mark.asyncio
async def test_private_url_is_filtered(tmp_path: Path):
    search = FakeSearchService(
        items=[
            {
                "title": "Internal",
                "url": "http://127.0.0.1/secret",
                "snippet": "Reranking improves retrieval.",
            }
        ]
    )
    service = WebVerificationService(
        search, _settings(tmp_path)
    )
    result = await service.verify(
        kind="ENTITY", name="Reranking", target_domain_name="RAG"
    )
    assert result["status"] == "NO_RESULTS"
    assert result["results"] == []
