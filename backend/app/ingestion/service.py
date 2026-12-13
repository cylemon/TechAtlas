from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.db.base import utcnow
from app.db.models import (
    DataSource,
    DomainSource,
    IngestionJob,
    SeedDomain,
    Source,
    SourceBindingEvent,
    SourceDomainProcessing,
    SourceMention,
)
from app.errors import ConflictError, NotFoundError, ValidationError
from app.ingestion.base import (
    AdapterError,
    AdapterNotAvailable,
    InvalidAdapterConfig,
    RawItem,
    compute_content_hash,
)
from app.ingestion.registry import build_adapter, validate_source
from app.ingestion.release import parse_release_level
from app.ingestion.text import parse_utc_datetime
from app.schemas.data_sources import DataSourceCreate, DataSourceUpdate
from app.services.briefing_entries import BriefingEntryService
from app.services.source_registry import write_binding_event
from app.services.source_routing import (
    RouteRecord,
    SourceRoutingService,
)
from app.source_categories import (
    classify_source,
    default_authority_tier,
)

logger = logging.getLogger("techatlas.ingestion")

_ACTIVE_JOB_STATUSES = ("PENDING", "RUNNING")
_TERMINAL_JOB_STATUSES = ("COMPLETED", "FAILED", "CANCELLED")

# Error codes follow the existing numeric envelope convention while the
# symbolic names mirror the API contract.
SOURCE_NOT_FOUND = 40401
JOB_NOT_FOUND = 40402
SOURCE_BUSY = 40901
DUPLICATE_CHANNEL = 40902
ADAPTER_NOT_AVAILABLE = 42201
INVALID_ADAPTER_CONFIG = 42202
SOURCE_PAUSED = 40904


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _iso_utc(value: datetime | None) -> str | None:
    if value is None:
        return None
    return (
        value.replace(tzinfo=UTC)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _json_dict(value: str | None) -> dict:
    if not value:
        return {}
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _json_list(value: str | None) -> list:
    if not value:
        return []
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return []
    return parsed if isinstance(parsed, list) else []


def _retry_delay_sec(source: DataSource) -> int:
    if source.consecutive_failures <= 0:
        return source.fetch_interval_sec
    exponent = min(source.consecutive_failures, 10)
    backoff = 300 * (2 ** (exponent - 1))
    return min(source.fetch_interval_sec, backoff)


def _is_release_source(data_source: DataSource) -> bool:
    return (
        data_source.adapter_type == "GITHUB_TOPIC"
        or "releases.atom"
        in data_source.endpoint_or_query.casefold()
    )


def _is_due(source: DataSource, now: datetime) -> bool:
    if source.last_attempt_at is None:
        return True
    delay = timedelta(seconds=_retry_delay_sec(source))
    return now - source.last_attempt_at >= delay


def _schedule_reason(
    status: str,
    active_bound_domain_count: int,
    *,
    pool_fetch_all_active: bool = False,
) -> str:
    if status == "PAUSED":
        return "PAUSED"
    if active_bound_domain_count <= 0:
        return (
            "POOL_ONLY"
            if pool_fetch_all_active
            else "NO_ACTIVE_DOMAIN"
        )
    return "SCHEDULED"


class DataSourceService:
    """Global data-source lifecycle, scheduled ingestion jobs and status."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings
        self._tasks: set[asyncio.Task[None]] = set()
        self._running_jobs: set[str] = set()
        self._briefing = BriefingEntryService(
            session_factory,
            None,  # NEWS/SYSTEM templates do not call the model
            settings,
        )
        self._routing = SourceRoutingService(settings)

    # ------------------------------------------------------------- queries
    async def list_sources(self) -> dict:
        async with self._session_factory() as session:
            sources = (
                (
                    await session.execute(
                        select(DataSource).order_by(
                            DataSource.created_at, DataSource.id
                        )
                    )
                )
                .scalars()
                .all()
            )
            return {"items": await self._decorate(session, list(sources))}

    async def get_source(self, source_id: str) -> dict:
        async with self._session_factory() as session:
            source = await session.get(DataSource, source_id)
            if source is None:
                raise NotFoundError(
                    "数据信源不存在。", code=SOURCE_NOT_FOUND
                )
            items = await self._decorate(session, [source])
        return items[0]

    async def list_binding_events(
        self,
        source_id: str,
        *,
        domain_id: str | None = None,
        limit: int = 50,
    ) -> dict:
        async with self._session_factory() as session:
            source = await session.get(DataSource, source_id)
            if source is None:
                raise NotFoundError(
                    "数据信源不存在。", code=SOURCE_NOT_FOUND
                )
            query = select(SourceBindingEvent).where(
                SourceBindingEvent.data_source_id == source_id
            )
            if domain_id:
                query = query.where(
                    SourceBindingEvent.domain_id == domain_id
                )
            events = (
                (
                    await session.execute(
                        query.order_by(
                            SourceBindingEvent.created_at.desc(),
                            SourceBindingEvent.id.desc(),
                        ).limit(max(1, min(200, limit)))
                    )
                )
                .scalars()
                .all()
            )
        return {
            "items": [
                {
                    "id": event.id,
                    "domain_id": event.domain_id,
                    "candidate_id": event.candidate_id,
                    "data_source_id": event.data_source_id,
                    "source_name": source.name,
                    "action": event.action,
                    "actor": event.actor,
                    "reason": event.reason,
                    "created_at": _iso_utc(event.created_at),
                }
                for event in events
            ]
        }

    async def get_job(self, job_id: str) -> dict:
        async with self._session_factory() as session:
            job = await session.get(IngestionJob, job_id)
            if job is None:
                raise NotFoundError(
                    "抓取任务不存在。", code=JOB_NOT_FOUND
                )
            return self._job_out(job)

    async def create_manual_job(
        self,
        source_id: str,
        *,
        refresh_domain_id: str | None = None,
    ) -> dict:
        """Create or reuse a manual ingestion job.

        Domain-scoped jobs carry ``refresh_domain_id`` so ingestion bypasses
        the subscription baseline and only dispatches to that domain.
        """
        async with self._session_factory() as session:
            source = await session.get(DataSource, source_id)
            if source is None:
                raise NotFoundError(
                    "数据信源不存在。", code=SOURCE_NOT_FOUND
                )
            if source.status != "ACTIVE":
                raise ConflictError(
                    "信源已暂停，启用后才能抓取。",
                    code=SOURCE_PAUSED,
                )
            if refresh_domain_id is not None:
                domain = await session.get(
                    SeedDomain, refresh_domain_id
                )
                if domain is None or not domain.is_active:
                    raise ConflictError(
                        "领域不存在或已停用，无法采集。",
                        code=SOURCE_PAUSED,
                    )
                subscription = await session.get(
                    DomainSource, (refresh_domain_id, source_id)
                )
                if subscription is None:
                    raise ValidationError(
                        "领域未订阅该信源。",
                        code=INVALID_CHANNEL_IDS,
                    )
            active = await self._active_job(session, source_id)
            if active is not None:
                return self._job_out(active)
            job = IngestionJob(
                id=_new_id("job"),
                data_source_id=source_id,
                refresh_domain_id=refresh_domain_id,
                trigger_source="MANUAL",
                status="PENDING",
            )
            session.add(job)
            try:
                await session.commit()
            except IntegrityError:
                await session.rollback()
                active = await self._active_job(session, source_id)
                if active is not None:
                    return self._job_out(active)
                raise
            job_id = job.id
        return await self.get_job(job_id)

    async def run_job_now(
        self,
        job_id: str,
        *,
        wait_timeout_sec: float = 120.0,
    ) -> dict:
        """Run a queued job immediately, or wait for the scheduler's run.

        The scheduler may already own the row; polling keeps both drivers
        from executing the same fetch twice.
        """
        job = await self.get_job(job_id)
        if job["status"] not in _ACTIVE_JOB_STATUSES:
            return job
        await self._run_job_tracked(job_id)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + max(1.0, wait_timeout_sec)
        while True:
            job = await self.get_job(job_id)
            if job["status"] not in _ACTIVE_JOB_STATUSES:
                return job
            if loop.time() >= deadline:
                return job
            await asyncio.sleep(0.25)

    # -------------------------------------------------------------- writes
    async def create_source(self, payload: DataSourceCreate) -> dict:
        endpoint, config = self._validate_source(
            payload.adapter_type,
            payload.endpoint_or_query,
            payload.adapter_config,
        )
        category = payload.source_category or classify_source(
            payload.adapter_type,
            endpoint,
            payload.name,
            config,
        )
        authority = (
            payload.authority_tier
            or default_authority_tier(category)
        )
        source = DataSource(
            id=_new_id("ds"),
            name=payload.name,
            adapter_type=payload.adapter_type,
            endpoint_or_query=endpoint,
            adapter_config_json=json.dumps(config, ensure_ascii=False),
            source_category=category,
            authority_tier=authority,
            topics_json=json.dumps(
                payload.topics or [], ensure_ascii=False
            ),
            fetch_interval_sec=payload.fetch_interval_sec,
            status=payload.status,
        )
        async with self._session_factory() as session:
            duplicate = await session.scalar(
                select(DataSource.id).where(
                    DataSource.adapter_type == payload.adapter_type,
                    DataSource.endpoint_or_query == endpoint,
                )
            )
            if duplicate is not None:
                raise self._duplicate_error()
            session.add(source)
            await write_binding_event(
                session,
                action="CREATE",
                actor="USER",
                reason="用户在系统设置中创建数据信源。",
                data_source_id=source.id,
            )
            try:
                await session.commit()
            except IntegrityError as exc:
                await session.rollback()
                raise self._duplicate_error() from exc
        return await self.get_source(source.id)

    async def update_source(
        self,
        source_id: str,
        payload: DataSourceUpdate,
    ) -> dict:
        provided = payload.model_fields_set
        async with self._session_factory() as session:
            source = await session.get(DataSource, source_id)
            if source is None:
                raise NotFoundError(
                    "数据信源不存在。", code=SOURCE_NOT_FOUND
                )
            active_job = await self._active_job(session, source_id)
            current_config = _json_dict(source.adapter_config_json)
            try:
                _, normalized_current = self._validate_source(
                    source.adapter_type,
                    source.endpoint_or_query,
                    current_config,
                )
            except ValidationError:
                # Preserve legacy/corrupt configs so name-only edits work.
                normalized_current = dict(current_config)

            endpoint_provided = (
                "endpoint_or_query" in provided
                and payload.endpoint_or_query is not None
            )
            config_provided = "adapter_config" in provided
            effective_endpoint = source.endpoint_or_query
            effective_config = normalized_current
            if endpoint_provided:
                effective_endpoint = payload.endpoint_or_query or ""
            if config_provided:
                raw_config = payload.adapter_config or {}
            else:
                raw_config = normalized_current
            if endpoint_provided or config_provided:
                effective_endpoint, effective_config = self._validate_source(
                    source.adapter_type,
                    effective_endpoint,
                    raw_config,
                )

            endpoint_changed = (
                effective_endpoint != source.endpoint_or_query
            )
            config_changed = effective_config != normalized_current
            freq_changed = (
                "fetch_interval_sec" in provided
                and payload.fetch_interval_sec is not None
                and payload.fetch_interval_sec
                != source.fetch_interval_sec
            )
            if active_job is not None and (
                endpoint_changed or config_changed or freq_changed
            ):
                raise self._busy_error()

            if endpoint_changed or endpoint_provided:
                duplicate = await session.scalar(
                    select(DataSource.id).where(
                        DataSource.adapter_type == source.adapter_type,
                        DataSource.endpoint_or_query == effective_endpoint,
                        DataSource.id != source.id,
                    )
                )
                if duplicate is not None:
                    raise self._duplicate_error()

            if "name" in provided and payload.name is not None:
                source.name = payload.name
            if "status" in provided and payload.status is not None:
                source.status = payload.status
            if (
                "source_category" in provided
                and payload.source_category is not None
            ):
                source.source_category = payload.source_category
                if (
                    "authority_tier" not in provided
                    or payload.authority_tier is None
                ):
                    source.authority_tier = default_authority_tier(
                        payload.source_category
                    )
            if (
                "authority_tier" in provided
                and payload.authority_tier is not None
            ):
                source.authority_tier = payload.authority_tier
            if "topics" in provided:
                source.topics_json = json.dumps(
                    payload.topics or [], ensure_ascii=False
                )
            if freq_changed and payload.fetch_interval_sec is not None:
                source.fetch_interval_sec = payload.fetch_interval_sec
            if endpoint_provided or config_provided:
                source.endpoint_or_query = effective_endpoint
                source.adapter_config_json = json.dumps(
                    effective_config, ensure_ascii=False
                )
            if endpoint_changed or config_changed:
                source.last_attempt_at = None
                source.last_error = None
                source.consecutive_failures = 0
                source.consecutive_empty_fetches = 0
            if provided:
                # A user edit takes ownership away from the source-management
                # workflow; auto audit must not silently overwrite the new
                # settings.
                source.auto_managed = False
                # Editing a retired source is an explicit user revival.
                if source.retired_at is not None:
                    source.retired_at = None
                    source.retire_reason = None

            try:
                await session.commit()
            except IntegrityError as exc:
                await session.rollback()
                raise self._duplicate_error() from exc
        return await self.get_source(source_id)

    async def delete_source(self, source_id: str) -> dict:
        async with self._session_factory() as session:
            source = await session.get(DataSource, source_id)
            if source is None:
                raise NotFoundError(
                    "数据信源不存在。", code=SOURCE_NOT_FOUND
                )
            if await self._active_job(session, source_id) is not None:
                raise self._busy_error()
            subscription_count = await session.scalar(
                select(func.count())
                .select_from(DomainSource)
                .where(DomainSource.data_source_id == source_id)
            )
            await session.execute(
                update(Source)
                .where(Source.channel_id == source_id)
                .values(channel_id=None)
            )
            await session.execute(
                delete(DomainSource).where(
                    DomainSource.data_source_id == source_id
                )
            )
            await session.execute(
                delete(IngestionJob).where(
                    IngestionJob.data_source_id == source_id
                )
            )
            await session.delete(source)
            await session.commit()
        return {
            "deleted_subscription_count": int(subscription_count or 0)
        }

    # ------------------------------------------------------ job execution
    async def _run_job_tracked(self, job_id: str) -> None:
        if job_id in self._running_jobs:
            return
        self._running_jobs.add(job_id)
        try:
            await self._execute_job(job_id)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("抓取任务 %s 执行失败", job_id)
            await self._fail_job(job_id, "抓取任务内部错误。")
        finally:
            self._running_jobs.discard(job_id)

    async def _execute_job(self, job_id: str) -> None:
        now = utcnow()
        async with self._session_factory() as session:
            job = await session.get(IngestionJob, job_id)
            if job is None or job.status != "PENDING":
                return
            job.status = "RUNNING"
            job.started_at = now
            source = await session.get(DataSource, job.data_source_id)
            if source is None:
                job.status = "FAILED"
                job.error_message = "数据信源已删除。"
                job.finished_at = utcnow()
                await session.commit()
                return
            source.last_attempt_at = now
            adapter_type = source.adapter_type
            endpoint = source.endpoint_or_query
            config = _json_dict(source.adapter_config_json)
            await session.commit()

        try:
            adapter = build_adapter(
                adapter_type,
                self._settings.source_fetch_timeout_sec,
            )
            raw_items = await adapter.fetch(
                endpoint_or_query=endpoint,
                adapter_config=config,
            )
        except (AdapterNotAvailable, InvalidAdapterConfig) as exc:
            await self._fail_job(job_id, str(exc))
            return
        except AdapterError as exc:
            await self._fail_job(job_id, exc.message)
            return
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("数据信源 %s 抓取失败", adapter_type)
            await self._fail_job(job_id, "抓取失败，请稍后重试。")
            return

        try:
            await self._ingest(job_id, adapter_type, raw_items)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("抓取任务 %s 入库失败", job_id)
            await self._fail_job(job_id, "抓取结果入库失败。")

    async def _ingest(
        self,
        job_id: str,
        source_kind: str,
        raw_items: list[RawItem],
    ) -> None:
        now = utcnow()
        async with self._session_factory() as session:
            job = await session.get(IngestionJob, job_id)
            if job is None or job.status != "RUNNING":
                return
            source = await session.get(DataSource, job.data_source_id)
            if source is None:
                job.status = "FAILED"
                job.error_message = "数据信源已删除。"
                job.finished_at = utcnow()
                await session.commit()
                return

            refresh_domain_id = job.refresh_domain_id
            if refresh_domain_id is not None:
                domain = await session.get(SeedDomain, refresh_domain_id)
                if domain is None or not domain.is_active:
                    job.status = "FAILED"
                    job.error_message = "领域不存在或已停用。"
                    job.finished_at = utcnow()
                    await session.commit()
                    return
                subscription = await session.get(
                    DomainSource, (refresh_domain_id, source.id)
                )
                if subscription is None:
                    job.status = "FAILED"
                    job.error_message = "领域未订阅该信源。"
                    job.finished_at = utcnow()
                    await session.commit()
                    return
                subscriptions = [subscription]
                dispatch_budget = max(
                    0,
                    int(
                        self._settings
                        .domain_refresh_items_per_source
                    ),
                )
            else:
                subscriptions = (
                    await session.execute(
                        select(DomainSource)
                        .join(
                            SeedDomain,
                            SeedDomain.id == DomainSource.domain_id,
                        )
                        .where(
                            DomainSource.data_source_id == source.id,
                            SeedDomain.is_active.is_(True),
                        )
                    )
                ).scalars().all()
                dispatch_budget = None

            new_source_count = 0
            dispatched_count = 0
            seen_items: set[tuple] = set()
            seen_pairs: set[tuple[str, str]] = set()
            pool_mode = (
                refresh_domain_id is None
                and not subscriptions
                and self._settings.source_pool_enabled
            )
            routing_records: list[RouteRecord] = []
            pool_domains: list[SeedDomain] = []
            if pool_mode:
                pool_domains = (
                    (
                        await session.execute(
                            select(SeedDomain)
                            .where(SeedDomain.is_active.is_(True))
                            .order_by(SeedDomain.id)
                        )
                    )
                    .scalars()
                    .all()
                )

            for item in raw_items:
                identity = (
                    item.external_id,
                    item.url,
                    item.raw_content_hash,
                )
                if identity in seen_items:
                    continue
                seen_items.add(identity)

                record, created, content_changed = (
                    await self._upsert_source(
                        session, source, source_kind, item, now
                    )
                )
                if created:
                    new_source_count += 1
                if pool_mode:
                    routing_records.append(
                        RouteRecord(
                            record=record,
                            created=created,
                            content_changed=content_changed,
                        )
                    )

                for subscription in subscriptions:
                    # Scheduled fetches keep the subscription baseline rule:
                    # the first successful fetch records the current window
                    # without treating historical entries as new work.
                    # On-demand domain refresh deliberately bypasses the
                    # baseline so the existing window can seed an empty
                    # domain graph. It still skips rows already judged.
                    if refresh_domain_id is None:
                        if subscription.baseline_completed_at is None:
                            continue
                        if not created and not content_changed:
                            continue

                    domain_id = subscription.domain_id
                    pair = (record.id, domain_id)
                    if pair in seen_pairs:
                        continue
                    seen_pairs.add(pair)
                    processing = await session.get(
                        SourceDomainProcessing, pair
                    )
                    if processing is None:
                        if (
                            dispatch_budget is not None
                            and dispatch_budget <= 0
                        ):
                            continue
                        session.add(
                            SourceDomainProcessing(
                                evidence_source_id=record.id,
                                domain_id=domain_id,
                                status="PENDING",
                                attempts=0,
                                route_origin=(
                                    "MANUAL_REFRESH"
                                    if refresh_domain_id is not None
                                    else "BINDING"
                                ),
                            )
                        )
                        if dispatch_budget is not None:
                            dispatch_budget -= 1
                        dispatched_count += 1
                        await self._record_briefing_news(
                            session,
                            domain_id=domain_id,
                            record=record,
                            data_source=source,
                            occurred_at=record.fetched_at or now,
                        )
                    elif content_changed:
                        if (
                            dispatch_budget is not None
                            and dispatch_budget <= 0
                        ):
                            continue
                        needs_reset = (
                            processing.status != "PENDING"
                            or processing.attempts > 0
                            or processing.last_error is not None
                            or processing.next_retry_at is not None
                        )
                        if needs_reset:
                            processing.status = "PENDING"
                            processing.attempts = 0
                            processing.last_error = None
                            processing.next_retry_at = None
                            processing.updated_at = now
                            if dispatch_budget is not None:
                                dispatch_budget -= 1
                            dispatched_count += 1
                            await self._record_briefing_news(
                                session,
                                domain_id=domain_id,
                                record=record,
                                data_source=source,
                                occurred_at=record.fetched_at or now,
                            )

            # Establish the baseline only after the whole response has been
            # upserted, so no item from this first window slips through.
            for subscription in subscriptions:
                if subscription.baseline_completed_at is None:
                    subscription.baseline_completed_at = now

            if pool_mode and routing_records:

                async def _append_pool_news(
                    domain_id: str, record: Source
                ) -> None:
                    await self._record_briefing_news(
                        session,
                        domain_id=domain_id,
                        record=record,
                        data_source=source,
                        occurred_at=record.fetched_at or now,
                    )

                await self._routing.route_batch(
                    session,
                    records=routing_records,
                    data_source=source,
                    domains=pool_domains,
                    now=now,
                    append_news=_append_pool_news,
                )

            finished_at = utcnow()
            job.status = "COMPLETED"
            job.raw_item_count = len(raw_items)
            job.new_source_count = new_source_count
            job.dispatched_count = dispatched_count
            job.error_message = None
            job.finished_at = finished_at
            source.last_fetched_at = finished_at
            source.last_error = None
            source.consecutive_failures = 0
            source.consecutive_empty_fetches = (
                0
                if raw_items
                else int(source.consecutive_empty_fetches or 0) + 1
            )
            await session.commit()

    async def _record_briefing_news(
        self,
        session: AsyncSession,
        *,
        domain_id: str,
        record: Source,
        data_source: DataSource,
        occurred_at,
    ) -> None:
        domain = await session.get(SeedDomain, domain_id)
        if domain is None:
            return
        try:
            async with session.begin_nested():
                await self._briefing.append_news(
                    session,
                    domain=domain,
                    source=record,
                    data_source=data_source,
                    occurred_at=occurred_at,
                )
        except Exception:  # noqa: BLE001 - ingestion must stay durable
            logger.exception(
                "写入简报资讯条目失败 domain=%s source=%s",
                domain_id,
                record.id,
            )

    async def _fail_job(self, job_id: str, message: str) -> None:
        safe_message = (message.strip() or "抓取失败。")[:500]
        try:
            async with self._session_factory() as session:
                job = await session.get(IngestionJob, job_id)
                if job is None or job.status in _TERMINAL_JOB_STATUSES:
                    return
                job.status = "FAILED"
                job.error_message = safe_message
                job.finished_at = utcnow()
                source = await session.get(
                    DataSource, job.data_source_id
                )
                if source is not None:
                    source.last_error = safe_message
                    source.consecutive_failures = (
                        source.consecutive_failures + 1
                    )
                await session.commit()
        except Exception:
            logger.exception("刷新抓取任务失败状态时出错")

    async def _upsert_source(
        self,
        session: AsyncSession,
        data_source: DataSource,
        source_kind: str,
        item: RawItem,
        now: datetime,
    ) -> tuple[Source, bool, bool]:
        external_id = (item.external_id or "").strip() or None
        url = (item.url or "").strip() or None
        content_hash = item.raw_content_hash or compute_content_hash(
            item.title, item.raw_excerpt
        )
        published_at = parse_utc_datetime(item.published_at)
        release_level = (
            parse_release_level(item.title)
            if _is_release_source(data_source)
            else None
        )

        existing = await self._find_existing_source(
            session, source_kind, external_id, url, content_hash
        )
        if existing is not None:
            await self._record_source_mention(
                session, existing.id, data_source.id, now
            )
            existing.fetched_at = now
            if existing.channel_id is None:
                existing.channel_id = data_source.id
            if existing.raw_content_hash == content_hash:
                if not existing.raw_excerpt and item.raw_excerpt:
                    existing.raw_excerpt = item.raw_excerpt
                    existing.retention_state = "ACTIVE"
                    existing.excerpt_purged_at = None
                return existing, False, False

            conflict = await session.scalar(
                select(Source.id)
                .where(
                    Source.source_kind == source_kind,
                    Source.raw_content_hash == content_hash,
                    Source.id != existing.id,
                )
                .limit(1)
            )
            if conflict is not None:
                logger.warning(
                    "内容哈希冲突：信源 %s 的条目与已存在记录 %s 重复，"
                    "仅刷新 %s 的抓取时间。",
                    data_source.id,
                    conflict,
                    existing.id,
                )
                return existing, False, False

            existing.title = item.title
            existing.url = url
            existing.published_at = published_at
            existing.release_level = release_level
            existing.raw_excerpt = item.raw_excerpt
            existing.retention_state = "ACTIVE"
            existing.excerpt_purged_at = None
            existing.raw_content_hash = content_hash
            return existing, False, True

        record = Source(
            id=_new_id("src"),
            channel_id=data_source.id,
            source_kind=source_kind,
            external_id=external_id,
            title=item.title,
            url=url,
            published_at=published_at,
            release_level=release_level,
            raw_content_hash=content_hash,
            raw_excerpt=item.raw_excerpt,
            fetched_at=now,
        )
        session.add(record)
        await session.flush()
        await self._record_source_mention(
            session, record.id, data_source.id, now
        )
        return record, True, False

    async def _record_source_mention(
        self,
        session: AsyncSession,
        source_id: str,
        data_source_id: str,
        now: datetime,
    ) -> None:
        statement = (
            sqlite_insert(SourceMention)
            .values(
                source_id=source_id,
                data_source_id=data_source_id,
                first_seen_at=now,
                last_seen_at=now,
            )
            .on_conflict_do_update(
                index_elements=["source_id", "data_source_id"],
                set_={"last_seen_at": now},
            )
        )
        await session.execute(statement)

    async def _find_existing_source(
        self,
        session: AsyncSession,
        source_kind: str,
        external_id: str | None,
        url: str | None,
        content_hash: str,
    ) -> Source | None:
        if external_id:
            found = await session.scalar(
                select(Source)
                .where(
                    Source.source_kind == source_kind,
                    Source.external_id == external_id,
                )
                .limit(1)
            )
            if found is not None:
                return found
        if url:
            found = await session.scalar(
                select(Source)
                .where(
                    Source.source_kind == source_kind,
                    Source.url == url,
                )
                .limit(1)
            )
            if found is not None:
                return found
        if content_hash:
            found = await session.scalar(
                select(Source)
                .where(
                    Source.source_kind == source_kind,
                    Source.raw_content_hash == content_hash,
                )
                .limit(1)
            )
            if found is not None:
                return found
        return None

    # ----------------------------------------------------------- scheduler
    async def recover_interrupted_jobs(self) -> None:
        async with self._session_factory() as session:
            await session.execute(
                update(IngestionJob)
                .where(IngestionJob.status == "RUNNING")
                .values(status="PENDING", started_at=None)
            )
            await session.execute(
                update(SourceDomainProcessing)
                .where(SourceDomainProcessing.status == "RUNNING")
                .values(status="PENDING", updated_at=utcnow())
            )
            await session.commit()

    async def run_due_sources(self) -> dict:
        pending_executed = 0
        async with self._session_factory() as session:
            pending_ids = (
                (
                    await session.execute(
                        select(IngestionJob.id)
                        .where(IngestionJob.status == "PENDING")
                        .order_by(IngestionJob.created_at)
                    )
                )
                .scalars()
                .all()
            )
        for job_id in pending_ids:
            if job_id in self._running_jobs:
                continue
            await self._run_job_tracked(job_id)
            pending_executed += 1

        created_ids = await self._create_due_jobs()
        scheduled_executed = 0
        for job_id in created_ids:
            if job_id in self._running_jobs:
                continue
            await self._run_job_tracked(job_id)
            scheduled_executed += 1
        return {
            "pending_executed": pending_executed,
            "scheduled_created": len(created_ids),
            "scheduled_executed": scheduled_executed,
        }

    async def _create_due_jobs(self) -> list[str]:
        now = utcnow()
        async with self._session_factory() as session:
            bound_sources = (
                (
                    await session.execute(
                        select(DataSource)
                        .join(
                            DomainSource,
                            DomainSource.data_source_id == DataSource.id,
                        )
                        .join(
                            SeedDomain,
                            SeedDomain.id == DomainSource.domain_id,
                        )
                        .where(
                            DataSource.status == "ACTIVE",
                            SeedDomain.is_active.is_(True),
                        )
                        .distinct()
                        .order_by(DataSource.last_attempt_at)
                    )
                )
                .scalars()
                .all()
            )
            sources = list(bound_sources)
            pool_enabled = (
                self._settings.source_pool_enabled
                and self._settings.source_pool_fetch_all_active
            )
            max_pool_fetches = max(
                0,
                int(
                    self._settings.source_pool_max_fetches_per_tick
                ),
            )
            if pool_enabled and max_pool_fetches > 0:
                has_active_binding = (
                    select(DomainSource.data_source_id)
                    .join(
                        SeedDomain,
                        SeedDomain.id == DomainSource.domain_id,
                    )
                    .where(
                        DomainSource.data_source_id
                        == DataSource.id,
                        SeedDomain.is_active.is_(True),
                    )
                    .exists()
                )
                pool_sources = (
                    (
                        await session.execute(
                            select(DataSource)
                            .where(
                                DataSource.status == "ACTIVE",
                                DataSource.validation_status
                                == "VALID",
                                DataSource.retired_at.is_(None),
                                ~has_active_binding,
                            )
                            .order_by(DataSource.last_attempt_at)
                            .limit(max_pool_fetches)
                        )
                    )
                    .scalars()
                    .all()
                )
                sources.extend(pool_sources)
            busy_source_ids = set(
                (
                    await session.execute(
                        select(IngestionJob.data_source_id).where(
                            IngestionJob.status.in_(_ACTIVE_JOB_STATUSES)
                        )
                    )
                )
                .scalars()
                .all()
            )
            created: list[str] = []
            for source in sources:
                if source.id in busy_source_ids:
                    continue
                if not _is_due(source, now):
                    continue
                job = IngestionJob(
                    id=_new_id("job"),
                    data_source_id=source.id,
                    trigger_source="SCHEDULER",
                    status="PENDING",
                )
                try:
                    async with session.begin_nested():
                        session.add(job)
                        await session.flush()
                except IntegrityError:
                    continue
                created.append(job.id)
            await session.commit()
        return created

    async def shutdown(self) -> None:
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    # ------------------------------------------------------------ helpers
    def _validate_source(
        self,
        adapter_type: str,
        endpoint_or_query: str,
        raw_config: dict,
    ) -> tuple[str, dict]:
        try:
            return validate_source(
                adapter_type, endpoint_or_query, raw_config
            )
        except AdapterNotAvailable as exc:
            raise ValidationError(
                str(exc), code=ADAPTER_NOT_AVAILABLE
            ) from exc
        except InvalidAdapterConfig as exc:
            raise ValidationError(
                str(exc), code=INVALID_ADAPTER_CONFIG
            ) from exc

    @staticmethod
    def _busy_error() -> ConflictError:
        return ConflictError(
            "信源存在进行中的抓取任务，请等待任务结束后重试。",
            code=SOURCE_BUSY,
        )

    @staticmethod
    def _duplicate_error() -> ConflictError:
        return ConflictError(
            "同一适配器与端点/查询已存在，请直接编辑已有信源。",
            code=DUPLICATE_CHANNEL,
        )

    async def _active_job(
        self, session: AsyncSession, source_id: str
    ) -> IngestionJob | None:
        return await session.scalar(
            select(IngestionJob)
            .where(
                IngestionJob.data_source_id == source_id,
                IngestionJob.status.in_(_ACTIVE_JOB_STATUSES),
            )
            .order_by(IngestionJob.created_at.desc())
            .limit(1)
        )

    async def _decorate(
        self,
        session: AsyncSession,
        sources: list[DataSource],
    ) -> list[dict]:
        if not sources:
            return []
        source_ids = [source.id for source in sources]
        domain_rows = (
            await session.execute(
                select(
                    DomainSource.data_source_id,
                    SeedDomain.id,
                    SeedDomain.name,
                    SeedDomain.is_active,
                    DomainSource.bound_by,
                    DomainSource.auto_managed,
                    DomainSource.coverage_status,
                    DomainSource.last_relevant_at,
                    DomainSource.relevant_item_count,
                    DomainSource.zero_relevance_streak,
                    DomainSource.briefing_hit_count,
                    DomainSource.last_briefing_hit_at,
                )
                .join(
                    SeedDomain,
                    SeedDomain.id == DomainSource.domain_id,
                )
                .where(DomainSource.data_source_id.in_(source_ids))
                .order_by(SeedDomain.name)
            )
        ).all()
        domains_by_source: dict[str, list[dict]] = defaultdict(list)
        for (
            data_source_id,
            domain_id,
            name,
            is_active,
            bound_by,
            auto_managed,
            coverage_status,
            last_relevant_at,
            relevant_item_count,
            zero_relevance_streak,
            briefing_hit_count,
            last_briefing_hit_at,
        ) in domain_rows:
            domains_by_source[data_source_id].append(
                {
                    "id": domain_id,
                    "name": name,
                    "is_active": bool(is_active),
                    "bound_by": bound_by,
                    "auto_managed": bool(auto_managed),
                    "coverage_status": coverage_status,
                    "last_relevant_at": _iso_utc(last_relevant_at),
                    "relevant_item_count": int(
                        relevant_item_count or 0
                    ),
                    "zero_relevance_streak": int(
                        zero_relevance_streak or 0
                    ),
                    "briefing_hit_count": int(
                        briefing_hit_count or 0
                    ),
                    "last_briefing_hit_at": _iso_utc(
                        last_briefing_hit_at
                    ),
                }
            )

        job_rows = (
            (
                await session.execute(
                    select(IngestionJob)
                    .where(
                        IngestionJob.data_source_id.in_(source_ids),
                        IngestionJob.status.in_(_ACTIVE_JOB_STATUSES),
                    )
                    .order_by(IngestionJob.created_at.desc())
                )
            )
            .scalars()
            .all()
        )
        active_jobs: dict[str, IngestionJob] = {}
        for job in job_rows:
            active_jobs.setdefault(job.data_source_id, job)

        items: list[dict] = []
        for source in sources:
            domains = domains_by_source.get(source.id, [])
            active_count = sum(
                1 for domain in domains if domain["is_active"]
            )
            reason = _schedule_reason(
                source.status,
                active_count,
                pool_fetch_all_active=(
                    self._settings.source_pool_fetch_all_active
                ),
            )
            active_job = active_jobs.get(source.id)
            briefing_hit_count = sum(
                domain["briefing_hit_count"] for domain in domains
            )
            items.append(
                {
                    "id": source.id,
                    "name": source.name,
                    "adapter_type": source.adapter_type,
                    "endpoint_or_query": source.endpoint_or_query,
                    "adapter_config": _json_dict(
                        source.adapter_config_json
                    ),
                    "source_category": (
                        source.source_category or "MEDIA"
                    ),
                    "authority_tier": (
                        source.authority_tier or "NORMAL"
                    ),
                    "topics": [
                        str(item)
                        for item in _json_list(
                            source.topics_json
                        )
                    ],
                    "fetch_interval_sec": source.fetch_interval_sec,
                    "status": source.status,
                    "created_by": source.created_by,
                    "auto_managed": bool(source.auto_managed),
                    "validation_status": source.validation_status,
                    "quality_score": source.quality_score,
                    "last_validated_at": _iso_utc(
                        source.last_validated_at
                    ),
                    "retired_at": _iso_utc(source.retired_at),
                    "retire_reason": source.retire_reason,
                    "last_attempt_at": _iso_utc(
                        source.last_attempt_at
                    ),
                    "last_fetched_at": _iso_utc(
                        source.last_fetched_at
                    ),
                    "last_error": source.last_error,
                    "consecutive_failures": source.consecutive_failures,
                    "consecutive_empty_fetches": int(
                        source.consecutive_empty_fetches or 0
                    ),
                    "scheduled": reason in {
                        "SCHEDULED",
                        "POOL_ONLY",
                    },
                    "schedule_reason": reason,
                    "bound_domains": domains,
                    "bound_domain_count": len(domains),
                    "active_bound_domain_count": active_count,
                    "briefing_hit_count": briefing_hit_count,
                    "active_job": (
                        {
                            "job_id": active_job.id,
                            "trigger_source": active_job.trigger_source,
                            "status": active_job.status,
                            "started_at": _iso_utc(
                                active_job.started_at
                            ),
                        }
                        if active_job is not None
                        else None
                    ),
                }
            )
        return items

    @staticmethod
    def _job_out(job: IngestionJob) -> dict:
        return {
            "job_id": job.id,
            "data_source_id": job.data_source_id,
            "refresh_domain_id": job.refresh_domain_id,
            "trigger_source": job.trigger_source,
            "status": job.status,
            "raw_item_count": job.raw_item_count,
            "new_source_count": job.new_source_count,
            "dispatched_count": job.dispatched_count,
            "error_message": job.error_message,
            "created_at": _iso_utc(job.created_at),
            "started_at": _iso_utc(job.started_at),
            "finished_at": _iso_utc(job.finished_at),
        }
