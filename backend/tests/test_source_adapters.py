from __future__ import annotations

import pytest
import respx
from httpx import Response

from app.ingestion.arxiv import ARXIV_API_URL, ArxivAdapter
from app.ingestion.base import AdapterError, InvalidAdapterConfig
from app.ingestion.configs import ALL_ADAPTER_TYPES
from app.ingestion.github import GITHUB_API_URL, GithubAdapter
from app.ingestion.registry import build_adapter, validate_source
from app.ingestion.rss import RssAdapter
from app.ingestion.semantic_scholar import (
    SEMANTIC_SCHOLAR_API_URL,
    SemanticScholarAdapter,
)
from app.ingestion.web_monitor import WebMonitorAdapter

ARXIV_XML = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>http://arxiv.org/abs/2512.00001v1</id>
    <title>  Agent   systems for science </title>
    <summary> We study autonomous agents. </summary>
    <published>2025-12-01T18:00:00Z</published>
    <link rel="alternate" href="http://arxiv.org/abs/2512.00001v1"/>
  </entry>
  <entry>
    <id>http://arxiv.org/abs/2512.00002v1</id>
    <title>Robot learning</title>
    <summary>Embodied intelligence.</summary>
    <updated>2025-12-02T08:30:00Z</updated>
  </entry>
</feed>
"""

RSS_XML = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Test feed</title>
    <item>
      <title>Agent &amp; robotics</title>
      <link>https://example.com/a</link>
      <guid>guid-a</guid>
      <description><![CDATA[<p>Robot <b>agents</b> learn.</p>]]></description>
      <pubDate>Tue, 02 Dec 2025 09:00:00 GMT</pubDate>
    </item>
    <item>
      <title>Hiring notice</title>
      <link>https://example.com/b</link>
      <guid>guid-b</guid>
      <description>We are hiring.</description>
    </item>
    <item>
      <title>Embodied AI</title>
      <link>https://example.com/c</link>
      <guid>guid-c</guid>
      <description>Robots in the real world.</description>
    </item>
  </channel>
</rss>
"""

ATOM_XML = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Atom feed</title>
  <entry>
    <id>tag:example.com,2025:1</id>
    <title>Embodied agents</title>
    <link rel="alternate" href="https://example.com/atom-1"/>
    <summary>An agent walks.</summary>
    <updated>2025-12-02T10:00:00Z</updated>
  </entry>
</feed>
"""


async def test_arxiv_adapter_parses_entries_and_builds_query() -> None:
    with respx.mock(assert_all_called=False) as mock:
        route = mock.get(url__startswith=ARXIV_API_URL).mock(
            return_value=Response(200, text=ARXIV_XML)
        )
        adapter = ArxivAdapter()
        items = await adapter.fetch(
            endpoint_or_query="cat:cs.AI",
            adapter_config={
                "categories": ["cs.RO"],
                "max_results": 20,
                "sort_by": "relevance",
            },
            limit=11,
        )

    assert len(items) == 2
    assert items[0].title == "Agent systems for science"
    assert items[0].external_id == "http://arxiv.org/abs/2512.00001v1"
    assert items[0].url == "http://arxiv.org/abs/2512.00001v1"
    assert items[0].published_at == "2025-12-01T18:00:00Z"
    assert items[1].published_at == "2025-12-02T08:30:00Z"
    request = route.calls[0].request
    assert request.url.params["search_query"] == (
        "(cat:cs.AI) AND (cat:cs.RO)"
    )
    assert request.url.params["max_results"] == "11"
    assert request.url.params["sortBy"] == "relevance"
    assert request.url.params["sortOrder"] == "descending"


async def test_rss_adapter_filters_and_limits() -> None:
    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://example.com/feed.xml").mock(
            return_value=Response(200, text=RSS_XML)
        )
        adapter = RssAdapter()
        items = await adapter.fetch(
            endpoint_or_query="https://example.com/feed.xml",
            adapter_config={
                "include_keywords": ["agent", "robot", "embodied"],
                "exclude_keywords": ["hiring"],
            },
        )

    assert [item.title for item in items] == [
        "Agent & robotics",
        "Embodied AI",
    ]
    assert items[0].raw_excerpt == "Robot agents learn."
    assert items[0].external_id == "guid-a"
    assert items[0].published_at == "2025-12-02T09:00:00Z"

    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://example.com/feed.xml").mock(
            return_value=Response(200, text=RSS_XML)
        )
        items = await RssAdapter().fetch(
            endpoint_or_query="https://example.com/feed.xml",
            adapter_config={},
            limit=2,
        )
    assert len(items) == 2


async def test_atom_adapter_parses_entries() -> None:
    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://example.com/atom.xml").mock(
            return_value=Response(200, text=ATOM_XML)
        )
        items = await RssAdapter().fetch(
            endpoint_or_query="https://example.com/atom.xml",
            adapter_config={},
        )
    assert len(items) == 1
    assert items[0].title == "Embodied agents"
    assert items[0].url == "https://example.com/atom-1"
    assert items[0].external_id == "tag:example.com,2025:1"
    assert items[0].published_at == "2025-12-02T10:00:00Z"


async def test_rss_adapter_rejects_invalid_xml() -> None:
    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://example.com/bad.xml").mock(
            return_value=Response(200, text="not xml")
        )
        with pytest.raises(AdapterError):
            await RssAdapter().fetch(
                endpoint_or_query="https://example.com/bad.xml",
                adapter_config={},
            )


S2_PAYLOAD = {
    "data": [
        {
            "paperId": "paper-1",
            "title": "Agent systems for science",
            "abstract": "We study autonomous agents.",
            "url": "https://example.com/paper-1",
            "publicationDate": "2025-12-01",
        },
        {
            "paperId": "paper-2",
            "title": None,
            "abstract": "A paper without a title field.",
            "url": None,
            "publicationDate": None,
        },
    ]
}

GITHUB_RELEASES_ATOM = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>tag:github.com,2008:Repository/1/release/2</id>
    <title>v1.2.0</title>
    <content type="html">Fixes &amp; improvements</content>
    <updated>2025-12-01T10:00:00Z</updated>
    <link rel="alternate" href="https://github.com/a/b/releases/tag/v1.2.0"/>
  </entry>
</feed>
"""

WEB_HTML = """<!DOCTYPE html>
<html><body><section id="news">
  <article class="card">
    <h2><a href="/articles/1">Agent runtime</a></h2>
    <p>Robot agents learn.</p>
  </article>
  <article class="card">
    <h2><a href="javascript:alert(1)">Hiring notice</a></h2>
    <p>We are hiring.</p>
  </article>
  <article class="card">
    <h2><a href="https://example.com/a3">Robot ethics</a></h2>
    <p>Embodied AI.</p>
  </article>
</section></body></html>
"""


async def test_semantic_scholar_adapter_parses_and_limits() -> None:
    with respx.mock(assert_all_called=False) as mock:
        route = mock.get(SEMANTIC_SCHOLAR_API_URL).mock(
            return_value=Response(200, json=S2_PAYLOAD)
        )
        items = await SemanticScholarAdapter().fetch(
            endpoint_or_query="agent systems",
            adapter_config={
                "fields": ["title", "abstract", "publicationDate"],
                "max_results": 100,
            },
            limit=2,
        )

    assert len(items) == 2
    assert items[0].title == "Agent systems for science"
    assert items[0].external_id == "paper-1"
    assert items[0].url == "https://example.com/paper-1"
    assert items[0].published_at == "2025-12-01T00:00:00Z"
    assert items[1].title == "A paper without a title field."
    assert items[1].external_id == "paper-2"
    assert items[1].url == "https://www.semanticscholar.org/paper/paper-2"
    params = route.calls[0].request.url.params
    assert params["query"] == "agent systems"
    assert params["limit"] == "2"
    assert params["fields"] == "title,abstract,publicationDate"


async def test_semantic_scholar_adapter_reports_rate_limit() -> None:
    with respx.mock(assert_all_called=False) as mock:
        mock.get(SEMANTIC_SCHOLAR_API_URL).mock(
            return_value=Response(429)
        )
        with pytest.raises(AdapterError, match="429"):
            await SemanticScholarAdapter().fetch(
                endpoint_or_query="agents",
                adapter_config={},
            )


async def test_github_repo_release_feed() -> None:
    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://github.com/a/b/releases.atom").mock(
            return_value=Response(200, text=GITHUB_RELEASES_ATOM)
        )
        items = await GithubAdapter().fetch(
            endpoint_or_query="a/b",
            adapter_config={"kind": "repo", "events": ["release"]},
        )

    assert len(items) == 1
    assert items[0].title == "v1.2.0"
    assert items[0].raw_excerpt == "Fixes & improvements"
    assert items[0].url == "https://github.com/a/b/releases/tag/v1.2.0"
    assert items[0].published_at == "2025-12-01T10:00:00Z"


async def test_github_repo_commits_and_issues() -> None:
    with respx.mock(assert_all_called=False) as mock:
        commits_route = mock.get(
            f"{GITHUB_API_URL}/repos/a/b/commits"
        ).mock(
            return_value=Response(
                200,
                json=[
                    {
                        "sha": "abc123",
                        "commit": {
                            "message": "Fix bug\n\nDetails",
                            "author": {"date": "2025-12-02T00:00:00Z"},
                        },
                        "html_url": "https://github.com/a/b/commit/abc123",
                    }
                ],
            )
        )
        issues_route = mock.get(
            f"{GITHUB_API_URL}/repos/a/b/issues"
        ).mock(
            return_value=Response(
                200,
                json=[
                    {
                        "number": 3,
                        "title": "Issue title",
                        "body": "Issue body",
                        "html_url": "https://github.com/a/b/issues/3",
                        "updated_at": "2025-12-02T01:00:00Z",
                    },
                    {
                        "number": 4,
                        "title": "A pull request",
                        "body": "PR body",
                        "pull_request": {"url": "x"},
                    },
                ],
            )
        )
        items = await GithubAdapter().fetch(
            endpoint_or_query="a/b",
            adapter_config={"events": ["commit", "issue"]},
        )

    assert [item.title for item in items] == [
        "Fix bug",
        "Issue title",
    ]
    assert items[0].external_id == "abc123"
    assert items[0].raw_excerpt == "Fix bug Details"
    assert items[1].external_id == "a/b#issue-3"
    assert (
        commits_route.calls[0].request.headers["x-github-api-version"]
        == "2022-11-28"
    )
    assert "authorization" not in commits_route.calls[0].request.headers
    assert issues_route.calls[0].request.url.params["state"] == "all"
    assert issues_route.calls[0].request.url.params["since"]


async def test_github_topic_resolves_latest_releases() -> None:
    with respx.mock(assert_all_called=False) as mock:
        search_route = mock.get(
            f"{GITHUB_API_URL}/search/repositories"
        ).mock(
            return_value=Response(
                200,
                json={
                    "items": [
                        {"full_name": "a/b"},
                        {"full_name": "c/d"},
                    ]
                },
            )
        )
        mock.get("https://github.com/a/b/releases.atom").mock(
            return_value=Response(200, text=GITHUB_RELEASES_ATOM)
        )
        mock.get("https://github.com/c/d/releases.atom").mock(
            return_value=Response(404)
        )
        items = await GithubAdapter().fetch(
            endpoint_or_query="machine-learning",
            adapter_config={"kind": "topic", "events": ["release"]},
        )

    assert len(items) == 1
    assert items[0].url == "https://github.com/a/b/releases/tag/v1.2.0"
    params = search_route.calls[0].request.url.params
    assert params["q"] == "topic:machine-learning"
    assert params["per_page"] == "10"


async def test_github_rate_limit_surfaces_adapter_error() -> None:
    with respx.mock(assert_all_called=False) as mock:
        mock.get(f"{GITHUB_API_URL}/repos/a/b/commits").mock(
            return_value=Response(
                403, headers={"x-ratelimit-remaining": "0"}
            )
        )
        with pytest.raises(AdapterError, match="速率限制"):
            await GithubAdapter().fetch(
                endpoint_or_query="a/b",
                adapter_config={"events": ["commit"]},
            )


async def test_web_monitor_css_extracts_items_and_resolves_links() -> None:
    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://example.com/news").mock(
            return_value=Response(200, text=WEB_HTML)
        )
        items = await WebMonitorAdapter().fetch(
            endpoint_or_query="https://example.com/news",
            adapter_config={
                "format": "css",
                "item_selector": "#news article.card",
                "title_selector": "h2 a",
                "link_selector": "h2 a",
                "content_selector": "p",
                "exclude_keywords": ["hiring"],
            },
        )

    assert [item.title for item in items] == [
        "Agent runtime",
        "Robot ethics",
    ]
    assert items[0].url == "https://example.com/articles/1"
    assert items[0].external_id == "https://example.com/articles/1"
    assert items[0].raw_excerpt == "Robot agents learn."


async def test_web_monitor_rejects_unsafe_links() -> None:
    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://example.com/news").mock(
            return_value=Response(200, text=WEB_HTML)
        )
        items = await WebMonitorAdapter().fetch(
            endpoint_or_query="https://example.com/news",
            adapter_config={
                "item_selector": "#news article.card",
                "title_selector": "h2",
                "link_selector": "h2 a",
                "content_selector": "p",
            },
        )

    assert len(items) == 3
    assert items[1].title == "Hiring notice"
    assert items[1].url is None
    assert items[1].external_id is None


async def test_web_monitor_resolves_links_against_final_url() -> None:
    html = (
        '<html><body><article><h2><a href="articles/1">'
        "Agent runtime</a></h2><p>Robots.</p></article></body></html>"
    )
    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://example.com/news").mock(
            return_value=Response(
                302, headers={"location": "https://example.com/section/"}
            )
        )
        mock.get("https://example.com/section/").mock(
            return_value=Response(200, text=html)
        )
        items = await WebMonitorAdapter().fetch(
            endpoint_or_query="https://example.com/news",
            adapter_config={
                "item_selector": "article",
                "title_selector": "h2 a",
                "link_selector": "h2 a",
                "content_selector": "p",
            },
        )

    assert items[0].url == "https://example.com/section/articles/1"


async def test_web_monitor_xpath_extracts_attribute_links() -> None:
    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://example.com/news").mock(
            return_value=Response(200, text=WEB_HTML)
        )
        items = await WebMonitorAdapter().fetch(
            endpoint_or_query="https://example.com/news",
            adapter_config={
                "format": "xpath",
                "item_selector": "//article",
                "title_selector": ".//h2/a",
                "link_selector": ".//h2/a/@href",
                "content_selector": ".//p",
                "include_keywords": ["robot"],
            },
        )

    assert [item.title for item in items] == [
        "Agent runtime",
        "Robot ethics",
    ]
    assert items[0].external_id == "https://example.com/articles/1"


def test_all_adapter_types_build() -> None:
    for adapter_type in ALL_ADAPTER_TYPES:
        adapter = build_adapter(adapter_type)
        assert adapter.adapter_type == adapter_type


def test_adapter_config_validation_rejects_invalid_inputs() -> None:
    with pytest.raises(InvalidAdapterConfig, match="owner/repo"):
        validate_source(
            "GITHUB_TOPIC",
            "https://github.com/a/b",
            {},
        )
    with pytest.raises(InvalidAdapterConfig, match="release"):
        validate_source(
            "GITHUB_TOPIC",
            "machine-learning",
            {"kind": "topic", "events": ["commit"]},
        )
    with pytest.raises(InvalidAdapterConfig, match="选择器"):
        validate_source(
            "WEB_MONITOR",
            "https://example.com/news",
            {"item_selector": "article["},
        )
    with pytest.raises(InvalidAdapterConfig, match="选择器"):
        validate_source(
            "WEB_MONITOR",
            "https://example.com/news",
            {
                "format": "xpath",
                "item_selector": "//x:article",
            },
        )
    with pytest.raises(InvalidAdapterConfig, match="API URL"):
        validate_source(
            "SEMANTIC_SCHOLAR",
            "https://api.semanticscholar.org/graph/v1/paper/search",
            {},
        )
    with pytest.raises(InvalidAdapterConfig, match="http"):
        validate_source(
            "WEB_MONITOR",
            "not-a-url",
            {"item_selector": "article"},
        )


def test_parse_release_level_classifies_versions() -> None:
    from app.ingestion.release import parse_release_level

    assert parse_release_level("v1.2.3") == "PATCH"
    assert parse_release_level("Release 2.1.0") == "MINOR"
    assert parse_release_level("v3.0.0") == "MAJOR"
    assert parse_release_level("nightly build") is None
    assert parse_release_level(None) is None
