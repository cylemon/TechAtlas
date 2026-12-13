from __future__ import annotations

import hashlib
from dataclasses import dataclass

USER_AGENT = "TechAtlas/0.1 (local research assistant)"


class AdapterError(Exception):
    """A source adapter failed to fetch or parse a channel."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class InvalidAdapterConfig(ValueError):
    """``adapter_config`` does not match the adapter's typed schema."""


class AdapterNotAvailable(ValueError):
    """The adapter exists in the domain model but is not shipped yet."""


@dataclass(frozen=True)
class RawItem:
    title: str
    raw_excerpt: str
    raw_content_hash: str
    external_id: str | None = None
    url: str | None = None
    published_at: str | None = None


def compute_content_hash(title: str, raw_excerpt: str) -> str:
    return hashlib.sha256(
        f"{title}{raw_excerpt}".encode("utf-8")
    ).hexdigest()


class BaseSourceAdapter:
    adapter_type: str = ""

    def __init__(self, timeout_sec: float = 30.0) -> None:
        self._timeout_sec = timeout_sec

    async def fetch(
        self,
        *,
        endpoint_or_query: str,
        adapter_config: dict,
        limit: int | None = None,
    ) -> list[RawItem]:
        raise NotImplementedError
