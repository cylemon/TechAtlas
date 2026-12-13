from __future__ import annotations

import hashlib
import json
import logging
import uuid

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.base import utcnow
from app.db.models import (
    DataSource,
    DomainSource,
    SeedDomain,
    Source,
    SourceBindingEvent,
)
from app.errors import ValidationError
from app.services.briefing_entries import BriefingEntryService
from app.services.source_rejections import (
    add_user_rejection_rows,
    clear_rejection_keys,
)
from app.source_categories import (
    classify_source,
    default_authority_tier,
)

logger = logging.getLogger("techatlas.source_registry")

MAX_REJECTIONS = 200
INVALID_CHANNEL_IDS = 42203


def json_list(value: str | None) -> list:
    if not value:
        return []
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return []
    return parsed if isinstance(parsed, list) else []


def suggestion_key(adapter_type: str, endpoint_or_query: str) -> str:
    """Stable identifier for a source suggestion.

    The key does not depend on a database row, so a rejected suggestion keeps
    the same identity when 信源管理 rediscovers it later.
    """
    seed = f"{adapter_type.strip().upper()}|{endpoint_or_query.strip().casefold()}"
    return f"sug_{hashlib.sha1(seed.encode('utf-8')).hexdigest()[:16]}"


def _event_id() -> str:
    return f"sbe_{uuid.uuid4().hex[:12]}"


async def write_binding_event(
    session: AsyncSession,
    *,
    action: str,
    actor: str,
    reason: str | None = None,
    domain_id: str | None = None,
    candidate_id: str | None = None,
    data_source_id: str | None = None,
) -> SourceBindingEvent:
    event = SourceBindingEvent(
        id=_event_id(),
        domain_id=domain_id,
        candidate_id=candidate_id,
        data_source_id=data_source_id,
        action=action,
        actor=actor,
        reason=reason,
    )
    session.add(event)
    if domain_id:
        try:
            source_name = None
            if data_source_id:
                data_source = await session.get(
                    DataSource, data_source_id
                )
                source_name = (
                    data_source.name
                    if data_source is not None
                    else None
                )
            service = BriefingEntryService(
                None, None, get_settings()  # type: ignore[arg-type]
            )
            async with session.begin_nested():
                await service.append_source_event(
                    session,
                    event=event,
                    source_name=source_name,
                    occurred_at=utcnow(),
                )
        except Exception:  # noqa: BLE001 - binding must stay durable
            logger.exception(
                "写入简报信源事件条目失败 event=%s", event.id
            )
    return event


async def ensure_source(
    session: AsyncSession,
    *,
    actor: str,
    name: str,
    adapter_type: str,
    endpoint_or_query: str,
    adapter_config: dict,
    fetch_interval_sec: int = 21600,
    validation_status: str = "VALID",
    quality_score: float | None = None,
    source_category: str | None = None,
    authority_tier: str | None = None,
    topics: list[str] | None = None,
    domain_id: str | None = None,
    candidate_id: str | None = None,
    reason: str | None = None,
) -> tuple[DataSource, bool]:
    """Return an existing global source or create one for a workflow/user action.

    Callers must validate the adapter and endpoint first. The unique index on
    ``(adapter_type, endpoint_or_query)`` remains the final duplicate guard.
    """
    existing = (
        await session.execute(
            select(DataSource).where(
                DataSource.adapter_type == adapter_type,
                DataSource.endpoint_or_query == endpoint_or_query,
            )
        )
    ).scalars().first()
    if existing is not None:
        return existing, False
    now = utcnow()
    category = (
        source_category
        or classify_source(
            adapter_type,
            endpoint_or_query,
            name,
            adapter_config,
        )
    )
    source = DataSource(
        id=f"ds_{uuid.uuid4().hex[:12]}",
        name=name[:200] or endpoint_or_query[:200],
        adapter_type=adapter_type,
        endpoint_or_query=endpoint_or_query,
        adapter_config_json=json.dumps(
            adapter_config, ensure_ascii=False
        ),
        source_category=category,
        authority_tier=(
            authority_tier or default_authority_tier(category)
        ),
        topics_json=json.dumps(topics or [], ensure_ascii=False),
        fetch_interval_sec=max(60, int(fetch_interval_sec)),
        status="ACTIVE",
        created_by=actor,
        auto_managed=(actor == "WORKFLOW"),
        validation_status=validation_status,
        quality_score=quality_score,
        last_validated_at=now,
    )
    session.add(source)
    await session.flush()
    await write_binding_event(
        session,
        action="CREATE",
        actor=actor,
        reason=reason or "信源方案确认后创建。",
        domain_id=domain_id,
        candidate_id=candidate_id,
        data_source_id=source.id,
    )
    return source, True


async def bind_domain_source(
    session: AsyncSession,
    *,
    domain_id: str,
    data_source_id: str,
    actor: str,
    auto_managed: bool,
    reason: str | None = None,
) -> bool:
    existing = await session.get(
        DomainSource, (domain_id, data_source_id)
    )
    if existing is not None:
        return False
    session.add(
        DomainSource(
            domain_id=domain_id,
            data_source_id=data_source_id,
            bound_by=actor,
            auto_managed=auto_managed,
            coverage_status="PENDING",
        )
    )
    await write_binding_event(
        session,
        action="BIND",
        actor=actor,
        reason=reason or "订阅信源。",
        domain_id=domain_id,
        data_source_id=data_source_id,
    )
    return True


async def unbind_domain_source(
    session: AsyncSession,
    *,
    domain_id: str,
    data_source_id: str,
    actor: str,
    reason: str | None = None,
) -> bool:
    binding = await session.get(
        DomainSource, (domain_id, data_source_id)
    )
    if binding is None:
        return False
    await session.delete(binding)
    await write_binding_event(
        session,
        action="UNBIND",
        actor=actor,
        reason=reason or "取消信源订阅。",
        domain_id=domain_id,
        data_source_id=data_source_id,
    )
    return True


async def active_bound_source_count(
    session: AsyncSession, domain_id: str
) -> int:
    return int(
        await session.scalar(
            select(func.count())
            .select_from(DomainSource)
            .join(
                DataSource,
                DataSource.id == DomainSource.data_source_id,
            )
            .where(
                DomainSource.domain_id == domain_id,
                DataSource.status == "ACTIVE",
                DataSource.retired_at.is_(None),
            )
        )
        or 0
    )


async def recompute_onboarding_status(
    session: AsyncSession, domain_id: str
) -> str:
    domain = await session.get(SeedDomain, domain_id)
    if domain is None:
        return "PENDING_SOURCES"
    active = await active_bound_source_count(session, domain_id)
    domain.onboarding_status = (
        "READY" if active > 0 else "PENDING_SOURCES"
    )
    domain.updated_at = utcnow()
    return domain.onboarding_status


def rejection_keys_for_source(source: DataSource) -> list[str]:
    return [
        source.id,
        suggestion_key(
            source.adapter_type, source.endpoint_or_query
        ),
    ]


def is_source_rejected(
    domain: SeedDomain,
    *,
    source: DataSource | None = None,
    suggestion_id: str | None = None,
    source_id: str | None = None,
) -> bool:
    rejected = {str(item) for item in json_list(domain.source_rejections_json)}
    if suggestion_id and suggestion_id in rejected:
        return True
    if source_id and source_id in rejected:
        return True
    if source is not None:
        if source.id in rejected:
            return True
        if (
            suggestion_key(
                source.adapter_type, source.endpoint_or_query
            )
            in rejected
        ):
            return True
    return False


async def add_user_rejection(
    session: AsyncSession,
    *,
    domain_id: str,
    keys: list[str],
) -> None:
    domain = await session.get(SeedDomain, domain_id)
    if domain is None:
        return
    values = [
        str(item)
        for item in json_list(domain.source_rejections_json)
        if str(item).strip()
    ]
    seen = set(values)
    for key in keys:
        text = str(key).strip()
        if not text or text in seen:
            continue
        seen.add(text)
        values.append(text)
    domain.source_rejections_json = json.dumps(
        values[-MAX_REJECTIONS:], ensure_ascii=False
    )
    domain.updated_at = utcnow()
    await add_user_rejection_rows(
        session,
        domain_id=domain_id,
        keys=[str(key) for key in keys if str(key).strip()],
    )


async def clear_user_rejection(
    session: AsyncSession,
    *,
    domain_id: str,
    keys: list[str],
) -> None:
    domain = await session.get(SeedDomain, domain_id)
    if domain is None:
        return
    remove = {str(key) for key in keys}
    values = [
        str(item)
        for item in json_list(domain.source_rejections_json)
        if str(item) not in remove
    ]
    domain.source_rejections_json = json.dumps(
        values, ensure_ascii=False
    )
    domain.updated_at = utcnow()
    await clear_rejection_keys(
        session,
        domain_id=domain_id,
        keys=[str(key) for key in keys if str(key).strip()],
    )


def _source_preview(source: DataSource) -> dict:
    return {
        "id": source.id,
        "name": source.name,
        "adapter_type": source.adapter_type,
        "status": source.status,
    }


async def revision_source_snapshot(
    session: AsyncSession,
    *,
    domain_id: str,
    channel_ids: list[str],
) -> dict:
    """Validate a revision source snapshot without writing anything.

    The returned ``added``/``removed``/``claimed`` lists describe what a
    confirmed revision would change. Existing auto-managed bindings that stay
    selected are ``claimed`` because confirmation transfers them to the user.
    """
    desired: list[str] = []
    seen: set[str] = set()
    for raw in channel_ids:
        data_source_id = str(raw).strip()
        if not data_source_id or data_source_id in seen:
            continue
        seen.add(data_source_id)
        desired.append(data_source_id)

    sources: dict[str, DataSource] = {}
    if desired:
        rows = (
            (
                await session.execute(
                    select(DataSource).where(
                        DataSource.id.in_(desired)
                    )
                )
            )
            .scalars()
            .all()
        )
        sources = {source.id: source for source in rows}
    invalid = [
        data_source_id
        for data_source_id in desired
        if data_source_id not in sources
    ]
    if invalid:
        raise ValidationError(
            "部分数据信源不存在或已删除。",
            code=INVALID_CHANNEL_IDS,
            data={"invalid_channel_ids": invalid},
        )
    retired = [
        data_source_id
        for data_source_id in desired
        if sources[data_source_id].retired_at is not None
    ]
    if retired:
        raise ValidationError(
            "已退役的信源不能订阅，请先在系统设置中恢复。",
            code=INVALID_CHANNEL_IDS,
            data={"retired_channel_ids": retired},
        )

    binding_rows = (
        (
            await session.execute(
                select(DomainSource).where(
                    DomainSource.domain_id == domain_id
                )
            )
        )
        .scalars()
        .all()
    )
    bindings = {
        binding.data_source_id: binding for binding in binding_rows
    }
    desired_set = set(desired)
    added = [
        _source_preview(sources[data_source_id])
        for data_source_id in desired
        if data_source_id not in bindings
    ]
    removed: list[dict] = []
    for data_source_id in sorted(set(bindings) - desired_set):
        binding_source = await session.get(
            DataSource, data_source_id
        )
        if binding_source is not None:
            removed.append(_source_preview(binding_source))
    claimed = [
        _source_preview(sources[data_source_id])
        for data_source_id in desired
        if data_source_id in bindings
        and (
            bindings[data_source_id].bound_by != "USER"
            or bool(bindings[data_source_id].auto_managed)
        )
    ]
    paused = [
        source.name
        for source in sources.values()
        if source.status == "PAUSED"
    ]
    return {
        "desired_ids": desired,
        "added": added,
        "removed": removed,
        "claimed": claimed,
        "kept_count": len(desired_set & set(bindings)),
        "before_count": len(bindings),
        "after_count": len(desired),
        "paused_names": paused,
        "changed": bool(added or removed or claimed),
    }


async def replace_user_bindings(
    session: AsyncSession,
    *,
    domain_id: str,
    channel_ids: list[str],
    claim_existing: bool = False,
    bind_reason: str | None = None,
    unbind_reason: str | None = None,
    claim_reason: str | None = None,
) -> None:
    """Apply a user subscription snapshot and record audit events."""
    binding_rows = (
        (
            await session.execute(
                select(DomainSource).where(
                    DomainSource.domain_id == domain_id
                )
            )
        )
        .scalars()
        .all()
    )
    bindings = {
        binding.data_source_id: binding for binding in binding_rows
    }
    existing = set(bindings)
    desired = set(channel_ids)
    removed = existing - desired
    for data_source_id in sorted(removed):
        source = await session.get(DataSource, data_source_id)
        await session.execute(
            delete(DomainSource).where(
                DomainSource.domain_id == domain_id,
                DomainSource.data_source_id == data_source_id,
            )
        )
        await write_binding_event(
            session,
            action="UNBIND",
            actor="USER",
            reason=(
                unbind_reason
                or "用户在领域订阅中取消信源。"
            ),
            domain_id=domain_id,
            data_source_id=data_source_id,
        )
        if source is not None:
            await add_user_rejection(
                session,
                domain_id=domain_id,
                keys=rejection_keys_for_source(source),
            )
    for data_source_id in channel_ids:
        if data_source_id in existing:
            binding = bindings[data_source_id]
            source = await session.get(DataSource, data_source_id)
            if (
                claim_existing
                and source is not None
                and (
                    binding.bound_by != "USER"
                    or bool(binding.auto_managed)
                )
            ):
                binding.bound_by = "USER"
                binding.auto_managed = False
                await write_binding_event(
                    session,
                    action="BIND",
                    actor="USER",
                    reason=(
                        claim_reason
                        or "用户在领域修订中确认该订阅。"
                    ),
                    domain_id=domain_id,
                    data_source_id=data_source_id,
                )
            if source is not None:
                await clear_user_rejection(
                    session,
                    domain_id=domain_id,
                    keys=rejection_keys_for_source(source),
                )
            continue
        session.add(
            DomainSource(
                domain_id=domain_id,
                data_source_id=data_source_id,
                bound_by="USER",
                auto_managed=False,
            )
        )
        await write_binding_event(
            session,
            action="BIND",
            actor="USER",
            reason=(
                bind_reason
                or "用户在领域订阅中选择信源。"
            ),
            domain_id=domain_id,
            data_source_id=data_source_id,
        )
        source = await session.get(DataSource, data_source_id)
        if source is not None:
            await clear_user_rejection(
                session,
                domain_id=domain_id,
                keys=rejection_keys_for_source(source),
            )
    await recompute_onboarding_status(session, domain_id)


async def record_processing_outcome(
    session: AsyncSession,
    *,
    evidence_source_id: str,
    domain_id: str,
    status: str,
    now,
) -> None:
    """Update per-binding relevance counters from the processing ledger."""
    if status not in {"DONE", "SKIPPED"}:
        return
    evidence = await session.get(Source, evidence_source_id)
    if evidence is None or not evidence.channel_id:
        return
    binding = await session.get(
        DomainSource, (domain_id, evidence.channel_id)
    )
    if binding is None:
        return
    if status == "DONE":
        binding.relevant_item_count += 1
        binding.last_relevant_at = now
        binding.zero_relevance_streak = 0
        binding.coverage_status = "GOOD"
        return
    binding.zero_relevance_streak += 1
    binding.coverage_status = (
        "GOOD" if binding.relevant_item_count > 0 else "THIN"
    )


async def pause_source(
    session: AsyncSession,
    *,
    source: DataSource,
    actor: str = "WORKFLOW",
    reason: str,
    domain_id: str | None = None,
) -> bool:
    if source.status == "PAUSED":
        return False
    source.status = "PAUSED"
    source.updated_at = utcnow()
    await write_binding_event(
        session,
        action="PAUSE",
        actor=actor,
        reason=reason,
        domain_id=domain_id,
        data_source_id=source.id,
    )
    return True


async def resume_source(
    session: AsyncSession,
    *,
    source: DataSource,
    actor: str = "USER",
    reason: str,
    domain_id: str | None = None,
) -> bool:
    """Reactivate a paused or retired source and write an audit event."""
    changed = (
        source.status != "ACTIVE"
        or source.retired_at is not None
    )
    source.status = "ACTIVE"
    source.retired_at = None
    source.retire_reason = None
    source.consecutive_failures = 0
    source.consecutive_empty_fetches = 0
    source.last_error = None
    source.updated_at = utcnow()
    await write_binding_event(
        session,
        action="RESUME",
        actor=actor,
        reason=reason,
        domain_id=domain_id,
        data_source_id=source.id,
    )
    return changed


async def retire_source(
    session: AsyncSession,
    *,
    source: DataSource,
    reason: str,
    domain_id: str | None = None,
) -> bool:
    if source.retired_at is not None:
        return False
    now = utcnow()
    source.status = "PAUSED"
    source.retired_at = now
    source.retire_reason = reason
    source.updated_at = now
    await write_binding_event(
        session,
        action="RETIRE",
        actor="WORKFLOW",
        reason=reason,
        domain_id=domain_id,
        data_source_id=source.id,
    )
    return True
