from __future__ import annotations

# Entry kinds that belong to the technology-intelligence reading surface.
TECH_KINDS: tuple[str, ...] = (
    "NEWS",
    "VERIFIED_FACT",
    "CANDIDATE",
)

# Entry kinds that describe internal system/content changes. They are read
# through the observability content-changes view rather than the briefing.
SYSTEM_CHANGE_KINDS: tuple[str, ...] = (
    "PENDING",
    "SYSTEM",
    "AI_INFERRED",
)
