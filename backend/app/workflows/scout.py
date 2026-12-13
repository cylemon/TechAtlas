from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.db.base import utcnow
from app.db.models import (
    CandidateDomainPool,
    CandidateOriginDomain,
    ProposalJudgment,
    SeedDomain,
    SystemConfig,
)
from app.normalization import normalize_name
from app.services.configs import (
    SCOUT_MAX_CANDIDATES_DEFAULT,
    SCOUT_MAX_CANDIDATES_KEY,
    SCOUT_MAX_CANDIDATES_MAX,
    SCOUT_MAX_CANDIDATES_MIN,
)
from app.services.embeddings import (
    EmbeddingSelection,
    cosine_similarity,
    normalize_vector,
    parse_vector,
    read_embedding_selection,
    selection_model_key,
)
from app.services.execution_runs import track_execution_unit
from app.workflows.evidence import evidence_quote_hits
from app.workflows.structured import generate_structured

logger = logging.getLogger("techatlas.scout")

RecommendationLevel = Literal["HIGH", "MEDIUM", "EXPLORATORY"]
_SCOUT_EMBED_BATCH = 32
_EMBED_CACHE_LIMIT = 2048
# The candidate card presents the domain-scout judgment as an objective relation.
# Speculative wording is rejected instead of shown as if it were evidence.
SPECULATIVE_MARKERS = (
    "可能",
    "或许",
    "也许",
    "预计",
    "有望",
    "潜力",
    "推测",
    "猜测",
    "或将",
    "将会",
    "有待验证",
    "likely",
    "might",
    "could",
    "probably",
    "presumably",
    "speculat",
)
MAX_SCOUT_EVIDENCE_ITEMS = 5


class ScoutCandidate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    normalized_key: str = ""
    cross_domain_scenario: str = Field(min_length=1, max_length=2000)
    evidence_quote: str = Field(min_length=1, max_length=4000)
    recommendation_level: RecommendationLevel = "EXPLORATORY"
    confidence: float = Field(0.5, ge=0.0, le=1.0)
    rationale: str = Field(min_length=1, max_length=2000)


class ScoutOutput(BaseModel):
    candidates: list[ScoutCandidate] = Field(default_factory=list)


@dataclass
class _SemanticPlan:
    similar_hints: dict[str, list[dict]] = field(
        default_factory=dict
    )


SCOUT_SYSTEM_PROMPT = """# Role
你是 TechAtlas 的领域侦察执行单元。你的任务是从当前领域已命中的内容中，识别出值得进入“候选领域”的外部技术或领域。

# Decision Rules
1. 只识别“外部技术 × 当前领域”的明确关联；原文必须把两者放在同一论述中，说明组合、依赖、赋能或对比关系。普通共现、同段罗列、泛泛提及、作者展望一律不纳入。
2. 候选必须是技术/研究方向层面的概念，而不是具体产品、公司、营销口号或过于宽泛的通用词。单篇论文中的单一方法、模型、任务或组件名不构成领域候选，除非原文明确把它作为持续演进的独立方向。
3. 必须有原文逐字证据（evidence_quote）支撑该关联；没有证据就不输出。evidence_quote 必须逐字复制原文，禁止改写、总结、翻译或拼接。
4. rationale 只能复述 evidence_quote 中明确陈述的事实，说明原文如何把候选与当前领域关联起来；禁止推测、预测、猜测或补充原文没有的信息。rationale 与 cross_domain_scenario 中不得出现“可能、或许、也许、预计、有望、潜力、推测、猜测、或将、将会”等推测性表述。
5. 不要求候选已被多个来源支持。单篇内容中出现的高价值新兴组合也可以纳入；支持来源数仅作为展示信息，不作为准入门槛。
6. 已有种子领域、已有候选领域（含正在判断的候选）一律排除；不要重复输出同一候选，也不要改写已有候选的名称。
7. 每条内容最多输出 {max_candidates} 个候选；宁缺毋滥。
8. name 优先逐字使用 evidence_quote 中出现的外部技术/领域名称；如果原文只有描述性表述，使用领域内公认术语，并在 rationale 中说明命名依据。
9. 输出 recommendation_level 与 rationale：HIGH=原文明确陈述的新兴跨域组合；MEDIUM=原文明确陈述但展开有限的组合；EXPLORATORY=原文仅简要提及、仍需观察。rationale 必须可读、可审计。
10. 只输出 CrossDomainScoutOutput JSON，不输出 Markdown 闲聊文本。

# Output JSON
{{"candidates": [{{"name": "候选外部技术/领域名称", "normalized_key": "小写去空白的归一化键", "cross_domain_scenario": "原文明确陈述的、与当前领域的组合或赋能场景", "evidence_quote": "原文逐字引用片段", "recommendation_level": "HIGH", "confidence": 0.8, "rationale": "只基于 evidence_quote 的判断理由"}}]}}
"""

JudgmentEnqueuer = Callable[[dict], Awaitable[dict]]


def _is_speculative(text: str | None) -> bool:
    lowered = (text or "").casefold()
    return any(marker in lowered for marker in SPECULATIVE_MARKERS)


def _read_cap(value: str | None) -> int:
    try:
        parsed = int((value or "").strip())
    except (TypeError, ValueError):
        return SCOUT_MAX_CANDIDATES_DEFAULT
    if not (
        SCOUT_MAX_CANDIDATES_MIN <= parsed <= SCOUT_MAX_CANDIDATES_MAX
    ):
        return SCOUT_MAX_CANDIDATES_DEFAULT
    return parsed


class ScoutService:
    """Detect cross-domain candidates and enqueue domain judgment.

    Scout is a best-effort sub-step of the extraction pipeline. It never
    creates candidate cards or writes the graph: every accepted scout item
    becomes a ``PROPOSAL_JUDGMENT`` job, and the domain judge materializes a
    card only after it accepts the proposal.
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        provider_router,
        settings: Settings,
        *,
        judgment_enqueuer: JudgmentEnqueuer | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._provider_router = provider_router
        self._settings = settings
        self._judgment_enqueuer = judgment_enqueuer
        # Scout no longer writes embedding caches back to candidate rows.
        # Keep the per-process cache so a large pool is embedded once per
        # model, not once per processed source row.
        self._embedding_cache: dict[
            tuple[str, str, str], list[float]
        ] = {}

    async def run(
        self,
        *,
        evidence_source_id: str,
        domain_id: str,
        domain_name: str,
        domain_description: str | None,
        domain_keywords: list[str],
        raw_excerpt: str,
        source_title: str | None,
        selection: dict[str, str] | None = None,
    ) -> dict:
        (
            domain_names,
            excluded_keys,
            max_candidates,
            budget_exhausted,
        ) = await self._load_scope(domain_id)
        if budget_exhausted:
            logger.info(
                "领域侦察跳过 source=%s domain=%s：候选预算已用尽",
                evidence_source_id,
                domain_id,
            )
            return {
                "candidates": 0,
                "enqueued": 0,
                "rejected": {"budget_exhausted": 1},
                "budget_exhausted": True,
            }
        async with track_execution_unit(
            "domain_scout",
            trigger_source="EVENT",
            run_ref_type="SOURCE_DOMAIN",
            run_ref_id=f"{evidence_source_id}:{domain_id}",
        ):
            messages = self._messages(
                evidence_source_id=evidence_source_id,
                domain_id=domain_id,
                domain_name=domain_name,
                domain_description=domain_description,
                domain_keywords=domain_keywords,
                raw_excerpt=raw_excerpt,
                source_title=source_title,
                existing_domain_names=domain_names,
                excluded_keys=excluded_keys,
                max_candidates=max_candidates,
            )
            output = await generate_structured(
                self._provider_router,
                messages=messages,
                schema=ScoutOutput,
                temperature=0.1,
                selection=selection,
            )

            accepted, rejected = self._filter_output(
                output.candidates,
                raw_excerpt=raw_excerpt,
                existing_domain_names=domain_names,
                excluded_keys=excluded_keys,
                max_candidates=max_candidates,
            )
            if not accepted:
                return {
                    "candidates": 0,
                    "enqueued": 0,
                    "rejected": rejected,
                }
            plan = await self._semantic_plan(accepted)
            enqueued = await self._enqueue_judgments(
                accepted,
                evidence_source_id=evidence_source_id,
                domain_id=domain_id,
                plan=plan,
            )
            logger.info(
                "领域侦察完成 source=%s domain=%s candidates=%s "
                "enqueued=%s rejected=%s",
                evidence_source_id,
                domain_id,
                len(accepted),
                enqueued,
                rejected,
            )
            return {
                "candidates": len(accepted),
                "enqueued": enqueued,
                "rejected": rejected,
            }

    async def _enqueue_judgments(
        self,
        candidates: list[ScoutCandidate],
        *,
        evidence_source_id: str,
        domain_id: str,
        plan: _SemanticPlan,
    ) -> int:
        if self._judgment_enqueuer is None:
            return 0
        enqueued = 0
        for item in candidates:
            key = normalize_name(item.name)
            payload = {
                "name": item.name,
                "origin": "SCOUT",
                "user_intent": item.cross_domain_scenario,
                "rationale": item.rationale,
                "origin_domain_id": domain_id,
                "supporting_source_ids": [evidence_source_id],
                "cross_domain_scenario": (
                    item.cross_domain_scenario
                ),
                "recommendation_level": item.recommendation_level,
                "scout_confidence": item.confidence,
                "scout_rationale": item.rationale,
                "scout_evidence": [
                    {
                        "source_id": evidence_source_id,
                        "quote": item.evidence_quote,
                    }
                ][:MAX_SCOUT_EVIDENCE_ITEMS],
                "similar_hints": plan.similar_hints.get(key, []),
            }
            try:
                result = await self._judgment_enqueuer(payload)
            except Exception:
                logger.exception(
                    "领域侦察候选判断入队失败 name=%s", item.name
                )
                continue
            if result.get("job_id"):
                enqueued += 1
        return enqueued

    # ------------------------------------------------------------ prompts
    def _messages(
        self,
        *,
        evidence_source_id: str,
        domain_id: str,
        domain_name: str,
        domain_description: str | None,
        domain_keywords: list[str],
        raw_excerpt: str,
        source_title: str | None,
        existing_domain_names: list[str],
        excluded_keys: list[str],
        max_candidates: int,
    ) -> list[dict]:
        excerpt_limit = max(
            500, int(self._settings.extraction_max_excerpt_chars)
        )
        excerpt = raw_excerpt
        if len(excerpt) > excerpt_limit:
            excerpt = excerpt[:excerpt_limit] + "\n…（原文已截断）"
        domain_list = (
            "、".join(name[:100] for name in existing_domain_names[:80])
            or "（无）"
        )
        excluded_list = (
            "、".join(key[:100] for key in excluded_keys[:200])
            or "（无）"
        )
        keyword_list = (
            "、".join(
                keyword[:100] for keyword in domain_keywords[:20]
            )
            or "（未配置）"
        )
        description = (domain_description or "")[:1500] or "（未配置）"
        content = (
            "【命中领域】\n"
            f"领域 ID：{domain_id}\n"
            f"名称：{domain_name}\n"
            f"描述：{description}\n"
            f"关键词：{keyword_list}\n\n"
            f"【已有种子领域】{domain_list}\n"
            f"【已有候选/待判断归一化键】{excluded_list}\n"
            "【待侦察内容】\n"
            f"证据来源 ID：{evidence_source_id}\n"
            f"标题：{source_title or '（无标题）'}\n"
            "原文：\n"
            f"{excerpt}"
        )
        return [
            {
                "role": "system",
                "content": SCOUT_SYSTEM_PROMPT.format(
                    max_candidates=max_candidates
                ),
            },
            {"role": "user", "content": content},
        ]

    # ------------------------------------------------------------- filter
    def _filter_output(
        self,
        candidates: list[ScoutCandidate],
        *,
        raw_excerpt: str,
        existing_domain_names: list[str],
        excluded_keys: list[str],
        max_candidates: int,
    ) -> tuple[list[ScoutCandidate], dict[str, int]]:
        domain_keys = {
            normalize_name(name)
            for name in existing_domain_names
            if normalize_name(name)
        }
        excluded = {
            key for key in excluded_keys if key
        }
        accepted: list[ScoutCandidate] = []
        accepted_keys: set[str] = set()
        rejected = {
            "empty": 0,
            "existing_domain": 0,
            "existing_candidate": 0,
            "duplicate": 0,
            "speculative": 0,
            "ungrounded": 0,
            "over_cap": 0,
        }
        for item in candidates:
            name = item.name.strip()
            key = normalize_name(name)
            if not name or not key:
                rejected["empty"] += 1
                continue
            if key in domain_keys:
                rejected["existing_domain"] += 1
                continue
            if key in excluded:
                rejected["existing_candidate"] += 1
                continue
            if key in accepted_keys:
                rejected["duplicate"] += 1
                continue
            if _is_speculative(
                item.rationale
            ) or _is_speculative(item.cross_domain_scenario):
                rejected["speculative"] += 1
                continue
            if not evidence_quote_hits(
                item.evidence_quote, raw_excerpt
            ):
                rejected["ungrounded"] += 1
                continue
            if len(accepted) >= max_candidates:
                rejected["over_cap"] += 1
                continue
            item.name = name
            accepted.append(item)
            accepted_keys.add(key)
        return accepted, rejected

    # ---------------------------------------------------------- budget
    async def _load_scope(
        self,
        domain_id: str,
    ) -> tuple[list[str], list[str], int, bool]:
        async with self._session_factory() as session:
            domain_names = list(
                (
                    await session.execute(
                        select(SeedDomain.name).order_by(
                            SeedDomain.name
                        )
                    )
                )
                .scalars()
                .all()
            )
            candidate_keys = list(
                (
                    await session.execute(
                        select(
                            CandidateDomainPool.normalized_key
                        ).order_by(
                            CandidateDomainPool.normalized_key
                        )
                    )
                )
                .scalars()
                .all()
            )
            pending_judgment_keys = list(
                (
                    await session.execute(
                        select(ProposalJudgment.normalized_key).where(
                            ProposalJudgment.proposal_kind
                            == "DOMAIN",
                            ProposalJudgment.status == "JUDGING",
                        )
                    )
                )
                .scalars()
                .all()
            )
            config = await session.get(
                SystemConfig, SCOUT_MAX_CANDIDATES_KEY
            )
            max_candidates = _read_cap(
                config.config_value if config is not None else None
            )
            pending_candidate_count = int(
                await session.scalar(
                    select(func.count())
                    .select_from(CandidateDomainPool)
                    .where(
                        CandidateDomainPool.status
                        == "PENDING_CONFIRMATION"
                    )
                )
                or 0
            )
            pending_judgment_count = int(
                await session.scalar(
                    select(func.count())
                    .select_from(ProposalJudgment)
                    .where(
                        ProposalJudgment.proposal_kind
                        == "DOMAIN",
                        ProposalJudgment.status == "JUDGING",
                    )
                )
                or 0
            )
            day_start = utcnow().replace(
                hour=0, minute=0, second=0, microsecond=0
            )
            domain_new_count = int(
                await session.scalar(
                    select(
                        func.count(
                            func.distinct(
                                CandidateOriginDomain.candidate_id
                            )
                        )
                    )
                    .select_from(CandidateOriginDomain)
                    .where(
                        CandidateOriginDomain.domain_id
                        == domain_id,
                        CandidateOriginDomain.first_seen_at
                        >= day_start,
                    )
                )
                or 0
            )
            scout_judgments = (
                await session.execute(
                    select(ProposalJudgment.payload_json).where(
                        ProposalJudgment.proposal_kind
                        == "DOMAIN",
                        ProposalJudgment.origin == "SCOUT",
                        ProposalJudgment.created_at >= day_start,
                        ProposalJudgment.status == "JUDGING",
                    )
                )
            ).scalars().all()
        pending_scout_count = 0
        for raw in scout_judgments:
            try:
                payload = json.loads(raw or "{}")
            except (TypeError, ValueError):
                continue
            if (
                isinstance(payload, dict)
                and payload.get("origin_domain_id") == domain_id
            ):
                pending_scout_count += 1
        excluded = list(
            dict.fromkeys(
                [
                    *candidate_keys,
                    *pending_judgment_keys,
                ]
            )
        )
        budget_exhausted = (
            pending_candidate_count + pending_judgment_count
            >= max(
                0, int(self._settings.scout_max_pending_candidates)
            )
            or domain_new_count + pending_scout_count
            >= max(
                0,
                int(
                    self._settings
                    .scout_max_new_candidates_per_day
                ),
            )
        )
        return (
            domain_names,
            excluded,
            max_candidates,
            budget_exhausted,
        )

    # ------------------------------------------------------- similarity
    async def _semantic_plan(
        self,
        candidates: list[ScoutCandidate],
    ) -> _SemanticPlan:
        """Collect semantic duplicate hints for newly enqueued items.

        Similarity never merges or rejects a candidate; it only travels with
        the judgment payload so the domain judge and the candidate card can
        show a hint.
        """

        async with self._session_factory() as session:
            selection = await read_embedding_selection(session)
            if selection is None:
                return _SemanticPlan()
            existing = list(
                (
                    await session.execute(
                        select(CandidateDomainPool).order_by(
                            CandidateDomainPool.first_seen_at,
                            CandidateDomainPool.id,
                        )
                    )
                )
                .scalars()
                .all()
            )
        if not existing:
            return _SemanticPlan()

        model_key = selection_model_key(selection)
        existing_vectors: dict[str, list[float]] = {}
        incoming_vectors: dict[str, list[float]] = {}
        pending: list[
            tuple[str, str, str, tuple[str, str, str]]
        ] = []
        for candidate in existing:
            vector = (
                parse_vector(candidate.embedding_json)
                if candidate.embedding_model == model_key
                else None
            )
            if vector is not None:
                existing_vectors[candidate.id] = vector
                continue
            cache_key = (
                "existing",
                candidate.id,
                model_key,
            )
            cached = self._embedding_cache.get(cache_key)
            if cached is not None:
                existing_vectors[candidate.id] = cached
                continue
            pending.append(
                (
                    "existing",
                    candidate.id,
                    candidate.candidate_name,
                    cache_key,
                )
            )
        for item in candidates:
            key = normalize_name(item.name)
            cache_key = ("incoming", key, model_key)
            cached = self._embedding_cache.get(cache_key)
            if cached is not None:
                incoming_vectors[key] = cached
                continue
            pending.append(
                ("incoming", key, item.name, cache_key)
            )
        if pending:
            try:
                vectors = await self._embed_batch(
                    selection,
                    [item[2] for item in pending],
                )
            except Exception as exc:  # noqa: BLE001 - hint only
                logger.warning(
                    "候选相似提示降级：%s", type(exc).__name__
                )
                return _SemanticPlan()
            if len(vectors) != len(pending):
                logger.warning("候选相似提示降级：返回数量不一致")
                return _SemanticPlan()
            for (kind, key, _text, cache_key), raw in zip(
                pending, vectors, strict=True
            ):
                vector = normalize_vector(raw)
                if vector is None:
                    continue
                self._remember_vector(cache_key, vector)
                if kind == "incoming":
                    incoming_vectors[key] = vector
                else:
                    existing_vectors[key] = vector
        pool = [
            {
                "id": candidate.id,
                "name": candidate.candidate_name,
                "vector": existing_vectors[candidate.id],
            }
            for candidate in existing
            if candidate.id in existing_vectors
        ]
        threshold = float(
            self._settings.dedupe_similarity_hint_threshold
        )
        hints_by_key: dict[str, list[dict]] = {}
        for item in candidates:
            key = normalize_name(item.name)
            vector = incoming_vectors.get(key)
            if vector is None:
                continue
            hints: list[dict] = []
            for entry in pool:
                score = cosine_similarity(vector, entry["vector"])
                if score < threshold:
                    continue
                hints.append(
                    {
                        "kind": "CANDIDATE",
                        "id": entry["id"],
                        "name": entry["name"],
                        "similarity": round(score, 4),
                        "matched_by": "SEMANTIC",
                    }
                )
            if hints:
                hints.sort(
                    key=lambda hint: hint["similarity"],
                    reverse=True,
                )
                hints_by_key[key] = hints[:3]
        return _SemanticPlan(similar_hints=hints_by_key)

    def _remember_vector(
        self,
        key: tuple[str, str, str],
        vector: list[float],
    ) -> None:
        if len(self._embedding_cache) >= _EMBED_CACHE_LIMIT:
            self._embedding_cache.clear()
        self._embedding_cache[key] = vector

    async def _embed_batch(
        self,
        selection: EmbeddingSelection,
        texts: list[str],
    ) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), _SCOUT_EMBED_BATCH):
            batch = texts[start : start + _SCOUT_EMBED_BATCH]
            part = await self._provider_router.embed_texts(
                provider_id=selection.provider_id,
                model_id=selection.model_id,
                texts=batch,
                timeout_sec=max(
                    1.0,
                    min(self._settings.embedding_timeout_sec, 30.0),
                ),
            )
            vectors.extend(part)
        return vectors
