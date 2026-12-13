from __future__ import annotations

from typing import Literal

from fastapi import APIRouter

from app.api.deps import KnowledgeCandidateServiceDep
from app.schemas.admission import (
    KnowledgeAcceptOut,
    KnowledgeCandidateListOut,
    KnowledgeCandidateOut,
    KnowledgeCandidatePatchInput,
    KnowledgeDecisionInput,
    KnowledgeIntegrationRetryOut,
    KnowledgeRejectOut,
)
from app.schemas.common import ApiEnvelope

router = APIRouter(tags=["knowledge-candidates"])

ListStatus = Literal[
    "PENDING_CONFIRMATION",
    "INTEGRATION_FAILED",
    "ALL",
]


def _ok(data) -> dict:
    return {"code": 0, "message": "ok", "data": data}


@router.get(
    "/knowledge-candidates",
    response_model=ApiEnvelope[KnowledgeCandidateListOut],
)
async def list_all_knowledge_candidates(
    service: KnowledgeCandidateServiceDep,
    domain_id: str | None = None,
    status: ListStatus = "PENDING_CONFIRMATION",
):
    return _ok(
        await service.list(domain_id=domain_id, status=status)
    )


@router.get(
    "/knowledge-candidates/{item_type}/{item_id}",
    response_model=ApiEnvelope[KnowledgeCandidateOut],
)
async def get_knowledge_candidate(
    item_type: Literal["ENTITY", "RELATION"],
    item_id: str,
    service: KnowledgeCandidateServiceDep,
):
    return _ok(await service.get(item_type, item_id))


@router.patch(
    "/knowledge-candidates/{item_type}/{item_id}",
    response_model=ApiEnvelope[KnowledgeCandidateOut],
)
async def patch_knowledge_candidate(
    item_type: Literal["ENTITY", "RELATION"],
    item_id: str,
    payload: KnowledgeCandidatePatchInput,
    service: KnowledgeCandidateServiceDep,
):
    return _ok(
        await service.patch(item_type, item_id, payload)
    )


@router.post(
    "/knowledge-candidates/{item_type}/{item_id}/integration/retry",
    response_model=ApiEnvelope[KnowledgeIntegrationRetryOut],
)
async def retry_knowledge_integration(
    item_type: Literal["ENTITY", "RELATION"],
    item_id: str,
    service: KnowledgeCandidateServiceDep,
):
    return _ok(
        await service.retry_integration(item_type, item_id)
    )


@router.post(
    "/knowledge-candidates/{item_type}/{item_id}/integration/orphan-only",
    response_model=ApiEnvelope[KnowledgeCandidateOut],
)
async def set_knowledge_candidate_orphan_only(
    item_type: Literal["ENTITY", "RELATION"],
    item_id: str,
    service: KnowledgeCandidateServiceDep,
):
    return _ok(
        await service.set_orphan_only(item_type, item_id)
    )


@router.get(
    "/domains/{domain_id}/knowledge-candidates",
    response_model=ApiEnvelope[KnowledgeCandidateListOut],
)
async def list_knowledge_candidates(
    domain_id: str,
    service: KnowledgeCandidateServiceDep,
    status: ListStatus = "PENDING_CONFIRMATION",
):
    return _ok(
        await service.list(domain_id=domain_id, status=status)
    )


@router.post(
    "/domains/{domain_id}/knowledge-candidates/accept",
    response_model=ApiEnvelope[KnowledgeAcceptOut],
)
async def accept_knowledge_candidates(
    domain_id: str,
    payload: KnowledgeDecisionInput,
    service: KnowledgeCandidateServiceDep,
):
    return _ok(
        await service.accept(
            domain_id,
            entity_ids=payload.entity_ids,
            relation_ids=payload.relation_ids,
            decisions=payload.decisions,
        )
    )


@router.post(
    "/domains/{domain_id}/knowledge-candidates/reject",
    response_model=ApiEnvelope[KnowledgeRejectOut],
)
async def reject_knowledge_candidates(
    domain_id: str,
    payload: KnowledgeDecisionInput,
    service: KnowledgeCandidateServiceDep,
):
    return _ok(
        await service.reject(
            domain_id,
            entity_ids=payload.entity_ids,
            relation_ids=payload.relation_ids,
        )
    )
