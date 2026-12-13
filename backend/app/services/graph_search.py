from __future__ import annotations

import asyncio
import json
import logging

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.db.models import Entity, Relation, SeedDomain
from app.errors import NotFoundError, ValidationError
from app.providers.router import ProviderRouter
from app.services.embeddings import (
    MIN_VECTOR_SIMILARITY,
    cosine_similarity,
    load_indexed_entities_for_domains,
    normalize_vector,
    read_embedding_selection,
)

logger = logging.getLogger("techatlas.graph_search")

GRAPH_SEARCH_DOMAIN_NOT_FOUND = 40403
GRAPH_SEARCH_BYTE_BUDGET = 3600


def _entity_filters(
    stmt,
    *,
    status: str | None,
    include_inferred: bool | None,
):
    if status is not None:
        stmt = stmt.where(Entity.status == status)
    if include_inferred is False:
        stmt = stmt.where(Entity.is_inferred.is_(False))
    return stmt


async def search_graph_entities(
    session_factory: async_sessionmaker[AsyncSession],
    provider_router: ProviderRouter,
    *,
    query: str,
    domain_id: str | None,
    top_k: int,
    embedding_timeout_sec: float,
    status: str | None = None,
    include_inferred: bool | None = None,
    byte_budget: int = GRAPH_SEARCH_BYTE_BUDGET,
) -> dict:
    """Search entities by vector recall plus exact name/alias matching.

    Vector failures never fail the search; they degrade to name matching and
    are reported through ``degraded``/``note``. When ``status`` or
    ``include_inferred`` is provided, both the vector index and the name
    projection are filtered consistently.
    """
    candidates: dict[str, dict] = {}
    degraded = False
    note: str | None = None
    vector_count = 0

    async with session_factory() as session:
        selection = await read_embedding_selection(session)

    if selection is None:
        degraded = True
        note = "尚未配置向量检索模型，当前使用名称/别名匹配。"
    else:
        try:
            async with asyncio.timeout(
                max(1.0, min(embedding_timeout_sec, 10.0))
            ):
                vectors = await provider_router.embed_texts(
                    provider_id=selection.provider_id,
                    model_id=selection.model_id,
                    texts=[query],
                    timeout_sec=embedding_timeout_sec,
                )
            if not vectors:
                raise ValueError("empty embedding response")
            query_vector = normalize_vector(
                [float(value) for value in vectors[0]]
            )
            if query_vector is None:
                raise ValueError("zero query vector")
            async with session_factory() as session:
                indexed = await load_indexed_entities_for_domains(
                    session,
                    selection,
                    [domain_id] if domain_id else None,
                    status=status,
                    include_inferred=include_inferred,
                )
            vector_count = len(indexed)
            for entity, vector in indexed:
                score = cosine_similarity(query_vector, vector)
                if score >= MIN_VECTOR_SIMILARITY:
                    candidates[entity.id] = {
                        "entity": entity,
                        "score": score,
                        "match_type": "vector",
                    }
            if vector_count == 0:
                degraded = True
                note = (
                    "当前查询范围内尚无向量索引，"
                    "已使用名称/别名匹配。"
                )
        except Exception as exc:  # noqa: BLE001 - degrade to name match
            degraded = True
            note = "向量模型调用失败，当前使用名称/别名匹配。"
            logger.warning(
                "search_graph 向量检索降级：%s",
                type(exc).__name__,
            )

    escaped_query = (
        query.replace("\\", "\\\\")
        .replace("%", "\\%")
        .replace("_", "\\_")
    )
    like_pattern = f"%{escaped_query}%"
    async with session_factory() as session:
        stmt = select(Entity).where(
            or_(
                Entity.name.ilike(like_pattern, escape="\\"),
                Entity.aliases_json.ilike(like_pattern, escape="\\"),
            )
        )
        if domain_id:
            stmt = stmt.where(Entity.domain_id == domain_id)
        stmt = _entity_filters(
            stmt,
            status=status,
            include_inferred=include_inferred,
        )
        name_limit = top_k if degraded else top_k * 2
        stmt = stmt.limit(name_limit)
        name_entities = (await session.execute(stmt)).scalars().all()
        query_lower = query.lower()
        for entity in name_entities:
            name_lower = entity.name.lower()
            if name_lower == query_lower:
                score = 1.0
            elif name_lower.startswith(query_lower):
                score = 0.9
            else:
                score = 0.6
            current = candidates.get(entity.id)
            if current is None or score > current["score"]:
                candidates[entity.id] = {
                    "entity": entity,
                    "score": score,
                    "match_type": "name",
                }

    ranked = sorted(
        candidates.values(),
        key=lambda item: (
            -item["score"],
            item["entity"].name.casefold(),
            item["entity"].id,
        ),
    )[:top_k]

    items: list[dict] = []
    async with session_factory() as session:
        for candidate in ranked:
            entity: Entity = candidate["entity"]
            degree_stmt = select(func.count()).select_from(
                Relation
            ).where(
                Relation.superseded_at.is_(None),
                or_(
                    Relation.source_entity_id == entity.id,
                    Relation.target_entity_id == entity.id,
                ),
            )
            if status is not None:
                degree_stmt = degree_stmt.where(
                    Relation.status == status
                )
            if include_inferred is False:
                degree_stmt = degree_stmt.where(
                    Relation.is_inferred.is_(False)
                )
            degree = await session.scalar(degree_stmt)
            items.append(
                {
                    "entity_id": entity.id,
                    "name": entity.name,
                    "entity_type": entity.entity_type,
                    "is_custom": bool(entity.is_custom),
                    "custom_label": entity.custom_label,
                    "domain_id": entity.domain_id,
                    "status": entity.status,
                    "similarity_score": round(
                        float(candidate["score"]), 4
                    ),
                    "match_type": candidate["match_type"],
                    "degree": int(degree or 0),
                    "confidence_score": entity.confidence_score,
                    "is_inferred": bool(entity.is_inferred),
                    "is_orphan": bool(entity.is_orphan),
                    "proposed_by": entity.proposed_by,
                }
            )

    if not degraded and not items:
        note = "本地图谱中未找到与查询足够接近的实体。"
    truncated = False
    while (
        len(
            json.dumps(
                {
                    "items": items,
                    "degraded": degraded,
                    "mode": "name_fallback" if degraded else "vector",
                    "note": note,
                    "truncated": truncated,
                },
                ensure_ascii=False,
            )
        )
        > byte_budget
        and items
    ):
        items.pop()
        truncated = True
    return {
        "items": items,
        "degraded": degraded,
        "mode": "name_fallback" if degraded else "vector",
        "note": note,
        "truncated": truncated,
    }


class GraphSearchService:
    """HTTP-facing graph search with the canvas' visible-entity semantics."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        provider_router: ProviderRouter,
        settings: Settings,
    ) -> None:
        self._session_factory = session_factory
        self._provider_router = provider_router
        self._settings = settings

    async def search(
        self,
        *,
        query: str,
        domain_id: str | None,
        top_k: int,
    ) -> dict:
        query = " ".join(query.split())
        if not query:
            raise ValidationError("检索词不能为空。")

        if domain_id is not None:
            async with self._session_factory() as session:
                domain = await session.get(SeedDomain, domain_id)
                if domain is None:
                    raise NotFoundError(
                        "领域不存在或已被删除。",
                        code=GRAPH_SEARCH_DOMAIN_NOT_FOUND,
                    )

        result = await search_graph_entities(
            self._session_factory,
            self._provider_router,
            query=query,
            domain_id=domain_id,
            top_k=top_k,
            embedding_timeout_sec=self._settings.embedding_timeout_sec,
            status="VERIFIED",
            include_inferred=True,
        )
        return {
            "query": query,
            "domain_id": domain_id,
            **result,
        }
