from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Awaitable, Callable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.base import utcnow
from app.db.models import (
    Entity,
    KnowledgeIntegration,
    Relation,
    SeedDomain,
)
from app.errors import (
    ConflictError,
    NotFoundError,
    ValidationError,
)
from app.normalization import normalize_name
from app.ontology import validate_relation_types
from app.workflows.knowledge_judgment import ENTITY_TYPES

logger = logging.getLogger("techatlas.knowledge_integration_writer")

BridgeEnqueuer = Callable[[str, list[str]], Awaitable[dict]]
RelinkEnqueuer = Callable[..., Awaitable[dict]]

KNOWLEDGE_NOT_FOUND = 40407
KNOWLEDGE_INVALID_RELATION = 42205
KNOWLEDGE_INTEGRATION_INVALID = 42206


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _dump(value) -> str:
    return json.dumps(value, ensure_ascii=False)


def _json_dict(value: str | None) -> dict:
    if not value:
        return {}
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _preview_list(preview: dict, key: str) -> list[dict]:
    value = preview.get(key)
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def prune_preview(preview: dict) -> dict:
    """Drop edges whose edited-away intermediate node no longer exists.

    Editing a preview is deterministic: removing a proposed node should not
    leave dangling relation/path suggestions, but it also should not force
    the user to remove each dependent entry by hand.
    """

    if not isinstance(preview, dict):
        return preview
    node_ids = {
        str(node.get("temp_id") or "")
        for node in _preview_list(preview, "proposed_nodes")
    }
    node_ids.discard("")
    warnings = [
        str(item)
        for item in (preview.get("warnings") or [])
        if str(item).strip()
    ]

    def _dangling(ref: object) -> bool:
        text = str(ref or "")
        return text.startswith("pn_") and text not in node_ids

    kept_relations: list[dict] = []
    for relation in _preview_list(preview, "proposed_relations"):
        if _dangling(relation.get("source_ref")) or _dangling(
            relation.get("target_ref")
        ):
            warnings.append(
                "中间节点被移除，依赖它的关系建议已一并删除。"
            )
            continue
        kept_relations.append(relation)

    kept_paths: list[dict] = []
    for path in _preview_list(preview, "proposed_paths"):
        if any(
            _dangling(step.get("source_ref"))
            or _dangling(step.get("target_ref"))
            for step in (path.get("steps") or [])
            if isinstance(step, dict)
        ):
            warnings.append(
                "中间节点被移除，依赖它的路径建议已一并删除。"
            )
            continue
        kept_paths.append(path)

    preview["proposed_relations"] = kept_relations
    preview["proposed_paths"] = kept_paths
    preview["warnings"] = list(dict.fromkeys(warnings))
    return preview


def validate_preview_structure(preview: dict) -> None:
    """Reject malformed previews before they are stored or applied."""

    if not isinstance(preview, dict):
        raise ValidationError(
            "整合预览格式不正确。",
            code=KNOWLEDGE_INTEGRATION_INVALID,
        )
    node_ids = {
        str(node.get("temp_id") or "")
        for node in _preview_list(preview, "proposed_nodes")
    }
    node_ids.discard("")
    anchor_ids = {
        str(anchor.get("id") or "")
        for anchor in _preview_list(preview, "anchors")
    }
    anchor_ids.discard("")
    allowed_refs = {"ITEM", *node_ids, *anchor_ids}
    if len(node_ids) != len(
        _preview_list(preview, "proposed_nodes")
    ):
        raise ValidationError(
            "整合预览存在重复或缺少标识的中间节点。",
            code=KNOWLEDGE_INTEGRATION_INVALID,
        )
    for node in _preview_list(preview, "proposed_nodes"):
        entity_type = str(node.get("entity_type") or "")
        if entity_type not in ENTITY_TYPES or (
            entity_type == "CUSTOM_ENTITY"
        ):
            raise ValidationError(
                "整合预览包含不受支持的中间节点类型。",
                code=KNOWLEDGE_INTEGRATION_INVALID,
            )
    for relation in _preview_list(
        preview, "proposed_relations"
    ):
        relation_type = str(relation.get("relation_type") or "")
        if (
            not str(relation.get("temp_id") or "")
            or not relation_type
            or relation_type == "CUSTOM_RELATION"
        ):
            raise ValidationError(
                "整合预览包含不完整或不受支持的关系建议。",
                code=KNOWLEDGE_INTEGRATION_INVALID,
            )
        for key in ("source_ref", "target_ref"):
            ref = str(relation.get(key) or "")
            if ref not in allowed_refs:
                raise ValidationError(
                    "整合预览引用了不存在的节点。",
                    code=KNOWLEDGE_INTEGRATION_INVALID,
                )
    for path in _preview_list(preview, "proposed_paths"):
        steps = path.get("steps")
        if not isinstance(steps, list):
            raise ValidationError(
                "整合预览路径格式不正确。",
                code=KNOWLEDGE_INTEGRATION_INVALID,
            )
        for step in steps:
            if not isinstance(step, dict) or str(
                step.get("relation_type") or ""
            ) == "CUSTOM_RELATION":
                raise ValidationError(
                    "整合预览路径格式不正确。",
                    code=KNOWLEDGE_INTEGRATION_INVALID,
                )
            for key in ("source_ref", "target_ref"):
                if str(step.get(key) or "") not in allowed_refs:
                    raise ValidationError(
                        "整合预览路径引用了不存在的节点。",
                        code=KNOWLEDGE_INTEGRATION_INVALID,
                    )
    for replacement in _preview_list(
        preview, "proposed_replacements"
    ):
        if not str(replacement.get("relation_id") or ""):
            raise ValidationError(
                "整合预览缺少需要替代的关系。",
                code=KNOWLEDGE_INTEGRATION_INVALID,
            )
        steps = replacement.get("replacement_steps")
        if not isinstance(steps, list) or not steps:
            raise ValidationError(
                "整合预览替代路径为空。",
                code=KNOWLEDGE_INTEGRATION_INVALID,
            )
        for step in steps:
            if not isinstance(step, dict):
                raise ValidationError(
                    "整合预览替代路径格式不正确。",
                    code=KNOWLEDGE_INTEGRATION_INVALID,
                )
            if str(
                step.get("relation_type") or ""
            ) == "CUSTOM_RELATION":
                raise ValidationError(
                    "整合预览替代路径包含不受支持的关系类型。",
                    code=KNOWLEDGE_INTEGRATION_INVALID,
                )


class KnowledgeIntegrationWriter:
    """Apply accepted integration proposals and verify candidate rows.

    Planning never writes the graph. This writer is the only place where an
    accepted preview turns into entities/relations, and it does so in the
    same transaction that moves the candidates out of ``PENDING_ADMISSION``.
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        relation_review=None,
        bridge_enqueuer: BridgeEnqueuer | None = None,
        relink_enqueuer: RelinkEnqueuer | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._relation_review = relation_review
        self._bridge_enqueuer = bridge_enqueuer
        self._relink_enqueuer = relink_enqueuer

    async def confirm(
        self,
        domain_id: str,
        *,
        entity_ids: list[str],
        relation_ids: list[str],
        decisions: list[dict] | None = None,
    ) -> dict:
        requested_entities = list(dict.fromkeys(entity_ids))
        requested_relations = list(dict.fromkeys(relation_ids))
        if not requested_entities and not requested_relations:
            raise ValidationError("请选择要确认的候选知识。")
        decision_map: dict[tuple[str, str], dict] = {}
        for decision in decisions or []:
            item_type = str(decision.get("item_type") or "")
            item_id = str(decision.get("item_id") or "")
            if not item_type or not item_id:
                raise ValidationError(
                    "候选知识决策缺少条目。"
                )
            key = (item_type, item_id)
            if key in decision_map:
                raise ValidationError(
                    "同一候选知识不能提交多个决策。"
                )
            mode = str(decision.get("mode") or "INTEGRATE")
            if mode not in {"INTEGRATE", "ORPHAN_ONLY"}:
                raise ValidationError(
                    "候选知识确认方式不受支持。"
                )
            accepted = decision.get("accepted_proposal_ids")
            if accepted is not None and not isinstance(
                accepted, list
            ):
                raise ValidationError(
                    "整合建议选择格式不正确。"
                )
            decision_map[key] = {
                "mode": mode,
                "accepted_proposal_ids": (
                    None
                    if accepted is None
                    else [
                        str(item) for item in accepted
                    ]
                ),
            }
        selected_keys = {
            *[("ENTITY", item_id) for item_id in requested_entities],
            *[("RELATION", item_id) for item_id in requested_relations],
        }
        unknown = set(decision_map) - selected_keys
        if unknown:
            raise ValidationError(
                "决策中包含未选中的候选知识。"
            )

        integration_results: list[dict] = []
        warnings: list[str] = []
        created_entity_ids: list[str] = []
        created_relation_ids: list[str] = []
        replacement_relation_ids: list[str] = []
        replaced_relation_ids: list[str] = []
        affected_entity_ids: set[str] = set()

        async with self._session_factory() as session:
            domain = await session.get(SeedDomain, domain_id)
            if domain is None:
                raise NotFoundError(
                    "领域不存在或已被删除。", code=40403
                )
            entities = await self._load_entities(
                session, domain_id, requested_entities
            )
            relations = await self._load_relations(
                session, domain_id, requested_relations
            )
            co_proposed = await self._co_proposed_endpoints(
                session, domain_id, relations
            )
            requested_entity_set = set(requested_entities)
            auto_entities = [
                entity
                for entity in co_proposed
                if entity.id not in requested_entity_set
            ]
            entities.extend(auto_entities)
            entities = list(
                {
                    entity.id: entity for entity in entities
                }.values()
            )
            auto_entity_ids = {
                entity.id for entity in auto_entities
            }
            selected_keys.update(
                {("ENTITY", entity.id) for entity in auto_entities}
            )
            entity_by_id = {entity.id: entity for entity in entities}
            relation_by_id = {
                relation.id: relation for relation in relations
            }

            decision_by_key: dict[tuple[str, str], dict] = {}
            for key in selected_keys:
                if (
                    key[0] == "ENTITY"
                    and key[1] in auto_entity_ids
                    and key not in decision_map
                ):
                    # Co-proposed endpoints are structural context for the
                    # relation. Confirm them with the group, but do not apply
                    # their own integration preview unless the user selected
                    # them explicitly.
                    decision_by_key[key] = {
                        "mode": "ORPHAN_ONLY",
                        "accepted_proposal_ids": None,
                    }
                    continue
                base = decision_map.get(
                    key, {"mode": "INTEGRATE"}
                )
                decision_by_key[key] = {
                    "mode": base.get("mode") or "INTEGRATE",
                    "accepted_proposal_ids": base.get(
                        "accepted_proposal_ids"
                    ),
                }

            integrations = await self._load_integrations(
                session,
                domain_id,
                [
                    *[entity.id for entity in entities],
                    *requested_relations,
                ],
            )
            for key in selected_keys:
                item_type, item_id = key
                integration = integrations.get(item_id)
                if (
                    key not in decision_map
                    and integration is not None
                    and _json_dict(
                        integration.preview_json
                    ).get("mode")
                    == "ORPHAN_ONLY"
                ):
                    decision_by_key[key]["mode"] = "ORPHAN_ONLY"
                decision = decision_by_key[key]
                if integration is None:
                    integration = KnowledgeIntegration(
                        item_id=item_id,
                        item_type=item_type,
                        domain_id=domain_id,
                        status="NOT_STARTED",
                    )
                    session.add(integration)
                    integrations[item_id] = integration
                if decision["mode"] == "ORPHAN_ONLY":
                    continue
                if integration.status in {
                    "RUNNING",
                    "REINTEGRATING",
                }:
                    raise ConflictError(
                        "候选知识仍在整合中，请稍后再确认。",
                        data={"item_id": item_id},
                    )
                if integration.status == "FAILED":
                    raise ConflictError(
                        "候选知识整合失败，请重试或选择仅新增孤岛。",
                        data={"item_id": item_id},
                    )

            # Verify entity rows first. A relation cannot be admitted while
            # one endpoint is still pending.
            for entity in entities:
                entity.status = "VERIFIED"
                entity.updated_at = utcnow()
                affected_entity_ids.add(entity.id)
            await session.flush()

            invalid_relations: list[str] = []
            for relation in relations:
                source = entity_by_id.get(
                    relation.source_entity_id
                ) or await session.get(
                    Entity, relation.source_entity_id
                )
                target = entity_by_id.get(
                    relation.target_entity_id
                ) or await session.get(
                    Entity, relation.target_entity_id
                )
                if (
                    source is None
                    or target is None
                    or source.status != "VERIFIED"
                    or target.status != "VERIFIED"
                ):
                    invalid_relations.append(relation.id)
                    continue
                if source.domain_id != domain_id or (
                    target.domain_id != domain_id
                ):
                    invalid_relations.append(relation.id)
                    continue
                if validate_relation_types(
                    relation.relation_type,
                    source.entity_type,
                    target.entity_type,
                    target_is_root=target.is_root,
                ):
                    invalid_relations.append(relation.id)
                    continue
                relation.status = "VERIFIED"
                relation.updated_at = utcnow()
                affected_entity_ids.update(
                    (relation.source_entity_id, relation.target_entity_id)
                )
            if invalid_relations:
                await session.rollback()
                raise ValidationError(
                    "关系端点尚未确认，或关系类型与实体类型不匹配；"
                    "请先确认实体或修正关系。",
                    code=KNOWLEDGE_INVALID_RELATION,
                    data={
                        "invalid_relation_ids": invalid_relations
                    },
                )
            await session.flush()

            for key in sorted(
                selected_keys,
                key=lambda item: (item[0] != "ENTITY", item[1]),
            ):
                item_type, item_id = key
                integration = integrations[item_id]
                decision = decision_by_key[key]
                result = {
                    "item_type": item_type,
                    "item_id": item_id,
                    "mode": decision["mode"],
                    "status": integration.status,
                    "applied_proposal_ids": [],
                    "warnings": [],
                }
                if decision["mode"] == "ORPHAN_ONLY":
                    integration.status = "ACCEPTED"
                    integration.error_message = None
                    integration.updated_at = utcnow()
                    result["status"] = "ORPHAN_ONLY"
                    integration_results.append(result)
                    continue
                if integration.status == "READY":
                    preview = _json_dict(
                        integration.preview_json
                    )
                    applied = await self._apply_preview(
                        session,
                        domain_id=domain_id,
                        item_id=item_id,
                        item_type=item_type,
                        preview=preview,
                        accepted_proposal_ids=decision[
                            "accepted_proposal_ids"
                        ],
                        relations_by_id=relation_by_id,
                        affected_entity_ids=affected_entity_ids,
                    )
                    created_entity_ids.extend(
                        applied["created_entity_ids"]
                    )
                    created_relation_ids.extend(
                        applied["created_relation_ids"]
                    )
                    replacement_relation_ids.extend(
                        applied["replacement_relation_ids"]
                    )
                    replaced_relation_ids.extend(
                        applied["replaced_relation_ids"]
                    )
                    result["applied_proposal_ids"] = applied[
                        "applied_proposal_ids"
                    ]
                    result["warnings"] = applied["warnings"]
                    warnings.extend(applied["warnings"])
                else:
                    result["warnings"] = [
                        "整合预览尚未生成，已按基础信息确认。"
                    ]
                    warnings.append(
                        "整合预览尚未生成，已按基础信息确认。"
                    )
                integration.status = "ACCEPTED"
                integration.error_message = None
                integration.updated_at = utcnow()
                result["status"] = "ACCEPTED"
                integration_results.append(result)

            await self._refresh_orphans(session, domain_id)
            await session.commit()

        accepted_entity_ids = [
            entity.id for entity in entities
        ]
        accepted_relation_ids = [
            relation.id for relation in relations
        ]
        bridge: dict = {}
        if self._bridge_enqueuer is not None and accepted_entity_ids:
            try:
                bridge = await self._bridge_enqueuer(
                    domain_id, accepted_entity_ids
                )
            except Exception:
                logger.exception(
                    "候选知识确认后的图谱补全入队失败 domain=%s",
                    domain_id,
                )
        relations_changed = bool(
            accepted_relation_ids
            or created_relation_ids
            or replaced_relation_ids
        )
        relink: dict = {}
        if (
            self._relink_enqueuer is not None
            and affected_entity_ids
            and relations_changed
        ):
            try:
                relink = await self._relink_enqueuer(
                    domain_id,
                    entity_ids=sorted(affected_entity_ids),
                    trigger_source="EVENT",
                )
            except Exception:
                logger.exception(
                    "候选知识确认后的关系重算入队失败 domain=%s",
                    domain_id,
                )
        return {
            "accepted_entity_ids": accepted_entity_ids,
            "accepted_relation_ids": accepted_relation_ids,
            "co_proposed_entity_ids": sorted(auto_entity_ids),
            "created_entity_ids": list(
                dict.fromkeys(created_entity_ids)
            ),
            "created_relation_ids": list(
                dict.fromkeys(created_relation_ids)
            ),
            "replacement_relation_ids": list(
                dict.fromkeys(replacement_relation_ids)
            ),
            "replaced_relation_ids": list(
                dict.fromkeys(replaced_relation_ids)
            ),
            "integration_results": integration_results,
            "warnings": list(dict.fromkeys(warnings)),
            "bridge_job_id": bridge.get("job_id"),
            "bridge_entity_count": int(
                bridge.get("entity_count") or 0
            ),
            "relink_job_id": relink.get("job_id"),
        }

    # ------------------------------------------------------------ loading
    async def _load_entities(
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

    async def _load_relations(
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

    async def _co_proposed_endpoints(
        self,
        session: AsyncSession,
        domain_id: str,
        relations: list[Relation],
    ) -> list[Entity]:
        """Load pending endpoints proposed together with a relation.

        ``propose_knowledge`` can create a relation and its missing
        endpoints in one judgment. Confirming the relation must confirm that
        group; otherwise verification would fail on the pending endpoint.
        Endpoints from another judgment are never pulled in silently.
        """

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

    async def _load_integrations(
        self,
        session: AsyncSession,
        domain_id: str,
        item_ids: list[str],
    ) -> dict[str, KnowledgeIntegration]:
        if not item_ids:
            return {}
        rows = list(
            (
                await session.execute(
                    select(KnowledgeIntegration).where(
                        KnowledgeIntegration.domain_id == domain_id,
                        KnowledgeIntegration.item_id.in_(item_ids),
                    )
                )
            )
            .scalars()
            .all()
        )
        return {row.item_id: row for row in rows}

    # ------------------------------------------------------------ preview
    async def _apply_preview(
        self,
        session: AsyncSession,
        *,
        domain_id: str,
        item_id: str,
        item_type: str,
        preview: dict,
        accepted_proposal_ids: list[str] | None,
        relations_by_id: dict[str, Relation],
        affected_entity_ids: set[str],
    ) -> dict:
        validate_preview_structure(preview)
        warnings: list[str] = []
        nodes = _preview_list(preview, "proposed_nodes")
        relation_proposals = _preview_list(
            preview, "proposed_relations"
        )
        path_proposals = _preview_list(
            preview, "proposed_paths"
        )
        replacements = _preview_list(
            preview, "proposed_replacements"
        )
        all_ids = {
            *[
                str(node.get("temp_id") or "")
                for node in nodes
            ],
            *[
                str(relation.get("temp_id") or "")
                for relation in relation_proposals
            ],
            *[
                str(path.get("temp_id") or "")
                for path in path_proposals
            ],
            *[
                str(replacement.get("temp_id") or "")
                for replacement in replacements
            ],
        }
        all_ids.discard("")
        if accepted_proposal_ids is None:
            # Conservative default: structure and paths are applied, but a
            # replacement is only applied when the caller selects it.
            selected = {
                *[
                    str(node.get("temp_id") or "")
                    for node in nodes
                ],
                *[
                    str(relation.get("temp_id") or "")
                    for relation in relation_proposals
                ],
                *[
                    str(path.get("temp_id") or "")
                    for path in path_proposals
                ],
            }
            selected.discard("")
        else:
            selected = {
                str(item) for item in accepted_proposal_ids
            }
            unknown = selected - all_ids
            if unknown:
                raise ValidationError(
                    "整合建议选择包含不存在的条目。",
                    code=KNOWLEDGE_INTEGRATION_INVALID,
                    data={"unknown_ids": sorted(unknown)},
                )

        all_entities = list(
            (
                await session.execute(
                    select(Entity).where(
                        Entity.domain_id == domain_id
                    )
                )
            )
            .scalars()
            .all()
        )
        entities_by_id = {
            entity.id: entity for entity in all_entities
        }
        entities_by_key = {
            entity.normalized_name: entity
            for entity in all_entities
        }
        anchors = {
            str(anchor.get("id") or ""): anchor
            for anchor in _preview_list(preview, "anchors")
            if anchor.get("id")
        }
        for anchor_id in anchors:
            anchor = entities_by_id.get(anchor_id)
            if (
                anchor is None
                or anchor.domain_id != domain_id
                or anchor.status != "VERIFIED"
            ):
                raise ValidationError(
                    "整合预览引用的图谱节点已不存在或尚未确认。",
                    code=KNOWLEDGE_INTEGRATION_INVALID,
                    data={"anchor_id": anchor_id},
                )

        # Dependency closure: a selected relation/path may reference a
        # proposed intermediate node that was not explicitly selected.
        required_node_ids: set[str] = {
            str(node.get("temp_id") or "")
            for node in nodes
            if str(node.get("temp_id") or "") in selected
        }
        for relation in relation_proposals:
            if str(relation.get("temp_id") or "") not in selected:
                continue
            for key in ("source_ref", "target_ref"):
                ref = str(relation.get(key) or "")
                if any(
                    str(node.get("temp_id") or "") == ref
                    for node in nodes
                ):
                    required_node_ids.add(ref)
        for path in path_proposals:
            if str(path.get("temp_id") or "") not in selected:
                continue
            for step in path.get("steps") or []:
                if not isinstance(step, dict):
                    continue
                for key in ("source_ref", "target_ref"):
                    ref = str(step.get(key) or "")
                    if any(
                        str(node.get("temp_id") or "") == ref
                        for node in nodes
                    ):
                        required_node_ids.add(ref)

        refs: dict[str, str] = {"ITEM": item_id}
        created_entity_ids: list[str] = []
        for node in nodes:
            temp_id = str(node.get("temp_id") or "")
            if temp_id not in required_node_ids:
                continue
            name = " ".join(
                str(node.get("name") or "").split()
            ).strip()
            normalized = normalize_name(name)
            if not normalized:
                warnings.append(
                    "部分中间节点名称为空，相关建议已跳过。"
                )
                continue
            existing = entities_by_key.get(normalized)
            if existing is not None:
                if existing.status != "VERIFIED":
                    warnings.append(
                        f"中间节点“{name}”仍是待确认知识，相关建议已跳过。"
                    )
                    continue
                refs[temp_id] = existing.id
                continue
            entity = Entity(
                id=_new_id("ent"),
                domain_id=domain_id,
                name=name,
                normalized_name=normalized,
                aliases_json="[]",
                entity_type=str(
                    node.get("entity_type") or "CONCEPT"
                ),
                is_custom=(
                    str(node.get("entity_type") or "")
                    == "CUSTOM_ENTITY"
                ),
                custom_label=None,
                custom_definition=None,
                is_inferred=True,
                inference_rationale=(
                    str(
                        preview.get("rationale")
                        or "候选知识整合推断的中间节点。"
                    )[:2000]
                ),
                proposed_by="ATLAS_BRIDGE",
                is_orphan=False,
                confidence_score=0.0,
                status="VERIFIED",
            )
            session.add(entity)
            await session.flush()
            entities_by_id[entity.id] = entity
            entities_by_key[normalized] = entity
            refs[temp_id] = entity.id
            created_entity_ids.append(entity.id)
            affected_entity_ids.add(entity.id)

        edge_keys = await self._edge_keys(session, domain_id)
        created_relation_ids: list[str] = []
        replacement_relation_ids: list[str] = []
        applied_relation_ids: list[str] = []

        async def _apply_edge(
            source_ref: str,
            target_ref: str,
            relation_type: str,
            rationale: str | None,
            *,
            proposal_id: str,
        ) -> bool:
            source_id = refs.get(source_ref) or (
                source_ref if source_ref in entities_by_id else None
            )
            target_id = refs.get(target_ref) or (
                target_ref if target_ref in entities_by_id else None
            )
            if not source_id or not target_id:
                raise ValidationError(
                    "整合预览中的关系端点无法解析。",
                    code=KNOWLEDGE_INTEGRATION_INVALID,
                    data={
                        "source_ref": source_ref,
                        "target_ref": target_ref,
                    },
                )
            source = entities_by_id.get(source_id)
            target = entities_by_id.get(target_id)
            if (
                source is None
                or target is None
                or source.status != "VERIFIED"
                or target.status != "VERIFIED"
            ):
                raise ValidationError(
                    "整合预览引用的图谱节点已不存在或尚未确认。",
                    code=KNOWLEDGE_INTEGRATION_INVALID,
                )
            if (
                source.domain_id != domain_id
                or target.domain_id != domain_id
            ):
                raise ValidationError(
                    "整合预览的关系端点不属于目标领域。",
                    code=KNOWLEDGE_INTEGRATION_INVALID,
                )
            if validate_relation_types(
                relation_type,
                source.entity_type,
                target.entity_type,
                target_is_root=target.is_root,
            ):
                raise ValidationError(
                    "整合预览包含与实体类型不匹配的关系。",
                    code=KNOWLEDGE_INTEGRATION_INVALID,
                    data={"relation_type": relation_type},
                )
            key = (
                source.id,
                relation_type,
                target.id,
                "",
            )
            if key in edge_keys:
                warnings.append(
                    "部分整合关系已存在于图谱，已跳过重复边。"
                )
                return False
            relation = Relation(
                id=_new_id("rel"),
                domain_id=domain_id,
                source_entity_id=source.id,
                target_entity_id=target.id,
                relation_type=relation_type,
                is_custom=False,
                custom_label=None,
                custom_definition=None,
                is_inferred=True,
                inference_rationale=(
                    str(
                        rationale
                        or preview.get("rationale")
                        or "候选知识整合推断的关系。"
                    )[:2000]
                ),
                proposed_by="ATLAS_BRIDGE",
                confidence_score=0.0,
                status="VERIFIED",
            )
            session.add(relation)
            await session.flush()
            edge_keys.add(key)
            created_relation_ids.append(relation.id)
            applied_relation_ids.append(proposal_id)
            affected_entity_ids.update((source.id, target.id))
            source.is_orphan = False
            target.is_orphan = False
            return True

        for relation in relation_proposals:
            proposal_id = str(relation.get("temp_id") or "")
            if proposal_id not in selected:
                continue
            await _apply_edge(
                str(relation.get("source_ref") or ""),
                str(relation.get("target_ref") or ""),
                str(relation.get("relation_type") or ""),
                relation.get("rationale"),
                proposal_id=proposal_id,
            )

        for path in path_proposals:
            proposal_id = str(path.get("temp_id") or "")
            if proposal_id not in selected:
                continue
            for step in path.get("steps") or []:
                if not isinstance(step, dict):
                    continue
                await _apply_edge(
                    str(step.get("source_ref") or ""),
                    str(step.get("target_ref") or ""),
                    str(step.get("relation_type") or ""),
                    path.get("rationale"),
                    proposal_id=proposal_id,
                )

        replaced_relation_ids: list[str] = []
        for replacement in replacements:
            proposal_id = str(replacement.get("temp_id") or "")
            if proposal_id not in selected:
                continue
            if self._relation_review is None:
                raise ValidationError(
                    "关系替代服务未启用。",
                    code=KNOWLEDGE_INTEGRATION_INVALID,
                )
            relation_id = str(
                replacement.get("relation_id") or ""
            )
            if (
                item_type == "RELATION"
                and relation_id == item_id
                and relation_id not in relations_by_id
            ):
                raise ValidationError(
                    "替代关系不是本次确认的候选。",
                    code=KNOWLEDGE_INTEGRATION_INVALID,
                )
            result = await self._relation_review.apply_replacement(
                domain_id,
                relation_id,
                {
                    "steps": replacement.get(
                        "replacement_steps"
                    )
                    or [],
                    "rationale": replacement.get("rationale"),
                },
                session=session,
            )
            if result.get("status") != "REPLACED":
                raise ValidationError(
                    "关系替代路径已失效，请重新生成整合预览。",
                    code=KNOWLEDGE_INTEGRATION_INVALID,
                    data={"relation_id": relation_id},
                )
            replacement_relation_ids.extend(
                result.get("replacement_relation_ids") or []
            )
            replaced_relation_ids.append(relation_id)
            applied_relation_ids.append(proposal_id)
            current = await session.get(Relation, relation_id)
            if current is not None:
                affected_entity_ids.update(
                    (
                        current.source_entity_id,
                        current.target_entity_id,
                    )
                )

        return {
            "created_entity_ids": created_entity_ids,
            "created_relation_ids": created_relation_ids,
            "replacement_relation_ids": list(
                dict.fromkeys(replacement_relation_ids)
            ),
            "replaced_relation_ids": list(
                dict.fromkeys(replaced_relation_ids)
            ),
            "applied_proposal_ids": list(
                dict.fromkeys(applied_relation_ids)
            ),
            "warnings": warnings,
        }

    async def _edge_keys(
        self,
        session: AsyncSession,
        domain_id: str,
    ) -> set[tuple[str, str, str, str]]:
        rows = (
            await session.execute(
                select(
                    Relation.source_entity_id,
                    Relation.relation_type,
                    Relation.target_entity_id,
                    Relation.custom_label,
                ).where(Relation.domain_id == domain_id)
            )
        ).all()
        return {
            (
                source_id,
                relation_type,
                target_id,
                custom_label or "",
            )
            for (
                source_id,
                relation_type,
                target_id,
                custom_label,
            ) in rows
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


__all__ = [
    "KnowledgeIntegrationWriter",
    "validate_preview_structure",
]
