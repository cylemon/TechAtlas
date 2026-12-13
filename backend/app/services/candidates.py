from __future__ import annotations

import json
import logging
import re
import uuid
from collections import defaultdict
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.db.base import utcnow
from app.db.models import (
    BackgroundJob,
    CandidateDomainPool,
    CandidateOriginDomain,
    DataSource,
    ProposalJudgment,
    SeedDomain,
    Source,
)
from app.errors import ConflictError, NotFoundError, ValidationError
from app.ingestion.base import (
    AdapterNotAvailable,
    InvalidAdapterConfig,
)
from app.ingestion.registry import validate_source
from app.normalization import normalize_name
from app.schemas.evolution import CandidatePatchInput
from app.services.briefing_entries import purge_entries_by_target
from app.services.domain_colors import pick_available_domain_color
from app.services.domain_similarity import DomainSimilarityService
from app.services.domains import ensure_domain_name_available
from app.services.embeddings import (
    cosine_similarity,
    embed_text_with_selection,
    normalize_vector,
    parse_vector,
    read_embedding_selection,
    selection_model_key,
)
from app.services.source_rejections import (
    sync_candidate_rejections,
)
from app.source_categories import normalize_required_categories

logger = logging.getLogger("techatlas.candidates")

CANDIDATE_NOT_FOUND = 40406
CANDIDATE_NOT_PENDING = 40905
CANDIDATE_NOT_READY = 40906
CANDIDATE_CURATING = 40907
INVALID_CANDIDATE_STATUS = 42204
INVALID_CANDIDATE_FIELD = 42205

LIFECYCLE_STATUSES = (
    "PENDING_CONFIRMATION",
    "PROMOTED",
    "DELETED",
)
ORIGINS = ("CONVERSATION", "SCOUT")
SOURCE_PLAN_STATUSES = (
    "NOT_REQUESTED",
    "PENDING",
    "DISCOVERING",
    "READY",
    "NO_MATCH",
    "FAILED",
    "STALE",
)
LEVEL_RANK = {"EXPLORATORY": 0, "MEDIUM": 1, "HIGH": 2}
EXCLUDED_SOURCE_KINDS = {"USER_DIALOGUE", "WEB_PAGE"}
VERSION_RE = re.compile(r"(?:^|[\s_-])v?\d+(?:\.\d+)*$", re.IGNORECASE)
UNDERSCORE_RE = re.compile(r"_")
MARKETING_SUFFIXES = (
    "解决方案",
    "framework",
    "platform",
    "solution",
)

CurationEnqueuer = Callable[[str], Awaitable[dict]]


def new_candidate_id() -> str:
    return f"cand_{uuid.uuid4().hex[:12]}"


def candidate_key(name: str) -> str:
    key = normalize_name(name)
    return key or " ".join(name.split()).casefold()


def json_list(value: str | None) -> list[str]:
    if not value:
        return []
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []
    return [item for item in parsed if isinstance(item, str)]


def json_dict(value: str | None) -> dict:
    if not value:
        return {}
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def merge_dict(current: dict, incoming: dict | None) -> dict:
    merged = dict(current)
    if incoming:
        merged.update(incoming)
    return merged


def iso_utc(value: datetime | None) -> str | None:
    if value is None:
        return None
    return (
        value.replace(tzinfo=UTC)
        .isoformat()
        .replace("+00:00", "Z")
    )


def dedupe_strings(values: list[str], *, limit: int | None = None) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        cleaned = " ".join(str(value).split()).strip()
        if not cleaned or cleaned.casefold() in seen:
            continue
        seen.add(cleaned.casefold())
        result.append(cleaned)
        if limit is not None and len(result) >= limit:
            break
    return result


def validate_candidate_name(name: str) -> list[str]:
    errors: list[str] = []
    cleaned = " ".join(name.split()).strip()
    if not cleaned:
        errors.append("候选名称不能为空。")
        return errors
    if len(cleaned) > 200:
        errors.append("候选名称不能超过 200 个字符。")
    if UNDERSCORE_RE.search(cleaned):
        errors.append("领域名称不能包含下划线。")
    if VERSION_RE.search(cleaned):
        errors.append("领域名称不能包含版本号。")
    lowered = cleaned.casefold()
    if any(lowered.endswith(suffix) for suffix in MARKETING_SUFFIXES):
        errors.append("领域名称不能使用营销后缀。")
    return errors


def charter_errors(candidate: CandidateDomainPool) -> list[str]:
    """Validate only user-visible candidate content.

    Scope, keywords and core questions are still generated internally for
    source discovery and downstream domain provisioning, but they are no
    longer shown or edited on candidate cards. They must therefore never
    block confirmation with errors the user cannot see or fix.
    """

    errors: list[str] = []
    if not (candidate.description or "").strip():
        errors.append("领域定义不能为空。")
    return errors


def _merge_origins(current: list[str], origin: str) -> list[str]:
    values = [item for item in current if item in ORIGINS]
    if origin in ORIGINS and origin not in values:
        values.append(origin)
    return values


def _dedupe_ids(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if not value or value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result


ADMISSION_BLOCKING_PREFIX = "准入结论不是 DOMAIN"


def _visible_validation(
    candidate: CandidateDomainPool, admission: dict
) -> dict:
    """Hide legacy admission errors for cards that have no verdict yet."""

    validation = json_dict(candidate.validation_json)
    if admission.get("decision"):
        return validation
    admission_errors = validation.get("admission_errors")
    charter_errors = validation.get("charter_errors")
    if not admission_errors and not charter_errors:
        return validation
    normalized = dict(validation)
    normalized["admission_errors"] = []
    if isinstance(charter_errors, list):
        normalized["charter_errors"] = [
            item
            for item in charter_errors
            if not str(item).startswith(ADMISSION_BLOCKING_PREFIX)
        ]
    return normalized


def _judgment_out(
    judgment: ProposalJudgment | None,
) -> dict | None:
    if judgment is None:
        return None
    return {
        "judgment_id": judgment.id,
        "proposal_kind": judgment.proposal_kind,
        "origin": judgment.origin,
        "status": judgment.status,
        "verdict": judgment.verdict,
        "reasons": json_list(judgment.reasons_json),
        "validation": json_dict(judgment.validation_json),
        "web_verification": json_dict(
            judgment.web_verification_json
        ),
        "judged_at": iso_utc(judgment.judged_at),
    }


def _candidate_out(
    candidate: CandidateDomainPool,
    *,
    origins: list[dict],
    sources: list[dict],
    judgment: ProposalJudgment | None = None,
) -> dict:
    admission = json_dict(candidate.admission_json)
    validation = _visible_validation(candidate, admission)
    rejudging = bool(validation.get("rejudging"))
    judgment_payload = _judgment_out(judgment)
    judgment_status = (
        "JUDGING"
        if rejudging
        else (
            judgment.status
            if judgment is not None
            else None
        )
    )
    source_plan = json_dict(candidate.source_plan_json)
    if not source_plan:
        source_plan = {
            "items": [],
            "status": candidate.source_plan_status,
            "rationale": "",
        }
    origin_context = json_dict(candidate.origin_context_json)
    duplicate_hints = origin_context.get("duplicate_hints")
    if not isinstance(duplicate_hints, list):
        duplicate_hints = []
    raw_evidence = origin_context.get("scout_evidence")
    scout_evidence_quotes: list[dict] = []
    if isinstance(raw_evidence, list):
        for entry in raw_evidence:
            if not isinstance(entry, dict):
                continue
            quote = str(entry.get("quote") or "").strip()
            if not quote:
                continue
            scout_evidence_quotes.append(
                {
                    "source_id": str(entry.get("source_id") or ""),
                    "quote": quote,
                }
            )
    origin_domains = [
        {**origin, "is_deleted": False} for origin in origins
    ]
    live_origin_ids = {
        str(origin.get("domain_id") or "") for origin in origins
    }
    snapshot = origin_context.get("deleted_origin_domains")
    if isinstance(snapshot, list):
        for entry in snapshot:
            if not isinstance(entry, dict):
                continue
            domain_id = str(entry.get("domain_id") or "")
            domain_name = str(entry.get("domain_name") or "").strip()
            if (
                not domain_id
                or not domain_name
                or domain_id in live_origin_ids
            ):
                continue
            origin_domains.append(
                {
                    "domain_id": domain_id,
                    "domain_name": domain_name,
                    "scenario": None,
                    "first_seen_at": None,
                    "last_seen_at": None,
                    "is_deleted": True,
                }
            )
            live_origin_ids.add(domain_id)
    return {
        "id": candidate.id,
        "candidate_name": candidate.candidate_name,
        "normalized_key": candidate.normalized_key,
        "accent_color": candidate.accent_color,
        "origins": json_list(candidate.origins_json),
        "origin_session_id": candidate.origin_session_id,
        "origin_context": origin_context,
        "duplicate_hints": duplicate_hints,
        "status": candidate.status,
        "judgment_id": (
            judgment.id if judgment is not None else None
        ),
        "judgment_status": judgment_status,
        "rejudging": rejudging,
        "judgment": judgment_payload,
        "description": candidate.description,
        "aliases": json_list(candidate.aliases_json),
        "scope_includes": json_list(candidate.scope_includes_json),
        "scope_excludes": json_list(candidate.scope_excludes_json),
        "keywords": json_list(candidate.keywords_json),
        "core_questions": json_list(candidate.core_questions_json),
        "name_basis": candidate.name_basis,
        "curator_rationale": candidate.curator_rationale,
        "admission": admission,
        "validation": validation,
        "source_need": json_dict(candidate.source_need_json),
        "source_plan": source_plan,
        "source_plan_status": candidate.source_plan_status,
        "user_rejected_source_ids": json_list(
            candidate.user_rejected_source_ids_json
        ),
        "duplicate_domain_id": candidate.duplicate_domain_id,
        "duplicate_candidate_id": candidate.duplicate_candidate_id,
        "charter_version": candidate.charter_version,
        "curated_at": iso_utc(candidate.curated_at),
        "cross_domain_scenario": candidate.cross_domain_scenario,
        "recommendation_level": candidate.recommendation_level,
        "scout_confidence": candidate.scout_confidence,
        "scout_rationale": candidate.scout_rationale,
        "scout_evidence_quotes": scout_evidence_quotes,
        "supporting_source_count": candidate.supporting_source_count,
        "supporting_sources": sources,
        "origin_domains": origin_domains,
        "promoted_domain_id": candidate.promoted_domain_id,
        "first_seen_at": iso_utc(candidate.first_seen_at),
        "last_seen_at": iso_utc(candidate.last_seen_at),
        "last_scouted_at": iso_utc(candidate.last_scouted_at),
    }


class CandidateService:
    """Candidate proposal center: create, edit, curate and hard-delete cards."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        judgment_enqueuer: CurationEnqueuer | None = None,
        source_discovery_enqueuer: CurationEnqueuer | None = None,
        provider_router: Any | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._judgment_enqueuer = judgment_enqueuer
        self._source_discovery_enqueuer = source_discovery_enqueuer
        self._provider_router = provider_router
        self._settings = settings
        self._domain_similarity = (
            DomainSimilarityService(
                session_factory, provider_router, settings
            )
            if provider_router is not None and settings is not None
            else None
        )

    # ------------------------------------------------------------- queries
    async def list_candidates(
        self,
        *,
        status: str = "PENDING_CONFIRMATION",
        origin: str = "ALL",
    ) -> dict:
        lifecycle = status.upper()
        origin_filter = origin.upper()
        if (
            lifecycle != "ALL"
            and lifecycle not in LIFECYCLE_STATUSES
        ):
            raise ValidationError(
                "无效的候选状态过滤。",
                code=INVALID_CANDIDATE_STATUS,
                data={"status": status},
            )
        if origin_filter != "ALL" and origin_filter not in ORIGINS:
            raise ValidationError(
                "无效的候选来源过滤。",
                code=INVALID_CANDIDATE_STATUS,
                data={"origin": origin},
            )

        async with self._session_factory() as session:
            stmt = select(CandidateDomainPool)
            if lifecycle != "ALL":
                stmt = stmt.where(
                    CandidateDomainPool.status == lifecycle
                )
            if origin_filter != "ALL":
                stmt = stmt.where(
                    CandidateDomainPool.origins_json.like(
                        f'%"{origin_filter}"%'
                    )
                )
            candidates = list(
                (
                    await session.execute(
                        stmt.order_by(
                            CandidateDomainPool.last_seen_at.desc(),
                            CandidateDomainPool.id,
                        )
                    )
                )
                .scalars()
                .all()
            )
            counts_rows = (
                await session.execute(
                    select(
                        CandidateDomainPool.status,
                        func.count(),
                    ).group_by(CandidateDomainPool.status)
                )
            ).all()
            counts = {
                status_name: int(count)
                for status_name, count in counts_rows
            }
            origin_values = (
                await session.execute(
                    select(CandidateDomainPool.origins_json)
                )
            ).scalars().all()
            origin_counts: dict[str, int] = {}
            for raw in origin_values:
                for item in json_list(raw):
                    if item in ORIGINS:
                        origin_counts[item] = (
                            origin_counts.get(item, 0) + 1
                        )
            items = await self._decorate(session, candidates)
        items.sort(
            key=lambda item: (
                LEVEL_RANK.get(
                    item["recommendation_level"], 0
                ),
                item["last_seen_at"] or "",
            ),
            reverse=True,
        )
        return {
            "items": items,
            "counts": {
                status_name: counts.get(status_name, 0)
                for status_name in LIFECYCLE_STATUSES
            },
            "origin_counts": {
                status_name: origin_counts.get(status_name, 0)
                for status_name in ORIGINS
            },
        }

    async def get_candidate(self, candidate_id: str) -> dict:
        async with self._session_factory() as session:
            candidate = await session.get(
                CandidateDomainPool, candidate_id
            )
            if candidate is None:
                raise self._not_found_error()
            items = await self._decorate(session, [candidate])
        return items[0]

    @staticmethod
    def _name_keys(
        name: str, aliases: list[str] | None = None
    ) -> set[str]:
        keys = {
            candidate_key(value)
            for value in [name, *(aliases or [])]
            if value and value.strip()
        }
        return {key for key in keys if key}

    async def find_domain_conflict(
        self,
        name: str,
        aliases: list[str] | None = None,
    ) -> dict | None:
        """Return an existing/narrower domain before creating a candidate."""

        incoming_keys = self._name_keys(name, aliases)
        async with self._session_factory() as session:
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
            for domain in domains:
                domain_keys = self._name_keys(
                    domain.name, json_list(domain.aliases_json)
                )
                if incoming_keys & domain_keys:
                    return {
                        "domain_id": domain.id,
                        "domain_name": domain.name,
                        "match_type": "NAME_OR_ALIAS",
                        "message": (
                            f"已存在领域【{domain.name}】，"
                            "请直接使用该领域。"
                        ),
                    }
            try:
                await ensure_domain_name_available(session, name)
            except ConflictError as exc:
                data = exc.data if isinstance(exc.data, dict) else {}
                return {
                    "domain_id": data.get("similar_domain_id"),
                    "domain_name": data.get(
                        "similar_domain_name"
                    ),
                    "match_type": "NARROWER_NAME",
                    "message": exc.message,
                }
            return None

    async def find_candidate_by_name(
        self,
        name: str,
        aliases: list[str] | None = None,
    ) -> dict | None:
        incoming_keys = self._name_keys(name, aliases)
        async with self._session_factory() as session:
            candidates = list(
                (
                    await session.execute(
                        select(CandidateDomainPool)
                        .order_by(
                            CandidateDomainPool.last_seen_at.desc(),
                            CandidateDomainPool.id,
                        )
                        .limit(500)
                    )
                )
                .scalars()
                .all()
            )
            for candidate in candidates:
                keys = self._name_keys(
                    candidate.candidate_name,
                    json_list(candidate.aliases_json),
                )
                if not (incoming_keys & keys):
                    continue
                return {
                    "candidate_id": candidate.id,
                    "candidate_name": candidate.candidate_name,
                    "status": candidate.status,
                    "judgment_id": candidate.judgment_id,
                    "promoted_domain_id": candidate.promoted_domain_id,
                    "match_type": "NAME_OR_ALIAS",
                }
            return None

    async def find_similar_domains(
        self,
        *,
        name: str,
        aliases: list[str] | None = None,
        user_intent: str | None = None,
        limit: int = 3,
    ) -> tuple[list[dict], bool]:
        if self._domain_similarity is None or self._settings is None:
            return [], True
        return await self._domain_similarity.find_similar(
            name=name,
            aliases=aliases,
            user_intent=user_intent,
            limit=limit,
        )

    async def find_similar_candidates(
        self,
        *,
        name: str,
        aliases: list[str] | None = None,
        user_intent: str | None = None,
        limit: int = 3,
    ) -> tuple[list[dict], bool]:
        """Return semantic duplicate hints for existing candidate cards.

        The result is advisory only. Nothing is merged or rejected here.
        """

        if self._provider_router is None or self._settings is None:
            return [], True
        timeout = max(
            1.0, float(self._settings.dedupe_similarity_timeout_sec)
        )
        threshold = float(
            self._settings.dedupe_similarity_hint_threshold
        )
        query_text = "\n".join(
            part
            for part in (
                f"名称：{name}",
                (
                    "别名：" + "、".join(aliases)
                    if aliases
                    else ""
                ),
                (
                    f"用户意图：{user_intent[:800]}"
                    if user_intent
                    else ""
                ),
            )
            if part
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
                model_key = selection_model_key(selection)
                candidates = list(
                    (
                        await session.execute(
                            select(CandidateDomainPool)
                            .where(
                                CandidateDomainPool.status
                                == "PENDING_CONFIRMATION"
                            )
                            .order_by(
                                CandidateDomainPool.last_seen_at.desc(),
                                CandidateDomainPool.id,
                            )
                            .limit(500)
                        )
                    )
                    .scalars()
                    .all()
                )
                degraded = False
                vectors: dict[str, list[float]] = {}
                pending: list[CandidateDomainPool] = []
                for candidate in candidates:
                    vector = (
                        parse_vector(candidate.embedding_json)
                        if candidate.embedding_model == model_key
                        else None
                    )
                    if vector is not None:
                        vectors[candidate.id] = vector
                    else:
                        pending.append(candidate)
                if pending:
                    texts = [
                        "\n".join(
                            [
                                f"名称：{candidate.candidate_name}",
                                *(
                                    [
                                        "别名："
                                        + "、".join(
                                            json_list(
                                                candidate.aliases_json
                                            )
                                        )
                                    ]
                                    if json_list(candidate.aliases_json)
                                    else []
                                ),
                            ]
                        )[:2000]
                        for candidate in pending
                    ]
                    for start in range(0, len(texts), 16):
                        batch = pending[start : start + 16]
                        batch_texts = texts[start : start + 16]
                        try:
                            raw = await self._provider_router.embed_texts(
                                provider_id=selection.provider_id,
                                model_id=selection.model_id,
                                texts=batch_texts,
                                timeout_sec=timeout,
                            )
                        except Exception:  # noqa: BLE001 - hint only
                            degraded = True
                            break
                        if len(raw) != len(batch):
                            degraded = True
                            continue
                        for candidate, values in zip(
                            batch, raw, strict=True
                        ):
                            unit = normalize_vector(values)
                            if (
                                unit is None
                                or len(unit) != len(query_vector)
                            ):
                                degraded = True
                                continue
                            vectors[candidate.id] = unit
                            candidate.embedding_model = model_key
                            candidate.embedding_dim = len(unit)
                            candidate.embedding_json = json.dumps(unit)
                hints = []
                for candidate in candidates:
                    vector = vectors.get(candidate.id)
                    if vector is None:
                        continue
                    score = cosine_similarity(query_vector, vector)
                    if score < threshold:
                        continue
                    hints.append(
                        {
                            "kind": "CANDIDATE",
                            "id": candidate.id,
                            "name": candidate.candidate_name,
                            "similarity": round(score, 4),
                            "matched_by": "SEMANTIC",
                            "status": candidate.status,
                            "judgment_id": candidate.judgment_id,
                        }
                    )
                hints.sort(
                    key=lambda item: item["similarity"], reverse=True
                )
                await session.commit()
                return hints[:limit], degraded
            except Exception as exc:  # noqa: BLE001 - hint only
                logger.warning(
                    "候选相似提示降级：%s", type(exc).__name__
                )
                await session.rollback()
                return [], True

    # -------------------------------------------------------------- writes
    async def create_candidate(
        self,
        *,
        origin: str,
        candidate_name: str,
        origin_domain_id: str | None = None,
        origin_session_id: str | None = None,
        origin_context: dict | None = None,
        aliases: list[str] | None = None,
        supporting_source_ids: list[str] | None = None,
        cross_domain_scenario: str | None = None,
        description: str | None = None,
        recommendation_level: str = "EXPLORATORY",
        scout_confidence: float | None = None,
        scout_rationale: str | None = None,
        enqueue_curation: bool = True,
    ) -> dict:
        # ``enqueue_curation`` is retained as a compatibility keyword for
        # scripts written against the old candidate API. It now means "queue
        # a background judgment" and never runs the retired curation flow.

        origin_value = origin.upper()
        if origin_value not in ORIGINS:
            raise ValidationError(
                "无效的候选来源。",
                code=INVALID_CANDIDATE_FIELD,
                data={"origin": origin},
            )
        name = " ".join(candidate_name.split()).strip()
        name_errors = validate_candidate_name(name)
        if name_errors:
            raise ValidationError(
                name_errors[0],
                code=INVALID_CANDIDATE_FIELD,
                data={"errors": name_errors},
            )
        key = candidate_key(name)
        source_ids = _dedupe_ids(
            supporting_source_ids or []
        )
        alias_values = dedupe_strings(
            [
                *[str(value) for value in (aliases or [])],
                name,
            ],
            limit=20,
        )
        now = utcnow()
        should_enqueue = False

        async with self._session_factory() as session:
            existing = (
                await session.execute(
                    select(CandidateDomainPool).where(
                        CandidateDomainPool.normalized_key == key
                    )
                )
            ).scalars().first()
            if existing is not None:
                candidate = existing
                origins = _merge_origins(
                    json_list(candidate.origins_json), origin_value
                )
                candidate.origins_json = json.dumps(
                    origins, ensure_ascii=False
                )
                candidate_aliases = json_list(
                    candidate.aliases_json
                )
                candidate_aliases.append(name)
                candidate_aliases.extend(alias_values)
                candidate.aliases_json = json.dumps(
                    dedupe_strings(
                        candidate_aliases, limit=20
                    ),
                    ensure_ascii=False,
                )
                merged_ids = _dedupe_ids(
                    json_list(candidate.supporting_source_ids_json)
                    + source_ids
                )
                candidate.supporting_source_ids_json = json.dumps(
                    merged_ids, ensure_ascii=False
                )
                candidate.supporting_source_count = len(merged_ids)
                if (
                    origin_session_id
                    and not candidate.origin_session_id
                ):
                    candidate.origin_session_id = origin_session_id
                candidate.origin_context_json = json.dumps(
                    merge_dict(
                        json_dict(candidate.origin_context_json),
                        origin_context,
                    ),
                    ensure_ascii=False,
                )
                if description and not candidate.description:
                    candidate.description = description
                if (
                    cross_domain_scenario
                    and not candidate.cross_domain_scenario
                ):
                    candidate.cross_domain_scenario = (
                        cross_domain_scenario
                    )
                candidate.last_seen_at = now
                if origin_value == "SCOUT":
                    candidate.last_scouted_at = now
                if origin_domain_id:
                    await self._upsert_origin_domain(
                        session,
                        candidate.id,
                        origin_domain_id,
                        cross_domain_scenario,
                        now,
                    )
                should_enqueue = (
                    candidate.status != "PROMOTED"
                    and not candidate.judgment_id
                )
                candidate_id = candidate.id
            else:
                embedding, embedding_model = await self._embed_text(
                    session, name
                )
                candidate = CandidateDomainPool(
                    id=new_candidate_id(),
                    candidate_name=name,
                    normalized_key=key,
                    accent_color=await pick_available_domain_color(
                        session
                    ),
                    embedding_json=(
                        json.dumps(embedding)
                        if embedding is not None
                        else None
                    ),
                    embedding_model=embedding_model,
                    embedding_dim=(
                        len(embedding)
                        if embedding is not None
                        else None
                    ),
                    aliases_json=json.dumps(
                        alias_values, ensure_ascii=False
                    ),
                    origins_json=json.dumps(
                        [origin_value], ensure_ascii=False
                    ),
                    origin_session_id=origin_session_id,
                    origin_context_json=json.dumps(
                        origin_context or {}, ensure_ascii=False
                    ),
                    status="PENDING_CONFIRMATION",
                    description=description,
                    recommendation_level=(
                        recommendation_level
                        if recommendation_level
                        in LEVEL_RANK
                        else "EXPLORATORY"
                    ),
                    scout_confidence=scout_confidence,
                    scout_rationale=scout_rationale,
                    supporting_source_count=len(source_ids),
                    supporting_source_ids_json=json.dumps(
                        source_ids, ensure_ascii=False
                    ),
                    cross_domain_scenario=cross_domain_scenario,
                    first_seen_at=now,
                    last_seen_at=now,
                    last_scouted_at=(
                        now if origin_value == "SCOUT" else None
                    ),
                )
                session.add(candidate)
                await session.flush()
                if origin_domain_id:
                    await self._upsert_origin_domain(
                        session,
                        candidate.id,
                        origin_domain_id,
                        cross_domain_scenario,
                        now,
                    )
                should_enqueue = True
                candidate_id = candidate.id
            try:
                await session.commit()
            except IntegrityError as exc:
                await session.rollback()
                logger.warning(
                    "候选创建写入冲突 key=%s：%s", key, exc
                )
                raise ConflictError(
                    "候选归一化键冲突，请重试。",
                    code=CANDIDATE_NOT_PENDING,
                ) from exc

        if should_enqueue and enqueue_curation:
            await self._enqueue_judgment(candidate_id)
        await self._enqueue_source_discovery(candidate_id)
        return await self.get_candidate(candidate_id)

    async def patch_candidate(
        self,
        candidate_id: str,
        payload: CandidatePatchInput,
    ) -> dict:
        provided = payload.model_fields_set
        async with self._session_factory() as session:
            candidate = await session.get(
                CandidateDomainPool, candidate_id
            )
            if candidate is None:
                raise self._not_found_error()
            if candidate.status == "PROMOTED":
                raise ConflictError(
                    "已创建的候选不可再编辑。",
                    code=CANDIDATE_NOT_PENDING,
                )
            if json_dict(candidate.validation_json).get(
                "rejudging"
            ):
                raise ConflictError(
                    "候选正在重新判断，请等待任务完成后再编辑。",
                    code=CANDIDATE_CURATING,
                )

            user_edited = json_dict(
                candidate.validation_json
            ).get("user_edited_fields")
            edited_fields = set(
                user_edited if isinstance(user_edited, list) else []
            )

            source_relevant_changed = False
            concept_changed = False
            if (
                "candidate_name" in provided
                and payload.candidate_name
                and payload.candidate_name != candidate.candidate_name
            ):
                name = payload.candidate_name
                errors = validate_candidate_name(name)
                if errors:
                    raise ValidationError(
                        errors[0],
                        code=INVALID_CANDIDATE_FIELD,
                        data={"errors": errors},
                    )
                key = candidate_key(name)
                duplicate = (
                    await session.execute(
                        select(CandidateDomainPool).where(
                            CandidateDomainPool.normalized_key == key,
                            CandidateDomainPool.id != candidate.id,
                        )
                    )
                ).scalars().first()
                if duplicate is not None:
                    raise ValidationError(
                        "已存在同名候选领域。",
                        code=INVALID_CANDIDATE_FIELD,
                        data={
                            "duplicate_candidate_id": duplicate.id,
                        },
                    )
                domain_duplicate = await self._find_domain_duplicate(
                    session, name
                )
                if domain_duplicate is not None:
                    raise ValidationError(
                        "领域名称已存在，请使用已有领域或换一个名称。",
                        code=INVALID_CANDIDATE_FIELD,
                        data={
                            "duplicate_domain_id": (
                                domain_duplicate.id
                            ),
                            "duplicate_domain_name": (
                                domain_duplicate.name
                            ),
                        },
                    )
                try:
                    await ensure_domain_name_available(
                        session, name
                    )
                except ConflictError as exc:
                    raise ValidationError(
                        exc.message,
                        code=INVALID_CANDIDATE_FIELD,
                        data=exc.data,
                    ) from exc
                candidate.candidate_name = name
                candidate.normalized_key = key
                candidate.duplicate_domain_id = None
                candidate.duplicate_candidate_id = None
                edited_fields.add("candidate_name")
                source_relevant_changed = True
                concept_changed = True

            list_fields = (
                ("aliases", "aliases_json", 20),
                ("scope_includes", "scope_includes_json", 20),
                ("scope_excludes", "scope_excludes_json", 20),
                ("keywords", "keywords_json", 30),
                ("core_questions", "core_questions_json", 10),
            )
            for field, column, limit in list_fields:
                if field not in provided:
                    continue
                values = getattr(payload, field)
                cleaned = dedupe_strings(values or [], limit=limit + 1)
                if len(cleaned) > limit:
                    raise ValidationError(
                        f"字段 {field} 最多允许 {limit} 项。",
                        code=INVALID_CANDIDATE_FIELD,
                    )
                current = dedupe_strings(
                    json_list(getattr(candidate, column)),
                    limit=limit + 1,
                )
                if cleaned == current:
                    continue
                setattr(
                    candidate,
                    column,
                    json.dumps(cleaned, ensure_ascii=False),
                )
                edited_fields.add(field)
                if field != "aliases":
                    concept_changed = True
                if field in {
                    "scope_includes",
                    "scope_excludes",
                    "keywords",
                    "core_questions",
                }:
                    source_relevant_changed = True

            if "description" in provided:
                description = (
                    payload.description.strip()
                    if payload.description
                    else None
                )
                if description != candidate.description:
                    candidate.description = description
                    edited_fields.add("description")
                    source_relevant_changed = True
                    concept_changed = True

            if "required_categories" in provided:
                required = normalize_required_categories(
                    payload.required_categories or []
                )
                source_need = json_dict(
                    candidate.source_need_json
                )
                current = normalize_required_categories(
                    source_need.get("required_categories") or []
                )
                if required != current:
                    source_need["required_categories"] = required
                    candidate.source_need_json = json.dumps(
                        source_need, ensure_ascii=False
                    )
                    edited_fields.add("required_categories")
                    source_relevant_changed = True

            if "user_rejected_source_ids" in provided:
                rejected = _dedupe_ids(
                    payload.user_rejected_source_ids or []
                )
                current_rejected = json_list(
                    candidate.user_rejected_source_ids_json
                )
                if rejected != current_rejected:
                    candidate.user_rejected_source_ids_json = (
                        json.dumps(rejected, ensure_ascii=False)
                    )
                    await sync_candidate_rejections(
                        session,
                        candidate_id=candidate.id,
                        keys=rejected,
                    )
                    edited_fields.add(
                        "user_rejected_source_ids"
                    )

            if "source_plan" in provided and payload.source_plan:
                plan = await self._validate_source_plan(
                    session, payload.source_plan
                )
                if payload.source_plan.status in SOURCE_PLAN_STATUSES:
                    source_plan_status = payload.source_plan.status
                else:
                    source_plan_status = (
                        "READY" if plan["items"] else "NO_MATCH"
                    )
                current_plan = json_dict(candidate.source_plan_json)
                if (
                    plan != current_plan
                    or source_plan_status
                    != candidate.source_plan_status
                ):
                    candidate.source_plan_json = json.dumps(
                        plan, ensure_ascii=False
                    )
                    candidate.source_plan_status = (
                        source_plan_status
                    )
                    edited_fields.add("source_plan")

            if (
                source_relevant_changed
                and "source_plan" not in provided
                and candidate.status == "PENDING_CONFIRMATION"
                and candidate.source_plan_status
                in {"READY", "NO_MATCH", "FAILED"}
            ):
                candidate.source_plan_status = "STALE"
                stale_plan = json_dict(candidate.source_plan_json)
                if stale_plan:
                    stale_plan["status"] = "STALE"
                    candidate.source_plan_json = json.dumps(
                        stale_plan, ensure_ascii=False
                    )

            if concept_changed:
                # The accepted judgment belongs to the content it was run on.
                # Any substantive edit invalidates it and queues a new
                # background judgment; confirmation stays disabled meanwhile.
                candidate.admission_json = "{}"
                candidate.curated_at = None
                candidate.curator_rationale = None
                candidate.validation_json = "{}"

            await session.flush()
            validation = await self._validation_payload(
                session, candidate, edited_fields
            )
            if concept_changed:
                validation["rejudging"] = True
                validation["ready"] = False
            candidate.validation_json = json.dumps(
                validation, ensure_ascii=False
            )
            await session.commit()
        if concept_changed:
            await self._enqueue_judgment(candidate_id)
        return await self.get_candidate(candidate_id)

    async def enqueue_rejudge(
        self, candidate_id: str
    ) -> dict:
        async with self._session_factory() as session:
            candidate = await session.get(
                CandidateDomainPool, candidate_id
            )
            if candidate is None:
                raise self._not_found_error()
            if candidate.status == "PROMOTED":
                raise ConflictError(
                    "已创建的候选无需重新判断。",
                    code=CANDIDATE_NOT_PENDING,
                )
            validation = json_dict(candidate.validation_json)
            validation["rejudging"] = True
            validation["ready"] = False
            candidate.validation_json = json.dumps(
                validation, ensure_ascii=False
            )
            await session.commit()
        if self._judgment_enqueuer is None:
            await self._clear_rejudging(
                candidate_id,
                "判断服务未启用，暂时无法重新判断。",
            )
            raise ConflictError(
                "判断服务未启用，暂时无法重新判断。"
            )
        try:
            job = await self._judgment_enqueuer(candidate_id)
        except Exception:
            await self._clear_rejudging(
                candidate_id,
                "判断任务入队失败，请重试。",
            )
            raise
        return {
            "candidate_id": candidate_id,
            "job_id": job.get("job_id")
            if isinstance(job, dict)
            else None,
            "status": "JUDGING",
        }

    async def delete_candidate(self, candidate_id: str) -> dict:
        async with self._session_factory() as session:
            candidate = await session.get(
                CandidateDomainPool, candidate_id
            )
            if candidate is None:
                raise self._not_found_error()
            if candidate.status == "PROMOTED":
                raise ConflictError(
                    "该候选已创建为正式领域，无法忽略。",
                    code=CANDIDATE_NOT_PENDING,
                )
            now = utcnow()
            await session.execute(
                update(BackgroundJob)
                .where(
                    BackgroundJob.candidate_id == candidate_id,
                    BackgroundJob.status.in_(
                        ("PENDING", "RUNNING")
                    ),
                )
                .values(
                    status="CANCELLED",
                    finished_at=now,
                    progress_json=json.dumps(
                        {
                            "stage": "CANCELLED",
                            "percent": 0,
                            "message": "候选已忽略，任务已取消。",
                        },
                        ensure_ascii=False,
                    ),
                )
            )
            await session.execute(
                delete(ProposalJudgment).where(
                    ProposalJudgment.pending_item_id
                    == candidate_id
                )
            )
            # Candidate cards are independent information units in the
            # briefing feed. Ignoring the candidate removes its related
            # entries from every edition, including archived ones.
            await purge_entries_by_target(
                session,
                target_type="CANDIDATE",
                target_ids=[candidate_id],
            )
            await session.delete(candidate)
            await session.commit()
        return {"deleted": True, "candidate_id": candidate_id}

    # ------------------------------------------------------------ helpers
    async def _enqueue_judgment(self, candidate_id: str) -> None:
        if self._judgment_enqueuer is None:
            await self._clear_rejudging(
                candidate_id,
                "判断服务未启用，暂时无法重新判断。",
            )
            return
        try:
            await self._judgment_enqueuer(candidate_id)
        except Exception:
            logger.exception(
                "候选判断任务入队失败 candidate=%s", candidate_id
            )
            await self._clear_rejudging(
                candidate_id,
                "判断任务入队失败，请重试。",
            )

    async def _clear_rejudging(
        self, candidate_id: str, message: str
    ) -> None:
        try:
            async with self._session_factory() as session:
                candidate = await session.get(
                    CandidateDomainPool, candidate_id
                )
                if candidate is None:
                    return
                validation = json_dict(
                    candidate.validation_json
                )
                validation.pop("rejudging", None)
                validation["failure"] = message
                validation["ready"] = False
                candidate.validation_json = json.dumps(
                    validation, ensure_ascii=False
                )
                await session.commit()
        except Exception:
            logger.exception(
                "候选重新判断状态回滚失败 candidate=%s",
                candidate_id,
            )

    async def _enqueue_source_discovery(
        self, candidate_id: str
    ) -> None:
        """Start source discovery alongside curation, not after it.

        The candidate card should never ask the user to configure sources just
        because the curation job has not finished yet.
        """
        if self._source_discovery_enqueuer is None:
            return
        try:
            candidate = await self.get_candidate(candidate_id)
            if candidate["status"] != "PENDING_CONFIRMATION":
                return
            if candidate["source_plan_status"] not in {
                "NOT_REQUESTED",
                "PENDING",
                "STALE",
            }:
                return
            await self._source_discovery_enqueuer(candidate_id)
        except Exception:
            logger.exception(
                "候选信源发现入队失败 candidate=%s", candidate_id
            )

    async def _embed_text(
        self,
        session: AsyncSession,
        text: str,
    ) -> tuple[list[float] | None, str | None]:
        """Cache a candidate-name vector; failures never block creation."""

        if self._provider_router is None or self._settings is None:
            return None, None
        try:
            selection = await read_embedding_selection(session)
            if selection is None:
                return None, None
            vector = await embed_text_with_selection(
                self._provider_router,
                selection,
                text,
                timeout_sec=max(
                    1.0,
                    min(
                        float(
                            self._settings.dedupe_similarity_timeout_sec
                        ),
                        8.0,
                    ),
                ),
            )
            if vector is None:
                return None, None
            return vector, selection_model_key(selection)
        except Exception as exc:  # noqa: BLE001 - cache is optional
            logger.warning(
                "候选向量缓存失败：%s", type(exc).__name__
            )
            return None, None

    async def _find_domain_duplicate(
        self, session: AsyncSession, name: str
    ) -> SeedDomain | None:
        key = candidate_key(name)
        return (
            await session.execute(
                select(SeedDomain)
                .where(
                    (SeedDomain.normalized_name == key)
                    | (
                        func.lower(SeedDomain.name)
                        == name.casefold()
                    )
                )
                .limit(1)
            )
        ).scalars().first()

    async def _hard_errors(
        self,
        session: AsyncSession,
        candidate: CandidateDomainPool,
    ) -> list[str]:
        errors = validate_candidate_name(candidate.candidate_name)
        incoming_keys = self._name_keys(
            candidate.candidate_name,
            json_list(candidate.aliases_json),
        )
        domain_duplicate = None
        for domain in (
            (
                await session.execute(
                    select(SeedDomain).order_by(
                        SeedDomain.name, SeedDomain.id
                    )
                )
            )
            .scalars()
            .all()
        ):
            if incoming_keys & self._name_keys(
                domain.name, json_list(domain.aliases_json)
            ):
                domain_duplicate = domain
                break
        if domain_duplicate is not None:
            errors.append(
                f"已有领域【{domain_duplicate.name}】，请直接使用该领域。"
            )
        else:
            try:
                await ensure_domain_name_available(
                    session, candidate.candidate_name
                )
            except ConflictError as exc:
                errors.append(exc.message)
        duplicates = list(
            (
                await session.execute(
                    select(CandidateDomainPool).where(
                        CandidateDomainPool.id != candidate.id
                    )
                )
            )
            .scalars()
            .all()
        )
        for other in duplicates:
            if incoming_keys & self._name_keys(
                other.candidate_name,
                json_list(other.aliases_json),
            ):
                errors.append("已存在同名候选领域。")
                break
        return errors

    async def _validation_payload(
        self,
        session: AsyncSession,
        candidate: CandidateDomainPool,
        edited_fields: set[str],
    ) -> dict:
        hard_errors = await self._hard_errors(session, candidate)
        admission = json_dict(candidate.admission_json)
        admission_errors: list[str] = []
        decision = admission.get("decision")
        # A fresh/uncured card has no decision yet. Treating that as a
        # non-DOMAIN verdict produced a false blocking error as soon as the
        # user edited the card before curation had run.
        if decision and decision != "DOMAIN":
            admission_errors.append(
                "准入结论不是 DOMAIN，暂不能创建为领域。"
            )
        warnings: list[str] = []
        description = (candidate.description or "").strip()
        if not description:
            warnings.append("领域定义尚未填写。")

        previous = json_dict(candidate.validation_json)
        # Recompute from the current card instead of carrying stale LLM
        # errors for hidden fields the user can no longer edit.
        current_charter_errors = (
            charter_errors(candidate)
            if previous.get("mode") == "LLM"
            else []
        )

        ready = (
            bool(decision)
            and not hard_errors
            and not admission_errors
            and not current_charter_errors
            and bool(description)
        )
        return {
            "hard_errors": hard_errors,
            "charter_errors": current_charter_errors,
            "admission_errors": admission_errors,
            "warnings": warnings,
            "ready": ready,
            "user_edited_fields": sorted(edited_fields),
            "mode": previous.get("mode") or "USER_EDIT",
            "checked_at": iso_utc(utcnow()),
        }

    async def _validate_source_plan(
        self,
        session: AsyncSession,
        plan,
    ) -> dict:
        items: list[dict] = []
        seen: set[str] = set()
        for item in plan.items:
            if item.mode == "EXISTING":
                if not item.existing_source_id:
                    raise ValidationError(
                        "复用信源必须提供 existing_source_id。",
                        code=INVALID_CANDIDATE_FIELD,
                    )
                source = await session.get(
                    DataSource, item.existing_source_id
                )
                if source is None:
                    raise ValidationError(
                        "信源方案引用了不存在的信源。",
                        code=INVALID_CANDIDATE_FIELD,
                        data={
                            "invalid_source_id": (
                                item.existing_source_id
                            )
                        },
                    )
                payload = {
                    "mode": "EXISTING",
                    "existing_source_id": source.id,
                    "name": source.name,
                    "adapter_type": source.adapter_type,
                    "endpoint_or_query": (
                        source.endpoint_or_query
                    ),
                    "adapter_config": json_dict(
                        source.adapter_config_json
                    ),
                    "source_category": (
                        source.source_category or "MEDIA"
                    ),
                    "authority_tier": (
                        source.authority_tier or "NORMAL"
                    ),
                    "fetch_interval_sec": (
                        source.fetch_interval_sec
                    ),
                    "rationale": item.rationale,
                    "validation_status": "VALID",
                    "quality_score": source.quality_score,
                }
                if item.suggestion_id:
                    payload["suggestion_id"] = item.suggestion_id
                if item.origin:
                    payload["origin"] = item.origin
                if item.probe_summary:
                    payload["probe_summary"] = item.probe_summary
                if item.probed_at:
                    payload["probed_at"] = item.probed_at
                key = f"existing:{source.id}"
            else:
                try:
                    endpoint, config = validate_source(
                        item.adapter_type,
                        item.endpoint_or_query,
                        item.adapter_config,
                    )
                except (AdapterNotAvailable, InvalidAdapterConfig) as exc:
                    raise ValidationError(
                        str(exc),
                        code=INVALID_CANDIDATE_FIELD,
                    ) from exc
                validation_status = item.validation_status
                if item.adapter_type == "WEB_MONITOR":
                    validation_status = "PENDING"
                payload = {
                    "mode": "NEW",
                    "existing_source_id": None,
                    "name": item.name,
                    "adapter_type": item.adapter_type,
                    "endpoint_or_query": endpoint,
                    "adapter_config": config,
                    "source_category": item.source_category,
                    "fetch_interval_sec": item.fetch_interval_sec,
                    "rationale": item.rationale,
                    "validation_status": validation_status,
                    "quality_score": item.quality_score,
                }
                if item.suggestion_id:
                    payload["suggestion_id"] = item.suggestion_id
                if item.origin:
                    payload["origin"] = item.origin
                if item.probe_summary:
                    payload["probe_summary"] = item.probe_summary
                if item.probed_at:
                    payload["probed_at"] = item.probed_at
                key = f"new:{item.adapter_type}:{endpoint}"
            if key in seen:
                continue
            seen.add(key)
            items.append(payload)
        status = plan.status
        if status not in SOURCE_PLAN_STATUSES:
            status = "READY" if items else "NO_MATCH"
        result = {
            "items": items,
            "status": status,
            "rationale": plan.rationale,
        }
        if plan.checked_at:
            result["checked_at"] = plan.checked_at
        if plan.error:
            result["error"] = plan.error
        return result

    async def _upsert_origin_domain(
        self,
        session: AsyncSession,
        candidate_id: str,
        domain_id: str,
        scenario: str | None,
        now: datetime,
    ) -> None:
        origin = await session.get(
            CandidateOriginDomain, (candidate_id, domain_id)
        )
        if origin is None:
            session.add(
                CandidateOriginDomain(
                    candidate_id=candidate_id,
                    domain_id=domain_id,
                    scenario=scenario,
                    first_seen_at=now,
                    last_seen_at=now,
                )
            )
        else:
            origin.scenario = scenario or origin.scenario
            origin.last_seen_at = now

    async def _decorate(
        self,
        session: AsyncSession,
        candidates: list[CandidateDomainPool],
    ) -> list[dict]:
        if not candidates:
            return []
        candidate_ids = [candidate.id for candidate in candidates]

        origin_rows = (
            await session.execute(
                select(CandidateOriginDomain, SeedDomain)
                .join(
                    SeedDomain,
                    SeedDomain.id == CandidateOriginDomain.domain_id,
                )
                .where(
                    CandidateOriginDomain.candidate_id.in_(
                        candidate_ids
                    )
                )
                .order_by(
                    CandidateOriginDomain.first_seen_at,
                    CandidateOriginDomain.domain_id,
                )
            )
        ).all()
        origins_by_candidate: dict[str, list[dict]] = defaultdict(list)
        for origin, domain in origin_rows:
            origins_by_candidate[origin.candidate_id].append(
                {
                    "domain_id": domain.id,
                    "domain_name": domain.name,
                    "scenario": origin.scenario,
                    "first_seen_at": iso_utc(origin.first_seen_at),
                    "last_seen_at": iso_utc(origin.last_seen_at),
                }
            )

        judgment_ids = [
            candidate.judgment_id
            for candidate in candidates
            if candidate.judgment_id
        ]
        judgment_rows = (
            await session.execute(
                select(ProposalJudgment)
                .where(
                    or_(
                        ProposalJudgment.id.in_(judgment_ids),
                        ProposalJudgment.pending_item_id.in_(
                            candidate_ids
                        ),
                    )
                )
                .order_by(
                    ProposalJudgment.created_at,
                    ProposalJudgment.id,
                )
            )
        ).scalars().all()
        judgment_by_id = {
            row.id: row for row in judgment_rows
        }
        judgment_by_candidate: dict[
            str, ProposalJudgment
        ] = {}
        for row in judgment_rows:
            if not row.pending_item_id:
                continue
            judgment_by_candidate[row.pending_item_id] = row

        all_source_ids: list[str] = []
        for candidate in candidates:
            for source_id in json_list(
                candidate.supporting_source_ids_json
            ):
                if source_id not in all_source_ids:
                    all_source_ids.append(source_id)
        source_rows = (
            await session.execute(
                select(Source, DataSource)
                .outerjoin(
                    DataSource, DataSource.id == Source.channel_id
                )
                .where(Source.id.in_(all_source_ids))
            )
        ).all()
        sources_by_id: dict[str, dict] = {}
        for source, channel in source_rows:
            if channel is None or not source.channel_id:
                continue
            if source.source_kind in EXCLUDED_SOURCE_KINDS:
                continue
            sources_by_id[source.id] = {
                "evidence_source_id": source.id,
                "title": source.title,
                "url": source.url,
                "channel_id": channel.id,
                "channel_name": channel.name,
                "published_at": iso_utc(source.published_at),
                "fetched_at": iso_utc(source.fetched_at),
            }

        items: list[dict] = []
        for candidate in candidates:
            source_ids = json_list(
                candidate.supporting_source_ids_json
            )
            supporting_sources = [
                sources_by_id[source_id]
                for source_id in source_ids
                if source_id in sources_by_id
            ]
            items.append(
                _candidate_out(
                    candidate,
                    origins=origins_by_candidate.get(
                        candidate.id, []
                    ),
                    sources=supporting_sources,
                    judgment=(
                        judgment_by_id.get(
                            candidate.judgment_id or ""
                        )
                        or judgment_by_candidate.get(
                            candidate.id
                        )
                    ),
                )
            )
        return items

    @staticmethod
    def _not_found_error() -> NotFoundError:
        return NotFoundError(
            "候选领域不存在或已被删除。",
            code=CANDIDATE_NOT_FOUND,
        )
