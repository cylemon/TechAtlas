"""Helpers for normalizing and accumulating provider token usage."""

from __future__ import annotations

from typing import Any

_TOKEN_KEYS = ("prompt_tokens", "completion_tokens", "total_tokens")


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return max(0, value)
    if isinstance(value, float):
        return max(0, int(value))
    return None


def normalize_usage(
    usage: dict | None,
) -> dict[str, int | None] | None:
    """Return a token-usage dict with stable keys.

    ``None`` means the provider did not report usage at all. A dict may
    still contain ``None`` for individual fields when the provider only
    reports part of the counts.
    """
    if not isinstance(usage, dict):
        return None
    prompt = _as_int(usage.get("prompt_tokens"))
    completion = _as_int(usage.get("completion_tokens"))
    total = _as_int(usage.get("total_tokens"))
    if total is None and (prompt is not None or completion is not None):
        total = (prompt or 0) + (completion or 0)
    if prompt is None and completion is None and total is None:
        return None
    return {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": total,
    }


def merge_usage(
    current: dict | None,
    usage: dict | None,
) -> dict | None:
    """Accumulate one provider usage payload into ``current``."""
    normalized = normalize_usage(usage)
    if normalized is None:
        return current
    if current is None:
        return normalized
    merged = dict(current)
    for key in _TOKEN_KEYS:
        value = normalized.get(key)
        if value is None:
            continue
        merged[key] = int(merged.get(key) or 0) + value
    return merged
