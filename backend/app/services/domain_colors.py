from __future__ import annotations

import random
from collections import Counter

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import CandidateDomainPool, SeedDomain

# Fixed, medium-contrast palette. Every domain gets one color when its
# candidate card is created; promotion copies it to the seed domain so the
# briefing bars and the graph domain switcher keep the same visual identity.
# A fixed palette (instead of arbitrary random hex values) keeps contrast
# predictable and makes collisions easy to avoid.
DOMAIN_COLOR_PALETTE: tuple[str, ...] = (
    "#D9480F",  # orange
    "#C2255C",  # rose
    "#862E9C",  # purple
    "#5F3DC4",  # indigo
    "#1C7ED6",  # blue
    "#1098AD",  # cyan
    "#087F5B",  # teal green
    "#5C940D",  # olive
    "#E67700",  # amber
    "#A61E4D",  # wine
    "#495057",  # slate
    "#2B8A3E",  # green
)

_PALETTE_SET = set(DOMAIN_COLOR_PALETTE)


def normalize_domain_color(value: object) -> str | None:
    """Return a palette color or ``None`` for unknown/legacy values."""

    if not isinstance(value, str):
        return None
    color = value.strip().upper()
    return color if color in _PALETTE_SET else None


def pick_domain_color(
    used_seed_colors: list[str | None],
    used_candidate_colors: list[str | None],
) -> str:
    """Pick an unused palette color; fall back to the least used one."""

    counts: Counter[str] = Counter()
    for color in [*used_seed_colors, *used_candidate_colors]:
        normalized = normalize_domain_color(color)
        if normalized is not None:
            counts[normalized] += 1

    unused = [
        color
        for color in DOMAIN_COLOR_PALETTE
        if counts.get(color, 0) == 0
    ]
    if unused:
        return random.choice(unused)

    least_used = min(
        counts.get(color, 0) for color in DOMAIN_COLOR_PALETTE
    )
    candidates = [
        color
        for color in DOMAIN_COLOR_PALETTE
        if counts.get(color, 0) == least_used
    ]
    return random.choice(candidates)


async def pick_available_domain_color(session: AsyncSession) -> str:
    """Pick a domain color using the current database assignments."""

    used_seed = list(
        (
            await session.scalars(
                select(SeedDomain.accent_color).where(
                    SeedDomain.accent_color.is_not(None)
                )
            )
        ).all()
    )
    used_candidates = list(
        (
            await session.scalars(
                select(CandidateDomainPool.accent_color).where(
                    CandidateDomainPool.accent_color.is_not(None)
                )
            )
        ).all()
    )
    return pick_domain_color(used_seed, used_candidates)
