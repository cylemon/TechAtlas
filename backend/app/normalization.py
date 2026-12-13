from __future__ import annotations

import re
import unicodedata

_WHITESPACE_RE = re.compile(r"[\s\r\n\t]+")
# Quotes are removed for evidence anchoring because models often normalise
# them differently from the source text.
_QUOTE_RE = re.compile(r"[“”\"'‘’`]")


def normalize_text(text: str) -> str:
    """Normalise text for evidence substring anchoring.

    Lowercases, collapses whitespace and strips quote characters. The result
    is used only for matching, never displayed.
    """
    normalized = unicodedata.normalize("NFKC", text).casefold().strip()
    normalized = _WHITESPACE_RE.sub(" ", normalized)
    return _QUOTE_RE.sub("", normalized)


def normalize_name(name: str) -> str:
    """Build the per-domain entity dedupe key.

    Lowercases, normalises compatibility characters and removes whitespace
    and punctuation while retaining ``+`` and ``#`` so names such as ``C++``
    and ``C#`` do not collapse into ``C``.
    """
    normalized = unicodedata.normalize("NFKC", name).casefold()
    kept: list[str] = []
    for char in normalized:
        if char.isspace():
            continue
        if char in {"+", "#"}:
            kept.append(char)
            continue
        if unicodedata.category(char).startswith("P"):
            continue
        kept.append(char)
    return "".join(kept)
