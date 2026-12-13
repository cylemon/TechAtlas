from __future__ import annotations

import json
import logging
import uuid
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
)
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.capabilities.base import (
    Capability,
    CapabilityContext,
    CapabilitySpec,
)
from app.db.base import utcnow
from app.db.models import (
    AtlasAction,
    BackgroundJob,
    Entity,
    Relation,
    SeedDomain,
)
from app.errors import ValidationError
from app.normalization import normalize_name
from app.ontology import (
    RELATION_LABELS as RELATION_TYPE_LABELS,
)
from app.ontology import (
    EntityType,
    validate_relation_types,
)
from app.ontology import (
    ExtractionRelationType as RelationType,
)
from app.workflows.orphan_resolver import OrphanResolverService

logger = logging.getLogger("techatlas.graph_edits")

ENTITY_TYPE_LABELS = {
    "CONCEPT": "核心概念",
    "TECHNIQUE": "技术算法",
    "TOOL": "工具框架",
    "APPLICATION": "前沿应用",
    "BENCHMARK": "评测基准",
    "CUSTOM_ENTITY": "开放自定义",
}
CHANGE_LABELS = {
    "endpoints": "关系端点",
    "name": "名称",
    "entity_type": "实体类型",
    "relation_type": "关系类型",
    "aliases": "别名",
    "custom_label": "自定义标签",
    "custom_definition": "自定义定义",
    "description": "领域描述",
    "keywords": "关键词",
    "core_questions": "核心问题",
}

def _job_id() -> str:
    return f"job_{uuid.uuid4().hex[:12]}"


def _entity_id() -> str:
    return f"ent_{uuid.uuid4().hex[:12]}"


def _relation_id() -> str:
    return f"rel_{uuid.uuid4().hex[:12]}"


def _json_loads(value: str | None) -> dict:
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


def _dump_list(values: list[str]) -> str:
    return json.dumps(values, ensure_ascii=False)


def _strip_optional(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def _normalize_items(
    values: list[str] | None,
    *,
    max_items: int,
    max_length: int,
) -> list[str] | None:
    if values is None:
        return None
    normalized: list[str] = []
    seen: set[str] = set()
    for raw in values:
        item = raw.strip()
        if not item:
            continue
        if len(item) > max_length:
            raise ValueError(
                f"单项内容不能超过 {max_length} 个字符。"
            )
        key = item.casefold()
        if key in seen:
            continue
        seen.add(key)
        normalized.append(item)
    if len(normalized) > max_items:
        raise ValueError(f"最多填写 {max_items} 项。")
    return normalized


def _format_change_value(field: str, value: object) -> str | None:
    if value is None:
        return None
    if field == "entity_type" and isinstance(value, str):
        label = ENTITY_TYPE_LABELS.get(value, value)
        return f"{label}（{value}）"
    if field == "relation_type" and isinstance(value, str):
        label = RELATION_TYPE_LABELS.get(value, value)
        return f"{label}（{value}）"
    if isinstance(value, list):
        items = [str(item).strip() for item in value if str(item).strip()]
        return "、".join(items) or None
    text = str(value).strip()
    return text or None


def _make_change(
    field: str,
    before: object,
    after: object,
) -> dict | None:
    if before == after:
        return None
    return {
        "field": field,
        "label": CHANGE_LABELS.get(field, field),
        "before": _format_change_value(field, before),
        "after": _format_change_value(field, after),
    }


def _compact_changes(changes: list[dict | None]) -> list[dict]:
    return [change for change in changes if change is not None]


def _payload(action: AtlasAction) -> dict:
    return {
        "action_id": action.id,
        "action_type": action.action_type,
        "status": action.status,
        "input": _json_loads(action.input_json),
        "result": _json_loads(action.result_json),
        "fact_check_record_id": action.fact_check_record_id,
        "error_message": action.error_message,
    }


class GraphEntityEditInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entity_id: str | None = Field(
        None,
        description=(
            "仅历史更新 action 使用：已有实体的真实 entity_id；"
            "新动作只允许新建实体，应省略。不要虚构 ID。"
        ),
    )
    name: str | None = Field(
        None,
        min_length=1,
        max_length=200,
        description=(
            "实体的完整名称；新建实体或按名称定位时必填。"
            "通过 entity_id 修正已有实体时可省略，表示保持原名。"
        ),
    )
    entity_type: EntityType | None = Field(
        None,
        description=(
            "实体类型；新建实体时必填，修正已有实体时省略表示保持原类型。"
        ),
    )
    aliases: list[str] | None = Field(
        None,
        description=(
            "别名列表；省略表示保持原值，空数组表示清空。"
        ),
    )
    custom_label: str | None = Field(
        None,
        description=(
            "CUSTOM_ENTITY 的简洁中文标签；省略表示保持原值。"
        ),
    )
    custom_definition: str | None = Field(
        None,
        description=(
            "CUSTOM_ENTITY 的一句话定义；省略表示保持原值。"
        ),
    )

    @field_validator("entity_id", "name")
    @classmethod
    def _strip_id_or_name(
        cls, value: str | None
    ) -> str | None:
        return _strip_optional(value)

    @field_validator("entity_id")
    @classmethod
    def _entity_id_not_blank(
        cls, value: str | None
    ) -> str | None:
        if value is None:
            return None
        if not value:
            raise ValueError("entity_id 不能为空字符串。")
        return value

    @field_validator("aliases")
    @classmethod
    def _normalize_aliases(
        cls, value: list[str] | None
    ) -> list[str] | None:
        return _normalize_items(
            value, max_items=20, max_length=100
        )

    @field_validator("custom_label", "custom_definition")
    @classmethod
    def _strip_custom(
        cls, value: str | None
    ) -> str | None:
        return _strip_optional(value)


class GraphRelationEditInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    relation_id: str | None = Field(
        None,
        description=(
            "仅历史更新 action 使用：已有关系的真实 relation_id；"
            "新动作只允许新建关系，应省略。不要虚构 ID。"
        ),
    )
    source_entity_id: str | None = Field(
        None,
        description="起点实体的真实 entity_id；新建关系时必填。",
    )
    target_entity_id: str | None = Field(
        None,
        description="终点实体的真实 entity_id；新建关系时必填。",
    )
    relation_type: RelationType | None = Field(
        None,
        description=(
            "关系类型；新建关系时必填，修正已有关系时省略表示保持原类型。"
        ),
    )
    custom_label: str | None = Field(
        None,
        description=(
            "CUSTOM_RELATION 的简洁中文标签；省略表示保持原值。"
        ),
    )
    custom_definition: str | None = Field(
        None,
        description=(
            "CUSTOM_RELATION 的一句话定义；省略表示保持原值。"
        ),
    )

    @field_validator(
        "relation_id",
        "source_entity_id",
        "target_entity_id",
    )
    @classmethod
    def _strip_ids(
        cls, value: str | None
    ) -> str | None:
        return _strip_optional(value)

    @field_validator(
        "relation_id",
        "source_entity_id",
        "target_entity_id",
    )
    @classmethod
    def _ids_not_blank(
        cls, value: str | None
    ) -> str | None:
        if value is None:
            return None
        if not value:
            raise ValueError("ID 不能为空字符串。")
        return value

    @field_validator("custom_label", "custom_definition")
    @classmethod
    def _strip_custom(
        cls, value: str | None
    ) -> str | None:
        return _strip_optional(value)


class ExecuteGraphEditInput(BaseModel):
    action_id: str = Field(..., min_length=1)
    decision: Literal["CONFIRM", "CANCEL"]


async def _load_domain(
    session: AsyncSession, domain_id: str
) -> SeedDomain:
    domain = await session.get(SeedDomain, domain_id)
    if domain is None:
        raise ValidationError("目标领域不存在或已被删除。")
    return domain


def _validate_entity_final(final: dict) -> None:
    if not final["name"]:
        raise ValidationError("实体名称不能为空。")
    if not final["entity_type"]:
        raise ValidationError("新建实体必须提供 entity_type。")
    if final["entity_type"] == "CUSTOM_ENTITY":
        if not final["custom_label"]:
            raise ValidationError(
                "CUSTOM_ENTITY 必须提供 custom_label。"
            )
        if not final["custom_definition"]:
            raise ValidationError(
                "CUSTOM_ENTITY 必须提供 custom_definition。"
            )
    else:
        final["custom_label"] = None
        final["custom_definition"] = None
    if not normalize_name(final["name"]):
        raise ValidationError("实体名称包含无效字符。")


async def _plan_entity_edit(
    session: AsyncSession,
    domain_id: str,
    edit: GraphEntityEditInput,
    *,
    require_change: bool = True,
) -> dict:
    existing: Entity | None = None
    if edit.entity_id:
        existing = await session.get(Entity, edit.entity_id)
        if existing is None:
            raise ValidationError(
                "目标实体不存在或已被删除。"
            )
        if existing.domain_id != domain_id:
            raise ValidationError(
                "目标实体不属于该领域，无法在此处修改。"
            )
    else:
        if not edit.name:
            raise ValidationError(
                "按名称定位实体时必须提供 name；"
                "已知 entity_id 时可直接修正。"
            )
        existing = await session.scalar(
            select(Entity).where(
                Entity.domain_id == domain_id,
                Entity.normalized_name == normalize_name(
                    edit.name
                ),
            )
        )

    old_name = existing.name if existing is not None else None
    old_entity_type = (
        existing.entity_type if existing is not None else None
    )
    old_aliases = (
        _json_list(existing.aliases_json)
        if existing is not None
        else []
    )
    old_custom_label = (
        existing.custom_label if existing is not None else None
    )
    old_custom_definition = (
        existing.custom_definition
        if existing is not None
        else None
    )

    final_name = (
        edit.name.strip()
        if edit.name
        else old_name
    )
    if not final_name:
        raise ValidationError("新建实体必须提供名称。")
    final_entity_type = (
        edit.entity_type
        if edit.entity_type is not None
        else old_entity_type
    )
    final_aliases = (
        list(edit.aliases)
        if edit.aliases is not None
        else old_aliases
    )
    if "custom_label" in edit.model_fields_set:
        final_custom_label = edit.custom_label
    else:
        final_custom_label = old_custom_label
    if "custom_definition" in edit.model_fields_set:
        final_custom_definition = edit.custom_definition
    else:
        final_custom_definition = old_custom_definition

    final = {
        "name": final_name,
        "entity_type": final_entity_type,
        "aliases": final_aliases,
        "custom_label": final_custom_label,
        "custom_definition": final_custom_definition,
    }
    _validate_entity_final(final)

    normalized = normalize_name(final["name"])
    collision = await session.scalar(
        select(Entity.id).where(
            Entity.domain_id == domain_id,
            Entity.normalized_name == normalized,
            Entity.id != (existing.id if existing is not None else ""),
        )
    )
    if collision is not None:
        raise ValidationError(
            "同一领域已存在同名实体，请使用不同名称。"
        )

    if existing is None:
        changes = _compact_changes(
            [
                _make_change("name", None, final["name"]),
                _make_change(
                    "entity_type", None, final["entity_type"]
                ),
                (
                    _make_change("aliases", [], final["aliases"])
                    if final["aliases"]
                    else None
                ),
                (
                    _make_change(
                        "custom_label",
                        None,
                        final["custom_label"],
                    )
                    if final["custom_label"]
                    else None
                ),
                (
                    _make_change(
                        "custom_definition",
                        None,
                        final["custom_definition"],
                    )
                    if final["custom_definition"]
                    else None
                ),
            ]
        )
    else:
        changes = _compact_changes(
            [
                _make_change(
                    "name", old_name, final["name"]
                ),
                _make_change(
                    "entity_type",
                    old_entity_type,
                    final["entity_type"],
                ),
                _make_change(
                    "aliases", old_aliases, final["aliases"]
                ),
                _make_change(
                    "custom_label",
                    old_custom_label,
                    final["custom_label"],
                ),
                _make_change(
                    "custom_definition",
                    old_custom_definition,
                    final["custom_definition"],
                ),
            ]
        )
        if not changes and require_change:
            raise ValidationError(
                "没有检测到实际修改，请确认目标属性与新值。"
            )

    return {
        "existing": existing,
        "creating": existing is None,
        "final": final,
        "changes": changes,
    }


def _validate_relation_final(final: dict) -> None:
    if not final["relation_type"]:
        raise ValidationError("新建关系必须提供 relation_type。")
    if final["relation_type"] == "CUSTOM_RELATION":
        if not final["custom_label"]:
            raise ValidationError(
                "CUSTOM_RELATION 必须提供 custom_label。"
            )
        if not final["custom_definition"]:
            raise ValidationError(
                "CUSTOM_RELATION 必须提供 custom_definition。"
            )
    else:
        final["custom_label"] = None
        final["custom_definition"] = None


async def _load_relation_endpoint(
    session: AsyncSession,
    entity_id: str,
    domain_id: str,
    *,
    label: str,
) -> Entity:
    entity = await session.get(Entity, entity_id)
    if entity is None:
        raise ValidationError(f"{label}实体不存在或已被删除。")
    if entity.domain_id != domain_id:
        raise ValidationError(
            f"{label}实体不属于目标领域，无法建立关系。"
        )
    return entity


async def _plan_relation_edit(
    session: AsyncSession,
    domain_id: str,
    edit: GraphRelationEditInput,
    *,
    require_change: bool = True,
) -> dict:
    existing: Relation | None = None
    if edit.relation_id:
        existing = await session.get(
            Relation, edit.relation_id
        )
        if existing is None:
            raise ValidationError(
                "目标关系不存在或已被删除。"
            )
        if existing.domain_id != domain_id:
            raise ValidationError(
                "目标关系不属于该领域，无法在此处修改。"
            )

    source_id = edit.source_entity_id
    target_id = edit.target_entity_id
    if existing is not None:
        if (
            source_id is not None
            and source_id != existing.source_entity_id
        ):
            raise ValidationError(
                "修正关系时不能更换起点实体；请新建一条关系。"
            )
        if (
            target_id is not None
            and target_id != existing.target_entity_id
        ):
            raise ValidationError(
                "修正关系时不能更换终点实体；请新建一条关系。"
            )
        source_id = existing.source_entity_id
        target_id = existing.target_entity_id
    else:
        if not source_id or not target_id:
            raise ValidationError(
                "新建关系必须提供起点与终点 entity_id。"
            )
        if source_id == target_id:
            raise ValidationError(
                "关系的起点与终点不能是同一实体。"
            )
        if edit.relation_type is None:
            raise ValidationError(
                "新建关系必须提供 relation_type。"
            )
        existing = await session.scalar(
            select(Relation).where(
                Relation.domain_id == domain_id,
                Relation.source_entity_id == source_id,
                Relation.target_entity_id == target_id,
                Relation.relation_type == edit.relation_type,
                func.coalesce(
                    Relation.custom_label, ""
                )
                == (edit.custom_label or ""),
            )
        )

    if not source_id or not target_id:
        raise ValidationError("关系端点缺失。")
    source_entity = await _load_relation_endpoint(
        session, source_id, domain_id, label="起点"
    )
    target_entity = await _load_relation_endpoint(
        session, target_id, domain_id, label="终点"
    )

    final_relation_type = (
        edit.relation_type
        if edit.relation_type is not None
        else (
            existing.relation_type
            if existing is not None
            else None
        )
    )
    if existing is not None:
        if "custom_label" in edit.model_fields_set:
            final_custom_label = edit.custom_label
        else:
            final_custom_label = existing.custom_label
        if "custom_definition" in edit.model_fields_set:
            final_custom_definition = edit.custom_definition
        else:
            final_custom_definition = (
                existing.custom_definition
            )
    else:
        final_custom_label = edit.custom_label
        final_custom_definition = edit.custom_definition
    final = {
        "relation_type": final_relation_type,
        "custom_label": final_custom_label,
        "custom_definition": final_custom_definition,
    }
    _validate_relation_final(final)
    type_error = validate_relation_types(
        final["relation_type"],
        source_entity.entity_type,
        target_entity.entity_type,
        target_is_root=target_entity.is_root,
    )
    if type_error:
        raise ValidationError(
            "关系类型与实体类型不匹配，请选择正确的关系类型或方向。"
        )

    if existing is None:
        changes = _compact_changes(
            [
                {
                    "field": "endpoints",
                    "label": CHANGE_LABELS["endpoints"],
                    "before": None,
                    "after": (
                        f"{source_entity.name} → "
                        f"{target_entity.name}"
                    ),
                },
                _make_change(
                    "relation_type",
                    None,
                    final["relation_type"],
                ),
                (
                    _make_change(
                        "custom_label",
                        None,
                        final["custom_label"],
                    )
                    if final["custom_label"]
                    else None
                ),
                (
                    _make_change(
                        "custom_definition",
                        None,
                        final["custom_definition"],
                    )
                    if final["custom_definition"]
                    else None
                ),
            ]
        )
    else:
        changes = _compact_changes(
            [
                _make_change(
                    "relation_type",
                    existing.relation_type,
                    final["relation_type"],
                ),
                _make_change(
                    "custom_label",
                    existing.custom_label,
                    final["custom_label"],
                ),
                _make_change(
                    "custom_definition",
                    existing.custom_definition,
                    final["custom_definition"],
                ),
            ]
        )
        if not changes and require_change:
            raise ValidationError(
                "没有检测到实际修改，请确认目标属性与新值。"
            )

    collision = await session.scalar(
        select(Relation.id).where(
            Relation.domain_id == domain_id,
            Relation.source_entity_id == source_id,
            Relation.target_entity_id == target_id,
            Relation.relation_type
            == final["relation_type"],
            func.coalesce(Relation.custom_label, "")
            == (final["custom_label"] or ""),
            Relation.id
            != (
                existing.id
                if existing is not None
                else ""
            ),
        )
    )
    if collision is not None:
        raise ValidationError(
            "该起点、终点与关系类型已存在相同关系。"
        )

    return {
        "existing": existing,
        "creating": existing is None,
        "source_entity": source_entity,
        "target_entity": target_entity,
        "final": final,
        "changes": changes,
    }


class ExecuteGraphEditCapability(Capability):
    spec = CapabilitySpec(
        name="execute_graph_edit",
        description=(
            "仅用于排空历史 GRAPH_EDIT 待确认动作：用户确认后，由确定性"
            "代码执行单条实体或单条关系的 Upsert / 属性修正，不调用模型。"
            "新提案不再创建此类 Action，该能力不接受 Atlas 直接调用。"
        ),
        input_model=ExecuteGraphEditInput,
        triggers=frozenset({"API"}),
        effect="WRITE_CONFIRM",
        timeout_sec=30,
        ui_renderer="graph_edit",
    )

    async def run(
        self,
        ctx: CapabilityContext,
        payload: ExecuteGraphEditInput,
    ) -> dict:
        async with ctx.session_factory() as session:
            action = await session.get(
                AtlasAction, payload.action_id
            )
            if action is None:
                raise ValidationError(
                    "动作不存在或已随会话删除。"
                )
            if action.action_type != "GRAPH_EDIT":
                raise ValidationError(
                    "该动作不是图谱编辑。"
                )
            if action.status != "AWAITING_CONFIRMATION":
                return _payload(action)

            result = _json_loads(action.result_json)
            if payload.decision == "CANCEL":
                action.status = "CANCELLED"
                result.update(
                    {
                        "decision": "CANCEL",
                        "options": [],
                        "applied": False,
                        "summary": "图谱编辑已取消。",
                        "note": "未写入任何变更。",
                    }
                )
                action.result_json = json.dumps(
                    result, ensure_ascii=False
                )
                action.updated_at = utcnow()
                await session.commit()
                return _payload(action)

            preview_status = result.get("preview_status")
            preview_output = result.get("preview_output")
            if (
                preview_output is None
                and preview_status in {"PENDING", "RUNNING"}
            ):
                raise ValidationError(
                    "图谱编辑预览尚未生成完成，请稍后重试。"
                )
            if (
                preview_output is None
                and preview_status == "FAILED"
            ):
                raise ValidationError(
                    "图谱编辑预览生成失败，请重新发起。"
                )

            action_input = _json_loads(action.input_json)
            operation = action_input.get("operation")
            domain_id = action_input.get("domain_id")
            if not isinstance(domain_id, str) or not domain_id:
                raise ValidationError(
                    "图谱编辑动作缺少目标领域。"
                )
            domain = await _load_domain(session, domain_id)
            rationale = str(
                action_input.get("rationale") or ""
            ).strip()
            if not rationale:
                rationale = "用户请求的图谱修改。"

            if operation == "UPSERT_ENTITY":
                entity_data = action_input.get("entity")
                if not isinstance(entity_data, dict):
                    raise ValidationError(
                        "图谱编辑动作缺少实体信息。"
                    )
                edit = GraphEntityEditInput.model_validate(
                    entity_data
                )
                plan = await _plan_entity_edit(
                    session,
                    domain.id,
                    edit,
                    require_change=False,
                )
                final = plan["final"]
                entity = plan["existing"]
                creating_entity = entity is None
                if entity is None:
                    entity = Entity(
                        id=_entity_id(),
                        domain_id=domain.id,
                        name=final["name"],
                        normalized_name=normalize_name(
                            final["name"]
                        ),
                        aliases_json=_dump_list(
                            final["aliases"]
                        ),
                        entity_type=final["entity_type"],
                        is_custom=(
                            final["entity_type"]
                            == "CUSTOM_ENTITY"
                        ),
                        custom_label=final["custom_label"],
                        custom_definition=final[
                            "custom_definition"
                        ],
                        is_inferred=True,
                        inference_rationale=(
                            f"Atlas 图谱编辑：{rationale}"
                            "（用户确认，未绑定原文证据）"
                        )[:2000],
                        proposed_by="USER_DIALOGUE",
                        is_orphan=True,
                        confidence_score=0.5,
                        status="VERIFIED",
                    )
                    session.add(entity)
                    await session.flush()
                else:
                    entity.name = final["name"]
                    entity.normalized_name = normalize_name(
                        final["name"]
                    )
                    entity.aliases_json = _dump_list(
                        final["aliases"]
                    )
                    entity.entity_type = final[
                        "entity_type"
                    ]
                    entity.is_custom = (
                        final["entity_type"]
                        == "CUSTOM_ENTITY"
                    )
                    entity.custom_label = final[
                        "custom_label"
                    ]
                    entity.custom_definition = final[
                        "custom_definition"
                    ]
                    entity.updated_at = utcnow()
                if (
                    creating_entity
                    and isinstance(preview_output, dict)
                    and preview_output.get("can_bridge")
                ):
                    # Persist the entity before applying the already-previewed
                    # path; relation placement runs in its own transaction.
                    await session.commit()
                    resolver = OrphanResolverService(
                        ctx.session_factory,
                        ctx.provider_router,
                        ctx.settings,
                    )
                    try:
                        result["attached_relations"] = (
                            await resolver.apply_plan_for_entity(
                                domain_id=domain.id,
                                entity_id=entity.id,
                                steps=preview_output.get("steps")
                                or [],
                                rationale=str(
                                    preview_output.get("rationale")
                                    or ""
                                ),
                                bridge_types=preview_output.get(
                                    "bridge_types"
                                )
                                or {},
                            )
                        )
                    except Exception as exc:  # noqa: BLE001
                        result["attached_relations"] = None
                        result["relation_preview_error"] = (
                            "关系建议写入失败，节点保持孤立。"
                        )
                        logger.warning(
                            "图谱编辑关系建议写入失败 entity=%s error=%s",
                            entity.id,
                            type(exc).__name__,
                        )
                if creating_entity:
                    attached = result.get("attached_relations")
                    attached_relations = (
                        attached.get("created_relations", 0)
                        if isinstance(attached, dict)
                        else 0
                    )
                    # Always review the new node's neighborhood. When the
                    # preview already attached relations this is a re-score;
                    # otherwise the job first bridges the orphan.
                    session.add(
                        BackgroundJob(
                            id=_job_id(),
                            job_type="GRAPH_BRIDGE",
                            status="PENDING",
                            domain_id=domain.id,
                            trigger_source="EVENT",
                            input_json=json.dumps(
                                {
                                    "mode": "RELINK",
                                    "domain_id": domain.id,
                                    "entity_ids": [entity.id],
                                    "scope": "NEIGHBORHOOD",
                                },
                                ensure_ascii=False,
                            ),
                            progress_json=json.dumps(
                                {
                                    "stage": "QUEUED",
                                    "percent": 0,
                                    "message": (
                                        "等待复核新节点邻域的关系。"
                                        if attached_relations
                                        else "等待为新节点推断关系。"
                                    ),
                                },
                                ensure_ascii=False,
                            ),
                        )
                    )
                no_change = not plan["changes"]
                result.update(
                    {
                        "decision": "CONFIRM",
                        "options": [],
                        "applied": not no_change,
                        "entity_id": entity.id,
                        "changes": plan["changes"],
                        "summary": (
                            f"图谱实体「{entity.name}」"
                            + (
                                "已与目标属性一致。"
                                if no_change
                                else "已写入。"
                            )
                        ),
                        "note": (
                            "目标属性已与当前一致，无需重复写入。"
                            if no_change
                            else (
                                "实体修改已写入图谱；"
                                "未新增原文证据。"
                            )
                        ),
                    }
                )
            elif operation == "UPSERT_RELATION":
                relation_data = action_input.get("relation")
                if not isinstance(relation_data, dict):
                    raise ValidationError(
                        "图谱编辑动作缺少关系信息。"
                    )
                edit = GraphRelationEditInput.model_validate(
                    relation_data
                )
                plan = await _plan_relation_edit(
                    session,
                    domain.id,
                    edit,
                    require_change=False,
                )
                final = plan["final"]
                relation = plan["existing"]
                if relation is None:
                    relation = Relation(
                        id=_relation_id(),
                        domain_id=domain.id,
                        source_entity_id=(
                            plan["source_entity"].id
                        ),
                        target_entity_id=(
                            plan["target_entity"].id
                        ),
                        relation_type=final[
                            "relation_type"
                        ],
                        is_custom=(
                            final["relation_type"]
                            == "CUSTOM_RELATION"
                        ),
                        custom_label=final["custom_label"],
                        custom_definition=final[
                            "custom_definition"
                        ],
                        is_inferred=True,
                        inference_rationale=(
                            f"Atlas 图谱编辑：{rationale}"
                            "（用户确认，未绑定原文证据）"
                        )[:2000],
                        proposed_by="USER_DIALOGUE",
                        confidence_score=0.5,
                        status="VERIFIED",
                    )
                    session.add(relation)
                    await session.flush()
                else:
                    relation.relation_type = final[
                        "relation_type"
                    ]
                    relation.is_custom = (
                        final["relation_type"]
                        == "CUSTOM_RELATION"
                    )
                    relation.custom_label = final[
                        "custom_label"
                    ]
                    relation.custom_definition = final[
                        "custom_definition"
                    ]
                    relation.updated_at = utcnow()
                plan["source_entity"].is_orphan = False
                plan["target_entity"].is_orphan = False
                plan["source_entity"].updated_at = utcnow()
                plan["target_entity"].updated_at = utcnow()
                if plan["changes"]:
                    session.add(
                        BackgroundJob(
                            id=_job_id(),
                            job_type="GRAPH_BRIDGE",
                            status="PENDING",
                            domain_id=domain.id,
                            trigger_source="EVENT",
                            input_json=json.dumps(
                                {
                                    "mode": "RELINK",
                                    "domain_id": domain.id,
                                    "entity_ids": [
                                        plan[
                                            "source_entity"
                                        ].id,
                                        plan[
                                            "target_entity"
                                        ].id,
                                    ],
                                    "scope": "NEIGHBORHOOD",
                                },
                                ensure_ascii=False,
                            ),
                            progress_json=json.dumps(
                                {
                                    "stage": "QUEUED",
                                    "percent": 0,
                                    "message": (
                                        "等待复核关系变更后的邻域关系。"
                                    ),
                                },
                                ensure_ascii=False,
                            ),
                        )
                    )
                no_change = not plan["changes"]
                result.update(
                    {
                        "decision": "CONFIRM",
                        "options": [],
                        "applied": not no_change,
                        "relation_id": relation.id,
                        "changes": plan["changes"],
                        "summary": (
                            f"关系「{plan['source_entity'].name} → "
                            f"{plan['target_entity'].name}」"
                            + (
                                "已与目标属性一致。"
                                if no_change
                                else "已写入。"
                            )
                        ),
                        "note": (
                            "目标属性已与当前一致，无需重复写入。"
                            if no_change
                            else (
                                "关系修改已写入图谱；"
                                "未新增原文证据。"
                            )
                        ),
                    }
                )
            else:
                raise ValidationError(
                    "图谱编辑动作包含不支持的操作。"
                )

            action.status = "COMPLETED"
            action.result_json = json.dumps(
                result, ensure_ascii=False
            )
            action.updated_at = utcnow()
            try:
                await session.commit()
            except IntegrityError as exc:
                await session.rollback()
                raise ValidationError(
                    "写入冲突：图谱中已存在相同实体或关系。"
                ) from exc
            return _payload(action)


