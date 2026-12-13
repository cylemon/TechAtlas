from __future__ import annotations

import json
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import utcnow
from app.db.models import (
    CandidateDomainPool,
    Entity,
    ProposalJudgment,
    Relation,
    SeedDomain,
)
from app.normalization import normalize_name
from app.proposals.types import EntityProposal, RelationProposal
from app.services.candidates import candidate_key, validate_candidate_name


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


def name_keys(name: str, aliases: list[str] | None = None) -> set[str]:
    keys = {
        candidate_key(value)
        for value in [name, *(aliases or [])]
        if value and str(value).strip()
    }
    return {key for key in keys if key}


def _entity_keys(entity: Entity) -> set[str]:
    return name_keys(entity.name, _json_list(entity.aliases_json))


def _domain_keys(domain: SeedDomain) -> set[str]:
    return name_keys(domain.name, _json_list(domain.aliases_json))


def _candidate_keys(candidate: CandidateDomainPool) -> set[str]:
    return name_keys(
        candidate.candidate_name,
        _json_list(candidate.aliases_json),
    )


@dataclass
class ExistingRef:
    kind: str
    id: str
    name: str
    status: str | None = None
    message: str | None = None

    def as_dict(self) -> dict:
        return {
            "kind": self.kind,
            "id": self.id,
            "name": self.name,
            "status": self.status,
            "message": self.message,
        }


@dataclass
class DomainPrecheck:
    status: str
    existing: ExistingRef | None = None
    hints: list[dict] = field(default_factory=list)
    message: str | None = None
    validation: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.status == "OK"


@dataclass
class EntityPrecheck:
    status: str
    entity: Entity | None = None
    hints: list[dict] = field(default_factory=list)
    message: str | None = None

    @property
    def ok(self) -> bool:
        return self.status == "OK"


@dataclass
class EndpointRef:
    name: str
    status: str
    id: str | None = None
    entity_type: str | None = None
    is_root: bool = False
    entity: Entity | None = None

    @property
    def exists(self) -> bool:
        return self.status in {
            "EXISTING",
            "PENDING",
        }

    @property
    def known(self) -> bool:
        return self.status != "NOT_FOUND"

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "status": self.status,
            "id": self.id,
            "entity_type": self.entity_type,
            "is_root": self.is_root,
        }


@dataclass
class RelationPrecheck:
    status: str
    source: EndpointRef
    target: EndpointRef
    relation: Relation | None = None
    message: str | None = None

    @property
    def ok(self) -> bool:
        return self.status == "OK"


async def precheck_domain(
    session: AsyncSession,
    *,
    name: str,
    aliases: list[str] | None = None,
    allow_similar: bool = False,
    similarity_hints: list[dict] | None = None,
) -> DomainPrecheck:
    cleaned = " ".join(name.split()).strip()
    name_errors = validate_candidate_name(cleaned)
    if name_errors:
        return DomainPrecheck(
            status="INVALID",
            message=name_errors[0],
            validation=name_errors,
        )
    keys = name_keys(cleaned, aliases)

    domains = (
        (
            await session.execute(
                select(SeedDomain).order_by(
                    SeedDomain.name, SeedDomain.id
                )
            )
        )
        .scalars()
        .all()
    )
    for domain in domains:
        if keys & _domain_keys(domain):
            return DomainPrecheck(
                status="EXISTING_DOMAIN",
                existing=ExistingRef(
                    kind="DOMAIN",
                    id=domain.id,
                    name=domain.name,
                    status="ACTIVE" if domain.is_active else "PAUSED",
                    message=f"已存在领域【{domain.name}】。",
                ),
                message=f"已存在领域【{domain.name}】，请直接使用该领域。",
            )

    candidates = (
        (
            await session.execute(
                select(CandidateDomainPool)
                .where(
                    CandidateDomainPool.status.in_(
                        ("PENDING_CONFIRMATION", "PROMOTED")
                    )
                )
                .order_by(
                    CandidateDomainPool.last_seen_at.desc(),
                    CandidateDomainPool.id,
                )
            )
        )
        .scalars()
        .all()
    )
    for candidate in candidates:
        if keys & _candidate_keys(candidate):
            return DomainPrecheck(
                status="EXISTING_CANDIDATE",
                existing=ExistingRef(
                    kind="CANDIDATE",
                    id=candidate.id,
                    name=candidate.candidate_name,
                    status=candidate.status,
                    message=(
                        "该候选领域已存在，未重复创建。"
                    ),
                ),
                message="该候选领域已存在，请打开已有候选查看或编辑。",
            )

    judgments = (
        (
            await session.execute(
                select(ProposalJudgment)
                .where(
                    ProposalJudgment.proposal_kind == "DOMAIN",
                    ProposalJudgment.normalized_key.in_(keys),
                    ProposalJudgment.status.in_(
                        (
                            "JUDGING",
                            "ACCEPTED",
                            "NEEDS_FIX",
                            "REJECTED",
                        )
                    ),
                )
                .order_by(
                    ProposalJudgment.created_at.desc(),
                    ProposalJudgment.id.desc(),
                )
            )
        )
        .scalars()
        .all()
    )
    now = utcnow()
    for judgment in judgments:
        if (
            judgment.expires_at is not None
            and judgment.expires_at < now
        ):
            continue
        if judgment.pending_item_id:
            return DomainPrecheck(
                status="EXISTING_JUDGMENT",
                existing=ExistingRef(
                    kind="JUDGMENT",
                    id=judgment.id,
                    name=judgment.proposed_name,
                    status=judgment.status,
                    message="该提案已通过判断并进入候选。",
                ),
                message="该提案已通过判断，请打开已有候选查看。",
            )
        return DomainPrecheck(
            status="EXISTING_JUDGMENT",
            existing=ExistingRef(
                kind="JUDGMENT",
                id=judgment.id,
                name=judgment.proposed_name,
                status=judgment.status,
                message="该提案已有判断记录。",
            ),
            message="该提案已有判断记录，可查看原因后重试。",
        )

    hints = list(similarity_hints or [])
    if hints and not allow_similar:
        return DomainPrecheck(
            status="SIMILAR",
            hints=hints,
            message=(
                "发现语义相近的已有领域或候选。请确认是使用已有对象，"
                "还是仍要创建候选；如仍要创建，需要用户明确确认。"
            ),
        )
    return DomainPrecheck(status="OK", hints=hints)


async def precheck_entity(
    session: AsyncSession,
    *,
    domain_id: str,
    name: str,
    aliases: list[str] | None = None,
    similarity_hints: list[dict] | None = None,
) -> EntityPrecheck:
    cleaned = " ".join(name.split()).strip()
    key = normalize_name(cleaned)
    if not key:
        return EntityPrecheck(
            status="INVALID",
            message="实体名称包含无效字符。",
        )
    keys = name_keys(cleaned, aliases)
    entities = (
        (
            await session.execute(
                select(Entity)
                .where(
                    Entity.domain_id == domain_id,
                    Entity.status.in_(
                        ("VERIFIED", "PENDING_ADMISSION")
                    ),
                )
                .order_by(Entity.created_at, Entity.id)
            )
        )
        .scalars()
        .all()
    )
    for entity in entities:
        if keys & _entity_keys(entity):
            return EntityPrecheck(
                status="EXISTING_ENTITY",
                entity=entity,
                hints=list(similarity_hints or []),
                message=(
                    f"目标领域已存在实体【{entity.name}】"
                    f"（状态：{entity.status}）。"
                ),
            )
    return EntityPrecheck(
        status="OK",
        hints=list(similarity_hints or []),
    )


def _find_co_proposed(
    proposal: EntityProposal,
    co_proposed: list[EntityProposal],
) -> EntityProposal | None:
    keys = name_keys(proposal.name, proposal.aliases)
    for item in co_proposed:
        if keys & name_keys(item.name, item.aliases):
            return item
    return None


async def resolve_endpoint(
    session: AsyncSession,
    *,
    domain_id: str,
    name: str,
    aliases: list[str] | None = None,
) -> EndpointRef:
    keys = name_keys(name, aliases)
    entities = (
        (
            await session.execute(
                select(Entity)
                .where(
                    Entity.domain_id == domain_id,
                    Entity.status.in_(
                        ("VERIFIED", "PENDING_ADMISSION")
                    ),
                )
                .order_by(Entity.created_at, Entity.id)
            )
        )
        .scalars()
        .all()
    )
    for entity in entities:
        if keys & _entity_keys(entity):
            return EndpointRef(
                name=entity.name,
                status=(
                    "EXISTING"
                    if entity.status == "VERIFIED"
                    else "PENDING"
                ),
                id=entity.id,
                entity_type=entity.entity_type,
                is_root=entity.is_root,
                entity=entity,
            )
    return EndpointRef(name=" ".join(name.split()), status="NOT_FOUND")


async def precheck_relation(
    session: AsyncSession,
    *,
    domain_id: str,
    relation: RelationProposal,
    co_proposed_entities: list[EntityProposal] | None = None,
) -> RelationPrecheck:
    co_proposed = list(co_proposed_entities or [])
    source = await resolve_endpoint(
        session,
        domain_id=domain_id,
        name=relation.source_name,
    )
    target = await resolve_endpoint(
        session,
        domain_id=domain_id,
        name=relation.target_name,
    )

    source_draft = _find_co_proposed(
        EntityProposal(
            name=relation.source_name,
            entity_type="",
        ),
        co_proposed,
    )
    if source.status == "NOT_FOUND" and source_draft is not None:
        source = EndpointRef(
            name=source_draft.name,
            status="CO_PROPOSED",
            entity_type=source_draft.entity_type,
        )
    target_draft = _find_co_proposed(
        EntityProposal(
            name=relation.target_name,
            entity_type="",
        ),
        co_proposed,
    )
    if target.status == "NOT_FOUND" and target_draft is not None:
        target = EndpointRef(
            name=target_draft.name,
            status="CO_PROPOSED",
            entity_type=target_draft.entity_type,
        )

    if not source.known or not target.known:
        missing = [
            item
            for item in (source, target)
            if not item.known
        ]
        names = "、".join(item.name for item in missing)
        return RelationPrecheck(
            status="ENDPOINT_NOT_FOUND",
            source=source,
            target=target,
            message=(
                f"未定位关系端点：{names}。请先创建对应实体候选，"
                "或在本次提案中一并提议。"
            ),
        )

    if (
        source.id is not None
        and target.id is not None
        and source.id == target.id
    ):
        return RelationPrecheck(
            status="INVALID",
            source=source,
            target=target,
            message="关系的起点与终点不能是同一实体。",
        )

    if source.id is not None and target.id is not None:
        existing = await session.scalar(
            select(Relation).where(
                Relation.domain_id == domain_id,
                Relation.source_entity_id == source.id,
                Relation.target_entity_id == target.id,
                Relation.relation_type == relation.relation_type,
                func.coalesce(Relation.custom_label, "")
                == (relation.custom_label or ""),
                Relation.status.in_(
                    ("VERIFIED", "PENDING_ADMISSION")
                ),
                Relation.superseded_at.is_(None),
            )
        )
        if existing is not None:
            return RelationPrecheck(
                status="EXISTING_RELATION",
                source=source,
                target=target,
                relation=existing,
                message="目标领域已存在相同关系。",
            )
    return RelationPrecheck(
        status="OK",
        source=source,
        target=target,
    )
