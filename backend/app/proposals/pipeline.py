from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.db.base import utcnow
from app.db.models import (
    BackgroundJob,
    CandidateDomainPool,
    CandidateOriginDomain,
    Entity,
    EvidenceLink,
    KnowledgeIntegration,
    ProposalJudgment,
    Relation,
    SeedDomain,
    Source,
)
from app.normalization import normalize_name
from app.proposals.normalization import (
    DomainPrecheck,
    precheck_domain,
    precheck_entity,
    precheck_relation,
)
from app.proposals.types import (
    DomainProposalRequest,
    EntityProposal,
    KnowledgeProposalRequest,
    ProposalReceipt,
    RelationProposal,
    UserEvidence,
)
from app.services.action_resolution import resolve_domain_reference
from app.services.candidates import candidate_key
from app.services.domain_colors import pick_available_domain_color
from app.services.proposal_judgments import ProposalJudgmentService
from app.workflows.domain_judgment import (
    DomainJudgeService,
    DomainJudgmentResult,
)
from app.workflows.knowledge_judgment import (
    KnowledgeJudgeService,
    KnowledgeJudgmentResult,
)
from app.workflows.web_verification import WebVerificationService

logger = logging.getLogger("techatlas.proposal_pipeline")

SourceDiscoveryEnqueuer = Callable[[str], Awaitable[dict]]
IntegrationEnqueuer = Callable[..., Awaitable[dict]]


class MaterializationError(Exception):
    """The accepted judgment cannot be turned into candidate rows."""


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _iso(value: datetime | None) -> str | None:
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


def _json_dict(value: str | None) -> dict:
    if not value:
        return {}
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _dump(value) -> str:
    return json.dumps(value, ensure_ascii=False)


def _web_receipt(web: dict | None) -> dict:
    if not web:
        return {}
    return {
        "status": web.get("status"),
        "reference_count": len(web.get("results") or []),
        "evidence_count": len(
            web.get("evidence_candidates") or []
        ),
        "error_message": web.get("error_message"),
    }


class ProposalPipeline:
    """Normalize → verify → judge → create candidate.

    The pipeline is deliberately not referenced by ``main.py`` yet: Phase 1
    lands and tests it in isolation so Phase 2 can switch the domain
    candidate center over without a dual state machine.
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
        *,
        judgment_service: ProposalJudgmentService,
        web_verification: WebVerificationService,
        domain_judge: DomainJudgeService,
        knowledge_judge: KnowledgeJudgeService,
        source_discovery_enqueuer: SourceDiscoveryEnqueuer | None = None,
        integration_enqueuer: IntegrationEnqueuer | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings
        self._judgments = judgment_service
        self._web = web_verification
        self._domain_judge = domain_judge
        self._knowledge_judge = knowledge_judge
        self._source_discovery_enqueuer = (
            source_discovery_enqueuer
        )
        self._integration_enqueuer = integration_enqueuer

    # -------------------------------------------------------------- domain
    async def submit_domain(
        self,
        request: DomainProposalRequest,
        *,
        allow_similar: bool = False,
        similarity_override_reason: str | None = None,
        similarity_hints: list[dict] | None = None,
        selection: dict[str, str] | None = None,
        sync_wait: bool | None = None,
    ) -> ProposalReceipt:
        cleaned_name = " ".join(request.name.split()).strip()
        request = DomainProposalRequest(
            **{
                **request.as_dict(),
                "name": cleaned_name,
            }
        )
        async with self._session_factory() as session:
            precheck = await precheck_domain(
                session,
                name=request.name,
                aliases=request.aliases,
                allow_similar=allow_similar,
                similarity_hints=similarity_hints,
            )
        receipt = self._domain_precheck_receipt(
            precheck, request
        )
        if receipt is not None:
            if receipt.status == "NEEDS_FIX":
                judgment_id = (
                    await self._record_precheck_failure(
                        kind="DOMAIN",
                        origin=request.origin,
                        target_domain_id=(
                            request.origin_domain_id
                        ),
                        origin_session_id=(
                            request.origin_session_id
                        ),
                        name=request.name,
                        payload=request.as_dict(),
                        reasons=receipt.reasons
                        or [receipt.message],
                    )
                )
                receipt.judgment_id = judgment_id
                receipt.judgment_status = "NEEDS_FIX"
            return receipt

        judgment = await self._judgments.create(
            proposal_kind="DOMAIN",
            origin=request.origin,
            trust_mode="DECLARED",
            # A domain is a container, not a node in an existing domain.
            # ``origin_domain_id`` only says which domain's evidence suggested
            # it and stays in the payload for scout provenance.
            target_domain_id=None,
            origin_session_id=request.origin_session_id,
            normalized_key=candidate_key(request.name),
            proposed_name=request.name,
            payload={
                **request.as_dict(),
                "similarity_override_reason": (
                    similarity_override_reason
                ),
                "similar_hints": precheck.hints,
            },
        )
        judgment_id = judgment["judgment_id"]

        web: dict = {}
        if request.origin == "CONVERSATION":
            web = await self._web.verify(
                kind="DOMAIN",
                name=request.name,
                aliases=request.aliases,
                keywords=request.keywords,
            )
            await self._judgments.update(
                judgment_id, web_verification=web
            )

        wait = (
            sync_wait
            if sync_wait is not None
            else request.origin == "CONVERSATION"
        )
        try:
            result = await asyncio.wait_for(
                self._domain_judge.judge(
                    request,
                    web_verification=web,
                    similarity_hints=precheck.hints,
                    selection=selection,
                ),
                timeout=self._judgment_wait_seconds(wait),
            )
        except TimeoutError:
            await self._enqueue_judgment_job(
                judgment_id=judgment_id,
                kind="DOMAIN",
                payload=request.as_dict(),
                web_verification=web,
                selection=selection,
                target_domain_id=request.origin_domain_id,
                similarity_hints=precheck.hints,
            )
            return ProposalReceipt(
                status="JUDGING",
                judgment_id=judgment_id,
                judgment_status="JUDGING",
                web_verification=_web_receipt(web),
                message=(
                    "提案判断超时，已在后台继续；完成后会通知你。"
                ),
            )

        return await self._apply_domain_result(
            judgment_id,
            result,
            request=request,
            web=web,
            similarity_hints=precheck.hints,
        )

    async def submit_scout_domain(
        self,
        payload: dict,
        *,
        selection: dict[str, str] | None = None,
    ) -> ProposalReceipt:
        """Judge a Scout proposal in the background.

        Scout has already checked the evidence quote and quotas. Similarity
        hints are advisory, so they must not block candidate creation the way
        a user-declared domain proposal can.
        """

        request = self._domain_request_from_payload(payload)
        hints = [
            item
            for item in (payload.get("similar_hints") or [])
            if isinstance(item, dict)
        ]
        return await self.submit_domain(
            request,
            allow_similar=True,
            similarity_hints=hints,
            selection=selection,
            sync_wait=False,
        )

    async def _apply_domain_result(
        self,
        judgment_id: str,
        result: DomainJudgmentResult,
        *,
        request: DomainProposalRequest,
        web: dict,
        reclassified_from: str | None = None,
        materialize: bool = True,
        existing_candidate_id: str | None = None,
        similarity_hints: list[dict] | None = None,
    ) -> ProposalReceipt:
        validation = dict(result.validation)
        if result.charter is not None:
            validation["charter"] = result.charter
        if result.source_need is not None:
            validation["source_need"] = result.source_need
        status = self._judgment_status_for_domain(result)
        now = utcnow()
        expires_at = (
            now + timedelta(
                days=max(
                    0,
                    int(
                        self._settings
                        .proposal_judgment_ttl_days
                    ),
                )
            )
            if status
            in {
                "REJECTED",
                "NEEDS_FIX",
                "FAILED",
                "RECLASSIFIED",
            }
            else None
        )
        await self._judgments.update(
            judgment_id,
            status=status,
            verdict=result.decision,
            reasons=result.reasons,
            validation=validation,
            web_verification=web,
            related_domain_id=result.related_domain_id,
            related_candidate_id=result.related_candidate_id,
            related_judgment_id=reclassified_from,
            judged_at=now,
            expires_at=expires_at,
        )

        if result.accepted and result.charter:
            candidate_id = existing_candidate_id
            if materialize:
                try:
                    candidate_id = await self._materialize_domain(
                        judgment_id=judgment_id,
                        request=request,
                        result=result,
                        web=web,
                        similarity_hints=similarity_hints,
                    )
                except Exception:
                    logger.exception(
                        "领域候选物化失败 judgment=%s",
                        judgment_id,
                    )
                    await self._judgments.update(
                        judgment_id,
                        status="FAILED",
                        reasons=[
                            "判断已通过，但候选创建失败，请重试。"
                        ],
                        judged_at=now,
                    )
                    return ProposalReceipt(
                        status="FAILED",
                        judgment_id=judgment_id,
                        judgment_status="FAILED",
                        web_verification=_web_receipt(web),
                        message=(
                            "判断已通过，但候选创建失败，请重试。"
                        ),
                        degraded=True,
                    )
            await self._judgments.update(
                judgment_id,
                status="ACCEPTED",
                pending_item_id=candidate_id,
            )
            if candidate_id:
                await self._maybe_enqueue_source_discovery(
                    candidate_id
                )
            note = (
                "已转入知识判断。"
                if reclassified_from
                else "候选领域已创建，信源方案正在后台准备。"
            )
            return ProposalReceipt(
                status="CREATED",
                judgment_id=judgment_id,
                judgment_status="ACCEPTED",
                candidate_id=candidate_id,
                web_verification=_web_receipt(web),
                message=note,
                reasons=result.reasons,
            )

        if result.decision == "KNOWLEDGE_POINT":
            if request.origin_domain_id:
                knowledge = await self.submit_knowledge(
                    KnowledgeProposalRequest(
                        kind="ENTITY",
                        origin=request.origin,
                        domain_id=request.origin_domain_id,
                        entity=EntityProposal(
                            name=(
                                result.charter["name"]
                                if result.charter
                                else request.name
                            ),
                            entity_type="CONCEPT",
                            aliases=(
                                result.charter["aliases"]
                                if result.charter
                                else request.aliases
                            ),
                            definition=(
                                result.charter["description"]
                                if result.charter
                                else request.user_intent
                            ),
                        ),
                        rationale=request.user_intent
                        or request.rationale,
                        origin_session_id=(
                            request.origin_session_id
                        ),
                    ),
                )
                if knowledge.judgment_id:
                    await self._judgments.update(
                        judgment_id,
                        related_judgment_id=(
                            knowledge.judgment_id
                        ),
                    )
                return ProposalReceipt(
                    status=(
                        "CREATED"
                        if knowledge.item_ids
                        else knowledge.status
                    ),
                    judgment_id=knowledge.judgment_id,
                    judgment_status=knowledge.judgment_status,
                    candidate_id=None,
                    item_ids=knowledge.item_ids,
                    trust=knowledge.trust,
                    web_verification=knowledge.web_verification,
                    integration_status=(
                        knowledge.integration_status
                    ),
                    message=(
                        "提案更像知识点，已转知识判断并创建候选知识。"
                    ),
                    reasons=knowledge.reasons,
                )
            return ProposalReceipt(
                status="RECLASSIFIED",
                judgment_id=judgment_id,
                judgment_status="RECLASSIFIED",
                web_verification=_web_receipt(web),
                message=(
                    "提案更像知识点。请指定目标领域后改走知识提案。"
                ),
                reasons=result.reasons,
            )

        return ProposalReceipt(
            status=self._domain_failure_status(result),
            judgment_id=judgment_id,
            judgment_status=status,
            web_verification=_web_receipt(web),
            message=" ".join(result.reasons)
            or "领域判断未通过。",
            reasons=result.reasons,
            related={
                "domain_id": result.related_domain_id,
                "candidate_id": result.related_candidate_id,
            },
            degraded=result.decision == "FAILED",
        )

    # ----------------------------------------------------------- knowledge
    async def submit_knowledge(
        self,
        request: KnowledgeProposalRequest,
        *,
        selection: dict[str, str] | None = None,
        sync_wait: bool | None = None,
    ) -> ProposalReceipt:
        async with self._session_factory() as session:
            resolution = await resolve_domain_reference(
                session,
                domain_id=request.domain_id,
                domain_name=request.domain_name,
            )
            if (
                resolution.status != "OK"
                or resolution.domain is None
            ):
                return ProposalReceipt(
                    status=resolution.status,
                    message=(
                        resolution.message
                        or "请指定目标领域。"
                    ),
                    related={
                        "candidates": resolution.candidates
                    },
                )
            domain = resolution.domain
            precheck_receipt = await self._knowledge_precheck(
                session, request, domain
            )
        name = (
            request.entity.name
            if request.kind == "ENTITY" and request.entity
            else (
                f"{request.relation.source_name} "
                f"{request.relation.relation_type} "
                f"{request.relation.target_name}"
                if request.relation
                else ""
            )
        )
        if precheck_receipt is not None:
            if precheck_receipt.status == "NEEDS_FIX":
                judgment_id = (
                    await self._record_precheck_failure(
                        kind=request.kind,
                        origin=request.origin,
                        target_domain_id=domain.id,
                        origin_session_id=(
                            request.origin_session_id
                        ),
                        name=name,
                        payload=request.as_dict(),
                        reasons=precheck_receipt.reasons
                        or [precheck_receipt.message],
                    )
                )
                precheck_receipt.judgment_id = judgment_id
                precheck_receipt.judgment_status = "NEEDS_FIX"
            return precheck_receipt
        normalized_key = candidate_key(name)
        judgment = await self._judgments.create(
            proposal_kind=request.kind,
            origin=request.origin,
            trust_mode=(
                "EVIDENCE_GATED"
                if request.origin == "EXTRACTION"
                else "DECLARED"
            ),
            target_domain_id=domain.id,
            origin_session_id=request.origin_session_id,
            normalized_key=normalized_key,
            proposed_name=name,
            payload=request.as_dict(),
            user_evidence=(
                request.user_evidence.as_dict()
                if request.user_evidence
                else {}
            ),
        )
        judgment_id = judgment["judgment_id"]

        web: dict = {}
        if request.origin == "CONVERSATION":
            web = await self._web.verify(
                kind=request.kind,
                name=name,
                target_domain_name=domain.name,
                entity_type=(
                    request.entity.entity_type
                    if request.entity
                    else None
                ),
                relation=(
                    request.relation.as_dict()
                    if request.relation
                    else None
                ),
                aliases=(
                    request.entity.aliases
                    if request.entity
                    else ()
                ),
            )
            await self._judgments.update(
                judgment_id, web_verification=web
            )

        wait = (
            sync_wait
            if sync_wait is not None
            else request.origin == "CONVERSATION"
        )
        entity_precheck = None
        relation_precheck = None
        async with self._session_factory() as session:
            if request.kind == "ENTITY" and request.entity:
                entity_precheck = await precheck_entity(
                    session,
                    domain_id=domain.id,
                    name=request.entity.name,
                    aliases=request.entity.aliases,
                )
            elif request.relation:
                relation_precheck = await precheck_relation(
                    session,
                    domain_id=domain.id,
                    relation=request.relation,
                    co_proposed_entities=(
                        request.co_proposed_entities
                    ),
                )

        try:
            if request.origin == "EXTRACTION":
                result = await asyncio.wait_for(
                    self._knowledge_judge.evaluate_evidence_gated(
                        request,
                        domain=domain,
                        evidence_quote=(
                            request.evidence_quote or ""
                        ),
                        source_excerpt=(
                            request.evidence_source_excerpt
                            or ""
                        ),
                        entity_precheck=entity_precheck,
                        relation_precheck=relation_precheck,
                        source_id=request.evidence_source_id,
                    ),
                    timeout=self._judgment_wait_seconds(wait),
                )
            else:
                result = await asyncio.wait_for(
                    self._knowledge_judge.judge_declared(
                        request,
                        domain=domain,
                        entity_precheck=entity_precheck,
                        relation_precheck=relation_precheck,
                        web_verification=web,
                        selection=selection,
                    ),
                    timeout=self._judgment_wait_seconds(wait),
                )
        except TimeoutError:
            await self._enqueue_judgment_job(
                judgment_id=judgment_id,
                kind=request.kind,
                payload=request.as_dict(),
                web_verification=web,
                selection=selection,
                target_domain_id=domain.id,
            )
            return ProposalReceipt(
                status="JUDGING",
                judgment_id=judgment_id,
                judgment_status="JUDGING",
                web_verification=_web_receipt(web),
                message=(
                    "提案判断超时，已在后台继续；完成后会通知你。"
                ),
            )

        return await self._apply_knowledge_result(
            judgment_id,
            result,
            request=request,
            domain=domain,
            web=web,
        )

    async def _apply_knowledge_result(
        self,
        judgment_id: str,
        result: KnowledgeJudgmentResult,
        *,
        request: KnowledgeProposalRequest,
        domain: SeedDomain,
        web: dict,
    ) -> ProposalReceipt:
        validation = dict(result.validation)
        if result.entity is not None:
            validation["entity"] = result.entity
        if result.relation is not None:
            validation["relation"] = result.relation
        validation["trust"] = result.trust
        validation["evidence"] = result.evidence
        validation["references"] = result.references
        status = self._judgment_status_for_knowledge(result)
        now = utcnow()
        expires_at = (
            now + timedelta(
                days=max(
                    0,
                    int(
                        self._settings
                        .proposal_judgment_ttl_days
                    ),
                )
            )
            if status
            in {
                "REJECTED",
                "NEEDS_FIX",
                "FAILED",
                "RECLASSIFIED",
            }
            else None
        )
        related_candidate_id = (
            result.related_entity_id
            or result.related_relation_id
        )
        await self._judgments.update(
            judgment_id,
            status=status,
            verdict=result.decision,
            reasons=result.reasons + result.warnings,
            validation=validation,
            web_verification=web,
            related_candidate_id=related_candidate_id,
            judged_at=now,
            expires_at=expires_at,
        )

        if result.decision == "RECLASSIFY_DOMAIN":
            domain_request = DomainProposalRequest(
                name=(
                    request.entity.name
                    if request.entity
                    else request.relation.source_name
                    if request.relation
                    else ""
                ),
                origin=request.origin,
                user_intent=request.rationale,
                aliases=(
                    request.entity.aliases
                    if request.entity
                    else []
                ),
                origin_session_id=request.origin_session_id,
            )
            receipt = await self.submit_domain(
                domain_request,
                sync_wait=False,
            )
            if receipt.judgment_id:
                await self._judgments.update(
                    judgment_id,
                    related_judgment_id=receipt.judgment_id,
                )
            return ProposalReceipt(
                status=(
                    "CREATED"
                    if receipt.candidate_id
                    else receipt.status
                ),
                judgment_id=receipt.judgment_id,
                judgment_status=receipt.judgment_status,
                candidate_id=receipt.candidate_id,
                web_verification=receipt.web_verification,
                message=(
                    "提案更像一个领域，已转领域判断。"
                    + (
                        "候选领域已创建。"
                        if receipt.candidate_id
                        else ""
                    )
                ),
                reasons=receipt.reasons,
            )

        if result.accepted:
            try:
                item_ids = await self._materialize_knowledge(
                    judgment_id=judgment_id,
                    request=request,
                    result=result,
                    web=web,
                    domain_id=domain.id,
                )
            except MaterializationError as exc:
                await self._judgments.update(
                    judgment_id,
                    status="NEEDS_FIX",
                    reasons=[str(exc)],
                    judged_at=now,
                )
                return ProposalReceipt(
                    status="NEEDS_FIX",
                    judgment_id=judgment_id,
                    judgment_status="NEEDS_FIX",
                    web_verification=_web_receipt(web),
                    message=str(exc),
                    reasons=[str(exc)],
                )
            except Exception:
                logger.exception(
                    "知识候选物化失败 judgment=%s", judgment_id
                )
                await self._judgments.update(
                    judgment_id,
                    status="FAILED",
                    reasons=[
                        "判断已通过，但候选创建失败，请重试。"
                    ],
                    judged_at=now,
                )
                return ProposalReceipt(
                    status="FAILED",
                    judgment_id=judgment_id,
                    judgment_status="FAILED",
                    web_verification=_web_receipt(web),
                    message="判断已通过，但候选创建失败，请重试。",
                    degraded=True,
                )
            primary = item_ids[0] if item_ids else None
            if primary:
                await self._judgments.update(
                    judgment_id,
                    status="ACCEPTED",
                    pending_item_id=primary,
                )
            integration_status = "NOT_STARTED"
            if self._integration_enqueuer is not None:
                try:
                    await self._integration_enqueuer(
                        item_ids=item_ids,
                        domain_id=domain.id,
                        judgment_id=judgment_id,
                    )
                    integration_status = "INTEGRATING"
                except Exception:
                    logger.exception(
                        "知识整合入队失败 judgment=%s",
                        judgment_id,
                    )
            return ProposalReceipt(
                status="CREATED",
                judgment_id=judgment_id,
                judgment_status="ACCEPTED",
                item_ids=item_ids,
                trust=result.trust,
                web_verification=_web_receipt(web),
                integration_status=integration_status,
                message=(
                    "候选知识已创建，关系整合正在后台进行。"
                    if integration_status == "INTEGRATING"
                    else "候选知识已创建，等待整合。"
                ),
                reasons=result.reasons,
            )

        return ProposalReceipt(
            status=self._knowledge_failure_status(result),
            judgment_id=judgment_id,
            judgment_status=status,
            trust=result.trust,
            web_verification=_web_receipt(web),
            message=" ".join(result.reasons)
            or "知识判断未通过。",
            reasons=result.reasons + result.warnings,
            related={
                "entity_id": result.related_entity_id,
                "relation_id": result.related_relation_id,
            },
            degraded=result.decision == "FAILED",
        )

    async def resume_domain_judgment(
        self,
        *,
        judgment_id: str,
        payload: dict,
        web_verification: dict | None = None,
        selection: dict[str, str] | None = None,
    ) -> ProposalReceipt:
        """Continue a domain judgment that previously exceeded sync wait."""

        request = self._domain_request_from_payload(payload)
        web = web_verification or {}
        hints = [
            item
            for item in (payload.get("similar_hints") or [])
            if isinstance(item, dict)
        ]
        result = await asyncio.wait_for(
            self._domain_judge.judge(
                request,
                web_verification=web,
                similarity_hints=hints,
                selection=selection,
            ),
            timeout=self._judgment_wait_seconds(False),
        )
        return await self._apply_domain_result(
            judgment_id,
            result,
            request=request,
            web=web,
            similarity_hints=hints,
        )

    async def resume_knowledge_judgment(
        self,
        *,
        judgment_id: str,
        payload: dict,
        web_verification: dict | None = None,
        selection: dict[str, str] | None = None,
    ) -> ProposalReceipt:
        """Continue a knowledge judgment that exceeded sync wait."""

        request = self._knowledge_request_from_payload(payload)
        web = web_verification or {}
        async with self._session_factory() as session:
            resolution = await resolve_domain_reference(
                session,
                domain_id=request.domain_id,
                domain_name=request.domain_name,
            )
            if (
                resolution.status != "OK"
                or resolution.domain is None
            ):
                message = (
                    resolution.message or "请指定目标领域。"
                )
                await self._judgments.update(
                    judgment_id,
                    status="FAILED",
                    reasons=[message],
                    judged_at=utcnow(),
                )
                return ProposalReceipt(
                    status="FAILED",
                    judgment_id=judgment_id,
                    judgment_status="FAILED",
                    message=message,
                    reasons=[message],
                )
            domain = resolution.domain
            entity_precheck = None
            relation_precheck = None
            if request.kind == "ENTITY" and request.entity:
                entity_precheck = await precheck_entity(
                    session,
                    domain_id=domain.id,
                    name=request.entity.name,
                    aliases=request.entity.aliases,
                )
            elif request.relation:
                relation_precheck = await precheck_relation(
                    session,
                    domain_id=domain.id,
                    relation=request.relation,
                    co_proposed_entities=(
                        request.co_proposed_entities
                    ),
                )

        if request.origin == "EXTRACTION":
            result = await asyncio.wait_for(
                self._knowledge_judge.evaluate_evidence_gated(
                    request,
                    domain=domain,
                    evidence_quote=request.evidence_quote or "",
                    source_excerpt=(
                        request.evidence_source_excerpt or ""
                    ),
                    entity_precheck=entity_precheck,
                    relation_precheck=relation_precheck,
                    source_id=request.evidence_source_id,
                ),
                timeout=self._judgment_wait_seconds(False),
            )
        else:
            result = await asyncio.wait_for(
                self._knowledge_judge.judge_declared(
                    request,
                    domain=domain,
                    entity_precheck=entity_precheck,
                    relation_precheck=relation_precheck,
                    web_verification=web,
                    selection=selection,
                ),
                timeout=self._judgment_wait_seconds(False),
            )
        return await self._apply_knowledge_result(
            judgment_id,
            result,
            request=request,
            domain=domain,
            web=web,
        )

    # ------------------------------------------------------------- rejudge
    async def rejudge_candidate(
        self,
        candidate_id: str,
        *,
        selection: dict[str, str] | None = None,
        enqueue_on_timeout: bool = True,
    ) -> ProposalReceipt:
        async with self._session_factory() as session:
            candidate = await session.get(
                CandidateDomainPool, candidate_id
            )
            if candidate is None:
                return ProposalReceipt(
                    status="NOT_FOUND",
                    message="候选领域不存在或已被删除。",
                )
            request = self._domain_request_from_candidate(
                candidate
            )
        judgment = await self._judgments.create(
            proposal_kind="DOMAIN",
            origin=request.origin,
            trust_mode="DECLARED",
            # A domain is a container, not a node in an existing domain.
            # ``origin_domain_id`` only says which domain's evidence suggested
            # it and stays in the payload for scout provenance.
            target_domain_id=None,
            origin_session_id=request.origin_session_id,
            normalized_key=candidate_key(request.name),
            proposed_name=request.name,
            payload={
                **request.as_dict(),
                "rejudge_candidate_id": candidate_id,
            },
        )
        judgment_id = judgment["judgment_id"]
        web: dict = {}
        if request.origin == "CONVERSATION":
            web = await self._web.verify(
                kind="DOMAIN",
                name=request.name,
                aliases=request.aliases,
                keywords=request.keywords,
            )
            await self._judgments.update(
                judgment_id, web_verification=web
            )
        try:
            result = await asyncio.wait_for(
                self._domain_judge.judge(
                    request,
                    web_verification=web,
                    selection=selection,
                    exclude_candidate_id=candidate_id,
                ),
                timeout=self._judgment_wait_seconds(False),
            )
        except TimeoutError:
            if enqueue_on_timeout:
                await self._enqueue_judgment_job(
                    judgment_id=judgment_id,
                    kind="DOMAIN_REJUDGE",
                    payload=request.as_dict(),
                    web_verification=web,
                    selection=selection,
                    target_domain_id=(
                        request.origin_domain_id
                    ),
                    candidate_id=candidate_id,
                )
            return ProposalReceipt(
                status="JUDGING",
                judgment_id=judgment_id,
                judgment_status="JUDGING",
                web_verification=_web_receipt(web),
                message="重新判断超时，已在后台继续。",
            )
        receipt = await self._apply_domain_result(
            judgment_id,
            result,
            request=request,
            web=web,
            materialize=False,
            existing_candidate_id=candidate_id,
        )
        await self._update_candidate_from_rejudge(
            candidate_id=candidate_id,
            judgment_id=judgment_id,
            result=result,
        )
        return receipt

    # --------------------------------------------------------- materializer
    async def _materialize_domain(
        self,
        *,
        judgment_id: str,
        request: DomainProposalRequest,
        result: DomainJudgmentResult,
        web: dict,
        similarity_hints: list[dict] | None = None,
    ) -> str:
        if not result.charter or not result.source_need:
            raise MaterializationError("领域章程不完整。")
        charter = result.charter
        source_need = result.source_need
        now = utcnow()
        candidate_id = _new_id("cand")
        aliases = list(charter.get("aliases") or [])
        admission = {
            "decision": "DOMAIN",
            "reasons": list(result.reasons),
            "checked_at": _iso(now),
        }
        validation = dict(result.validation)
        validation["charter"] = charter
        validation["source_need"] = source_need
        origin_context = {
            "user_intent": request.user_intent,
            "rationale": request.rationale,
            "web_verification": web,
            "scout_evidence": list(request.scout_evidence),
        }
        if similarity_hints:
            origin_context["duplicate_hints"] = [
                dict(item) for item in similarity_hints
            ]
        async with self._session_factory() as session:
            row = CandidateDomainPool(
                id=candidate_id,
                candidate_name=charter["name"],
                normalized_key=candidate_key(
                    charter["name"]
                ),
                accent_color=await pick_available_domain_color(
                    session
                ),
                origins_json=_dump([request.origin]),
                origin_session_id=request.origin_session_id,
                status="PENDING_CONFIRMATION",
                judgment_id=judgment_id,
                description=charter.get("description"),
                aliases_json=_dump(aliases),
                scope_includes_json=_dump(
                    charter.get("scope_includes") or []
                ),
                scope_excludes_json=_dump(
                    charter.get("scope_excludes") or []
                ),
                keywords_json=_dump(
                    charter.get("keywords") or []
                ),
                core_questions_json=_dump(
                    charter.get("core_questions") or []
                ),
                name_basis=charter.get("name_basis"),
                curator_rationale=(
                    request.rationale or request.user_intent
                ),
                admission_json=_dump(admission),
                validation_json=_dump(validation),
                source_need_json=_dump(source_need),
                source_plan_status="NOT_REQUESTED",
                origin_context_json=_dump(origin_context),
                duplicate_domain_id=(
                    result.related_domain_id
                ),
                duplicate_candidate_id=(
                    result.related_candidate_id
                ),
                charter_version=1,
                cross_domain_scenario=(
                    request.cross_domain_scenario
                ),
                recommendation_level=(
                    request.recommendation_level
                    if request.recommendation_level
                    in {"EXPLORATORY", "MEDIUM", "HIGH"}
                    else "EXPLORATORY"
                ),
                scout_confidence=request.scout_confidence,
                scout_rationale=request.scout_rationale,
                supporting_source_count=len(
                    request.supporting_source_ids
                ),
                supporting_source_ids_json=_dump(
                    request.supporting_source_ids
                ),
                first_seen_at=now,
                last_seen_at=now,
                last_scouted_at=(
                    now if request.origin == "SCOUT" else None
                ),
            )
            session.add(row)
            await session.flush()
            if (
                request.origin == "SCOUT"
                and request.origin_domain_id
            ):
                session.add(
                    CandidateOriginDomain(
                        candidate_id=candidate_id,
                        domain_id=request.origin_domain_id,
                        scenario=(
                            request.cross_domain_scenario
                            or request.user_intent
                            or ""
                        ),
                        first_seen_at=now,
                        last_seen_at=now,
                    )
                )
            await session.commit()
        return candidate_id

    async def _materialize_knowledge(
        self,
        *,
        judgment_id: str,
        request: KnowledgeProposalRequest,
        result: KnowledgeJudgmentResult,
        web: dict,
        domain_id: str,
    ) -> list[str]:
        now = utcnow()
        item_ids: list[str] = []
        async with self._session_factory() as session:
            endpoint_ids: dict[str, str] = {}
            for draft in request.co_proposed_entities:
                key = normalize_name(draft.name)
                existing = await session.scalar(
                    select(Entity).where(
                        Entity.domain_id == domain_id,
                        Entity.normalized_name == key,
                    )
                )
                if existing is not None:
                    endpoint_ids[key] = existing.id
                    continue
                entity_id = _new_id("ent")
                entity = Entity(
                    id=entity_id,
                    domain_id=domain_id,
                    name=" ".join(draft.name.split()).strip(),
                    normalized_name=key,
                    aliases_json=_dump(
                        list(draft.aliases or [])
                    ),
                    entity_type=draft.entity_type,
                    is_custom=(
                        draft.entity_type == "CUSTOM_ENTITY"
                    ),
                    custom_label=draft.custom_label,
                    custom_definition=(
                        draft.custom_definition
                    ),
                    # Co-proposed endpoints are structural context unless a
                    # separate entity proposal supplies their own evidence.
                    is_inferred=True,
                    inference_rationale=(
                        "关系提案的关联端点（无独立原文证据）。"
                    ),
                    proposed_by="ATLAS_AI",
                    is_orphan=True,
                    confidence_score=0.5,
                    status="PENDING_ADMISSION",
                    judgment_id=judgment_id,
                )
                session.add(entity)
                await session.flush()
                endpoint_ids[key] = entity_id
                item_ids.append(entity_id)
                session.add(
                    KnowledgeIntegration(
                        item_id=entity_id,
                        item_type="ENTITY",
                        domain_id=entity.domain_id,
                        judgment_id=judgment_id,
                        status="NOT_STARTED",
                    )
                )

            if request.kind == "ENTITY":
                if result.entity is None:
                    raise MaterializationError(
                        "知识判断缺少实体结构。"
                    )
                entity_id = await self._create_entity(
                    session,
                    domain_id=domain_id,
                    judgment_id=judgment_id,
                    entity=result.entity,
                    trust=result.trust or "INFERRED",
                    evidence=result.evidence,
                    rationale=request.rationale,
                )
                item_ids.insert(0, entity_id)
            else:
                if result.relation is None:
                    raise MaterializationError(
                        "知识判断缺少关系结构。"
                    )
                relation = result.relation
                source_id = relation.get("source_entity_id")
                target_id = relation.get("target_entity_id")
                if not source_id:
                    source_id = endpoint_ids.get(
                        normalize_name(
                            relation.get("source_name") or ""
                        )
                    )
                if not target_id:
                    target_id = endpoint_ids.get(
                        normalize_name(
                            relation.get("target_name") or ""
                        )
                    )
                if not source_id or not target_id:
                    raise MaterializationError(
                        "关系端点尚未创建，无法生成候选关系。"
                    )
                relation_id = _new_id("rel")
                row = Relation(
                    id=relation_id,
                    domain_id=domain_id,
                    source_entity_id=source_id,
                    target_entity_id=target_id,
                    relation_type=relation["relation_type"],
                    is_custom=(
                        relation["relation_type"]
                        == "CUSTOM_RELATION"
                    ),
                    custom_label=relation.get("custom_label"),
                    custom_definition=relation.get(
                        "custom_definition"
                    ),
                    is_inferred=result.trust != "FACT",
                    inference_rationale=(
                        None
                        if result.trust == "FACT"
                        else (
                            "知识提案："
                            f"{request.rationale or '无外部来源'}"
                            "（未绑定原文证据）"
                        )[:2000]
                    ),
                    proposed_by=(
                        "USER_DIALOGUE"
                        if result.trust == "FACT"
                        else "ATLAS_AI"
                    ),
                    confidence_score=(
                        1.0 if result.trust == "FACT" else 0.5
                    ),
                    status="PENDING_ADMISSION",
                    judgment_id=judgment_id,
                )
                session.add(row)
                await session.flush()
                item_ids.insert(0, relation_id)
                session.add(
                    KnowledgeIntegration(
                        item_id=relation_id,
                        item_type="RELATION",
                        domain_id=domain_id,
                        judgment_id=judgment_id,
                        status="NOT_STARTED",
                    )
                )
                if result.evidence:
                    await self._add_evidence(
                        session,
                        target_type="RELATION",
                        target_id=relation_id,
                        evidence=result.evidence,
                    )

            await self._refresh_orphans(
                session,
                domain_id=domain_id,
                now=now,
            )
            await session.commit()
        return list(dict.fromkeys(item_ids))

    async def _create_entity(
        self,
        session: AsyncSession,
        *,
        domain_id: str,
        judgment_id: str,
        entity: dict,
        trust: str,
        evidence: dict | None,
        rationale: str | None,
    ) -> str:
        key = normalize_name(entity["name"])
        existing = await session.scalar(
            select(Entity).where(
                Entity.domain_id == domain_id,
                Entity.normalized_name == key,
            )
        )
        if existing is not None:
            return existing.id
        entity_id = _new_id("ent")
        row = Entity(
            id=entity_id,
            domain_id=domain_id,
            name=entity["name"],
            normalized_name=key,
            aliases_json=_dump(
                list(entity.get("aliases") or [])
            ),
            entity_type=entity.get("entity_type")
            or "CONCEPT",
            is_custom=(
                entity.get("entity_type") == "CUSTOM_ENTITY"
            ),
            custom_label=entity.get("custom_label"),
            custom_definition=entity.get("custom_definition"),
            is_inferred=trust != "FACT",
            inference_rationale=(
                None
                if trust == "FACT"
                else (
                    "知识提案："
                    f"{rationale or '无外部来源'}"
                    "（未绑定原文证据）"
                )[:2000]
            ),
            proposed_by=(
                "USER_DIALOGUE" if trust == "FACT" else "ATLAS_AI"
            ),
            is_orphan=True,
            confidence_score=1.0 if trust == "FACT" else 0.5,
            status="PENDING_ADMISSION",
            judgment_id=judgment_id,
        )
        session.add(row)
        await session.flush()
        session.add(
            KnowledgeIntegration(
                item_id=entity_id,
                item_type="ENTITY",
                domain_id=domain_id,
                judgment_id=judgment_id,
                status="NOT_STARTED",
            )
        )
        if evidence:
            await self._add_evidence(
                session,
                target_type="ENTITY",
                target_id=entity_id,
                evidence=evidence,
            )
        return entity_id

    async def _add_evidence(
        self,
        session: AsyncSession,
        *,
        target_type: str,
        target_id: str,
        evidence: dict,
    ) -> None:
        quote = str(evidence.get("quote") or "").strip()
        if not quote:
            return
        source_id = str(
            evidence.get("source_id") or ""
        ).strip() or None
        if source_id is None:
            source_text = str(
                evidence.get("source_text") or quote
            )
            kind = str(evidence.get("kind") or "USER")
            source_url = evidence.get("source_url")
            title = evidence.get("title") or (
                source_url or quote[:80]
            )
            content_hash = hashlib.sha256(
                (
                    f"{source_url or ''}\n{source_text}"
                ).encode()
            ).hexdigest()
            if kind == "WEB" and source_url:
                existing = await session.scalar(
                    select(Source).where(
                        Source.source_kind == "WEB_PAGE",
                        Source.url == str(source_url),
                    )
                )
                if existing is not None:
                    source_id = existing.id
            if source_id is None:
                existing = await session.scalar(
                    select(Source).where(
                        Source.raw_content_hash == content_hash
                    )
                )
                if existing is not None:
                    source_id = existing.id
            if source_id is None:
                source_id = _new_id("src")
                session.add(
                    Source(
                        id=source_id,
                        source_kind=(
                            "WEB_PAGE"
                            if kind == "WEB"
                            else "USER_DIALOGUE"
                        ),
                        title=str(title)[:300],
                        url=(
                            str(source_url)
                            if source_url
                            else None
                        ),
                        raw_excerpt=source_text[:8000],
                        raw_content_hash=content_hash,
                        fetched_at=utcnow(),
                    )
                )
                await session.flush()
        session.add(
            EvidenceLink(
                id=_new_id("ev"),
                target_type=target_type,
                target_id=target_id,
                source_id=source_id,
                evidence_quote=quote[:4000],
                verification_url=evidence.get("source_url"),
            )
        )

    async def _resolve_domain_id(
        self,
        session: AsyncSession,
        request: KnowledgeProposalRequest,
    ) -> str:
        resolution = await resolve_domain_reference(
            session,
            domain_id=request.domain_id,
            domain_name=request.domain_name,
        )
        if (
            resolution.status != "OK"
            or resolution.domain is None
        ):
            raise MaterializationError(
                resolution.message or "目标领域不存在。"
            )
        return resolution.domain.id

    async def _refresh_orphans(
        self,
        session: AsyncSession,
        *,
        domain_id: str,
        now: datetime,
    ) -> None:
        rows = (
            await session.execute(
                select(Entity).where(
                    Entity.domain_id == domain_id,
                    Entity.status == "PENDING_ADMISSION",
                )
            )
        ).scalars().all()
        relation_rows = (
            await session.execute(
                select(
                    Relation.source_entity_id,
                    Relation.target_entity_id,
                ).where(
                    Relation.domain_id == domain_id,
                    Relation.status.in_(
                        ("VERIFIED", "PENDING_ADMISSION")
                    ),
                    Relation.superseded_at.is_(None),
                )
            )
        ).all()
        linked = {
            endpoint
            for source_id, target_id in relation_rows
            for endpoint in (source_id, target_id)
        }
        for row in rows:
            row.is_orphan = row.id not in linked
            row.updated_at = now

    # ------------------------------------------------------------- helpers
    async def _maybe_enqueue_source_discovery(
        self, candidate_id: str
    ) -> None:
        if self._source_discovery_enqueuer is None:
            return
        async with self._session_factory() as session:
            candidate = await session.get(
                CandidateDomainPool, candidate_id
            )
            if candidate is None:
                return
            if candidate.status == "PROMOTED":
                return
            if candidate.source_plan_status not in {
                "NOT_REQUESTED",
                "FAILED",
                "STALE",
            }:
                return
        try:
            await self._source_discovery_enqueuer(candidate_id)
        except Exception:
            logger.exception(
                "候选领域信源发现入队失败 candidate=%s",
                candidate_id,
            )

    def _judgment_wait_seconds(self, sync_wait: bool) -> float:
        value = (
            self._settings.proposal_judgment_sync_wait_sec
            if sync_wait
            else self._settings.proposal_judgment_timeout_sec
        )
        return max(1.0, float(value))

    def _domain_precheck_receipt(
        self,
        precheck: DomainPrecheck,
        request: DomainProposalRequest,
    ) -> ProposalReceipt | None:
        if precheck.status == "OK":
            if precheck.hints:
                logger.info(
                    "领域提案存在语义近邻提示 name=%s hints=%s",
                    request.name,
                    len(precheck.hints),
                )
            return None
        if precheck.status == "INVALID":
            return ProposalReceipt(
                status="NEEDS_FIX",
                message=precheck.message
                or "领域名称不合法。",
                reasons=list(precheck.validation),
                duplicate_hints=precheck.hints,
            )
        if precheck.status == "SIMILAR":
            return ProposalReceipt(
                status="SIMILAR_DOMAIN",
                message=precheck.message
                or "发现语义相近的已有对象。",
                duplicate_hints=precheck.hints,
                related={"existing": None},
            )
        existing = precheck.existing
        related: dict = {}
        if existing is not None:
            related = {
                "kind": existing.kind,
                "id": existing.id,
                "name": existing.name,
                "status": existing.status,
            }
        return ProposalReceipt(
            status="EXISTING",
            message=precheck.message
            or "同名领域或候选已存在。",
            duplicate_hints=precheck.hints,
            related=related,
        )

    async def _knowledge_precheck(
        self,
        session: AsyncSession,
        request: KnowledgeProposalRequest,
        domain: SeedDomain,
    ) -> ProposalReceipt | None:
        if request.kind == "ENTITY":
            if request.entity is None:
                return ProposalReceipt(
                    status="NEEDS_FIX",
                    message="实体提案必须提供 entity。",
                )
            precheck = await precheck_entity(
                session,
                domain_id=domain.id,
                name=request.entity.name,
                aliases=request.entity.aliases,
            )
            if precheck.status == "INVALID":
                return ProposalReceipt(
                    status="NEEDS_FIX",
                    message=precheck.message
                    or "实体名称不合法。",
                )
            if precheck.status == "EXISTING_ENTITY":
                assert precheck.entity is not None
                return ProposalReceipt(
                    status="EXISTING",
                    message=precheck.message
                    or "目标领域已存在同名实体。",
                    related={
                        "entity_id": precheck.entity.id,
                        "entity_name": precheck.entity.name,
                        "entity_status": precheck.entity.status,
                    },
                    duplicate_hints=precheck.hints,
                )
            return None
        if request.relation is None:
            return ProposalReceipt(
                status="NEEDS_FIX",
                message="关系提案必须提供 relation。",
            )
        precheck = await precheck_relation(
            session,
            domain_id=domain.id,
            relation=request.relation,
            co_proposed_entities=request.co_proposed_entities,
        )
        if precheck.status == "EXISTING_RELATION":
            assert precheck.relation is not None
            return ProposalReceipt(
                status="EXISTING",
                message=precheck.message
                or "目标领域已存在相同关系。",
                related={
                    "relation_id": precheck.relation.id,
                },
            )
        if precheck.status in {
            "ENDPOINT_NOT_FOUND",
            "INVALID",
        }:
            return ProposalReceipt(
                status="NEEDS_FIX",
                message=precheck.message
                or "关系结构不合法。",
                related={
                    "source": precheck.source.as_dict(),
                    "target": precheck.target.as_dict(),
                },
            )
        return None

    async def _record_precheck_failure(
        self,
        *,
        kind: str,
        origin: str,
        target_domain_id: str | None,
        origin_session_id: str | None,
        name: str,
        payload: dict,
        reasons: list[str | None],
    ) -> str:
        cleaned = [
            " ".join(str(item).split())[:500]
            for item in reasons
            if item and str(item).strip()
        ] or ["提案未通过确定性校验。"]
        judgment = await self._judgments.create(
            proposal_kind=kind,
            origin=origin,
            trust_mode=(
                "EVIDENCE_GATED"
                if origin == "EXTRACTION"
                else "DECLARED"
            ),
            target_domain_id=target_domain_id,
            origin_session_id=origin_session_id,
            normalized_key=candidate_key(name),
            proposed_name=name,
            payload=payload,
            status="NEEDS_FIX",
        )
        now = utcnow()
        await self._judgments.update(
            judgment["judgment_id"],
            verdict="INVALID",
            reasons=cleaned,
            validation={
                "ready": False,
                "hard_errors": cleaned,
                "warnings": [],
            },
            judged_at=now,
            expires_at=now
            + timedelta(
                days=max(
                    0,
                    int(
                        self._settings
                        .proposal_judgment_ttl_days
                    ),
                )
            ),
        )
        return judgment["judgment_id"]

    async def _enqueue_judgment_job(
        self,
        *,
        judgment_id: str,
        kind: str,
        payload: dict,
        web_verification: dict,
        selection: dict[str, str] | None,
        target_domain_id: str | None,
        candidate_id: str | None = None,
        similarity_hints: list[dict] | None = None,
    ) -> None:
        job = BackgroundJob(
            id=_new_id("job"),
            job_type="PROPOSAL_JUDGMENT",
            status="PENDING",
            domain_id=target_domain_id,
            candidate_id=candidate_id,
            trigger_source="EVENT",
            input_json=_dump(
                {
                    "judgment_id": judgment_id,
                    "kind": kind,
                    "payload": {
                        **payload,
                        "similar_hints": list(
                            similarity_hints or []
                        ),
                    },
                    "web_verification": web_verification,
                    "selection": selection,
                }
            ),
            progress_json=_dump(
                {
                    "stage": "QUEUED",
                    "percent": 0,
                    "message": "等待继续执行提案判断。",
                }
            ),
        )
        try:
            async with self._session_factory() as session:
                session.add(job)
                await session.commit()
        except IntegrityError:
            logger.info(
                "提案判断任务已存在，跳过重复入队 judgment=%s",
                judgment_id,
            )

    async def fail_judgment(
        self, judgment_id: str, *, message: str
    ) -> None:
        async with self._session_factory() as session:
            judgment = await session.get(
                ProposalJudgment, judgment_id
            )
            if judgment is None or judgment.status != "JUDGING":
                return
            reasons = _json_list(judgment.reasons_json)
            reasons.append(message)
            judgment.status = "FAILED"
            judgment.reasons_json = _dump(reasons)
            judgment.judged_at = utcnow()
            judgment.expires_at = utcnow() + timedelta(
                days=max(
                    0,
                    int(
                        self._settings
                        .proposal_judgment_ttl_days
                    ),
                )
            )
            await session.commit()

    async def abort_rejudge(
        self, candidate_id: str, *, message: str
    ) -> None:
        async with self._session_factory() as session:
            candidate = await session.get(
                CandidateDomainPool, candidate_id
            )
            if candidate is not None:
                validation = _json_dict(
                    candidate.validation_json
                )
                validation.pop("rejudging", None)
                validation["failure"] = message
                validation["ready"] = False
                candidate.validation_json = _dump(validation)
            judgment = (
                await session.execute(
                    select(ProposalJudgment)
                    .where(
                        ProposalJudgment.pending_item_id
                        == candidate_id,
                        ProposalJudgment.status == "JUDGING",
                    )
                    .order_by(
                        ProposalJudgment.created_at.desc(),
                        ProposalJudgment.id.desc(),
                    )
                    .limit(1)
                )
            ).scalars().first()
            if judgment is not None:
                reasons = _json_list(
                    judgment.reasons_json
                )
                reasons.append(message)
                judgment.status = "FAILED"
                judgment.reasons_json = _dump(reasons)
                judgment.judged_at = utcnow()
                judgment.expires_at = utcnow() + timedelta(
                    days=max(
                        0,
                        int(
                            self._settings
                            .proposal_judgment_ttl_days
                        ),
                    )
                )
            await session.commit()

    async def _update_candidate_from_rejudge(
        self,
        *,
        candidate_id: str,
        judgment_id: str,
        result: DomainJudgmentResult,
    ) -> None:
        async with self._session_factory() as session:
            candidate = await session.get(
                CandidateDomainPool, candidate_id
            )
            if candidate is None:
                return
            previous = _json_dict(candidate.validation_json)
            edited_fields = {
                str(item)
                for item in (
                    previous.get("user_edited_fields") or []
                )
                if isinstance(item, str)
            }
            candidate.judgment_id = judgment_id
            validation = dict(result.validation)
            validation["user_edited_fields"] = sorted(
                edited_fields
            )
            if result.charter:
                validation["charter"] = result.charter
            if result.source_need:
                validation["source_need"] = result.source_need
            candidate.validation_json = _dump(validation)
            candidate.admission_json = _dump(
                {
                    "decision": result.decision,
                    "reasons": list(result.reasons),
                    "checked_at": _iso(utcnow()),
                }
            )
            if result.accepted and result.charter:
                charter = result.charter
                if "candidate_name" not in edited_fields:
                    candidate.candidate_name = charter["name"]
                    candidate.normalized_key = candidate_key(
                        charter["name"]
                    )
                if "description" not in edited_fields:
                    candidate.description = charter.get(
                        "description"
                    )
                if "aliases" not in edited_fields:
                    candidate.aliases_json = _dump(
                        charter.get("aliases") or []
                    )
                if "scope_includes" not in edited_fields:
                    candidate.scope_includes_json = _dump(
                        charter.get("scope_includes") or []
                    )
                if "scope_excludes" not in edited_fields:
                    candidate.scope_excludes_json = _dump(
                        charter.get("scope_excludes") or []
                    )
                if "keywords" not in edited_fields:
                    candidate.keywords_json = _dump(
                        charter.get("keywords") or []
                    )
                if "core_questions" not in edited_fields:
                    candidate.core_questions_json = _dump(
                        charter.get("core_questions") or []
                    )
                candidate.name_basis = charter.get("name_basis")
                candidate.source_need_json = _dump(
                    result.source_need or {}
                )
            await session.commit()

    @staticmethod
    def _judgment_status_for_domain(
        result: DomainJudgmentResult,
    ) -> str:
        if result.accepted:
            return "ACCEPTED"
        return {
            "KNOWLEDGE_POINT": "RECLASSIFIED",
            "EXISTING_DOMAIN": "REJECTED",
            "DUPLICATE": "REJECTED",
            "NEEDS_FIX": "NEEDS_FIX",
            "INSUFFICIENT": "REJECTED",
            "FAILED": "FAILED",
        }.get(result.decision, "REJECTED")

    @staticmethod
    def _judgment_status_for_knowledge(
        result: KnowledgeJudgmentResult,
    ) -> str:
        if result.accepted:
            return "ACCEPTED"
        return {
            "EXISTING": "REJECTED",
            "RECLASSIFY_DOMAIN": "RECLASSIFIED",
            "NEEDS_FIX": "NEEDS_FIX",
            "REJECT": "REJECTED",
            "FAILED": "FAILED",
        }.get(result.decision, "REJECTED")

    @staticmethod
    def _domain_failure_status(
        result: DomainJudgmentResult,
    ) -> str:
        if result.decision == "FAILED":
            return "FAILED"
        if result.decision == "NEEDS_FIX":
            return "NEEDS_FIX"
        if result.decision == "KNOWLEDGE_POINT":
            return "RECLASSIFIED"
        return "REJECTED"

    @staticmethod
    def _knowledge_failure_status(
        result: KnowledgeJudgmentResult,
    ) -> str:
        if result.decision == "FAILED":
            return "FAILED"
        if result.decision == "NEEDS_FIX":
            return "NEEDS_FIX"
        if result.decision == "RECLASSIFY_DOMAIN":
            return "RECLASSIFIED"
        return "REJECTED"

    @staticmethod
    def _domain_request_from_candidate(
        candidate: CandidateDomainPool,
    ) -> DomainProposalRequest:
        origins = _json_list(candidate.origins_json)
        origin = (
            origins[0]
            if origins and origins[0] in {
                "CONVERSATION",
                "SCOUT",
                "EXTRACTION",
            }
            else "CONVERSATION"
        )
        context = _json_dict(candidate.origin_context_json)
        return DomainProposalRequest(
            name=candidate.candidate_name,
            origin=origin,
            user_intent=context.get("user_intent"),
            aliases=_json_list(candidate.aliases_json),
            keywords=_json_list(candidate.keywords_json),
            rationale=context.get("rationale"),
            origin_session_id=candidate.origin_session_id,
            supporting_source_ids=_json_list(
                candidate.supporting_source_ids_json
            ),
            cross_domain_scenario=(
                candidate.cross_domain_scenario
            ),
            recommendation_level=(
                candidate.recommendation_level
            ),
            scout_confidence=candidate.scout_confidence,
            scout_rationale=candidate.scout_rationale,
            scout_evidence=context.get("scout_evidence") or [],
        )

    @staticmethod
    def _domain_request_from_payload(
        payload: dict,
    ) -> DomainProposalRequest:
        return DomainProposalRequest(
            name=str(payload.get("name") or ""),
            origin=str(
                payload.get("origin") or "CONVERSATION"
            ),
            user_intent=payload.get("user_intent"),
            aliases=list(payload.get("aliases") or []),
            keywords=list(payload.get("keywords") or []),
            rationale=payload.get("rationale"),
            origin_session_id=payload.get(
                "origin_session_id"
            ),
            origin_domain_id=payload.get(
                "origin_domain_id"
            ),
            supporting_source_ids=list(
                payload.get("supporting_source_ids") or []
            ),
            cross_domain_scenario=payload.get(
                "cross_domain_scenario"
            ),
            recommendation_level=str(
                payload.get("recommendation_level")
                or "EXPLORATORY"
            ),
            scout_confidence=payload.get(
                "scout_confidence"
            ),
            scout_rationale=payload.get(
                "scout_rationale"
            ),
            scout_evidence=list(
                payload.get("scout_evidence") or []
            ),
        )

    @staticmethod
    def _knowledge_request_from_payload(
        payload: dict,
    ) -> KnowledgeProposalRequest:
        entity = payload.get("entity")
        relation = payload.get("relation")
        return KnowledgeProposalRequest(
            kind=str(payload.get("kind") or "ENTITY"),
            origin=str(
                payload.get("origin") or "CONVERSATION"
            ),
            domain_id=payload.get("domain_id"),
            domain_name=payload.get("domain_name"),
            entity=(
                EntityProposal(
                    name=str(entity.get("name") or ""),
                    entity_type=str(
                        entity.get("entity_type") or "CONCEPT"
                    ),
                    aliases=list(
                        entity.get("aliases") or []
                    ),
                    definition=entity.get("definition"),
                    custom_label=entity.get("custom_label"),
                    custom_definition=entity.get(
                        "custom_definition"
                    ),
                )
                if isinstance(entity, dict)
                else None
            ),
            relation=(
                RelationProposal(
                    source_name=str(
                        relation.get("source_name") or ""
                    ),
                    relation_type=str(
                        relation.get("relation_type") or ""
                    ),
                    target_name=str(
                        relation.get("target_name") or ""
                    ),
                    custom_label=relation.get(
                        "custom_label"
                    ),
                    custom_definition=relation.get(
                        "custom_definition"
                    ),
                )
                if isinstance(relation, dict)
                else None
            ),
            co_proposed_entities=[
                EntityProposal(
                    name=str(item.get("name") or ""),
                    entity_type=str(
                        item.get("entity_type") or "CONCEPT"
                    ),
                    aliases=list(item.get("aliases") or []),
                    definition=item.get("definition"),
                    custom_label=item.get("custom_label"),
                    custom_definition=item.get(
                        "custom_definition"
                    ),
                )
                for item in payload.get(
                    "co_proposed_entities"
                )
                or []
                if isinstance(item, dict)
            ],
            user_evidence=UserEvidence.from_dict(
                payload.get("user_evidence")
            ),
            rationale=payload.get("rationale"),
            origin_session_id=payload.get(
                "origin_session_id"
            ),
            evidence_source_id=payload.get(
                "evidence_source_id"
            ),
            evidence_quote=payload.get("evidence_quote"),
            evidence_source_excerpt=payload.get(
                "evidence_source_excerpt"
            ),
        )
