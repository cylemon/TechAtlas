from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.db.base import utcnow
from app.db.models import (
    CandidateDomainPool,
    DomainEmbedding,
    Entity,
    EntityEmbedding,
    SystemConfig,
)
from app.providers.registry import get_provider_spec
from app.providers.router import ProviderRouter

logger = logging.getLogger("techatlas.embeddings")

EMBEDDING_CONFIG_KEY = "embedding.model"
EMBEDDING_LAST_INDEXED_KEY = "embedding.last_indexed_at"
EMBEDDING_LAST_ERROR_KEY = "embedding.last_error"
EMBEDDING_CONFIG_CATEGORY = "VECTOR_SEARCH"
MAX_EMBEDDING_TEXT_CHARS = 2000
MIN_VECTOR_SIMILARITY = 0.2


@dataclass(frozen=True)
class EmbeddingSelection:
    provider_id: str
    model_id: str


def _json_list(value: str | None) -> list[str]:
    if not value:
        return []
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []
    return [item for item in parsed if isinstance(item, str) and item.strip()]


def build_entity_text(entity: Entity) -> str:
    """Construct the deterministic text indexed for one entity."""
    aliases = _json_list(entity.aliases_json)
    type_label = (
        entity.custom_label
        if entity.is_custom and entity.custom_label
        else entity.entity_type
    )
    parts = [f"名称：{entity.name}"]
    if aliases:
        parts.append("别名：" + "、".join(aliases))
    if type_label:
        parts.append(f"类型：{type_label}")
    if entity.custom_definition:
        parts.append(f"定义：{entity.custom_definition}")
    text = "\n".join(parts).strip()
    return text[:MAX_EMBEDDING_TEXT_CHARS]


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def normalize_vector(raw: list[float]) -> list[float] | None:
    if not raw or any(not math.isfinite(value) for value in raw):
        return None
    norm = math.sqrt(sum(value * value for value in raw))
    if norm <= 0:
        return None
    return [round(value / norm, 6) for value in raw]


def cosine_similarity(left: list[float], right: list[float]) -> float:
    if len(left) != len(right) or not left:
        return -1.0
    score = sum(a * b for a, b in zip(left, right, strict=True))
    return max(-1.0, min(1.0, score))


def parse_vector(raw: str | None) -> list[float] | None:
    if not raw:
        return None
    try:
        values = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(values, list) or not values:
        return None
    try:
        vector = [float(value) for value in values]
    except (TypeError, ValueError):
        return None
    if any(not math.isfinite(value) for value in vector):
        return None
    return vector or None


async def read_embedding_selection(
    session: AsyncSession,
) -> EmbeddingSelection | None:
    config = await session.get(SystemConfig, EMBEDDING_CONFIG_KEY)
    if config is None or not config.config_value:
        return None
    try:
        payload = json.loads(config.config_value)
    except (TypeError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    provider_id = payload.get("provider_id")
    model_id = payload.get("model_id")
    if not isinstance(provider_id, str) or not provider_id.strip():
        return None
    if not isinstance(model_id, str) or not model_id.strip():
        return None
    return EmbeddingSelection(
        provider_id=provider_id.strip(),
        model_id=model_id.strip(),
    )


def selection_model_key(selection: EmbeddingSelection) -> str:
    return f"{selection.provider_id}:{selection.model_id}"


async def embed_text_with_selection(
    provider_router: ProviderRouter,
    selection: EmbeddingSelection,
    text: str,
    *,
    timeout_sec: float,
) -> list[float] | None:
    """Embed one text and return a normalized vector."""
    vectors = await provider_router.embed_texts(
        provider_id=selection.provider_id,
        model_id=selection.model_id,
        texts=[text],
        timeout_sec=timeout_sec,
    )
    if not vectors:
        return None
    try:
        raw = [float(value) for value in vectors[0]]
    except (TypeError, ValueError):
        return None
    return normalize_vector(raw)


async def load_indexed_entities_for_domains(
    session: AsyncSession,
    selection: EmbeddingSelection,
    domain_ids: list[str] | None,
    *,
    status: str | None = None,
    include_inferred: bool | None = None,
) -> list[tuple[Entity, list[float]]]:
    if domain_ids is not None and not domain_ids:
        return []
    stmt = (
        select(Entity, EntityEmbedding)
        .join(
            EntityEmbedding,
            EntityEmbedding.entity_id == Entity.id,
        )
        .where(
            EntityEmbedding.provider_id == selection.provider_id,
            EntityEmbedding.model_id == selection.model_id,
        )
    )
    if domain_ids is not None:
        stmt = stmt.where(Entity.domain_id.in_(domain_ids))
    if status is not None:
        stmt = stmt.where(Entity.status == status)
    if include_inferred is False:
        stmt = stmt.where(Entity.is_inferred.is_(False))
    rows = (await session.execute(stmt)).all()
    indexed: list[tuple[Entity, list[float]]] = []
    for entity, embedding in rows:
        vector = parse_vector(embedding.vector_json)
        if vector is not None:
            indexed.append((entity, vector))
    return indexed


async def load_indexed_entities(
    session: AsyncSession,
    selection: EmbeddingSelection,
    domain_id: str | None,
) -> list[tuple[Entity, list[float]]]:
    return await load_indexed_entities_for_domains(
        session,
        selection,
        [domain_id] if domain_id else None,
    )


def _now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _clip_error(value: str) -> str:
    compact = " ".join(value.split())
    return compact[:300]


class EmbeddingService:
    """Owns the embedding-model selection and rebuildable entity vectors."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        provider_router: ProviderRouter,
        settings: Settings,
    ) -> None:
        self._session_factory = session_factory
        self._provider_router = provider_router
        self._settings = settings
        self._lock = asyncio.Lock()
        self._wake_listener: Callable[[], None] | None = None

    def set_wake_listener(
        self, listener: Callable[[], None] | None
    ) -> None:
        self._wake_listener = listener

    def _wake(self) -> None:
        if self._wake_listener is not None:
            self._wake_listener()

    # ------------------------------------------------------------- settings
    async def get_status(self) -> dict:
        async with self._session_factory() as session:
            selection = await read_embedding_selection(session)
            total = int(
                await session.scalar(
                    select(func.count()).select_from(Entity)
                )
                or 0
            )
            indexed = 0
            dimension: int | None = None
            if selection is not None:
                indexed = int(
                    await session.scalar(
                        select(func.count())
                        .select_from(EntityEmbedding)
                        .where(
                            EntityEmbedding.provider_id
                            == selection.provider_id,
                            EntityEmbedding.model_id
                            == selection.model_id,
                        )
                    )
                    or 0
                )
                dimension = await session.scalar(
                    select(EntityEmbedding.dimension)
                    .where(
                        EntityEmbedding.provider_id
                        == selection.provider_id,
                        EntityEmbedding.model_id == selection.model_id,
                    )
                    .limit(1)
                )
            last_indexed = await self._read_state(
                session, EMBEDDING_LAST_INDEXED_KEY
            )
            last_error = await self._read_state(
                session, EMBEDDING_LAST_ERROR_KEY
            )

        provider_name = None
        if selection is not None:
            spec = get_provider_spec(selection.provider_id)
            provider_name = spec.name if spec is not None else None
        return {
            "configured": selection is not None,
            "provider_id": selection.provider_id if selection else None,
            "model_id": selection.model_id if selection else None,
            "provider_name": provider_name,
            "dimension": int(dimension) if dimension is not None else None,
            "indexed_entity_count": indexed,
            "total_entity_count": total,
            "pending_entity_count": max(total - indexed, 0),
            "last_indexed_at": last_indexed,
            "last_error": last_error or None,
        }

    async def save_selection(
        self, provider_id: str, model_id: str
    ) -> dict:
        await self._provider_router.resolve_embedding_runtime(
            provider_id, model_id
        )
        payload = json.dumps(
            {"provider_id": provider_id, "model_id": model_id},
            ensure_ascii=False,
        )
        async with self._session_factory() as session:
            await self._write_state(
                session,
                EMBEDDING_CONFIG_KEY,
                payload,
                value_type="JSON",
                description="向量检索使用的供应商与嵌入模型",
            )
            await self._write_state(
                session,
                EMBEDDING_LAST_ERROR_KEY,
                "",
                value_type="STRING",
                description="最近一次向量索引失败原因",
            )
            await session.commit()
        self._wake()
        return await self.get_status()

    async def clear_selection(self) -> dict:
        async with self._session_factory() as session:
            await session.execute(delete(EntityEmbedding))
            await session.execute(delete(DomainEmbedding))
            await session.execute(
                update(CandidateDomainPool).values(
                    embedding_json=None,
                    embedding_model=None,
                    embedding_dim=None,
                )
            )
            for key in (
                EMBEDDING_CONFIG_KEY,
                EMBEDDING_LAST_INDEXED_KEY,
                EMBEDDING_LAST_ERROR_KEY,
            ):
                row = await session.get(SystemConfig, key)
                if row is not None:
                    await session.delete(row)
            await session.commit()
        return await self.get_status()

    # ------------------------------------------------------------- indexing
    async def index_pending(self, max_items: int | None = None) -> dict:
        async with self._lock:
            selection = await self._read_selection()
            if selection is None:
                return await self.get_status()
            limit = (
                max_items
                if max_items is not None
                else self._settings.embedding_index_max_per_tick
            )
            limit = max(1, min(limit, 2000))
            batch_size = max(
                1, min(self._settings.embedding_index_batch_size, 64)
            )
            pending = await self._pending_entities(selection, limit)
            if not pending:
                return await self.get_status()

            try:
                for start in range(0, len(pending), batch_size):
                    if not await self._selection_matches(selection):
                        break
                    batch = pending[start : start + batch_size]
                    vectors = await self._provider_router.embed_texts(
                        provider_id=selection.provider_id,
                        model_id=selection.model_id,
                        texts=[item[1] for item in batch],
                        timeout_sec=max(
                            1.0, self._settings.embedding_timeout_sec
                        ),
                    )
                    if len(vectors) != len(batch):
                        raise ValueError(
                            "向量模型返回数量与输入不一致。"
                        )
                    await self._store_batch(selection, batch, vectors)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - state is persisted
                logger.warning("向量索引失败：%s", exc)
                if await self._selection_matches(selection):
                    await self._record_error(_clip_error(str(exc)))
                return await self.get_status()
            if await self._selection_matches(selection):
                await self._record_success()
        return await self.get_status()

    async def _selection_matches(
        self, selection: EmbeddingSelection
    ) -> bool:
        return await self._read_selection() == selection

    async def _read_selection(
        self,
    ) -> EmbeddingSelection | None:
        async with self._session_factory() as session:
            return await read_embedding_selection(session)

    async def _pending_entities(
        self,
        selection: EmbeddingSelection,
        limit: int,
    ) -> list[tuple[Entity, str, str]]:
        async with self._session_factory() as session:
            entities = (
                (
                    await session.execute(
                        select(Entity).order_by(
                            Entity.created_at, Entity.id
                        )
                    )
                )
                .scalars()
                .all()
            )
            existing = {
                row.entity_id: row
                for row in (
                    await session.execute(select(EntityEmbedding))
                )
                .scalars()
                .all()
            }
        pending: list[tuple[Entity, str, str]] = []
        for entity in entities:
            text = build_entity_text(entity)
            digest = text_hash(text)
            cached = existing.get(entity.id)
            if (
                cached is not None
                and cached.provider_id == selection.provider_id
                and cached.model_id == selection.model_id
                and cached.source_text_hash == digest
            ):
                continue
            pending.append((entity, text, digest))
            if len(pending) >= limit:
                break
        return pending

    async def _store_batch(
        self,
        selection: EmbeddingSelection,
        batch: list[tuple[Entity, str, str]],
        vectors: list[list[float]],
    ) -> None:
        normalized: list[list[float]] = []
        dimensions: set[int] = set()
        for vector in vectors:
            unit = normalize_vector(vector)
            if unit is None:
                raise ValueError(
                    "向量模型返回了零向量或非有限数值。"
                )
            normalized.append(unit)
            dimensions.add(len(unit))
        if len(dimensions) > 1:
            raise ValueError("向量模型返回的维度不一致。")

        async with self._session_factory() as session:
            for (entity, _text, digest), unit in zip(
                batch, normalized, strict=True
            ):
                row = await session.get(EntityEmbedding, entity.id)
                if row is None:
                    row = EntityEmbedding(entity_id=entity.id)
                row.provider_id = selection.provider_id
                row.model_id = selection.model_id
                row.dimension = len(unit)
                row.vector_json = json.dumps(unit)
                row.source_text_hash = digest
                row.updated_at = utcnow()
                session.add(row)
            await session.commit()

    async def _record_success(self) -> None:
        async with self._session_factory() as session:
            await self._write_state(
                session,
                EMBEDDING_LAST_INDEXED_KEY,
                _now_iso(),
                value_type="STRING",
                description="最近一次向量索引完成时间",
            )
            await self._write_state(
                session,
                EMBEDDING_LAST_ERROR_KEY,
                "",
                value_type="STRING",
                description="最近一次向量索引失败原因",
            )
            await session.commit()

    async def _record_error(self, message: str) -> None:
        try:
            async with self._session_factory() as session:
                await self._write_state(
                    session,
                    EMBEDDING_LAST_ERROR_KEY,
                    message,
                    value_type="STRING",
                    description="最近一次向量索引失败原因",
                )
                await session.commit()
        except Exception:
            logger.exception("记录向量索引错误状态失败")

    async def _read_state(
        self, session: AsyncSession, key: str
    ) -> str | None:
        row = await session.get(SystemConfig, key)
        if row is None:
            return None
        value = (row.config_value or "").strip()
        return value or None

    async def _write_state(
        self,
        session: AsyncSession,
        key: str,
        value: str,
        *,
        value_type: str,
        description: str,
    ) -> None:
        row = await session.get(SystemConfig, key)
        if row is None:
            session.add(
                SystemConfig(
                    config_key=key,
                    config_value=value,
                    value_type=value_type,
                    category=EMBEDDING_CONFIG_CATEGORY,
                    description=description,
                )
            )
            return
        row.config_value = value
        row.value_type = value_type
        row.category = EMBEDDING_CONFIG_CATEGORY
        row.description = description
        row.updated_at = utcnow()


class EmbeddingIndexScheduler:
    """Periodically indexes entities; ``wake`` runs immediately.

    The service owns its own lock, so a save-triggered wake and a timed tick
    cannot index concurrently.
    """

    def __init__(
        self,
        service: EmbeddingService,
        interval_sec: float,
    ) -> None:
        self._service = service
        self._interval_sec = max(1.0, interval_sec)
        self._task: asyncio.Task[None] | None = None
        self._wake_event = asyncio.Event()

    def start(self) -> None:
        if self._task is not None:
            return
        self._task = asyncio.create_task(
            self._loop(), name="techatlas-embedding-indexer"
        )

    def wake(self) -> None:
        self._wake_event.set()

    async def stop(self) -> None:
        task = self._task
        self._task = None
        if task is None:
            return
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def run_once(self) -> dict:
        return await self._service.index_pending()

    async def _loop(self) -> None:
        while True:
            try:
                await self.run_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("向量索引调度器运行失败")
            try:
                await asyncio.wait_for(
                    self._wake_event.wait(), timeout=self._interval_sec
                )
            except TimeoutError:
                continue
            self._wake_event.clear()
