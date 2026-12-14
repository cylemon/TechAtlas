from __future__ import annotations

import json
import math
from collections import defaultdict
from datetime import UTC, datetime

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.base import utcnow
from app.db.models import (
    Entity,
    EvidenceLink,
    GraphLayout,
    Relation,
    SeedDomain,
    Source,
)
from app.errors import NotFoundError

DOMAIN_NOT_FOUND = 40403
ENTITY_NOT_FOUND = 40404
RELATION_NOT_FOUND = 40405

ENTITY_LEGEND = (
    {"key": "CONCEPT", "label": "核心概念"},
    {"key": "TECHNIQUE", "label": "技术算法"},
    {"key": "TOOL", "label": "工具框架"},
    {"key": "APPLICATION", "label": "前沿应用"},
    {"key": "BENCHMARK", "label": "评测基准"},
    {"key": "CUSTOM_ENTITY", "label": "开放自定义"},
)
EDGE_LEGEND = (
    {"key": "FACT", "label": "事实连边"},
    {"key": "INFERRED", "label": "推断桥梁"},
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


def _positions_map(
    value: str | None,
) -> dict[str, dict[str, float]]:
    if not value:
        return {}
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return {}
    if not isinstance(parsed, dict):
        return {}
    positions: dict[str, dict[str, float]] = {}
    for entity_id, position in parsed.items():
        if not isinstance(entity_id, str) or not isinstance(
            position, dict
        ):
            continue
        x = position.get("x")
        y = position.get("y")
        if (
            isinstance(x, (int, float))
            and not isinstance(x, bool)
            and isinstance(y, (int, float))
            and not isinstance(y, bool)
            and math.isfinite(x)
            and math.isfinite(y)
        ):
            positions[entity_id] = {
                "x": float(x),
                "y": float(y),
            }
    return positions


def _entity_out(entity: Entity, degree: int = 0) -> dict:
    return {
        "id": entity.id,
        "name": entity.name,
        "aliases": _json_list(entity.aliases_json),
        "entity_type": entity.entity_type,
        "is_custom": bool(entity.is_custom),
        "custom_label": entity.custom_label,
        "custom_definition": entity.custom_definition,
        "is_inferred": bool(entity.is_inferred),
        "inference_rationale": entity.inference_rationale,
        "proposed_by": entity.proposed_by,
        "is_orphan": bool(entity.is_orphan),
        "is_root": bool(entity.is_root),
        "status": entity.status,
        "confidence_score": entity.confidence_score,
        "self_consistency": entity.self_consistency,
        "evidence_grounding": entity.evidence_grounding,
        "ontology_alignment": entity.ontology_alignment,
        "degree": degree,
        "created_at": _iso_utc(entity.created_at),
        "updated_at": _iso_utc(entity.updated_at),
    }


def _relation_out(relation: Relation) -> dict:
    return {
        "id": relation.id,
        "source_entity_id": relation.source_entity_id,
        "target_entity_id": relation.target_entity_id,
        "relation_type": relation.relation_type,
        "is_custom": bool(relation.is_custom),
        "custom_label": relation.custom_label,
        "custom_definition": relation.custom_definition,
        "is_inferred": bool(relation.is_inferred),
        "inference_rationale": relation.inference_rationale,
        "proposed_by": relation.proposed_by,
        "superseded_by_relation_id": relation.superseded_by_relation_id,
        "superseded_at": _iso_utc(relation.superseded_at),
        "status": relation.status,
        "confidence_score": relation.confidence_score,
        "self_consistency": relation.self_consistency,
        "evidence_grounding": relation.evidence_grounding,
        "ontology_alignment": relation.ontology_alignment,
        "created_at": _iso_utc(relation.created_at),
        "updated_at": _iso_utc(relation.updated_at),
    }


def _entity_brief(entity: Entity) -> dict:
    return {
        "id": entity.id,
        "name": entity.name,
        "entity_type": entity.entity_type,
        "is_custom": bool(entity.is_custom),
        "custom_label": entity.custom_label,
        "status": entity.status,
        "is_inferred": bool(entity.is_inferred),
        "proposed_by": entity.proposed_by,
    }


def _source_brief(source: Source) -> dict:
    return {
        "id": source.id,
        "source_kind": source.source_kind,
        "external_id": source.external_id,
        "title": source.title,
        "url": source.url,
        "published_at": _iso_utc(source.published_at),
        "fetched_at": _iso_utc(source.fetched_at),
        "retention_state": source.retention_state,
        "saved_by_user": bool(source.saved_by_user),
    }


def _link_out(link: EvidenceLink, source: Source | None) -> dict:
    return {
        "id": link.id,
        "target_type": link.target_type,
        "target_id": link.target_id,
        "source_id": link.source_id,
        "evidence_quote": link.evidence_quote,
        "verification_url": link.verification_url,
        "source": _source_brief(source) if source is not None else None,
    }


class GraphService:
    """Graph projections plus the canvas layout persisted per domain."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        self._session_factory = session_factory

    async def get_graph(
        self,
        *,
        domain_id: str | None,
        include_inferred: bool,
        include_superseded: bool = False,
        status: str,
        entity_type: str | None,
        relation_type: str | None,
        evidence_source_id: str | None,
    ) -> dict:
        async with self._session_factory() as session:
            domains = await self._domains_with_entities(session)
            resolved_domain_id = domain_id
            if resolved_domain_id is None and domains:
                resolved_domain_id = domains[0]["id"]

            if resolved_domain_id is None:
                return self._empty_graph(domains)

            domain = await session.get(SeedDomain, resolved_domain_id)
            if domain is None:
                raise NotFoundError(
                    "领域不存在或已被删除。",
                    code=DOMAIN_NOT_FOUND,
                )

            evidence_node_ids: set[str] | None = None
            evidence_relation_ids: set[str] | None = None
            if evidence_source_id:
                evidence_node_ids, evidence_relation_ids = (
                    await self._evidence_subgraph_ids(
                        session,
                        resolved_domain_id,
                        evidence_source_id,
                    )
                )

            nodes = await self._load_nodes(
                session,
                resolved_domain_id,
                include_inferred=include_inferred,
                status=status,
                entity_type=entity_type,
                evidence_node_ids=evidence_node_ids,
            )
            node_ids = {node.id for node in nodes}
            relations = await self._load_relations(
                session,
                resolved_domain_id,
                include_inferred=include_inferred,
                include_superseded=include_superseded,
                status=status,
                relation_type=relation_type,
                evidence_relation_ids=evidence_relation_ids,
            )
            relations = [
                relation
                for relation in relations
                if relation.source_entity_id in node_ids
                and relation.target_entity_id in node_ids
            ]
            superseded_edge_count = await self._superseded_edge_count(
                session,
                resolved_domain_id,
                include_inferred=include_inferred,
                status=status,
                relation_type=relation_type,
                evidence_filter_active=evidence_relation_ids
                is not None,
                node_ids=node_ids,
            )

            degree: dict[str, int] = defaultdict(int)
            for relation in relations:
                degree[relation.source_entity_id] += 1
                degree[relation.target_entity_id] += 1

            node_items = [
                _entity_out(node, degree.get(node.id, 0))
                for node in nodes
            ]
            return {
                "domain_id": domain.id,
                "domain_name": domain.name,
                "domains": domains,
                "nodes": node_items,
                "edges": [
                    _relation_out(relation)
                    for relation in relations
                ],
                "orphan_count": sum(
                    1 for node in nodes if node.is_orphan
                ),
                "superseded_edge_count": superseded_edge_count,
                "legend": self._legend(),
            }

    async def get_positions(self, domain_id: str) -> dict:
        async with self._session_factory() as session:
            await self._require_domain(session, domain_id)
            layout = await session.get(GraphLayout, domain_id)
            return {
                "domain_id": domain_id,
                "positions": _positions_map(
                    layout.positions_json if layout else None
                ),
                "updated_at": (
                    _iso_utc(layout.updated_at)
                    if layout is not None
                    else None
                ),
            }

    async def save_positions(
        self,
        domain_id: str,
        positions: dict[str, dict[str, float]],
    ) -> dict:
        serialized = json.dumps(
            positions,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )
        now = utcnow()
        async with self._session_factory() as session:
            await self._require_domain(session, domain_id)
            layout = await session.get(GraphLayout, domain_id)
            if layout is None:
                session.add(
                    GraphLayout(
                        domain_id=domain_id,
                        positions_json=serialized,
                        updated_at=now,
                    )
                )
            else:
                layout.positions_json = serialized
                layout.updated_at = now
            await session.commit()
        return {
            "domain_id": domain_id,
            "positions": positions,
            "updated_at": _iso_utc(now),
        }

    @staticmethod
    async def _require_domain(
        session: AsyncSession, domain_id: str
    ) -> SeedDomain:
        domain = await session.get(SeedDomain, domain_id)
        if domain is None:
            raise NotFoundError(
                "领域不存在或已被删除。",
                code=DOMAIN_NOT_FOUND,
            )
        return domain

    async def get_entity_detail(self, entity_id: str) -> dict:
        async with self._session_factory() as session:
            entity = await session.get(Entity, entity_id)
            if entity is None:
                raise NotFoundError(
                    "实体不存在或已被删除。",
                    code=ENTITY_NOT_FOUND,
                )
            domain = await session.get(SeedDomain, entity.domain_id)

            relations = (
                (
                    await session.execute(
                        select(Relation)
                        .where(
                            Relation.domain_id == entity.domain_id,
                            Relation.superseded_at.is_(None),
                            or_(
                                Relation.source_entity_id == entity_id,
                                Relation.target_entity_id == entity_id,
                            ),
                        )
                        .order_by(
                            Relation.relation_type, Relation.id
                        )
                    )
                )
                .scalars()
                .all()
            )
            neighbor_ids = {
                relation.target_entity_id
                if relation.source_entity_id == entity_id
                else relation.source_entity_id
                for relation in relations
            }
            neighbors = {}
            if neighbor_ids:
                rows = (
                    (
                        await session.execute(
                            select(Entity).where(
                                Entity.id.in_(list(neighbor_ids))
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                neighbors = {row.id: row for row in rows}

            links = (
                (
                    await session.execute(
                        select(EvidenceLink)
                        .where(
                            EvidenceLink.target_type == "ENTITY",
                            EvidenceLink.target_id == entity_id,
                        )
                        .order_by(EvidenceLink.created_at)
                    )
                )
                .scalars()
                .all()
            )
            sources = await self._load_sources(
                session, {link.source_id for link in links}
            )

        relation_items = []
        for relation in relations:
            source_entity = neighbors.get(
                relation.source_entity_id
            )
            target_entity = neighbors.get(
                relation.target_entity_id
            )
            if relation.source_entity_id == entity_id:
                source_entity = entity
            if relation.target_entity_id == entity_id:
                target_entity = entity
            relation_items.append(
                {
                    "id": relation.id,
                    "source_entity_id": relation.source_entity_id,
                    "target_entity_id": relation.target_entity_id,
                    "source_name": (
                        source_entity.name
                        if source_entity is not None
                        else None
                    ),
                    "target_name": (
                        target_entity.name
                        if target_entity is not None
                        else None
                    ),
                    "relation_type": relation.relation_type,
                    "is_custom": bool(relation.is_custom),
                    "custom_label": relation.custom_label,
                    "is_inferred": bool(relation.is_inferred),
                    "proposed_by": relation.proposed_by,
                    "superseded_by_relation_id": (
                        relation.superseded_by_relation_id
                    ),
                    "status": relation.status,
                    "confidence_score": relation.confidence_score,
                }
            )

        return {
            "entity": _entity_out(entity, len(relations)),
            "domain": {
                "id": entity.domain_id,
                "name": domain.name if domain is not None else "",
            },
            "evidence_links": [
                _link_out(link, sources.get(link.source_id))
                for link in links
            ],
            "relations": relation_items,
        }

    async def get_relation_detail(self, relation_id: str) -> dict:
        async with self._session_factory() as session:
            relation = await session.get(Relation, relation_id)
            if relation is None:
                raise NotFoundError(
                    "关系不存在或已被删除。",
                    code=RELATION_NOT_FOUND,
                )
            domain = await session.get(SeedDomain, relation.domain_id)
            source_entity = await session.get(
                Entity, relation.source_entity_id
            )
            target_entity = await session.get(
                Entity, relation.target_entity_id
            )
            links = (
                (
                    await session.execute(
                        select(EvidenceLink)
                        .where(
                            EvidenceLink.target_type == "RELATION",
                            EvidenceLink.target_id == relation_id,
                        )
                        .order_by(EvidenceLink.created_at)
                    )
                )
                .scalars()
                .all()
            )
            sources = await self._load_sources(
                session, {link.source_id for link in links}
            )

        return {
            "relation": _relation_out(relation),
            "source_entity": (
                _entity_brief(source_entity)
                if source_entity is not None
                else {
                    "id": relation.source_entity_id,
                    "name": "（已删除）",
                    "entity_type": "CUSTOM_ENTITY",
                    "is_custom": True,
                    "custom_label": None,
                    "status": "REJECTED",
                    "is_inferred": False,
                    "proposed_by": "MIGRATION",
                }
            ),
            "target_entity": (
                _entity_brief(target_entity)
                if target_entity is not None
                else {
                    "id": relation.target_entity_id,
                    "name": "（已删除）",
                    "entity_type": "CUSTOM_ENTITY",
                    "is_custom": True,
                    "custom_label": None,
                    "status": "REJECTED",
                    "is_inferred": False,
                    "proposed_by": "MIGRATION",
                }
            ),
            "domain": {
                "id": relation.domain_id,
                "name": domain.name if domain is not None else "",
            },
            "evidence_links": [
                _link_out(link, sources.get(link.source_id))
                for link in links
            ],
        }

    # ------------------------------------------------------------ queries
    async def _domains_with_entities(
        self, session: AsyncSession
    ) -> list[dict]:
        rows = (
            await session.execute(
                select(
                    SeedDomain.id,
                    SeedDomain.name,
                    func.count(Entity.id),
                )
                .join(
                    Entity,
                    and_(
                        Entity.domain_id == SeedDomain.id,
                        Entity.status == "VERIFIED",
                    ),
                )
                .group_by(SeedDomain.id, SeedDomain.name)
                .order_by(SeedDomain.name, SeedDomain.id)
            )
        ).all()
        return [
            {
                "id": domain_id,
                "name": name,
                "entity_count": int(count),
            }
            for domain_id, name, count in rows
        ]

    async def _load_nodes(
        self,
        session: AsyncSession,
        domain_id: str,
        *,
        include_inferred: bool,
        status: str,
        entity_type: str | None,
        evidence_node_ids: set[str] | None,
    ) -> list[Entity]:
        stmt = select(Entity).where(
            Entity.domain_id == domain_id,
            Entity.status == status,
        )
        if not include_inferred:
            stmt = stmt.where(Entity.is_inferred.is_(False))
        if entity_type:
            stmt = stmt.where(Entity.entity_type == entity_type)
        if evidence_node_ids is not None:
            if not evidence_node_ids:
                return []
            stmt = stmt.where(
                Entity.id.in_(list(evidence_node_ids))
            )
        return list(
            (
                await session.execute(
                    stmt.order_by(Entity.name, Entity.id)
                )
            )
            .scalars()
            .all()
        )

    async def _load_relations(
        self,
        session: AsyncSession,
        domain_id: str,
        *,
        include_inferred: bool,
        include_superseded: bool,
        status: str,
        relation_type: str | None,
        evidence_relation_ids: set[str] | None,
    ) -> list[Relation]:
        stmt = select(Relation).where(
            Relation.domain_id == domain_id,
            Relation.status == status,
        )
        if not include_superseded:
            stmt = stmt.where(Relation.superseded_at.is_(None))
        if not include_inferred:
            stmt = stmt.where(Relation.is_inferred.is_(False))
        if relation_type:
            stmt = stmt.where(
                Relation.relation_type == relation_type
            )
        if evidence_relation_ids is not None:
            if not evidence_relation_ids:
                return []
            stmt = stmt.where(
                Relation.id.in_(list(evidence_relation_ids))
            )
        return list(
            (
                await session.execute(
                    stmt.order_by(
                        Relation.created_at, Relation.id
                    )
                )
            )
            .scalars()
            .all()
        )

    async def _superseded_edge_count(
        self,
        session: AsyncSession,
        domain_id: str,
        *,
        include_inferred: bool,
        status: str,
        relation_type: str | None,
        evidence_filter_active: bool,
        node_ids: set[str],
    ) -> int:
        # Evidence-scoped views focus on a source's subgraph; superseded
        # edges are not part of that projection.
        if evidence_filter_active or not node_ids:
            return 0
        stmt = select(
            Relation.source_entity_id,
            Relation.target_entity_id,
        ).where(
            Relation.domain_id == domain_id,
            Relation.status == status,
            Relation.superseded_at.is_not(None),
        )
        if not include_inferred:
            stmt = stmt.where(Relation.is_inferred.is_(False))
        if relation_type:
            stmt = stmt.where(
                Relation.relation_type == relation_type
            )
        rows = (await session.execute(stmt)).all()
        return sum(
            1
            for source_entity_id, target_entity_id in rows
            if source_entity_id in node_ids
            and target_entity_id in node_ids
        )

    async def _evidence_subgraph_ids(
        self,
        session: AsyncSession,
        domain_id: str,
        source_id: str,
    ) -> tuple[set[str], set[str]]:
        entity_ids = set(
            (
                await session.execute(
                    select(EvidenceLink.target_id).where(
                        EvidenceLink.source_id == source_id,
                        EvidenceLink.target_type == "ENTITY",
                    )
                )
            )
            .scalars()
            .all()
        )
        relation_ids = set(
            (
                await session.execute(
                    select(EvidenceLink.target_id).where(
                        EvidenceLink.source_id == source_id,
                        EvidenceLink.target_type == "RELATION",
                    )
                )
            )
            .scalars()
            .all()
        )
        if not relation_ids:
            return entity_ids, relation_ids
        endpoints = (
            await session.execute(
                select(
                    Relation.source_entity_id,
                    Relation.target_entity_id,
                ).where(
                    Relation.domain_id == domain_id,
                    Relation.id.in_(list(relation_ids)),
                )
            )
        ).all()
        for source_entity_id, target_entity_id in endpoints:
            entity_ids.add(source_entity_id)
            entity_ids.add(target_entity_id)
        return entity_ids, relation_ids

    async def _load_sources(
        self,
        session: AsyncSession,
        source_ids: set[str],
    ) -> dict[str, Source]:
        if not source_ids:
            return {}
        rows = (
            (
                await session.execute(
                    select(Source).where(
                        Source.id.in_(list(source_ids))
                    )
                )
            )
            .scalars()
            .all()
        )
        return {source.id: source for source in rows}

    @staticmethod
    def _legend() -> dict:
        return {
            "entity_types": list(ENTITY_LEGEND),
            "edge_kinds": list(EDGE_LEGEND),
        }

    @staticmethod
    def _empty_graph(domains: list[dict]) -> dict:
        return {
            "domain_id": None,
            "domain_name": None,
            "domains": domains,
            "nodes": [],
            "edges": [],
            "orphan_count": 0,
            "legend": GraphService._legend(),
        }
