from __future__ import annotations

from app.services.domain_colors import (
    DOMAIN_COLOR_PALETTE,
    pick_domain_color,
)


def test_pick_domain_color_prefers_unused_palette_entries() -> None:
    assert pick_domain_color([], []) in DOMAIN_COLOR_PALETTE

    used = list(DOMAIN_COLOR_PALETTE[:-1])
    assert pick_domain_color(used, []) == DOMAIN_COLOR_PALETTE[-1]


def test_pick_domain_color_falls_back_to_least_used() -> None:
    used = list(DOMAIN_COLOR_PALETTE)
    color = pick_domain_color(used, [DOMAIN_COLOR_PALETTE[0]])
    assert color in DOMAIN_COLOR_PALETTE
