"""GitHub release version classification.

The briefing news scan treats patch releases as low-signal by default. The
level is derived from the version embedded in the release title; there is no
LLM call and no network request.
"""

from __future__ import annotations

import re

_VERSION_RE = re.compile(
    r"(?<![0-9A-Za-z])v?(\d+)\.(\d+)(?:\.(\d+))?(?![0-9A-Za-z])",
    re.IGNORECASE,
)


def parse_release_level(title: str | None) -> str | None:
    """Return MAJOR / MINOR / PATCH for a release title, else ``None``.

    Without the previous version it is impossible to know the true semver
    distance, so this uses the common convention that a non-zero patch
    component is a patch release, a non-zero minor is a minor release and a
    zeroed minor/patch is a major release.
    """
    if not title:
        return None
    match = _VERSION_RE.search(title)
    if match is None:
        return None
    major = int(match.group(1))
    minor = int(match.group(2))
    patch = int(match.group(3) or 0)
    if patch > 0:
        return "PATCH"
    if minor > 0:
        return "MINOR"
    if major > 0:
        return "MAJOR"
    return "MINOR"
