from __future__ import annotations

import json

from sqlalchemy import func, select

from app.db.base import utcnow
from app.db.models import (
    BriefingEntry,
    DataSource,
    DomainSource,
    IngestionJob,
    SeedDomain,
    SourceDomainProcessing,
    SourceDomainRoute,
    SourceDomainStats,
)
from app.ingestion.base import RawItem, compute_content_hash


def _raw_item(index: int, *, title: str | None = None) -> RawItem:
    text = title or f"Agent framework release {index}"
    excerpt = f"Tool use update {index}"
    return RawItem(
        title=text,
        raw_excerpt=excerpt,
        raw_content_hash=compute_content_hash(text, excerpt),
        external_id=f"pool-{index}",
        url=f"https://example.com/pool/{index}",
    )


async def _seed_domain(app, domain_id: str = "dom_pool") -> None:
    async with app.state.session_factory() as session:
        session.add(
            SeedDomain(
                id=domain_id,
                name="AI Agent",
                keywords_json=json.dumps(["agent", "tool use"]),
                is_active=True,
            )
        )
        await session.commit()


async def _seed_pool_source(
    app,
    *,
    source_id: str = "ds_pool",
    validation_status: str = "VALID",
) -> None:
    async with app.state.session_factory() as session:
        session.add(
            DataSource(
                id=source_id,
                name="Pool Feed",
                adapter_type="RSS_ATOM",
                endpoint_or_query="https://example.com/pool.xml",
                adapter_config_json="{}",
                source_category="MEDIA",
                validation_status=validation_status,
                status="ACTIVE",
            )
        )
        await session.commit()


async def _ingest(app, source_id: str, items: list[RawItem]) -> None:
    async with app.state.session_factory() as session:
        job = IngestionJob(
            id=f"job_{source_id}_{len(items)}_{utcnow().timestamp()}",
            data_source_id=source_id,
            trigger_source="SCHEDULER",
            status="RUNNING",
        )
        session.add(job)
        await session.commit()
        job_id = job.id
    await app.state.data_source_service._ingest(
        job_id, "RSS_ATOM", items
    )


async def _count(app, model) -> int:
    async with app.state.session_factory() as session:
        return int(
            await session.scalar(
                select(func.count()).select_from(model)
            )
            or 0
        )


async def test_pool_jobs_include_unbound_valid_sources(
    client, app
) -> None:
    app.state.settings.source_pool_enabled = True
    app.state.settings.source_pool_fetch_all_active = True
    await _seed_pool_source(app)

    created = await app.state.data_source_service._create_due_jobs()

    assert len(created) == 1
    assert await _count(app, IngestionJob) == 1


async def test_pool_fetch_requires_enabled_switch(client, app) -> None:
    await _seed_pool_source(app)

    created = await app.state.data_source_service._create_due_jobs()

    assert created == []


async def test_pool_jobs_skip_invalid_unbound_sources(
    client, app
) -> None:
    app.state.settings.source_pool_enabled = True
    app.state.settings.source_pool_fetch_all_active = True
    await _seed_pool_source(app, validation_status="UNVERIFIED")

    created = await app.state.data_source_service._create_due_jobs()

    assert created == []


async def test_shadow_mode_records_baseline_then_routes(
    client, app
) -> None:
    app.state.settings.source_pool_enabled = True
    app.state.settings.source_pool_shadow_mode = True
    await _seed_domain(app)
    await _seed_pool_source(app)

    await _ingest(app, "ds_pool", [_raw_item(1), _raw_item(2)])
    async with app.state.session_factory() as session:
        routes = (
            await session.execute(select(SourceDomainRoute))
        ).scalars().all()
        assert len(routes) == 2
        assert {route.route_origin for route in routes} == {
            "BASELINE"
        }
        assert all(route.selected is False for route in routes)
    assert await _count(app, SourceDomainProcessing) == 0

    await _ingest(app, "ds_pool", [_raw_item(1), _raw_item(3)])
    async with app.state.session_factory() as session:
        routes = (
            await session.execute(
                select(SourceDomainRoute).order_by(
                    SourceDomainRoute.created_at,
                    SourceDomainRoute.id,
                )
            )
        ).scalars().all()
        assert len(routes) == 3
        pool_routes = [
            route for route in routes if route.route_origin == "POOL"
        ]
        assert len(pool_routes) == 1
        assert pool_routes[0].selected is False
        assert pool_routes[0].score >= 0.35
    assert await _count(app, SourceDomainProcessing) == 0
    assert await _count(app, BriefingEntry) == 0


async def test_live_mode_creates_processing_and_respects_daily_quota(
    client, app
) -> None:
    app.state.settings.source_pool_enabled = True
    app.state.settings.source_pool_shadow_mode = False
    app.state.settings.source_pool_max_candidates_per_domain_per_day = 1
    await _seed_domain(app)
    await _seed_pool_source(app)

    await _ingest(app, "ds_pool", [_raw_item(1)])
    await _ingest(app, "ds_pool", [_raw_item(2), _raw_item(3)])

    async with app.state.session_factory() as session:
        routes = (
            await session.execute(
                select(SourceDomainRoute).where(
                    SourceDomainRoute.route_origin == "POOL"
                )
            )
        ).scalars().all()
        assert len(routes) == 1
        assert routes[0].selected is True

        processing = (
            await session.execute(select(SourceDomainProcessing))
        ).scalars().all()
        assert len(processing) == 1
        assert processing[0].route_origin == "POOL"

        stats = await session.get(
            SourceDomainStats, ("dom_pool", "ds_pool")
        )
        assert stats is not None
        assert stats.routed_count == 1

    assert await _count(app, BriefingEntry) == 1


async def test_pool_route_skips_rejected_domain(client, app) -> None:
    app.state.settings.source_pool_enabled = True
    app.state.settings.source_pool_shadow_mode = False
    await _seed_domain(app)
    await _seed_pool_source(app)
    async with app.state.session_factory() as session:
        domain = await session.get(SeedDomain, "dom_pool")
        assert domain is not None
        domain.source_rejections_json = json.dumps(["ds_pool"])
        await session.commit()

    await _ingest(app, "ds_pool", [_raw_item(1)])

    assert await _count(app, SourceDomainRoute) == 0
    assert await _count(app, SourceDomainProcessing) == 0


async def test_bound_source_is_not_routed_by_pool(client, app) -> None:
    app.state.settings.source_pool_enabled = True
    app.state.settings.source_pool_shadow_mode = False
    await _seed_domain(app)
    await _seed_pool_source(app)
    async with app.state.session_factory() as session:
        session.add(
            DomainSource(
                domain_id="dom_pool",
                data_source_id="ds_pool",
                baseline_completed_at=utcnow(),
            )
        )
        await session.commit()

    await _ingest(app, "ds_pool", [_raw_item(1)])

    assert await _count(app, SourceDomainRoute) == 0
    assert await _count(app, SourceDomainProcessing) == 1
