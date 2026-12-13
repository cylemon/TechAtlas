from __future__ import annotations

from app.source_categories import (
    DEFAULT_REQUIRED_CATEGORIES,
    classify_source,
    default_authority_tier,
    missing_categories,
    normalize_categories,
    normalize_required_categories,
)


def test_classify_academic_and_code_adapters() -> None:
    assert classify_source("ARXIV", "cat:cs.AI") == "ACADEMIC"
    assert (
        classify_source("SEMANTIC_SCHOLAR", "graph retrieval")
        == "ACADEMIC"
    )
    assert (
        classify_source("GITHUB_TOPIC", "machine-learning")
        == "CODE"
    )
    assert (
        classify_source(
            "RSS_ATOM",
            "https://github.com/openai/openai-python/releases.atom",
        )
        == "CODE"
    )


def test_classify_official_media_community_and_standard() -> None:
    assert (
        classify_source(
            "RSS_ATOM", "https://openai.com/news/rss.xml"
        )
        == "OFFICIAL"
    )
    assert (
        classify_source(
            "RSS_ATOM", "https://www.anthropic.com/news/feed"
        )
        == "OFFICIAL"
    )
    assert (
        classify_source(
            "RSS_ATOM", "https://techcrunch.com/category/ai/feed/"
        )
        == "MEDIA"
    )
    assert (
        classify_source(
            "RSS_ATOM", "https://hnrss.org/frontpage?points=100"
        )
        == "COMMUNITY"
    )
    assert (
        classify_source(
            "RSS_ATOM", "https://www.alignmentforum.org/feed.xml"
        )
        == "COMMUNITY"
    )
    assert (
        classify_source(
            "RSS_ATOM", "https://www.w3.org/TR/feed.xml"
        )
        == "STANDARD"
    )
    assert (
        classify_source(
            "RSS_ATOM", "https://spectrum.ieee.org/feeds/topic/ai.rss"
        )
        == "MEDIA"
    )


def test_classify_unknown_feed_defaults_to_media() -> None:
    assert (
        classify_source(
            "RSS_ATOM", "https://example.com/feed.xml"
        )
        == "MEDIA"
    )


def test_normalize_and_missing_categories() -> None:
    assert normalize_categories(
        ["media", "OFFICIAL", "bogus", "MEDIA"]
    ) == ["OFFICIAL", "MEDIA"]
    assert (
        normalize_required_categories([])
        == DEFAULT_REQUIRED_CATEGORIES
    )
    assert missing_categories(
        ["OFFICIAL", "CODE", "MEDIA"],
        {"OFFICIAL", "CODE"},
    ) == ["MEDIA"]
    assert default_authority_tier("OFFICIAL") == "PRIMARY"
    assert default_authority_tier("COMMUNITY") == "NORMAL"
