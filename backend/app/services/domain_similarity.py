from __future__ import annotations

import json
import logging
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.db.models import DomainEmbedding, SeedDomain
from app.providers.router import ProviderRouter
from app.services.embeddings import (
    EmbeddingSelection,
    cosine_similarity,
    embed_text_with_selection,
    normalize_vector,
    parse_vector,
    read_embedding_selection,
    text_hash,
)

logger = logging.getLogger("techatlas.domain_similarity")

MAX_DOMAIN_SIGNATURE_CHARS = 2000
EMBED_BATCH_SIZE = 16


def _json_list(value: str | None) -> list[str]:
    if not value:
        return []
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []
    return [
        str(item).strip()
        for item in parsed
        if isinstance(item, str) and item.strip()
    ]


def build_domain_signature(domain: SeedDomain) -> str:
    """Deterministic text used to index one domain for duplicate hints."""

    aliases = _json_list(domain.aliases_json)
    scope = _json_list(domain.scope_includes_json)
    keywords = _json_list(domain.keywords_json)
    parts = [f"名称：{domain.name}"]
    if aliases:
        parts.append("别名：" + "、".join(aliases))
    if domain.description:
        parts.append(f"定义：{domain.description}")
    if scope:
        parts.append("包含范围：" + "、".join(scope))
    if keywords:
        parts.append("关键词：" + "、".join(keywords))
    return "\n".join(parts).strip()[:MAX_DOMAIN_SIGNATURE_CHARS]


def build_query_text(
    *,
    name: str,
    aliases: Iterable[str] | None = None,
    user_intent: str | None = None,
) -> str:
    parts = [f"名称：{name}"]
    cleaned_aliases = [
        str(item).strip()
        for item in (aliases or [])
        if str(item).strip()
    ]
    if cleaned_aliases:
        parts.append("别名：" + "、".join(cleaned_aliases))
    intent = (user_intent or "").strip()
    if intent:
        parts.append(f"用户意图：{intent[:800]}")
    return "\n".join(parts).strip()[:MAX_DOMAIN_SIGNATURE_CHARS]


class DomainSimilarityService:
    """Cache domain vectors and return duplicate hints.

    This service never writes to ``seed_domains`` and never decides that a
    candidate is a duplicate. It only provides ranked hints for the human
    confirmation flow; any embedding failure degrades to an empty hint list.
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        provider_router: ProviderRouter | None,
        settings: Settings,
    ) -> None:
        self._session_factory = session_factory
        self._provider_router = provider_router
        self._settings = settings

    async def find_similar(
        self,
        *,
        name: str,
        aliases: Iterable[str] | None = None,
        user_intent: str | None = None,
        limit: int = 3,
    ) -> tuple[list[dict], bool]:
        if self._provider_router is None:
            return [], True
        query_text = build_query_text(
            name=name,
            aliases=aliases,
            user_intent=user_intent,
        )
        threshold = float(self._settings.dedupe_similarity_hint_threshold)
        timeout = max(
            1.0, float(self._settings.dedupe_similarity_timeout_sec)
        )
        async with self._session_factory() as session:
            selection = await read_embedding_selection(session)
            if selection is None:
                return [], True
            try:
                query_vector = await embed_text_with_selection(
                    self._provider_router,
                    selection,
                    query_text,
                    timeout_sec=timeout,
                )
                if query_vector is None:
                    return [], True
                domains = list(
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
                if not domains:
                    return [], False
                vectors, degraded = await self._ensure_vectors(
                    session,
                    selection,
                    domains,
                    query_dim=len(query_vector),
                    timeout=timeout,
                )
                hints: list[dict] = []
                for domain in domains:
                    vector = vectors.get(domain.id)
                    if vector is None:
                        continue
                    score = cosine_similarity(query_vector, vector)
                    if score < threshold:
                        continue
                    hints.append(
                        {
                            "kind": "DOMAIN",
                            "id": domain.id,
                            "name": domain.name,
                            "similarity": round(score, 4),
                            "matched_by": "SEMANTIC",
                        }
                    )
                hints.sort(
                    key=lambda item: item["similarity"], reverse=True
                )
                return hints[:limit], degraded
            except Exception as exc:  # noqa: BLE001 - hint only
                logger.warning(
                    "领域相似提示降级：%s", type(exc).__name__
                )
                return [], True
            finally:
                try:
                    await session.commit()
                except Exception:  # noqa: BLE001 - cache is best effort
                    await session.rollback()

    async def _ensure_vectors(
        self,
        session: AsyncSession,
        selection: EmbeddingSelection,
        domains: list[SeedDomain],
        *,
        query_dim: int,
        timeout: float,
    ) -> tuple[dict[str, list[float]], bool]:
        cached = {
            row.domain_id: row
            for row in (
                (
                    await session.execute(
                        select(DomainEmbedding).where(
                            DomainEmbedding.provider_id
                            == selection.provider_id,
                            DomainEmbedding.model_id
                            == selection.model_id,
                        )
                    )
                )
                .scalars()
                .all()
            )
        }
        vectors: dict[str, list[float]] = {}
        pending: list[tuple[SeedDomain, str, str]] = []
        for domain in domains:
            signature = build_domain_signature(domain)
            digest = text_hash(signature)
            row = cached.get(domain.id)
            vector = parse_vector(row.vector_json) if row else None
            if (
                row is not None
                and row.source_text_hash == digest
                and row.dimension == query_dim
                and vector is not None
            ):
                vectors[domain.id] = vector
                continue
            pending.append((domain, signature, digest))

        degraded = False
        for start in range(0, len(pending), EMBED_BATCH_SIZE):
            batch = pending[start : start + EMBED_BATCH_SIZE]
            try:
                raw = await self._provider_router.embed_texts(
                    provider_id=selection.provider_id,
                    model_id=selection.model_id,
                    texts=[signature for _, signature, _ in batch],
                    timeout_sec=timeout,
                )
            except Exception as exc:  # noqa: BLE001 - hint only
                logger.warning(
                    "领域向量补齐失败：%s", type(exc).__name__
                )
                degraded = True
                break
            if len(raw) != len(batch):
                degraded = True
                continue
            for (domain, _signature, digest), values in zip(
                batch, raw, strict=True
            ):
                unit = normalize_vector(values)
                if unit is None or len(unit) != query_dim:
                    degraded = True
                    continue
                vectors[domain.id] = unit
                row = cached.get(domain.id)
                if row is None:
                    row = DomainEmbedding(
                        domain_id=domain.id,
                        provider_id=selection.provider_id,
                        model_id=selection.model_id,
                        dimension=len(unit),
                        vector_json=json.dumps(unit),
                        source_text_hash=digest,
                    )
                    session.add(row)
                    cached[domain.id] = row
                else:
                    row.provider_id = selection.provider_id
                    row.model_id = selection.model_id
                    row.dimension = len(unit)
                    row.vector_json = json.dumps(unit)
                    row.source_text_hash = digest
        return vectors, degraded
