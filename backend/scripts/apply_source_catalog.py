"""Apply the curated high-signal source catalog to a TechAtlas database.

Usage (from the backend directory):

    uv run python scripts/apply_source_catalog.py --dry-run
    uv run python scripts/apply_source_catalog.py
    uv run python scripts/apply_source_catalog.py --pause-legacy-hn

The script is idempotent: existing sources are matched by
``(adapter_type, endpoint_or_query)`` and are never deleted. Category and
topic fields are only filled when they are still the generic MEDIA default,
unless ``--force`` is passed.

Blockchain vertical feeds and Anthropic Engineering are intentionally not in
the catalog: as of this implementation no stable public RSS/Atom endpoint was
verified for them. Add them here only after checking the feed manually.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from sqlalchemy import select  # noqa: E402

from app.config import DEFAULT_DB_PATH  # noqa: E402
from app.db.session import (  # noqa: E402
    create_engine,
    create_session_factory,
    init_models,
)
from app.db.models import DataSource  # noqa: E402
from app.ingestion.registry import validate_source  # noqa: E402
from app.services.source_registry import ensure_source  # noqa: E402

CATALOG: list[dict] = [
    {
        "name": "Hacker News · 首页高赞",
        "adapter_type": "RSS_ATOM",
        "endpoint_or_query": "https://hnrss.org/frontpage?points=100",
        "source_category": "COMMUNITY",
        "authority_tier": "NORMAL",
        "topics": ["technology", "AI", "startup"],
        "fetch_interval_sec": 3600,
    },
    {
        "name": "arXiv · AI 综合",
        "adapter_type": "ARXIV",
        "endpoint_or_query": "cat:cs.AI",
        "source_category": "ACADEMIC",
        "authority_tier": "PRIMARY",
        "topics": ["AI", "machine learning"],
        "fetch_interval_sec": 21600,
    },
    {
        "name": "arXiv · 智能体与工具使用",
        "adapter_type": "ARXIV",
        "endpoint_or_query": (
            'abs:agent OR abs:"tool use" OR abs:"computer use"'
        ),
        "source_category": "ACADEMIC",
        "authority_tier": "PRIMARY",
        "topics": ["agent", "tool use", "computer use"],
        "fetch_interval_sec": 21600,
    },
    {
        "name": "arXiv · 多智能体与规划",
        "adapter_type": "ARXIV",
        "endpoint_or_query": 'abs:"multi-agent" OR abs:planning',
        "source_category": "ACADEMIC",
        "authority_tier": "PRIMARY",
        "topics": ["multi-agent", "planning"],
        "fetch_interval_sec": 21600,
    },
    {
        "name": "Hugging Face Blog",
        "adapter_type": "RSS_ATOM",
        "endpoint_or_query": "https://huggingface.co/blog/feed.xml",
        "source_category": "OFFICIAL",
        "authority_tier": "PRIMARY",
        "topics": ["open source", "models", "AI"],
        "fetch_interval_sec": 21600,
    },
    {
        "name": "Latent Space",
        "adapter_type": "RSS_ATOM",
        "endpoint_or_query": "https://www.latent.space/feed",
        "source_category": "MEDIA",
        "authority_tier": "NORMAL",
        "topics": ["AI engineering", "agents"],
        "fetch_interval_sec": 21600,
    },
]


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Apply the curated TechAtlas source catalog."
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=DEFAULT_DB_PATH,
        help="SQLite database path.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print planned changes without writing sources.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite category/topics on existing catalog sources.",
    )
    parser.add_argument(
        "--pause-legacy-hn",
        action="store_true",
        help="Pause legacy hnrss.org/newest feeds after adding the new HN source.",
    )
    return parser.parse_args()


async def _run(args: argparse.Namespace) -> int:
    engine = create_engine(args.db)
    await init_models(engine)
    session_factory = create_session_factory(engine)
    created = 0
    updated = 0
    unchanged = 0
    paused = 0
    try:
        async with session_factory() as session:
            for entry in CATALOG:
                endpoint, config = validate_source(
                    entry["adapter_type"],
                    entry["endpoint_or_query"],
                    {},
                )
                existing = (
                    await session.execute(
                        select(DataSource).where(
                            DataSource.adapter_type
                            == entry["adapter_type"],
                            DataSource.endpoint_or_query == endpoint,
                        )
                    )
                ).scalars().first()
                if existing is None:
                    created += 1
                    print(f"[create] {entry['name']} {endpoint}")
                    if args.dry_run:
                        continue
                    await ensure_source(
                        session,
                        actor="USER",
                        name=entry["name"],
                        adapter_type=entry["adapter_type"],
                        endpoint_or_query=endpoint,
                        adapter_config=config,
                        fetch_interval_sec=int(
                            entry["fetch_interval_sec"]
                        ),
                        validation_status="UNVERIFIED",
                        source_category=entry["source_category"],
                        authority_tier=entry["authority_tier"],
                        topics=entry["topics"],
                        reason="应用高信号信源目录。",
                    )
                    continue

                changes: dict = {}
                if args.force or existing.source_category in {
                    "",
                    "MEDIA",
                }:
                    if existing.source_category != entry[
                        "source_category"
                    ]:
                        changes["source_category"] = entry[
                            "source_category"
                        ]
                    if existing.authority_tier != entry[
                        "authority_tier"
                    ]:
                        changes["authority_tier"] = entry[
                            "authority_tier"
                        ]
                if args.force:
                    changes["name"] = entry["name"]
                    changes["topics_json"] = json.dumps(
                        entry["topics"], ensure_ascii=False
                    )
                if not changes:
                    unchanged += 1
                    print(f"[keep]   {existing.name} {endpoint}")
                    continue
                updated += 1
                print(
                    f"[update] {existing.name} {endpoint} "
                    f"{', '.join(changes)}"
                )
                if args.dry_run:
                    continue
                for field, value in changes.items():
                    setattr(existing, field, value)

            if args.pause_legacy_hn:
                legacy = (
                    await session.execute(
                        select(DataSource).where(
                            DataSource.adapter_type == "RSS_ATOM",
                            DataSource.endpoint_or_query.ilike(
                                "%hnrss.org/newest%"
                            ),
                            DataSource.status == "ACTIVE",
                        )
                    )
                ).scalars().all()
                for source in legacy:
                    paused += 1
                    print(f"[pause]  {source.name} {source.endpoint_or_query}")
                    if not args.dry_run:
                        source.status = "PAUSED"

            if not args.dry_run:
                await session.commit()
    finally:
        await engine.dispose()
    mode = "dry-run" if args.dry_run else "applied"
    print(
        f"{mode}: created={created} updated={updated} "
        f"unchanged={unchanged} paused={paused}"
    )
    return 0


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    raise SystemExit(asyncio.run(_run(_parse_args())))


if __name__ == "__main__":
    main()
