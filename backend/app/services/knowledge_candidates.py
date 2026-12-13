from __future__ import annotations

import json
import logging
from collections import defaultdict
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.base import utcnow
from app.db.models import (
    BackgroundJob,
    Entity,
    EvidenceLink,
    KnowledgeIntegration,
    ProposalJudgment,
    Relation,
    SeedDomain,
    Source,
)
from app.errors import (
    ConflictError,
    NotFoundError,
    ValidationError,
)
from app.normalization import normalize_name
from app.ontology import validate_relation_types
from app.services.knowledge_integration import (
    KnowledgeIntegrationWriter,
    prune_preview,
    validate_preview_structure,
)
from app.workflows.knowledge_judgment import ENTITY_TYPES

logger = logging.getLogger("techatlas.knowledge_candidates")

KNOWLEDGE_NOT_FOUND = 40407
DOMAIN_NOT_FOUND = 40403

IntegrationEnqueuer = Callable[[str], Awaitable[dict]]

LIST_STATUSES = (
    "PENDING_CONFIRMATION",
    "INTEGRATION_FAILED",
    "ALL",
)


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


def _clean(value: object, *, limit: int = 4000) -> str:
    return " ".join(str(value or "").split()).strip()[:limit]


class KnowledgeCandidateService:
    """Review queue for entities and relations awaiting confirmation.

    A candidate is any ``PENDING_ADMISSION`` entity/relation plus its
    ``knowledge_integrations`` row. Planning and editing never write the
    graph; confirmation delegates to ``KnowledgeIntegrationWriter``.
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        writer: KnowledgeIntegrationWriter | None = None,
        integration_enqueuer: IntegrationEnqueuer | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._writer = writer or KnowledgeIntegrationWriter(
            session_factory
        )
        self._integration_enqueuer = integration_enqueuer

    # --------------------------------------------------------------- list
    async def list(
        self,
        *,
        domain_id: str | None = None,
        status: str = "PENDING_CONFIRMATION",
    ) -> dict:
        if status not in LIST_STATUSES:
            raise ValidationError("候选知识状态筛选不受支持。")
        async with self._session_factory() as session:
            if domain_id is not None:
                domain = await session.get(SeedDomain, domain_id)
                if domain is None:
                    raise NotFoundError(
                        "领域不存在或已被删除。",
                        code=DOMAIN_NOT_FOUND,
                    )
            entities, relations = await self._load_pending(
                session, domain_id
            )
            await self._ensure_integrations(
                session, entities, relations
            )
            items = await self._build_items(
                session,
                entities,
                relations,
                domain_id=domain_id,
            )
            await session.commit()
        if status == "INTEGRATION_FAILED":
            items = [
                item
                for item in items
                if (item.get("integration") or {}).get("status")
                == "FAILED"
            ]
        return {
            "domain_id": domain_id,
            "items": items,
            "counts": {
                "entities": sum(
                    1 for item in items if item["kind"] == "ENTITY"
                ),
                "relations": sum(
                    1
                    for item in items
                    if item["kind"] == "RELATION"
                ),
                "integration_ready": sum(
                    1
                    for item in items
                    if (item.get("integration") or {}).get(
                        "status"
                    )
                    == "READY"
                ),
                "integration_running": sum(
                    1
                    for item in items
                    if (item.get("integration") or {}).get(
                        "status"
                    )
                    in {"RUNNING", "REINTEGRATING"}
                ),
                "integration_failed": sum(
                    1
                    for item in items
                    if (item.get("integration") or {}).get(
                        "status"
                    )
                    == "FAILED"
                ),
            },
        }

    async def get(
        self, item_type: str, item_id: str
    ) -> dict:
        item_type = item_type.upper()
        async with self._session_factory() as session:
            entity = (
                await session.get(Entity, item_id)
                if item_type == "ENTITY"
                else None
            )
            relation = (
                await session.get(Relation, item_id)
                if item_type == "RELATION"
                else None
            )
            if entity is not None and (
                entity.status == "PENDING_ADMISSION"
                and not entity.is_root
            ):
                entities, relations = [entity], []
            elif (
                relation is not None
                and relation.status == "PENDING_ADMISSION"
            ):
                entities, relations = [], [relation]
            else:
                raise NotFoundError(
                    "候选知识不存在或已处理。",
                    code=KNOWLEDGE_NOT_FOUND,
                )
            await self._ensure_integrations(
                session, entities, relations
            )
            items = await self._build_items(
                session,
                entities,
                relations,
                domain_id=None,
            )
            await session.commit()
        if not items:
            raise NotFoundError(
                "候选知识不存在或已处理。",
                code=KNOWLEDGE_NOT_FOUND,
            )
        return items[0]

    # -------------------------------------------------------------- patch
    async def patch(
        self,
        item_type: str,
        item_id: str,
        payload,
    ) -> dict:
        item_type = item_type.upper()
        fields = set(
            getattr(payload, "model_fields_set", set())
        )
        substantive_fields = {
            "name",
            "entity_type",
            "relation_type",
            "custom_definition",
        }
        presentation_fields = {"aliases", "custom_label"}
        editable_fields = substantive_fields | presentation_fields
        changes_record = bool(fields & editable_fields)
        changes_substantive = bool(fields & substantive_fields)
        preview = getattr(payload, "integration_preview", None)
        if changes_record and preview is not None:
            raise ValidationError(
                "基础字段与整合预览不能同时编辑；请先保存基础字段，"
                "待重新整合后再编辑预览。"
            )
        if not changes_record and preview is None:
            return await self.get(item_type, item_id)

        enqueued_job: dict | None = None
        enqueue_error: str | None = None
        async with self._session_factory() as session:
            item, entity, relation = await self._load_item(
                session, item_type, item_id
            )
            if item is None:
                raise NotFoundError(
                    "候选知识不存在或已处理。",
                    code=KNOWLEDGE_NOT_FOUND,
                )
            integration = await session.get(
                KnowledgeIntegration, item_id
            )
            if integration is None:
                integration = KnowledgeIntegration(
                    item_id=item_id,
                    item_type=item_type,
                    domain_id=item.domain_id,
                    judgment_id=item.judgment_id,
                    status="NOT_STARTED",
                )
                session.add(integration)
                await session.flush()
            if integration.status in {
                "RUNNING",
                "REINTEGRATING",
            }:
                raise ConflictError(
                    "候选知识正在整合，暂时不能编辑。"
                )

            if preview is not None:
                if not isinstance(preview, dict):
                    raise ValidationError(
                        "整合预览格式不正确。"
                    )
                preview = prune_preview(preview)
                await self._validate_preview(
                    session, item, preview
                )
                integration.preview_json = json.dumps(
                    preview, ensure_ascii=False
                )
                integration.status = "READY"
                integration.error_message = None
                integration.generated_at = utcnow()
                integration.updated_at = utcnow()
                await session.commit()
                return await self.get(item_type, item_id)

            if entity is not None:
                await self._patch_entity(
                    session, entity, payload, fields
                )
            if relation is not None:
                await self._patch_relation(
                    session, relation, payload, fields
                )
            await session.flush()
            await self._validate_pending_connections(
                session, item.domain_id, entity_id=item_id
            )
            if changes_substantive:
                integration.status = "REINTEGRATING"
                integration.error_message = None
                integration.updated_at = utcnow()
            item.updated_at = utcnow()
            await session.commit()
        if changes_substantive and self._integration_enqueuer is not None:
            try:
                enqueued_job = await self._integration_enqueuer(
                    item_id
                )
            except Exception:
                logger.exception(
                    "候选知识编辑后的整合入队失败 item=%s",
                    item_id,
                )
                enqueue_error = (
                    "整合预览重新生成入队失败，请稍后重试。"
                )
                async with self._session_factory() as session:
                    integration = await session.get(
                        KnowledgeIntegration, item_id
                    )
                    if integration is not None:
                        integration.status = "FAILED"
                        integration.error_message = enqueue_error
                        integration.updated_at = utcnow()
                        await session.commit()
        elif changes_substantive:
            enqueue_error = (
                "整合预览重新生成未入队，请稍后重试。"
            )
        result = await self.get(item_type, item_id)
        result["integration_job"] = enqueued_job
        if enqueue_error:
            result["enqueue_error"] = enqueue_error
        return result

    async def _patch_entity(
        self,
        session: AsyncSession,
        entity: Entity,
        payload,
        fields: set[str],
    ) -> None:
        if "name" in fields:
            name = _clean(getattr(payload, "name", None), limit=200)
            if not name:
                raise ValidationError("实体名称不能为空。")
            normalized = normalize_name(name)
            conflict = await session.scalar(
                select(Entity.id).where(
                    Entity.domain_id == entity.domain_id,
                    Entity.normalized_name == normalized,
                    Entity.id != entity.id,
                )
            )
            if conflict is not None:
                raise ConflictError(
                    "目标领域已存在同名实体。"
                )
            entity.name = name
            entity.normalized_name = normalized
        if "aliases" in fields:
            aliases = [
                _clean(item, limit=200)
                for item in (getattr(payload, "aliases", None) or [])
            ]
            entity.aliases_json = json.dumps(
                [item for item in aliases if item],
                ensure_ascii=False,
            )
        if "entity_type" in fields:
            entity_type = str(
                getattr(payload, "entity_type", "") or ""
            )
            if entity_type not in ENTITY_TYPES:
                raise ValidationError("实体类型不受支持。")
            entity.entity_type = entity_type
            entity.is_custom = entity_type == "CUSTOM_ENTITY"
        if "custom_label" in fields:
            entity.custom_label = (
                _clean(
                    getattr(payload, "custom_label", None),
                    limit=12,
                )
                or None
            )
        if "custom_definition" in fields:
            entity.custom_definition = (
                _clean(
                    getattr(payload, "custom_definition", None),
                    limit=2000,
                )
                or None
            )
        if entity.entity_type == "CUSTOM_ENTITY" and (
            not entity.custom_label
            or not entity.custom_definition
        ):
            raise ValidationError(
                "自定义实体必须提供自定义标签与定义。"
            )

    async def _patch_relation(
        self,
        session: AsyncSession,
        relation: Relation,
        payload,
        fields: set[str],
    ) -> None:
        if "relation_type" in fields:
            relation.relation_type = str(
                getattr(payload, "relation_type", "") or ""
            )
            relation.is_custom = (
                relation.relation_type == "CUSTOM_RELATION"
            )
        if "custom_label" in fields:
            relation.custom_label = (
                _clean(
                    getattr(payload, "custom_label", None),
                    limit=12,
                )
                or None
            )
        if "custom_definition" in fields:
            relation.custom_definition = (
                _clean(
                    getattr(payload, "custom_definition", None),
                    limit=2000,
                )
                or None
            )
        source = await session.get(
            Entity, relation.source_entity_id
        )
        target = await session.get(
            Entity, relation.target_entity_id
        )
        if source is None or target is None:
            raise ValidationError("关系端点不存在。")
        if validate_relation_types(
            relation.relation_type,
            source.entity_type,
            target.entity_type,
            target_is_root=target.is_root,
        ):
            raise ValidationError(
                "关系类型与端点实体类型不匹配。"
            )
        if relation.relation_type == "CUSTOM_RELATION" and (
            not relation.custom_label
            or not relation.custom_definition
        ):
            raise ValidationError(
                "自定义关系必须提供自定义标签与定义。"
            )

    async def _validate_pending_connections(
        self,
        session: AsyncSession,
        domain_id: str,
        *,
        entity_id: str | None = None,
    ) -> None:
        statement = select(Relation).where(
            Relation.domain_id == domain_id,
            Relation.status == "PENDING_ADMISSION",
        )
        if entity_id is not None:
            statement = statement.where(
                (Relation.source_entity_id == entity_id)
                | (Relation.target_entity_id == entity_id)
            )
        relations = (
            await session.execute(statement)
        ).scalars().all()
        if not relations:
            return
        endpoint_ids = {
            endpoint
            for relation in relations
            for endpoint in (
                relation.source_entity_id,
                relation.target_entity_id,
            )
        }
        entities = (
            await session.execute(
                select(Entity).where(
                    Entity.id.in_(endpoint_ids)
                )
            )
        ).scalars().all()
        by_id = {entity.id: entity for entity in entities}
        invalid: list[str] = []
        for relation in relations:
            source = by_id.get(relation.source_entity_id)
            target = by_id.get(relation.target_entity_id)
            if source is None or target is None:
                invalid.append(relation.id)
                continue
            if validate_relation_types(
                relation.relation_type,
                source.entity_type,
                target.entity_type,
                target_is_root=target.is_root,
            ):
                invalid.append(relation.id)
        if invalid:
            raise ValidationError(
                "修改后会有待确认关系与端点类型不匹配，请先调整关系。",
                data={"invalid_relation_ids": invalid},
            )

    async def _validate_preview(
        self,
        session: AsyncSession,
        item,
        preview: dict,
    ) -> None:
        validate_preview_structure(preview)
        anchor_ids = {
            str(anchor.get("id") or "")
            for anchor in preview.get("anchors") or []
            if isinstance(anchor, dict) and anchor.get("id")
        }
        if anchor_ids:
            verified = set(
                (
                    await session.execute(
                        select(Entity.id).where(
                            Entity.domain_id == item.domain_id,
                            Entity.id.in_(anchor_ids),
                            Entity.status == "VERIFIED",
                        )
                    )
                )
                .scalars()
                .all()
            )
            missing = anchor_ids - verified
            if missing:
                raise ValidationError(
                    "整合预览引用的图谱节点已不存在或尚未确认。",
                    data={"missing_anchor_ids": sorted(missing)},
                )

    # ------------------------------------------------------------- accept
    async def accept(
        self,
        domain_id: str,
        *,
        entity_ids: list[str],
        relation_ids: list[str],
        decisions: list | None = None,
    ) -> dict:
        normalized_decisions = [
            (
                decision.model_dump()
                if hasattr(decision, "model_dump")
                else dict(decision)
            )
            for decision in (decisions or [])
        ]
        return await self._writer.confirm(
            domain_id,
            entity_ids=entity_ids,
            relation_ids=relation_ids,
            decisions=normalized_decisions,
        )

    # ------------------------------------------------------------- reject
    async def reject(
        self,
        domain_id: str,
        *,
        entity_ids: list[str],
        relation_ids: list[str],
    ) -> dict:
        async with self._session_factory() as session:
            domain = await session.get(SeedDomain, domain_id)
            if domain is None:
                raise NotFoundError(
                    "领域不存在或已被删除。",
                    code=DOMAIN_NOT_FOUND,
                )
            entities = await self._load_pending_entities(
                session, domain_id, entity_ids
            )
            relations = await self._load_pending_relations(
                session, domain_id, relation_ids
            )
            co_proposed = await self._co_proposed_entities(
                session, domain_id, relations
            )
            if co_proposed:
                entities.extend(co_proposed)
            entities = list(
                {entity.id: entity for entity in entities}.values()
            )
            entity_id_set = {entity.id for entity in entities}
            related_relation_ids: set[str] = set()
            if entity_id_set:
                related_relation_ids = set(
                    (
                        await session.execute(
                            select(Relation.id).where(
                                Relation.domain_id == domain_id,
                                Relation.status
                                == "PENDING_ADMISSION",
                                (Relation.source_entity_id.in_(
                                    entity_id_set
                                ))
                                | (Relation.target_entity_id.in_(
                                    entity_id_set
                                )),
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
            target_ids = (
                entity_id_set
                | {relation.id for relation in relations}
                | related_relation_ids
            )
            if not target_ids:
                return {
                    "rejected_entity_ids": [],
                    "rejected_relation_ids": [],
                }
            await session.execute(
                delete(EvidenceLink).where(
                    EvidenceLink.target_id.in_(target_ids)
                )
            )
            await session.execute(
                delete(KnowledgeIntegration).where(
                    KnowledgeIntegration.item_id.in_(target_ids)
                )
            )
            await session.execute(
                delete(BackgroundJob).where(
                    BackgroundJob.job_type
                    == "KNOWLEDGE_INTEGRATION",
                    BackgroundJob.pending_item_id.in_(target_ids),
                    BackgroundJob.status.in_(
                        ("PENDING", "RUNNING")
                    ),
                )
            )
            await session.execute(
                delete(ProposalJudgment).where(
                    ProposalJudgment.pending_item_id.in_(
                        target_ids
                    )
                )
            )
            if related_relation_ids:
                await session.execute(
                    delete(Relation).where(
                        Relation.id.in_(related_relation_ids)
                    )
                )
            if relations:
                await session.execute(
                    delete(Relation).where(
                        Relation.id.in_(
                            [relation.id for relation in relations]
                        )
                    )
                )
            if entity_id_set:
                await session.execute(
                    delete(Entity).where(
                        Entity.id.in_(entity_id_set),
                        Entity.is_root.is_(False),
                    )
                )
            await self._refresh_orphans(session, domain_id)
            await session.commit()
        return {
            "rejected_entity_ids": [
                entity.id for entity in entities
            ],
            "rejected_relation_ids": sorted(
                {relation.id for relation in relations}
                | related_relation_ids
            ),
        }

    # ------------------------------------------------------------ retries
    async def retry_integration(
        self, item_type: str, item_id: str
    ) -> dict:
        item_type = item_type.upper()
        async with self._session_factory() as session:
            item, _entity, _relation = await self._load_item(
                session, item_type, item_id
            )
            if item is None:
                raise NotFoundError(
                    "候选知识不存在或已处理。",
                    code=KNOWLEDGE_NOT_FOUND,
                )
            integration = await session.get(
                KnowledgeIntegration, item_id
            )
            if integration is None:
                integration = KnowledgeIntegration(
                    item_id=item_id,
                    item_type=item_type,
                    domain_id=item.domain_id,
                    judgment_id=item.judgment_id,
                    status="REINTEGRATING",
                )
                session.add(integration)
            else:
                integration.status = "REINTEGRATING"
                integration.error_message = None
                integration.updated_at = utcnow()
            await session.commit()
        job: dict = {}
        if self._integration_enqueuer is not None:
            try:
                job = await self._integration_enqueuer(item_id)
            except Exception:
                logger.exception(
                    "候选知识整合重试入队失败 item=%s", item_id
                )
                raise ConflictError(
                    "整合重试入队失败，请稍后再试。"
                )
        return {
            "item_type": item_type,
            "item_id": item_id,
            "job_id": job.get("job_id"),
            "status": job.get("status") or "REINTEGRATING",
        }

    async def set_orphan_only(
        self, item_type: str, item_id: str
    ) -> dict:
        item_type = item_type.upper()
        async with self._session_factory() as session:
            item, _entity, _relation = await self._load_item(
                session, item_type, item_id
            )
            if item is None:
                raise NotFoundError(
                    "候选知识不存在或已处理。",
                    code=KNOWLEDGE_NOT_FOUND,
                )
            integration = await session.get(
                KnowledgeIntegration, item_id
            )
            if integration is None:
                integration = KnowledgeIntegration(
                    item_id=item_id,
                    item_type=item_type,
                    domain_id=item.domain_id,
                    judgment_id=item.judgment_id,
                    status="READY",
                )
                session.add(integration)
            preview = _json_dict(integration.preview_json)
            preview["mode"] = "ORPHAN_ONLY"
            integration.preview_json = json.dumps(
                preview, ensure_ascii=False
            )
            integration.status = "READY"
            integration.error_message = None
            integration.updated_at = utcnow()
            await session.commit()
        return await self.get(item_type, item_id)

    # ------------------------------------------------------------ helpers
    async def _load_pending(
        self,
        session: AsyncSession,
        domain_id: str | None,
    ) -> tuple[list[Entity], list[Relation]]:
        entity_stmt = select(Entity).where(
            Entity.status == "PENDING_ADMISSION",
            Entity.is_root.is_(False),
        )
        relation_stmt = select(Relation).where(
            Relation.status == "PENDING_ADMISSION"
        )
        if domain_id is not None:
            entity_stmt = entity_stmt.where(
                Entity.domain_id == domain_id
            )
            relation_stmt = relation_stmt.where(
                Relation.domain_id == domain_id
            )
        entities = list(
            (
                await session.execute(
                    entity_stmt.order_by(
                        Entity.created_at, Entity.normalized_name
                    )
                )
            )
            .scalars()
            .all()
        )
        relations = list(
            (
                await session.execute(
                    relation_stmt.order_by(
                        Relation.created_at, Relation.id
                    )
                )
            )
            .scalars()
            .all()
        )
        return entities, relations

    async def _load_item(
        self,
        session: AsyncSession,
        item_type: str,
        item_id: str,
    ) -> tuple[object | None, Entity | None, Relation | None]:
        if item_type == "ENTITY":
            entity = await session.get(Entity, item_id)
            if (
                entity is None
                or entity.status != "PENDING_ADMISSION"
                or entity.is_root
            ):
                return None, None, None
            return entity, entity, None
        if item_type == "RELATION":
            relation = await session.get(Relation, item_id)
            if (
                relation is None
                or relation.status != "PENDING_ADMISSION"
            ):
                return None, None, None
            return relation, None, relation
        raise ValidationError("候选知识类型不受支持。")

    async def _load_pending_entities(
        self,
        session: AsyncSession,
        domain_id: str,
        entity_ids: list[str],
    ) -> list[Entity]:
        if not entity_ids:
            return []
        rows = list(
            (
                await session.execute(
                    select(Entity).where(
                        Entity.domain_id == domain_id,
                        Entity.id.in_(entity_ids),
                        Entity.status == "PENDING_ADMISSION",
                        Entity.is_root.is_(False),
                    )
                )
            )
            .scalars()
            .all()
        )
        if len(rows) != len(set(entity_ids)):
            raise NotFoundError(
                "部分知识候选不存在或已处理。",
                code=KNOWLEDGE_NOT_FOUND,
            )
        return rows

    async def _load_pending_relations(
        self,
        session: AsyncSession,
        domain_id: str,
        relation_ids: list[str],
    ) -> list[Relation]:
        if not relation_ids:
            return []
        rows = list(
            (
                await session.execute(
                    select(Relation).where(
                        Relation.domain_id == domain_id,
                        Relation.id.in_(relation_ids),
                        Relation.status == "PENDING_ADMISSION",
                    )
                )
            )
            .scalars()
            .all()
        )
        if len(rows) != len(set(relation_ids)):
            raise NotFoundError(
                "部分关系候选不存在或已处理。",
                code=KNOWLEDGE_NOT_FOUND,
            )
        return rows

    async def _co_proposed_entities(
        self,
        session: AsyncSession,
        domain_id: str,
        relations: list[Relation],
    ) -> list[Entity]:
        """Pending endpoints created together with a rejected relation."""

        if not relations:
            return []
        endpoint_ids = {
            endpoint
            for relation in relations
            for endpoint in (
                relation.source_entity_id,
                relation.target_entity_id,
            )
        }
        if not endpoint_ids:
            return []
        rows = list(
            (
                await session.execute(
                    select(Entity).where(
                        Entity.id.in_(endpoint_ids),
                        Entity.domain_id == domain_id,
                        Entity.status == "PENDING_ADMISSION",
                        Entity.is_root.is_(False),
                        Entity.is_inferred.is_(True),
                    )
                )
            )
            .scalars()
            .all()
        )
        by_id = {entity.id: entity for entity in rows}
        found: list[Entity] = []
        seen: set[str] = set()
        for relation in relations:
            if not relation.judgment_id:
                continue
            for endpoint_id in (
                relation.source_entity_id,
                relation.target_entity_id,
            ):
                entity = by_id.get(endpoint_id)
                if (
                    entity is None
                    or entity.id in seen
                    or entity.judgment_id != relation.judgment_id
                ):
                    continue
                seen.add(entity.id)
                found.append(entity)
        return found

    async def _ensure_integrations(
        self,
        session: AsyncSession,
        entities: list[Entity],
        relations: list[Relation],
    ) -> None:
        item_ids = [
            *[entity.id for entity in entities],
            *[relation.id for relation in relations],
        ]
        if not item_ids:
            return
        existing = set(
            (
                await session.execute(
                    select(KnowledgeIntegration.item_id).where(
                        KnowledgeIntegration.item_id.in_(item_ids)
                    )
                )
            )
            .scalars()
            .all()
        )
        created = 0
        for entity in entities:
            if entity.id in existing:
                continue
            session.add(
                KnowledgeIntegration(
                    item_id=entity.id,
                    item_type="ENTITY",
                    domain_id=entity.domain_id,
                    judgment_id=entity.judgment_id,
                    status="NOT_STARTED",
                )
            )
            created += 1
        for relation in relations:
            if relation.id in existing:
                continue
            session.add(
                KnowledgeIntegration(
                    item_id=relation.id,
                    item_type="RELATION",
                    domain_id=relation.domain_id,
                    judgment_id=relation.judgment_id,
                    status="NOT_STARTED",
                )
            )
            created += 1
        if created:
            await session.flush()

    async def _build_items(
        self,
        session: AsyncSession,
        entities: list[Entity],
        relations: list[Relation],
        *,
        domain_id: str | None,
    ) -> list[dict]:
        all_ids = {
            *[entity.id for entity in entities],
            *[relation.id for relation in relations],
        }
        if not all_ids:
            return []
        integrations = {
            row.item_id: row
            for row in (
                await session.execute(
                    select(KnowledgeIntegration).where(
                        KnowledgeIntegration.item_id.in_(all_ids)
                    )
                )
            )
            .scalars()
            .all()
        }
        judgments = list(
            (
                await session.execute(
                    select(ProposalJudgment).where(
                        ProposalJudgment.pending_item_id.in_(all_ids)
                    )
                )
            )
            .scalars()
            .all()
        )
        judgment_ids = {
            item.judgment_id
            for item in [*entities, *relations]
            if item.judgment_id
        }
        if judgment_ids:
            judgments.extend(
                (
                    await session.execute(
                        select(ProposalJudgment).where(
                            ProposalJudgment.id.in_(judgment_ids)
                        )
                    )
                )
                .scalars()
                .all()
            )
        judgment_by_pending: dict[str, ProposalJudgment] = {}
        judgment_by_id: dict[str, ProposalJudgment] = {}
        for judgment in judgments:
            judgment_by_id[judgment.id] = judgment
            if judgment.pending_item_id:
                judgment_by_pending[
                    judgment.pending_item_id
                ] = judgment

        links = list(
            (
                await session.execute(
                    select(EvidenceLink, Source)
                    .join(
                        Source,
                        Source.id == EvidenceLink.source_id,
                    )
                    .where(EvidenceLink.target_id.in_(all_ids))
                )
            ).all()
        )
        links_by_target: dict[
            str, list[tuple[EvidenceLink, Source]]
        ] = defaultdict(list)
        for link, source in links:
            links_by_target[link.target_id].append((link, source))

        domain_ids = {
            item.domain_id for item in [*entities, *relations]
        }
        domains = {
            domain.id: domain
            for domain in (
                await session.execute(
                    select(SeedDomain).where(
                        SeedDomain.id.in_(domain_ids)
                    )
                )
            )
            .scalars()
            .all()
        }

        endpoint_ids = {
            endpoint
            for relation in relations
            for endpoint in (
                relation.source_entity_id,
                relation.target_entity_id,
            )
        } - all_ids
        endpoint_entities: dict[str, Entity] = {}
        if endpoint_ids:
            endpoint_entities = {
                entity.id: entity
                for entity in (
                    await session.execute(
                        select(Entity).where(
                            Entity.id.in_(endpoint_ids)
                        )
                    )
                )
                .scalars()
                .all()
            }
        names = {
            entity.id: entity.name for entity in entities
        }
        names.update(
            {
                entity.id: entity.name
                for entity in endpoint_entities.values()
            }
        )

        pending_entity_ids = {entity.id for entity in entities}
        relations_by_entity: dict[str, list[Relation]] = defaultdict(
            list
        )
        for relation in relations:
            relations_by_entity[relation.source_entity_id].append(
                relation
            )
            relations_by_entity[relation.target_entity_id].append(
                relation
            )
        entity_status = {
            entity.id: entity.status for entity in entities
        }
        entity_status.update(
            {
                entity.id: entity.status
                for entity in endpoint_entities.values()
            }
        )

        items: list[dict] = []
        for entity in entities:
            judgment = (
                judgment_by_pending.get(entity.id)
                or judgment_by_id.get(entity.judgment_id or "")
            )
            items.append(
                self._entity_item(
                    entity,
                    domain=domains.get(entity.domain_id),
                    integration=integrations.get(entity.id),
                    judgment=judgment,
                    links=[
                        pair
                        for pair in links_by_target.get(
                            entity.id, []
                        )
                    ],
                    pending_relations=relations_by_entity.get(
                        entity.id, []
                    ),
                    names=names,
                    entity_status=entity_status,
                    pending_entity_ids=pending_entity_ids,
                )
            )
        for relation in relations:
            judgment = (
                judgment_by_pending.get(relation.id)
                or judgment_by_id.get(relation.judgment_id or "")
            )
            items.append(
                self._relation_item(
                    relation,
                    domain=domains.get(relation.domain_id),
                    integration=integrations.get(relation.id),
                    judgment=judgment,
                    links=links_by_target.get(relation.id, []),
                    names=names,
                    entity_status=entity_status,
                    pending_entity_ids=pending_entity_ids,
                )
            )
        items.sort(
            key=lambda item: (
                item["kind"] != "ENTITY",
                item.get("created_at") or "",
            )
        )
        return items

    def _entity_item(
        self,
        entity: Entity,
        *,
        domain: SeedDomain | None,
        integration: KnowledgeIntegration | None,
        judgment: ProposalJudgment | None,
        links: list[tuple[EvidenceLink, Source]],
        pending_relations: list[Relation],
        names: dict[str, str],
        entity_status: dict[str, str],
        pending_entity_ids: set[str],
    ) -> dict:
        anchors: list[str] = []
        seen: set[str] = set()
        for relation in pending_relations:
            other_id = (
                relation.target_entity_id
                if relation.source_entity_id == entity.id
                else relation.source_entity_id
            )
            if (
                entity_status.get(other_id) != "VERIFIED"
                or other_id in pending_entity_ids
            ):
                continue
            name = names.get(other_id)
            if name and name not in seen:
                seen.add(name)
                anchors.append(name)
                if len(anchors) >= 5:
                    break
        return {
            "kind": "ENTITY",
            "id": entity.id,
            "domain_id": entity.domain_id,
            "domain_name": domain.name if domain else None,
            "name": entity.name,
            "entity_type": entity.entity_type,
            "custom_label": entity.custom_label,
            "custom_definition": entity.custom_definition,
            "aliases": _json_list(entity.aliases_json),
            "status": "PENDING_CONFIRMATION",
            "trust": (
                "INFERRED" if entity.is_inferred else "FACT"
            ),
            "judgment_id": entity.judgment_id,
            "judgment": self._judgment_payload(judgment),
            "anchor_names": anchors,
            "pending_relation_count": len(pending_relations),
            "confidence_score": entity.confidence_score,
            "evidence_count": len(links),
            "evidence_quotes": [
                link.evidence_quote
                for link, _source in links
                if link.evidence_quote
            ][:3],
            "evidence_links": self._evidence_links(links),
            "references": self._references(judgment),
            "inline_issues": self._inline_issues(
                integration, judgment
            ),
            "integration": self._integration_payload(integration),
            "created_at": _iso_utc(entity.created_at),
        }

    def _relation_item(
        self,
        relation: Relation,
        *,
        domain: SeedDomain | None,
        integration: KnowledgeIntegration | None,
        judgment: ProposalJudgment | None,
        links: list[tuple[EvidenceLink, Source]],
        names: dict[str, str],
        entity_status: dict[str, str],
        pending_entity_ids: set[str],
    ) -> dict:
        source_status = entity_status.get(
            relation.source_entity_id
        )
        target_status = entity_status.get(
            relation.target_entity_id
        )
        return {
            "kind": "RELATION",
            "id": relation.id,
            "domain_id": relation.domain_id,
            "domain_name": domain.name if domain else None,
            "source_entity_id": relation.source_entity_id,
            "target_entity_id": relation.target_entity_id,
            "source_name": names.get(
                relation.source_entity_id, "（未知实体）"
            ),
            "target_name": names.get(
                relation.target_entity_id, "（未知实体）"
            ),
            "source_status": source_status,
            "target_status": target_status,
            "source_is_existing": (
                source_status == "VERIFIED"
                and relation.source_entity_id
                not in pending_entity_ids
            ),
            "target_is_existing": (
                target_status == "VERIFIED"
                and relation.target_entity_id
                not in pending_entity_ids
            ),
            "relation_type": relation.relation_type,
            "custom_label": relation.custom_label,
            "custom_definition": relation.custom_definition,
            "status": "PENDING_CONFIRMATION",
            "trust": (
                "INFERRED" if relation.is_inferred else "FACT"
            ),
            "judgment_id": relation.judgment_id,
            "judgment": self._judgment_payload(judgment),
            "confidence_score": relation.confidence_score,
            "evidence_count": len(links),
            "evidence_quotes": [
                link.evidence_quote
                for link, _source in links
                if link.evidence_quote
            ][:3],
            "evidence_links": self._evidence_links(links),
            "references": self._references(judgment),
            "inline_issues": self._inline_issues(
                integration, judgment
            ),
            "integration": self._integration_payload(integration),
            "created_at": _iso_utc(relation.created_at),
        }

    @staticmethod
    def _evidence_links(
        links: list[tuple[EvidenceLink, Source]],
    ) -> list[dict]:
        return [
            {
                "quote": link.evidence_quote,
                "source_title": source.title,
                "source_url": source.url
                or link.verification_url,
            }
            for link, source in links
            if link.evidence_quote
        ][:8]

    @staticmethod
    def _judgment_payload(
        judgment: ProposalJudgment | None,
    ) -> dict | None:
        if judgment is None:
            return None
        validation = _json_dict(judgment.validation_json)
        return {
            "judgment_id": judgment.id,
            "proposal_kind": judgment.proposal_kind,
            "origin": judgment.origin,
            "status": judgment.status,
            "verdict": judgment.verdict,
            "reasons": _json_list(judgment.reasons_json),
            "warnings": list(
                validation.get("warnings") or []
            ),
            "trust": validation.get("trust"),
            "created_at": _iso_utc(judgment.created_at),
        }

    @staticmethod
    def _references(
        judgment: ProposalJudgment | None,
    ) -> list[dict]:
        if judgment is None:
            return []
        validation = _json_dict(judgment.validation_json)
        references = validation.get("references")
        if isinstance(references, list):
            return [
                {
                    "title": item.get("title"),
                    "url": item.get("url"),
                    "snippet": item.get("snippet"),
                }
                for item in references
                if isinstance(item, dict) and item.get("url")
            ][:8]
        web = _json_dict(judgment.web_verification_json)
        return [
            {
                "title": item.get("title"),
                "url": item.get("url"),
                "snippet": item.get("snippet"),
            }
            for item in (web.get("results") or [])
            if isinstance(item, dict) and item.get("url")
        ][:8]

    @staticmethod
    def _inline_issues(
        integration: KnowledgeIntegration | None,
        judgment: ProposalJudgment | None,
    ) -> list[str]:
        issues: list[str] = []
        if integration is not None and integration.error_message:
            issues.append(integration.error_message)
        if judgment is not None:
            validation = _json_dict(judgment.validation_json)
            issues.extend(
                str(item)
                for item in (
                    validation.get("hard_errors") or []
                )
                if str(item).strip()
            )
        return list(dict.fromkeys(issues))[:5]

    @staticmethod
    def _integration_payload(
        integration: KnowledgeIntegration | None,
    ) -> dict:
        if integration is None:
            return {
                "status": "NOT_STARTED",
                "preview": None,
                "error_message": None,
                "attempts": 0,
                "generated_at": None,
            }
        preview = (
            _json_dict(integration.preview_json)
            if integration.status == "READY"
            else None
        )
        return {
            "status": integration.status,
            "preview": preview,
            "error_message": integration.error_message,
            "attempts": integration.attempts,
            "generated_at": _iso_utc(integration.generated_at),
        }

    async def _refresh_orphans(
        self,
        session: AsyncSession,
        domain_id: str,
    ) -> None:
        entities = list(
            (
                await session.execute(
                    select(Entity).where(
                        Entity.domain_id == domain_id,
                        Entity.is_root.is_(False),
                    )
                )
            )
            .scalars()
            .all()
        )
        if not entities:
            return
        rows = (
            await session.execute(
                select(
                    Relation.source_entity_id,
                    Relation.target_entity_id,
                ).where(
                    Relation.domain_id == domain_id,
                    Relation.status == "VERIFIED",
                    Relation.superseded_at.is_(None),
                )
            )
        ).all()
        linked = {
            endpoint
            for source_id, target_id in rows
            for endpoint in (source_id, target_id)
        }
        now = utcnow()
        for entity in entities:
            entity.is_orphan = entity.id not in linked
            entity.updated_at = now


__all__ = ["KnowledgeCandidateService"]
