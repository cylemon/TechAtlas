from __future__ import annotations

import json
import logging
import re
import uuid
from collections import defaultdict
from datetime import UTC, datetime

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.base import utcnow
from app.db.models import (
    AtlasAction,
    BackgroundJob,
    Briefing,
    CandidateDomainPool,
    CandidateOriginDomain,
    DataSource,
    DomainEmbedding,
    DomainSource,
    Entity,
    EvidenceLink,
    IngestionJob,
    Relation,
    SeedDomain,
    SourceBindingEvent,
    SourceDomainProcessing,
    SystemConfig,
)
from app.errors import ConflictError, NotFoundError, ValidationError
from app.normalization import normalize_name
from app.schemas.domains import (
    DomainChannelsUpdate,
    DomainUpdate,
)
from app.services.briefing_entries import purge_entries_by_target
from app.services.source_registry import (
    add_user_rejection,
    clear_user_rejection,
    recompute_onboarding_status,
    rejection_keys_for_source,
    replace_user_bindings,
    resume_source,
    write_binding_event,
)
from app.source_categories import (
    missing_categories,
    normalize_required_categories,
)

DOMAIN_NOT_FOUND = 40403
SOURCE_EVENT_NOT_FOUND = 40404
DOMAIN_NAME_EXISTS = 40903
SOURCE_EVENT_NOT_UNDOABLE = 40910
SOURCE_EVENT_NOT_LATEST = 40911
SOURCE_NOT_ACTIVE = 40912
INVALID_CHANNEL_IDS = 42203
DOMAIN_PAUSED_REASON = "领域已停用。"
_LATIN_TOKEN_RE = re.compile(r"[a-z0-9+#]+")

logger = logging.getLogger("techatlas.domains")


def _new_entity_id() -> str:
    return f"ent_{uuid.uuid4().hex[:12]}"


def _domain_key(name: str) -> str:
    key = normalize_name(name)
    return key or " ".join(name.split()).casefold()


def _latin_tokens(name: str) -> set[str]:
    return set(_LATIN_TOKEN_RE.findall(name.casefold()))


def _root_entity(domain: SeedDomain) -> Entity:
    """The domain anchor is the one node every domain starts with."""
    return Entity(
        id=_new_entity_id(),
        domain_id=domain.id,
        name=domain.name,
        normalized_name=_domain_key(domain.name),
        aliases_json="[]",
        entity_type="CONCEPT",
        is_root=True,
        is_orphan=False,
        proposed_by="SEED_ROOT",
        confidence_score=1.0,
        status="VERIFIED",
    )


async def _replace_subscriptions(
    session: AsyncSession,
    domain_id: str,
    channel_ids: list[str],
) -> None:
    """Apply the user's subscription snapshot and write audit events."""
    await replace_user_bindings(
        session, domain_id=domain_id, channel_ids=channel_ids
    )


def _iso_utc(value: datetime | None) -> str | None:
    if value is None:
        return None
    return (
        value.replace(tzinfo=UTC)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _json_list(value: str | None) -> list[str]:
    if not value:
        return []
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []
    return [item for item in parsed if isinstance(item, str)]


def _clean_items(
    values: list[str] | None,
    *,
    max_items: int,
    max_length: int,
) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in values or []:
        item = " ".join(str(raw).split()).strip()
        if not item:
            continue
        if len(item) > max_length:
            raise ValidationError(
                f"单项内容不能超过 {max_length} 个字符。"
            )
        key = item.casefold()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(item)
    if len(cleaned) > max_items:
        raise ValidationError(f"最多填写 {max_items} 项。")
    return cleaned


def _json_dict(value: str | None) -> dict:
    if not value:
        return {}
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _build_source_coverage(
    domain: SeedDomain,
    channels: list[dict],
    *,
    core_target: int,
) -> dict:
    required = normalize_required_categories(
        _json_list(domain.required_categories_json)
    )
    categories: dict[str, dict] = {}
    for category in required:
        rows = [
            channel
            for channel in channels
            if channel.get("source_category") == category
        ]
        active = [
            channel
            for channel in rows
            if channel.get("status") == "ACTIVE"
        ]
        good = [
            channel
            for channel in active
            if channel.get("coverage_status") == "GOOD"
            or int(channel.get("relevant_item_count") or 0) > 0
        ]
        if not rows:
            status = "MISSING"
        elif not active or not good:
            status = "THIN"
        else:
            status = "OK"
        categories[category] = {
            "count": len(rows),
            "active_count": len(active),
            "good_count": len(good),
            "status": status,
        }

    active_channels = [
        channel
        for channel in channels
        if channel.get("status") == "ACTIVE"
    ]
    if not active_channels:
        level = "NONE"
    elif any(
        channel.get("coverage_status") == "GOOD"
        or int(channel.get("relevant_item_count") or 0) > 0
        for channel in active_channels
    ):
        level = "GOOD"
    else:
        level = "THIN"

    rejected_keys = _json_list(domain.source_rejections_json)
    gaps = missing_categories(
        required,
        {
            category
            for category, item in categories.items()
            if item["active_count"] > 0
        },
    )
    return {
        "level": level,
        "active_source_count": len(active_channels),
        "pending_source_count": 0 if active_channels else 1,
        "core_target": max(1, int(core_target)),
        "core_count": len(active_channels),
        "required_categories": required,
        "categories": categories,
        "gaps": gaps,
        "rejected_count": len(rejected_keys),
        "rejected_keys": rejected_keys,
    }


async def _read_core_target(session: AsyncSession) -> int:
    config = await session.get(
        SystemConfig, "source.max_sources_per_domain"
    )
    if config is None:
        return 15
    try:
        value = int(str(config.config_value).strip())
    except (TypeError, ValueError):
        return 15
    return min(30, max(1, value))


def _dedupe_channel_ids(channel_ids: list[str]) -> list[str]:
    deduped: list[str] = []
    seen: set[str] = set()
    for channel_id in channel_ids:
        if channel_id in seen:
            continue
        seen.add(channel_id)
        deduped.append(channel_id)
    return deduped


def is_domain_name_conflict(exc: IntegrityError) -> bool:
    """Whether a write failure is really the unique seed-domain name.

    Mapping every IntegrityError to ``DOMAIN_NAME_EXISTS`` hides unrelated
    schema or constraint failures behind a misleading message.
    """
    detail = str(getattr(exc, "orig", exc)).lower()
    return "unique" in detail and (
        "seed_domains.name" in detail
        or "seed_domains.normalized_name" in detail
        or "idx_seed_domains_normalized_name" in detail
    )


async def ensure_domain_name_available(
    session: AsyncSession,
    name: str,
    *,
    exclude_id: str | None = None,
) -> None:
    key = _domain_key(name)
    rows = (
        await session.execute(
            select(SeedDomain.id, SeedDomain.name).where(
                or_(
                    SeedDomain.normalized_name == key,
                    func.lower(SeedDomain.name) == name.lower(),
                )
            )
        )
    ).all()
    if exclude_id is not None:
        rows = [row for row in rows if row[0] != exclude_id]
    if rows:
        raise ConflictError(
            "领域名称已存在，请使用其他名称。",
            code=DOMAIN_NAME_EXISTS,
        )

    # Catch the common accidental case where a user enters a narrower name
    # than the one already tracked (e.g. "Agent" when "AI Agent" exists).
    # This is a warning, not an automatic merge: the user should either use
    # the existing domain or choose a clearly different name.
    incoming_tokens = _latin_tokens(name)
    if not incoming_tokens:
        return
    all_domains = (
        await session.execute(select(SeedDomain.id, SeedDomain.name))
    ).all()
    for existing_id, existing_name in all_domains:
        if exclude_id is not None and existing_id == exclude_id:
            continue
        existing_tokens = _latin_tokens(existing_name or "")
        if (
            incoming_tokens < existing_tokens
            and len("".join(incoming_tokens)) >= 3
        ):
            raise ConflictError(
                f"已存在更具体的领域【{existing_name}】，"
                f"请直接使用该领域，或换一个更明确的名称。",
                code=DOMAIN_NAME_EXISTS,
                data={
                    "similar_domain_id": existing_id,
                    "similar_domain_name": existing_name,
                },
            )


async def validate_channel_ids(
    session: AsyncSession,
    channel_ids: list[str],
) -> list[str]:
    deduped = _dedupe_channel_ids(channel_ids)
    if not deduped:
        return []
    existing = set(
        (
            await session.execute(
                select(DataSource.id).where(DataSource.id.in_(deduped))
            )
        )
        .scalars()
        .all()
    )
    invalid = [
        channel_id
        for channel_id in deduped
        if channel_id not in existing
    ]
    if invalid:
        raise ValidationError(
            "部分数据信源不存在或已删除。",
            code=INVALID_CHANNEL_IDS,
            data={"invalid_channel_ids": invalid},
        )
    return deduped


class DomainService:
    """Seed-domain lifecycle and global source subscriptions."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        self._session_factory = session_factory

    # ------------------------------------------------------------- queries
    async def list_domains(self) -> dict:
        async with self._session_factory() as session:
            domains = (
                (
                    await session.execute(
                        select(SeedDomain).order_by(
                            SeedDomain.created_at, SeedDomain.id
                        )
                    )
                )
                .scalars()
                .all()
            )
            return {
                "items": await self._decorate(session, list(domains))
            }

    async def get_domain(self, domain_id: str) -> dict:
        async with self._session_factory() as session:
            domain = await session.get(SeedDomain, domain_id)
            if domain is None:
                raise self._not_found_error()
            items = await self._decorate(session, [domain])
        return items[0]

    async def get_source_coverage(self, domain_id: str) -> dict:
        domain = await self.get_domain(domain_id)
        return dict(domain.get("source_coverage") or {})

    async def list_source_events(
        self, domain_id: str, *, limit: int = 50
    ) -> dict:
        async with self._session_factory() as session:
            domain = await session.get(SeedDomain, domain_id)
            if domain is None:
                raise self._not_found_error()
            rows = (
                await session.execute(
                    select(SourceBindingEvent, DataSource.name)
                    .outerjoin(
                        DataSource,
                        DataSource.id
                        == SourceBindingEvent.data_source_id,
                    )
                    .where(
                        SourceBindingEvent.domain_id == domain_id
                    )
                    .order_by(
                        SourceBindingEvent.created_at.desc(),
                        SourceBindingEvent.id.desc(),
                    )
                    .limit(max(1, min(200, limit)))
                )
            ).all()
        return {
            "items": [
                {
                    "id": event.id,
                    "domain_id": event.domain_id,
                    "candidate_id": event.candidate_id,
                    "data_source_id": event.data_source_id,
                    "source_name": source_name,
                    "action": event.action,
                    "actor": event.actor,
                    "reason": event.reason,
                    "created_at": _iso_utc(event.created_at),
                }
                for event, source_name in rows
            ]
        }

    async def undo_source_event(
        self, domain_id: str, event_id: str
    ) -> dict:
        """Undo the latest source-management action as a direct user action.

        Undo never deletes audit history: it applies the inverse change and
        writes a new USER event. Only the latest relevant auto-generated
        event can be undone so repeated clicks cannot walk backwards through
        history.
        """
        async with self._session_factory() as session:
            domain = await session.get(SeedDomain, domain_id)
            if domain is None:
                raise self._not_found_error()
            event = await session.get(
                SourceBindingEvent, event_id
            )
            if event is None or event.domain_id != domain_id:
                raise NotFoundError(
                    "信源事件不存在。",
                    code=SOURCE_EVENT_NOT_FOUND,
                )
            if (
                event.actor != "WORKFLOW"
                or event.action
                not in {"BIND", "UNBIND", "PAUSE", "RETIRE"}
            ):
                raise ConflictError(
                    "该信源事件不支持撤销。",
                    code=SOURCE_EVENT_NOT_UNDOABLE,
                )
            if not event.data_source_id:
                raise ConflictError(
                    "信源已删除，无法撤销该事件。",
                    code=SOURCE_EVENT_NOT_UNDOABLE,
                )
            source = await session.get(
                DataSource, event.data_source_id
            )
            if source is None:
                raise ConflictError(
                    "信源已删除，无法撤销该事件。",
                    code=SOURCE_EVENT_NOT_UNDOABLE,
                )

            if event.action in {"BIND", "UNBIND"}:
                latest_id = await session.scalar(
                    select(SourceBindingEvent.id)
                    .where(
                        SourceBindingEvent.domain_id
                        == domain_id,
                        SourceBindingEvent.data_source_id
                        == source.id,
                        SourceBindingEvent.action.in_(
                            ("BIND", "UNBIND")
                        ),
                    )
                    .order_by(
                        SourceBindingEvent.created_at.desc(),
                        SourceBindingEvent.id.desc(),
                    )
                    .limit(1)
                )
            else:
                latest_id = await session.scalar(
                    select(SourceBindingEvent.id)
                    .where(
                        SourceBindingEvent.data_source_id
                        == source.id,
                        SourceBindingEvent.action.in_(
                            ("PAUSE", "RETIRE", "RESUME")
                        ),
                    )
                    .order_by(
                        SourceBindingEvent.created_at.desc(),
                        SourceBindingEvent.id.desc(),
                    )
                    .limit(1)
                )
            if latest_id != event.id:
                raise ConflictError(
                    "只能撤销最近一条信源管理操作，"
                    "请刷新记录后重试。",
                    code=SOURCE_EVENT_NOT_LATEST,
                )

            binding = await session.get(
                DomainSource, (domain_id, source.id)
            )
            if event.action == "BIND":
                if binding is None:
                    raise ConflictError(
                        "该信源当前未绑定，无法撤销绑定。",
                        code=SOURCE_EVENT_NOT_UNDOABLE,
                    )
                await session.delete(binding)
                await write_binding_event(
                    session,
                    action="UNBIND",
                    actor="USER",
                    reason="用户撤销信源管理的信源绑定。",
                    domain_id=domain_id,
                    data_source_id=source.id,
                )
                await add_user_rejection(
                    session,
                    domain_id=domain_id,
                    keys=rejection_keys_for_source(source),
                )
            elif event.action == "UNBIND":
                if (
                    source.status != "ACTIVE"
                    or source.retired_at is not None
                ):
                    raise ConflictError(
                        "信源当前不是 ACTIVE 状态，"
                        "请先恢复信源后再撤销解绑。",
                        code=SOURCE_NOT_ACTIVE,
                    )
                if binding is None:
                    session.add(
                        DomainSource(
                            domain_id=domain_id,
                            data_source_id=source.id,
                            bound_by="USER",
                            auto_managed=False,
                        )
                    )
                else:
                    binding.bound_by = "USER"
                    binding.auto_managed = False
                await write_binding_event(
                    session,
                    action="BIND",
                    actor="USER",
                    reason="用户撤销信源管理的信源解绑。",
                    domain_id=domain_id,
                    data_source_id=source.id,
                )
                await clear_user_rejection(
                    session,
                    domain_id=domain_id,
                    keys=rejection_keys_for_source(source),
                )
            else:
                await resume_source(
                    session,
                    source=source,
                    actor="USER",
                    reason=(
                        "用户撤销信源管理的信源暂停。"
                        if event.action == "PAUSE"
                        else "用户撤销信源管理的信源退役。"
                    ),
                    domain_id=domain_id,
                )
                if event.action == "RETIRE" and binding is None:
                    session.add(
                        DomainSource(
                            domain_id=domain_id,
                            data_source_id=source.id,
                            bound_by="USER",
                            auto_managed=False,
                        )
                    )
                    await write_binding_event(
                        session,
                        action="BIND",
                        actor="USER",
                        reason=(
                            "撤销退役时恢复该领域的用户订阅。"
                        ),
                        domain_id=domain_id,
                        data_source_id=source.id,
                    )
                    await clear_user_rejection(
                        session,
                        domain_id=domain_id,
                        keys=rejection_keys_for_source(source),
                    )

            onboarding_status = (
                await recompute_onboarding_status(
                    session, domain_id
                )
            )
            await session.commit()
            return {
                "event_id": event.id,
                "undone": True,
                "action": event.action,
                "data_source_id": source.id,
                "source_name": source.name,
                "source_status": source.status,
                "onboarding_status": onboarding_status,
            }

    # -------------------------------------------------------------- writes
    async def update_domain(
        self,
        domain_id: str,
        payload: DomainUpdate,
    ) -> dict:
        provided = payload.model_fields_set
        async with self._session_factory() as session:
            domain = await session.get(SeedDomain, domain_id)
            if domain is None:
                raise self._not_found_error()

            if "is_active" in provided and payload.is_active is not None:
                domain.is_active = payload.is_active
                if not payload.is_active:
                    # A disabled domain must not keep draining its backlog.
                    # The current RUNNING row is allowed to finish; every
                    # queued/retryable row is closed without extraction.
                    await session.execute(
                        update(SourceDomainProcessing)
                        .where(
                            SourceDomainProcessing.domain_id == domain_id,
                            SourceDomainProcessing.status.in_(
                                ("PENDING", "FAILED")
                            ),
                        )
                        .values(
                            status="SKIPPED",
                            last_error=DOMAIN_PAUSED_REASON,
                            next_retry_at=None,
                            updated_at=utcnow(),
                        )
                    )
                    # An on-demand fetch/analysis job is ingestion, not a
                    # snapshot task: stop it with the domain. The runner
                    # checks progress between stages and will exit cleanly.
                    await session.execute(
                        update(BackgroundJob)
                        .where(
                            BackgroundJob.domain_id == domain_id,
                            BackgroundJob.job_type == "DOMAIN_REFRESH",
                            BackgroundJob.status.in_(
                                ("PENDING", "RUNNING")
                            ),
                        )
                        .values(
                            status="CANCELLED",
                            finished_at=utcnow(),
                            progress_json=json.dumps(
                                {
                                    "stage": "CANCELLED",
                                    "percent": 0,
                                    "message": "领域已停用，采集分析已取消。",
                                },
                                ensure_ascii=False,
                            ),
                        )
                    )
                    await session.execute(
                        update(IngestionJob)
                        .where(
                            IngestionJob.refresh_domain_id == domain_id,
                            IngestionJob.status.in_(
                                ("PENDING", "RUNNING")
                            ),
                        )
                        .values(
                            status="CANCELLED",
                            finished_at=utcnow(),
                            error_message="领域已停用，抓取任务已取消。",
                        )
                    )

            metadata_fields = {
                "name",
                "description",
                "aliases",
                "scope_includes",
                "scope_excludes",
                "keywords",
                "core_questions",
                "required_categories",
            }
            provided_metadata = provided & metadata_fields
            if provided_metadata:
                old_name = domain.name
                name_changed = False
                if "name" in provided_metadata:
                    new_name = " ".join(
                        (payload.name or "").split()
                    ).strip()
                    if not new_name:
                        raise ValidationError(
                            "领域名称不能为空。"
                        )
                    if new_name != domain.name:
                        from app.services.candidates import (
                            validate_candidate_name,
                        )

                        errors = validate_candidate_name(
                            new_name
                        )
                        if errors:
                            raise ValidationError(errors[0])
                        await ensure_domain_name_available(
                            session,
                            new_name,
                            exclude_id=domain.id,
                        )
                        key = _domain_key(new_name)
                        collision = await session.scalar(
                            select(Entity.id).where(
                                Entity.domain_id == domain_id,
                                Entity.normalized_name == key,
                                Entity.is_root.is_(False),
                            )
                        )
                        if collision is not None:
                            raise ValidationError(
                                "同领域已存在同名实体，"
                                "无法使用该领域名称。"
                            )
                        root = await session.scalar(
                            select(Entity).where(
                                Entity.domain_id == domain_id,
                                Entity.is_root.is_(True),
                            )
                        )
                        if root is not None:
                            root.name = new_name
                            root.normalized_name = key
                            root_aliases = _json_list(
                                root.aliases_json
                            )
                            if old_name not in root_aliases:
                                root_aliases.insert(0, old_name)
                            root.aliases_json = json.dumps(
                                root_aliases, ensure_ascii=False
                            )
                            root.updated_at = utcnow()
                        domain.name = new_name
                        domain.normalized_name = key
                        name_changed = True
                        await session.execute(
                            delete(DomainEmbedding).where(
                                DomainEmbedding.domain_id
                                == domain_id
                            )
                        )

                list_specs = {
                    "aliases": ("aliases_json", 20, 100),
                    "scope_includes": (
                        "scope_includes_json",
                        20,
                        200,
                    ),
                    "scope_excludes": (
                        "scope_excludes_json",
                        20,
                        200,
                    ),
                    "keywords": ("keywords_json", 30, 100),
                    "core_questions": (
                        "core_questions_json",
                        10,
                        500,
                    ),
                }
                list_updates: dict[str, list[str]] = {}
                for field, (
                    json_field,
                    max_items,
                    max_length,
                ) in list_specs.items():
                    if field not in provided_metadata:
                        continue
                    cleaned = _clean_items(
                        getattr(payload, field),
                        max_items=max_items,
                        max_length=max_length,
                    )
                    if field == "aliases" and name_changed:
                        if old_name not in cleaned:
                            cleaned.insert(0, old_name)
                    list_updates[json_field] = cleaned
                if (
                    name_changed
                    and "aliases" not in provided_metadata
                ):
                    aliases = _json_list(domain.aliases_json)
                    if old_name not in aliases:
                        aliases.insert(0, old_name)
                    list_updates["aliases_json"] = aliases

                final_includes = list_updates.get(
                    "scope_includes_json",
                    _json_list(domain.scope_includes_json),
                )
                final_excludes = list_updates.get(
                    "scope_excludes_json",
                    _json_list(domain.scope_excludes_json),
                )
                overlap = {
                    item.casefold() for item in final_includes
                } & {
                    item.casefold() for item in final_excludes
                }
                if overlap:
                    raise ValidationError(
                        "包含范围与排除范围不能重叠："
                        + "、".join(sorted(overlap))
                    )

                for json_field, values in list_updates.items():
                    setattr(
                        domain,
                        json_field,
                        json.dumps(values, ensure_ascii=False),
                    )
                if "required_categories" in provided_metadata:
                    required = normalize_required_categories(
                        payload.required_categories or []
                    )
                    domain.required_categories_json = json.dumps(
                        required, ensure_ascii=False
                    )
                if "description" in provided_metadata:
                    description = " ".join(
                        (payload.description or "").split()
                    ).strip()
                    domain.description = description or None
                domain.charter_version = (
                    int(domain.charter_version or 1) + 1
                )
                domain.updated_at = utcnow()

            try:
                await session.commit()
            except IntegrityError as exc:
                await session.rollback()
                if is_domain_name_conflict(exc):
                    raise ConflictError(
                        "领域名称已存在，请使用其他名称。",
                        code=DOMAIN_NAME_EXISTS,
                    ) from exc
                logger.exception("领域更新失败")
                raise
        return await self.get_domain(domain_id)

    async def replace_channels(
        self,
        domain_id: str,
        payload: DomainChannelsUpdate,
    ) -> dict:
        async with self._session_factory() as session:
            domain = await session.get(SeedDomain, domain_id)
            if domain is None:
                raise self._not_found_error()
            channel_ids = await validate_channel_ids(
                session, payload.channel_ids
            )
            await _replace_subscriptions(
                session, domain_id, channel_ids
            )
            domain.updated_at = utcnow()
            await session.commit()
        return await self.get_domain(domain_id)

    async def delete_domain(self, domain_id: str) -> dict:
        async with self._session_factory() as session:
            domain = await session.get(SeedDomain, domain_id)
            if domain is None:
                raise self._not_found_error()

            entity_ids = select(Entity.id).where(
                Entity.domain_id == domain_id
            )
            relation_ids = select(Relation.id).where(
                Relation.domain_id == domain_id
            )
            evidence_scope = or_(
                and_(
                    EvidenceLink.target_type == "ENTITY",
                    EvidenceLink.target_id.in_(entity_ids),
                ),
                and_(
                    EvidenceLink.target_type == "RELATION",
                    EvidenceLink.target_id.in_(relation_ids),
                ),
            )

            entity_count = await session.scalar(
                select(func.count())
                .select_from(Entity)
                .where(Entity.domain_id == domain_id)
            )
            relation_count = await session.scalar(
                select(func.count())
                .select_from(Relation)
                .where(Relation.domain_id == domain_id)
            )
            evidence_count = await session.scalar(
                select(func.count())
                .select_from(EvidenceLink)
                .where(evidence_scope)
            )
            briefing_count = await session.scalar(
                select(func.count())
                .select_from(Briefing)
                .where(Briefing.domain_id == domain_id)
            )
            candidate_count = await session.scalar(
                select(func.count())
                .select_from(CandidateDomainPool)
                .where(
                    CandidateDomainPool.promoted_domain_id == domain_id
                )
            )
            subscription_count = await session.scalar(
                select(func.count())
                .select_from(DomainSource)
                .where(DomainSource.domain_id == domain_id)
            )
            processing_count = await session.scalar(
                select(func.count())
                .select_from(SourceDomainProcessing)
                .where(
                    SourceDomainProcessing.domain_id == domain_id
                )
            )
            # Stop queued/running generation work before the domain's rows
            # disappear. Briefing and enrichment jobs share the same guard.
            cancelled_jobs = await session.execute(
                update(BackgroundJob)
                .where(
                    BackgroundJob.domain_id == domain_id,
                    BackgroundJob.status.in_(("PENDING", "RUNNING")),
                )
                .values(
                    status="CANCELLED",
                    finished_at=utcnow(),
                    progress_json=json.dumps(
                        {
                            "stage": "CANCELLED",
                            "percent": 0,
                            "message": "领域已删除，任务已取消。",
                        },
                        ensure_ascii=False,
                    ),
                )
            )
            cancelled_job_count = int(cancelled_jobs.rowcount or 0)
            cancelled_action_count = await self._cancel_domain_actions(
                session, domain_id
            )
            # A deleted domain must not keep an on-demand fetch running or
            # pending; its active ingestion jobs are scoped to this domain.
            await session.execute(
                update(IngestionJob)
                .where(
                    IngestionJob.refresh_domain_id == domain_id,
                    IngestionJob.status.in_(("PENDING", "RUNNING")),
                )
                .values(
                    status="CANCELLED",
                    finished_at=utcnow(),
                    error_message="领域已删除，抓取任务已取消。",
                )
            )

            await session.execute(
                delete(EvidenceLink).where(evidence_scope)
            )
            await session.execute(
                delete(Relation).where(Relation.domain_id == domain_id)
            )
            await session.execute(
                delete(Entity).where(Entity.domain_id == domain_id)
            )
            await session.execute(
                delete(Briefing).where(
                    Briefing.domain_id == domain_id
                )
            )
            await session.execute(
                delete(DomainSource).where(
                    DomainSource.domain_id == domain_id
                )
            )
            await session.execute(
                delete(SourceDomainProcessing).where(
                    SourceDomainProcessing.domain_id == domain_id
                )
            )
            # Candidate entries may live in other seed domains' briefings.
            # Remove them before the promoted candidate audit row is deleted
            # so no feed item points at a candidate that no longer exists.
            promoted_candidate_ids = list(
                (
                    await session.scalars(
                        select(CandidateDomainPool.id).where(
                            CandidateDomainPool.promoted_domain_id
                            == domain_id
                        )
                    )
                ).all()
            )
            if promoted_candidate_ids:
                await purge_entries_by_target(
                    session,
                    target_type="CANDIDATE",
                    target_ids=promoted_candidate_ids,
                )
            # A promoted candidate is only retained while its target domain
            # exists; deleting the domain removes that audit row too.
            await session.execute(
                delete(CandidateDomainPool).where(
                    CandidateDomainPool.promoted_domain_id == domain_id
                )
            )
            # Candidate origin rows cascade with the domain. Keep a name
            # snapshot on the remaining candidates so the card can still
            # show which seed domain proposed it, while new domain-scout runs only
            # use domains that still exist.
            await self._snapshot_candidate_origins(session, domain)
            await session.delete(domain)
            await session.commit()
        return {
            "deleted": True,
            "deleted_entity_count": int(entity_count or 0),
            "deleted_relation_count": int(relation_count or 0),
            "deleted_evidence_link_count": int(evidence_count or 0),
            "deleted_briefing_count": int(briefing_count or 0),
            "deleted_candidate_count": int(candidate_count or 0),
            "deleted_subscription_count": int(
                subscription_count or 0
            ),
            "deleted_processing_count": int(
                processing_count or 0
            ),
            "cancelled_job_count": cancelled_job_count,
            "cancelled_action_count": cancelled_action_count,
        }

    @staticmethod
    async def _snapshot_candidate_origins(
        session: AsyncSession,
        domain: SeedDomain,
    ) -> None:
        candidate_ids = list(
            (
                await session.execute(
                    select(CandidateOriginDomain.candidate_id).where(
                        CandidateOriginDomain.domain_id == domain.id
                    )
                )
            )
            .scalars()
            .all()
        )
        if not candidate_ids:
            return
        candidates = (
            (
                await session.execute(
                    select(CandidateDomainPool).where(
                        CandidateDomainPool.id.in_(candidate_ids)
                    )
                )
            )
            .scalars()
            .all()
        )
        for candidate in candidates:
            try:
                context = json.loads(
                    candidate.origin_context_json or "{}"
                )
            except (TypeError, ValueError):
                context = {}
            if not isinstance(context, dict):
                context = {}
            snapshot = context.get("deleted_origin_domains")
            entries: list[dict] = []
            if isinstance(snapshot, list):
                for item in snapshot:
                    if not isinstance(item, dict):
                        continue
                    domain_id = str(item.get("domain_id") or "")
                    domain_name = str(
                        item.get("domain_name") or ""
                    ).strip()
                    if not domain_id or not domain_name:
                        continue
                    entries.append(
                        {
                            "domain_id": domain_id,
                            "domain_name": domain_name,
                        }
                    )
            entries = [
                entry
                for entry in entries
                if entry["domain_id"] != domain.id
            ]
            entries.append(
                {
                    "domain_id": domain.id,
                    "domain_name": domain.name,
                }
            )
            context["deleted_origin_domains"] = entries
            candidate.origin_context_json = json.dumps(
                context, ensure_ascii=False
            )

    @staticmethod
    async def _cancel_domain_actions(
        session: AsyncSession, domain_id: str
    ) -> int:
        """Cancel pending Atlas actions that target the deleted domain."""
        actions = (
            (
                await session.execute(
                    select(AtlasAction).where(
                        AtlasAction.status == "AWAITING_CONFIRMATION"
                    )
                )
            )
            .scalars()
            .all()
        )
        cancelled = 0
        for action in actions:
            payload = _json_dict(action.input_json)
            target_domain_id = payload.get("domain_id") or payload.get(
                "target_domain_id"
            )
            if target_domain_id != domain_id:
                continue
            action.status = "CANCELLED"
            result = _json_dict(action.result_json)
            result["decision"] = "CANCEL"
            result["note"] = "领域已删除，动作已取消。"
            action.result_json = json.dumps(result, ensure_ascii=False)
            cancelled += 1
        return cancelled

    # ------------------------------------------------------------ helpers
    async def _decorate(
        self,
        session: AsyncSession,
        domains: list[SeedDomain],
    ) -> list[dict]:
        if not domains:
            return []
        domain_ids = [domain.id for domain in domains]
        core_target = await _read_core_target(session)

        channel_rows = (
            await session.execute(
                select(DomainSource, DataSource)
                .join(
                    DataSource,
                    DataSource.id == DomainSource.data_source_id,
                )
                .where(DomainSource.domain_id.in_(domain_ids))
                .order_by(DataSource.name, DataSource.id)
            )
        ).all()
        channels_by_domain: dict[str, list[dict]] = defaultdict(list)
        for subscription, data_source in channel_rows:
            channels_by_domain[subscription.domain_id].append(
                {
                    "id": data_source.id,
                    "name": data_source.name,
                    "adapter_type": data_source.adapter_type,
                    "endpoint_or_query": (
                        data_source.endpoint_or_query
                    ),
                    "source_category": (
                        data_source.source_category or "MEDIA"
                    ),
                    "authority_tier": (
                        data_source.authority_tier or "NORMAL"
                    ),
                    "fetch_interval_sec": (
                        data_source.fetch_interval_sec
                    ),
                    "status": data_source.status,
                    "bound_by": subscription.bound_by,
                    "auto_managed": bool(
                        subscription.auto_managed
                    ),
                    "coverage_status": (
                        subscription.coverage_status
                    ),
                    "last_relevant_at": _iso_utc(
                        subscription.last_relevant_at
                    ),
                    "relevant_item_count": (
                        subscription.relevant_item_count
                    ),
                    "zero_relevance_streak": (
                        subscription.zero_relevance_streak
                    ),
                    "briefing_hit_count": int(
                        subscription.briefing_hit_count or 0
                    ),
                    "last_briefing_hit_at": _iso_utc(
                        subscription.last_briefing_hit_at
                    ),
                }
            )

        entity_rows = (
            await session.execute(
                select(Entity.domain_id, func.count())
                .where(
                    Entity.domain_id.in_(domain_ids),
                    # Historical REJECTED rows are audit records, not
                    # current graph nodes.
                    Entity.status == "VERIFIED",
                )
                .group_by(Entity.domain_id)
            )
        ).all()
        entity_counts = {
            domain_id: int(count)
            for domain_id, count in entity_rows
        }
        non_root_rows = (
            await session.execute(
                select(Entity.domain_id, func.count())
                .where(
                    Entity.domain_id.in_(domain_ids),
                    Entity.status == "VERIFIED",
                    Entity.is_root.is_(False),
                )
                .group_by(Entity.domain_id)
            )
        ).all()
        non_root_counts = {
            domain_id: int(count)
            for domain_id, count in non_root_rows
        }
        relation_rows = (
            await session.execute(
                select(Relation.domain_id, func.count())
                .where(
                    Relation.domain_id.in_(domain_ids),
                    Relation.status == "VERIFIED",
                    Relation.superseded_at.is_(None),
                )
                .group_by(Relation.domain_id)
            )
        ).all()
        relation_counts = {
            domain_id: int(count)
            for domain_id, count in relation_rows
        }
        briefing_rows = (
            await session.execute(
                select(Briefing.domain_id, func.count())
                .where(Briefing.domain_id.in_(domain_ids))
                .group_by(Briefing.domain_id)
            )
        ).all()
        briefing_counts = {
            domain_id: int(count)
            for domain_id, count in briefing_rows
        }

        pending_entity_rows = (
            await session.execute(
                select(Entity.domain_id, func.count())
                .where(
                    Entity.domain_id.in_(domain_ids),
                    Entity.status == "PENDING_ADMISSION",
                    Entity.is_root.is_(False),
                )
                .group_by(Entity.domain_id)
            )
        ).all()
        pending_entity_counts = {
            domain_id: int(count)
            for domain_id, count in pending_entity_rows
        }
        pending_relation_rows = (
            await session.execute(
                select(Relation.domain_id, func.count())
                .where(
                    Relation.domain_id.in_(domain_ids),
                    Relation.status == "PENDING_ADMISSION",
                )
                .group_by(Relation.domain_id)
            )
        ).all()
        pending_relation_counts = {
            domain_id: int(count)
            for domain_id, count in pending_relation_rows
        }
        processing_rows = (
            await session.execute(
                select(
                    SourceDomainProcessing.domain_id,
                    SourceDomainProcessing.status,
                    func.count(),
                )
                .where(
                    SourceDomainProcessing.domain_id.in_(domain_ids)
                )
                .group_by(
                    SourceDomainProcessing.domain_id,
                    SourceDomainProcessing.status,
                )
            )
        ).all()
        pending_processing_counts: dict[str, int] = defaultdict(int)
        failed_processing_counts: dict[str, int] = defaultdict(int)
        for domain_id, status, count in processing_rows:
            if status == "PENDING":
                pending_processing_counts[domain_id] = int(count)
            elif status == "FAILED":
                failed_processing_counts[domain_id] = int(count)

        profile_rows = (
            (
                await session.execute(
                    select(BackgroundJob)
                    .where(
                        BackgroundJob.domain_id.in_(domain_ids),
                        BackgroundJob.job_type == "DOMAIN_PROFILE",
                    )
                    .order_by(
                        BackgroundJob.created_at.desc(),
                        BackgroundJob.id.desc(),
                    )
                )
            )
            .scalars()
            .all()
        )
        profile_jobs: dict[str, dict] = {}
        for job in profile_rows:
            if job.domain_id is None or job.domain_id in profile_jobs:
                continue
            profile_jobs[job.domain_id] = {
                "job_id": job.id,
                "status": job.status,
                "progress": _json_dict(job.progress_json),
                "error_message": job.error_message,
                "created_at": _iso_utc(job.created_at),
                "finished_at": _iso_utc(job.finished_at),
            }

        refresh_rows = (
            (
                await session.execute(
                    select(BackgroundJob)
                    .where(
                        BackgroundJob.domain_id.in_(domain_ids),
                        BackgroundJob.job_type == "DOMAIN_REFRESH",
                    )
                    .order_by(
                        BackgroundJob.created_at.desc(),
                        BackgroundJob.id.desc(),
                    )
                )
            )
            .scalars()
            .all()
        )
        refresh_jobs: dict[str, dict] = {}
        for job in refresh_rows:
            if job.domain_id is None or job.domain_id in refresh_jobs:
                continue
            refresh_jobs[job.domain_id] = {
                "job_id": job.id,
                "status": job.status,
                "progress": _json_dict(job.progress_json),
                "result": (
                    _json_dict(job.result_json)
                    if job.result_json
                    else None
                ),
                "error_message": job.error_message,
                "created_at": _iso_utc(job.created_at),
                "finished_at": _iso_utc(job.finished_at),
            }

        source_rows = (
            (
                await session.execute(
                    select(BackgroundJob)
                    .where(
                        BackgroundJob.domain_id.in_(domain_ids),
                        BackgroundJob.job_type.in_(
                            ("SOURCE_DISCOVERY", "SOURCE_AUDIT")
                        ),
                    )
                    .order_by(
                        BackgroundJob.created_at.desc(),
                        BackgroundJob.id.desc(),
                    )
                )
            )
            .scalars()
            .all()
        )
        source_jobs: dict[str, dict] = {}
        for job in source_rows:
            if job.domain_id is None or job.domain_id in source_jobs:
                continue
            source_jobs[job.domain_id] = {
                "job_id": job.id,
                "job_type": job.job_type,
                "status": job.status,
                "progress": _json_dict(job.progress_json),
                "result": (
                    _json_dict(job.result_json)
                    if job.result_json
                    else None
                ),
                "error_message": job.error_message,
                "created_at": _iso_utc(job.created_at),
                "finished_at": _iso_utc(job.finished_at),
            }

        items: list[dict] = []
        for domain in domains:
            channels = channels_by_domain.get(domain.id, [])
            coverage = _build_source_coverage(
                domain,
                channels,
                core_target=core_target,
            )
            items.append(
                {
                    "id": domain.id,
                    "name": domain.name,
                    "description": domain.description,
                    "aliases": _json_list(domain.aliases_json),
                    "scope_includes": _json_list(
                        domain.scope_includes_json
                    ),
                    "scope_excludes": _json_list(
                        domain.scope_excludes_json
                    ),
                    "keywords": _json_list(domain.keywords_json),
                    "core_questions": _json_list(
                        domain.core_questions_json
                    ),
                    "required_categories": (
                        normalize_required_categories(
                            _json_list(
                                domain.required_categories_json
                            )
                        )
                    ),
                    "name_basis": domain.name_basis,
                    "creation_source": domain.creation_source,
                    "charter_version": domain.charter_version,
                    "onboarding_status": domain.onboarding_status,
                    "source_coverage": coverage,
                    "is_active": bool(domain.is_active),
                    "accent_color": domain.accent_color,
                    "channels": channels,
                    "channel_count": len(channels),
                    "entity_count": entity_counts.get(domain.id, 0),
                    "non_root_entity_count": non_root_counts.get(
                        domain.id, 0
                    ),
                    "relation_count": relation_counts.get(
                        domain.id, 0
                    ),
                    "briefing_count": briefing_counts.get(
                        domain.id, 0
                    ),
                    "profile_job": profile_jobs.get(domain.id),
                    "refresh_job": refresh_jobs.get(domain.id),
                    "source_job": source_jobs.get(domain.id),
                    "pending_admission_entity_count": (
                        pending_entity_counts.get(domain.id, 0)
                    ),
                    "pending_admission_relation_count": (
                        pending_relation_counts.get(domain.id, 0)
                    ),
                    "pending_processing_count": (
                        pending_processing_counts.get(domain.id, 0)
                    ),
                    "failed_processing_count": (
                        failed_processing_counts.get(domain.id, 0)
                    ),
                    "created_at": _iso_utc(domain.created_at),
                    "updated_at": _iso_utc(domain.updated_at),
                }
            )
        return items

    @staticmethod
    def _not_found_error() -> NotFoundError:
        return NotFoundError(
            "领域不存在或已被删除。", code=DOMAIN_NOT_FOUND
        )
