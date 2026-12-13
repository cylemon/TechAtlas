"""Deterministic source taxonomy shared by ingestion and source management.

The taxonomy is intentionally code-only: it has no database or network
dependency so migrations, API validation and tests can classify a source
without running the rest of the application.
"""

from __future__ import annotations

from typing import Literal
from urllib.parse import urlsplit

SourceCategory = Literal[
    "OFFICIAL",
    "ACADEMIC",
    "CODE",
    "MEDIA",
    "COMMUNITY",
    "STANDARD",
]
AuthorityTier = Literal["PRIMARY", "NORMAL"]

SOURCE_CATEGORIES: tuple[str, ...] = (
    "OFFICIAL",
    "ACADEMIC",
    "CODE",
    "MEDIA",
    "COMMUNITY",
    "STANDARD",
)
CATEGORY_ORDER = {value: index for index, value in enumerate(SOURCE_CATEGORIES)}
DEFAULT_REQUIRED_CATEGORIES = [
    "OFFICIAL",
    "CODE",
    "MEDIA",
    "COMMUNITY",
]

# Hosts are matched by exact host or dotted suffix. Keep the official list
# explicit: a broad suffix such as ``google`` would classify unrelated sites.
_OFFICIAL_HOSTS = {
    "openai.com",
    "anthropic.com",
    "deepmind.google",
    "blog.google",
    "research.google",
    "ai.google",
    "ai.googleblog.com",
    "ai.meta.com",
    "research.facebook.com",
    "microsoft.com",
    "aws.amazon.com",
    "nvidia.com",
    "nvidia.cn",
    "bair.berkeley.edu",
    "databricks.com",
    "qwenlm.github.io",
    "cloudflare.com",
    "kubernetes.io",
    "tensorflow.org",
    "github.blog",
    "huggingface.co",
    "stability.ai",
    "mistral.ai",
    "cohere.com",
    "x.ai",
    "perplexity.ai",
    "pytorch.org",
    "machinelearning.apple.com",
    "developer.apple.com",
    "developer.nvidia.com",
}

_STANDARD_HOSTS = {
    "w3.org",
    "ietf.org",
    "iso.org",
    "iec.ch",
    "unicode.org",
    "whatwg.org",
    "standards.ieee.org",
}

_ACADEMIC_HOSTS = {
    "arxiv.org",
    "openreview.net",
    "nature.com",
    "science.org",
    "cell.com",
    "acm.org",
    "ieee.org",
    "springer.com",
    "sciencedirect.com",
    "plos.org",
    "biorxiv.org",
    "medrxiv.org",
    "jmlr.org",
    "papers.nips.cc",
    "proceedings.mlr.press",
    "aclweb.org",
}

_CODE_HOSTS = {
    "github.com",
    "gitlab.com",
    "bitbucket.org",
    "pypi.org",
    "npmjs.com",
    "crates.io",
}

_COMMUNITY_HOSTS = {
    "alignmentforum.org",
    "lesswrong.com",
    "hnrss.org",
    "news.ycombinator.com",
    "reddit.com",
    "substack.com",
    "medium.com",
    "dev.to",
    "hashnode.com",
    "simonwillison.net",
    "lilianweng.github.io",
}

_MEDIA_HOSTS = {
    "techcrunch.com",
    "theverge.com",
    "wired.com",
    "arstechnica.com",
    "cnbc.com",
    "technologyreview.com",
    "spectrum.ieee.org",
    "the-decoder.com",
    "marktechpost.com",
    "siliconangle.com",
    "syncedreview.com",
    "sciencedaily.com",
    "infoq.cn",
    "qbitai.com",
    "tmtpost.com",
    "sspai.com",
    "ifanr.com",
    "latent.space",
    "venturebeat.com",
    "reuters.com",
    "bloomberg.com",
    "nytimes.com",
    "wsj.com",
    "ft.com",
}


def _host(endpoint_or_query: str) -> str:
    try:
        parsed = urlsplit(endpoint_or_query.strip())
    except ValueError:
        return ""
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return ""
    return (parsed.hostname or "").casefold().strip(".")


def _host_matches(host: str, candidates: set[str]) -> bool:
    return any(
        host == candidate or host.endswith(f".{candidate}")
        for candidate in candidates
    )


def normalize_categories(values: object) -> list[str]:
    """Return valid categories in the canonical order, without defaults."""
    if not isinstance(values, (list, tuple, set)):
        return []
    seen: set[str] = set()
    for raw in values:
        text = str(raw).strip().upper()
        if text in CATEGORY_ORDER:
            seen.add(text)
    return sorted(seen, key=lambda item: CATEGORY_ORDER[item])


def normalize_required_categories(values: object) -> list[str]:
    """Normalize a required-category list and fall back to the default set."""
    normalized = normalize_categories(values)
    return normalized or list(DEFAULT_REQUIRED_CATEGORIES)


def missing_categories(
    required: list[str], present: set[str] | list[str]
) -> list[str]:
    present_set = {
        str(item).strip().upper()
        for item in present
        if str(item).strip()
    }
    return [
        category
        for category in normalize_categories(required)
        if category not in present_set
    ]


def default_authority_tier(category: str) -> str:
    return (
        "PRIMARY"
        if category in {"OFFICIAL", "ACADEMIC", "STANDARD"}
        else "NORMAL"
    )


def classify_source(
    adapter_type: str,
    endpoint_or_query: str,
    name: str = "",
    adapter_config: dict | None = None,
) -> str:
    """Classify a source into one coverage category.

    Rules are ordered from the most specific signal (adapter type, release
    feed URL) to the broadest (host category, then a textual fallback).
    The function never returns an unknown value: unclassified feeds are
    treated as media, the safest default for a generic RSS subscription.
    """
    adapter = str(adapter_type or "").strip().upper()
    endpoint = str(endpoint_or_query or "").strip()
    lowered_endpoint = endpoint.casefold()
    lowered_name = str(name or "").casefold()
    config = adapter_config if isinstance(adapter_config, dict) else {}

    if adapter in {"ARXIV", "SEMANTIC_SCHOLAR"}:
        return "ACADEMIC"
    if adapter == "GITHUB_TOPIC":
        return "CODE"

    host = _host(endpoint)
    if host:
        if host == "qwenlm.github.io":
            return "OFFICIAL"
        if _host_matches(host, _OFFICIAL_HOSTS):
            return "OFFICIAL"
        if _host_matches(host, _STANDARD_HOSTS):
            return "STANDARD"
        # Media is checked before academic so vertical publications such as
        # spectrum.ieee.org do not inherit the parent society's academic tag.
        if _host_matches(host, _MEDIA_HOSTS):
            return "MEDIA"
        if _host_matches(host, _ACADEMIC_HOSTS):
            return "ACADEMIC"
        if _host_matches(host, _CODE_HOSTS):
            return "CODE"
        if _host_matches(host, _COMMUNITY_HOSTS):
            return "COMMUNITY"
        if host.endswith(".github.io"):
            return "COMMUNITY"

    if "releases.atom" in lowered_endpoint:
        return "CODE"
    if "github.com/" in lowered_endpoint:
        return "CODE"

    if "arxiv" in lowered_name:
        return "ACADEMIC"
    if "release" in lowered_name and (
        "github" in lowered_name or adapter == "RSS_ATOM"
    ):
        return "CODE"
    if "journal" in lowered_name:
        return "ACADEMIC"
    if any(
        marker in lowered_name
        for marker in ("官方", "official", "research blog", "engineering blog")
    ):
        return "OFFICIAL"

    # A GitHub topic source carries its event kind in adapter_config.
    if str(config.get("kind") or "").casefold() == "topic":
        return "CODE"
    return "MEDIA"
