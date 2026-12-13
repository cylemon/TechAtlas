"""Resolve human-readable domain/entity references for Atlas actions.

Atlas no longer exposes graph-search or domain-list tools to the model.
Action tools accept names instead and resolve them here. Resolution is
deterministic first: exact name or alias matches only. Semantic search is
used solely to offer suggestions when nothing matches, never to pick an
entity automatically.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.db.models import Entity, SeedDomain
from app.normalization import normalize_name
from app.providers.router import ProviderRouter
from app.services.graph_search import search_graph_entities


@dataclass
class DomainResolution:
    status: str
    domain: SeedDomain | None = None
    candidates: list[dict] = field(default_factory=list)
    message: str | None = None


@dataclass
class EntityResolution:
    status: str
    entity: Entity | None = None
    candidates: list[dict] = field(default_factory=list)
    message: str | None = None
    degraded: bool = False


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


def _domain_candidate(domain: SeedDomain) -> dict:
    return {
        "domain_id": domain.id,
        "name": domain.name,
        "is_active": bool(domain.is_active),
    }


def _entity_candidate(entity: Entity) -> dict:
    return {
        "entity_id": entity.id,
        "name": entity.name,
        "entity_type": entity.entity_type,
        "status": entity.status,
        "is_inferred": bool(entity.is_inferred),
        "is_orphan": bool(entity.is_orphan),
    }


def _domain_names(domain: SeedDomain) -> list[str]:
    values = [domain.name, *_json_list(domain.aliases_json)]
    return [value for value in values if value.strip()]


def _domain_matches(domain: SeedDomain, key: str) -> bool:
    return any(
        normalize_name(value) == key for value in _domain_names(domain)
    )


def _domain_suggestion_matches(domain: SeedDomain, text: str) -> bool:
    needle = text.casefold()
    return any(needle in value.casefold() for value in _domain_names(domain))


async def resolve_domain_reference(
    session: AsyncSession,
    *,
    domain_id: str | None = None,
    domain_name: str | None = None,
    current_domain_id: str | None = None,
    require_active: bool = True,
) -> DomainResolution:
    """Resolve a domain by ID, exact name/alias, or the current context."""

    explicit_id = (domain_id or "").strip() or None
    explicit_name = " ".join((domain_name or "").split()).strip() or None
    context_id = (current_domain_id or "").strip() or None

    if explicit_id:
        domain = await session.get(SeedDomain, explicit_id)
        if domain is None:
            return DomainResolution(
                status="NOT_FOUND",
                message="目标领域不存在或已被删除。",
            )
        if require_active and not domain.is_active:
            return DomainResolution(
                status="NOT_FOUND",
                message="目标领域已停用，请先在领域演化中启用。",
                candidates=[_domain_candidate(domain)],
            )
        if explicit_name and not _domain_matches(
            domain, normalize_name(explicit_name)
        ):
            return DomainResolution(
                status="MISMATCH",
                message=(
                    "领域 ID 与领域名称不一致，请确认目标领域。"
                ),
                candidates=[_domain_candidate(domain)],
            )
        return DomainResolution(status="OK", domain=domain)

    if not explicit_name and context_id:
        explicit_id = context_id

    if explicit_id:
        domain = await session.get(SeedDomain, explicit_id)
        if domain is None:
            return DomainResolution(
                status="NOT_FOUND",
                message="当前领域不存在或已被删除。",
            )
        if require_active and not domain.is_active:
            return DomainResolution(
                status="NOT_FOUND",
                message="当前领域已停用，请先在领域演化中启用。",
                candidates=[_domain_candidate(domain)],
            )
        return DomainResolution(status="OK", domain=domain)

    if not explicit_name:
        return DomainResolution(
            status="NOT_FOUND",
            message="请指定目标领域。",
        )

    key = normalize_name(explicit_name)
    rows = (
        (
            await session.execute(
                select(SeedDomain)
                .where(SeedDomain.is_active.is_(True))
                .order_by(SeedDomain.created_at, SeedDomain.id)
            )
        )
        .scalars()
        .all()
    )
    matches = [
        domain for domain in rows if _domain_matches(domain, key)
    ]
    if len(matches) == 1:
        return DomainResolution(status="OK", domain=matches[0])
    if len(matches) > 1:
        return DomainResolution(
            status="AMBIGUOUS",
            message="找到多个名称或别名匹配的领域，请确认目标领域。",
            candidates=[_domain_candidate(item) for item in matches],
        )

    suggestions = [
        domain
        for domain in rows
        if _domain_suggestion_matches(domain, explicit_name)
    ][:5]
    return DomainResolution(
        status="NOT_FOUND",
        message="没有找到匹配的启用领域，请确认领域名称。",
        candidates=[_domain_candidate(item) for item in suggestions],
    )


async def resolve_entity_reference(
    session_factory: async_sessionmaker[AsyncSession],
    provider_router: ProviderRouter,
    settings: Settings,
    *,
    domain_id: str,
    name: str,
    max_suggestions: int = 5,
) -> EntityResolution:
    """Resolve an entity by exact name/alias inside one domain.

    Vector search only produces suggestions for a NOT_FOUND result. It is
    never used to choose an entity automatically, because linking an action
    to the wrong node is worse than asking the user to disambiguate.
    """

    stripped = " ".join(name.split()).strip()
    if not stripped:
        return EntityResolution(
            status="NOT_FOUND",
            message="实体名称不能为空。",
        )
    key = normalize_name(stripped)

    async with session_factory() as session:
        exact = await session.scalar(
            select(Entity).where(
                Entity.domain_id == domain_id,
                Entity.normalized_name == key,
                Entity.status == "VERIFIED",
            )
        )
        if exact is not None:
            return EntityResolution(status="OK", entity=exact)

        escaped = (
            stripped.replace("\\", "\\\\")
            .replace("%", "\\%")
            .replace("_", "\\_")
        )
        alias_rows = (
            (
                await session.execute(
                    select(Entity).where(
                        Entity.domain_id == domain_id,
                        Entity.status == "VERIFIED",
                        Entity.aliases_json.ilike(
                            f"%{escaped}%", escape="\\"
                        ),
                    )
                )
            )
            .scalars()
            .all()
        )
        alias_matches = [
            entity
            for entity in alias_rows
            if any(
                normalize_name(alias) == key
                for alias in _json_list(entity.aliases_json)
            )
        ]
        if len(alias_matches) == 1:
            return EntityResolution(
                status="OK", entity=alias_matches[0]
            )
        if len(alias_matches) > 1:
            return EntityResolution(
                status="AMBIGUOUS",
                message=(
                    "找到多个别名匹配的实体，请确认具体是哪一个。"
                ),
                candidates=[
                    _entity_candidate(item)
                    for item in alias_matches
                ],
            )

    search = await search_graph_entities(
        session_factory,
        provider_router,
        query=stripped,
        domain_id=domain_id,
        top_k=max_suggestions,
        status="VERIFIED",
        embedding_timeout_sec=settings.embedding_timeout_sec,
    )
    candidates = [
        {
            "entity_id": item.get("entity_id"),
            "name": item.get("name"),
            "entity_type": item.get("entity_type"),
            "status": item.get("status"),
            "similarity_score": item.get("similarity_score"),
            "match_type": item.get("match_type"),
            "is_inferred": item.get("is_inferred"),
            "is_orphan": item.get("is_orphan"),
        }
        for item in search.get("items") or []
    ]
    message = (
        "没有找到精确匹配的实体，请确认名称；"
        "如果下方有相近实体，请确认是否使用其中之一。"
    )
    if search.get("degraded"):
        message += " 当前仅使用名称/别名匹配。"
    return EntityResolution(
        status="NOT_FOUND",
        candidates=candidates,
        message=message,
        degraded=bool(search.get("degraded")),
    )
