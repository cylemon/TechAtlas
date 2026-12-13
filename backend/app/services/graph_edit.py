from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.capabilities.graph_edits import (
    GraphEntityEditInput,
    GraphRelationEditInput,
    _plan_entity_edit,
    _plan_relation_edit,
)
from app.db.base import utcnow
from app.db.models import Entity, Relation
from app.errors import ConflictError, NotFoundError, ValidationError
from app.normalization import normalize_name
from app.ontology import validate_relation_types

logger = logging.getLogger("techatlas.graph_edit")

RelinkEnqueuer = Callable[..., Awaitable[dict]]


def _parse_timestamp(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.strip())
    except ValueError as exc:
        raise ValidationError(
            "expected_updated_at 必须是 ISO 8601 时间。"
        ) from exc
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(UTC).replace(tzinfo=None)
    return parsed


def _same_timestamp(left: datetime, right: datetime) -> bool:
    return abs((left - right).total_seconds()) < 0.001


class GraphEditService:
    """Direct, user-initiated edits from the graph inspector.

    The service reuses the same planning/validation code as the
    ``GRAPH_EDIT`` action execution, but skips the confirmation card because
    the user is already editing inside the graph UI. Direct edits are marked
    ``USER_DIRECT`` and never create evidence links.
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        relink_enqueuer: RelinkEnqueuer | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._relink_enqueuer = relink_enqueuer

    async def update_entity(
        self,
        entity_id: str,
        edit: GraphEntityEditInput,
        *,
        expected_updated_at: str | None = None,
    ) -> dict:
        if edit.entity_id != entity_id:
            raise ValidationError("实体 ID 与路径不一致。")
        async with self._session_factory() as session:
            existing = await session.get(Entity, entity_id)
            if existing is None:
                raise NotFoundError("实体不存在或已被删除。")
            if existing.is_root:
                raise ValidationError(
                    "领域根节点请通过领域编辑修改名称。"
                )
            self._check_timestamp(
                existing.updated_at, expected_updated_at
            )
            plan = await _plan_entity_edit(
                session,
                existing.domain_id,
                edit,
            )
            entity = plan["existing"]
            assert entity is not None
            final = plan["final"]
            if final["entity_type"] != entity.entity_type:
                await self._ensure_entity_type_keeps_relations(
                    session,
                    entity,
                    final["entity_type"],
                )
            entity.name = final["name"]
            entity.normalized_name = normalize_name(final["name"])
            entity.aliases_json = json.dumps(
                final["aliases"], ensure_ascii=False
            )
            entity.entity_type = final["entity_type"]
            entity.is_custom = final["entity_type"] == "CUSTOM_ENTITY"
            entity.custom_label = final["custom_label"]
            entity.custom_definition = final["custom_definition"]
            entity.proposed_by = "USER_DIRECT"
            entity.updated_at = utcnow()
            await session.commit()
            return {
                "target_id": entity.id,
                "target_type": "ENTITY",
                "changes": plan["changes"],
                "updated_at": entity.updated_at.isoformat(),
            }

    async def update_relation(
        self,
        relation_id: str,
        edit: GraphRelationEditInput,
        *,
        expected_updated_at: str | None = None,
    ) -> dict:
        if edit.relation_id != relation_id:
            raise ValidationError("关系 ID 与路径不一致。")
        async with self._session_factory() as session:
            existing = await session.get(Relation, relation_id)
            if existing is None:
                raise NotFoundError("关系不存在或已被删除。")
            if existing.superseded_at is not None:
                raise ValidationError(
                    "已替代的关系仅保留审计记录，不能再编辑。"
                )
            self._check_timestamp(
                existing.updated_at, expected_updated_at
            )
            plan = await _plan_relation_edit(
                session,
                existing.domain_id,
                edit,
            )
            relation = plan["existing"]
            assert relation is not None
            source = plan["source_entity"]
            target = plan["target_entity"]
            if source.is_root or target.is_root:
                raise ValidationError(
                    "领域根节点相关的关系请通过领域编辑修改。"
                )
            final = plan["final"]
            relation.relation_type = final["relation_type"]
            relation.is_custom = (
                final["relation_type"] == "CUSTOM_RELATION"
            )
            relation.custom_label = final["custom_label"]
            relation.custom_definition = final["custom_definition"]
            relation.proposed_by = "USER_DIRECT"
            relation.updated_at = utcnow()
            domain_id = relation.domain_id
            endpoint_ids = [
                relation.source_entity_id,
                relation.target_entity_id,
            ]
            await session.commit()
            payload = {
                "target_id": relation.id,
                "target_type": "RELATION",
                "changes": plan["changes"],
                "updated_at": relation.updated_at.isoformat(),
            }
        await self._enqueue_relink(domain_id, endpoint_ids)
        return payload

    @staticmethod
    async def _ensure_entity_type_keeps_relations(
        session: AsyncSession,
        entity: Entity,
        new_type: str,
    ) -> None:
        relations = (
            (
                await session.execute(
                    select(Relation).where(
                        Relation.domain_id == entity.domain_id,
                        Relation.status == "VERIFIED",
                        Relation.superseded_at.is_(None),
                        or_(
                            Relation.source_entity_id == entity.id,
                            Relation.target_entity_id == entity.id,
                        ),
                    )
                )
            )
            .scalars()
            .all()
        )
        for relation in relations:
            other_id = (
                relation.target_entity_id
                if relation.source_entity_id == entity.id
                else relation.source_entity_id
            )
            other = await session.get(Entity, other_id)
            if other is None:
                continue
            if relation.source_entity_id == entity.id:
                error = validate_relation_types(
                    relation.relation_type,
                    new_type,
                    other.entity_type,
                    target_is_root=bool(other.is_root),
                )
            else:
                error = validate_relation_types(
                    relation.relation_type,
                    other.entity_type,
                    new_type,
                    target_is_root=bool(entity.is_root),
                )
            if error:
                raise ValidationError(
                    "新实体类型会使现有关系不符合本体，"
                    "请先调整相关关系。"
                )

    @staticmethod
    def _check_timestamp(
        current: datetime,
        expected: str | None,
    ) -> None:
        if not expected:
            return
        if not _same_timestamp(current, _parse_timestamp(expected)):
            raise ConflictError(
                "图谱内容已变化，请刷新详情后重试。"
            )

    async def _enqueue_relink(
        self,
        domain_id: str,
        entity_ids: list[str],
    ) -> None:
        if self._relink_enqueuer is None:
            return
        try:
            await self._relink_enqueuer(
                domain_id,
                entity_ids=list(dict.fromkeys(entity_ids)),
                trigger_source="EVENT",
            )
        except Exception as exc:  # noqa: BLE001 - edit already committed
            logger.warning(
                "直接编辑后关系重算入队失败 entity_ids=%s error=%s",
                entity_ids,
                type(exc).__name__,
            )
