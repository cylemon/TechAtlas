from __future__ import annotations

from typing import Literal

from fastapi import APIRouter

from app.api.deps import (
    CandidateServiceDep,
    DomainProvisioningServiceDep,
    SourceManagementServiceDep,
    SourceRejectionServiceDep,
)
from app.schemas.common import ApiEnvelope
from app.schemas.data_sources import SourceReviewOut
from app.schemas.evolution import (
    CandidateCardPromoteInput,
    CandidateDeleteOut,
    CandidateOut,
    CandidatePatchInput,
    CandidateRejudgeOut,
    EvolutionOverviewOut,
)
from app.schemas.source_rejections import (
    SourceRejectionActionOut,
    SourceRejectionListOut,
)

router = APIRouter(prefix="/evolution", tags=["evolution"])

CandidateStatusFilter = Literal[
    "PENDING_CONFIRMATION",
    "PROMOTED",
    "DELETED",
    "ALL",
]
OriginFilter = Literal["CONVERSATION", "SCOUT", "ALL"]


def _ok(data) -> dict:
    return {"code": 0, "message": "ok", "data": data}


@router.get(
    "/overview", response_model=ApiEnvelope[EvolutionOverviewOut]
)
async def evolution_overview(
    service: CandidateServiceDep,
    status: CandidateStatusFilter = "PENDING_CONFIRMATION",
    origin: OriginFilter = "ALL",
):
    return _ok(
        await service.list_candidates(
            status=status,
            origin=origin,
        )
    )


@router.get(
    "/candidates/{candidate_id}",
    response_model=ApiEnvelope[CandidateOut],
)
async def get_candidate(
    candidate_id: str,
    service: CandidateServiceDep,
):
    return _ok(await service.get_candidate(candidate_id))


@router.get(
    "/candidates/{candidate_id}/source-rejections",
    response_model=ApiEnvelope[SourceRejectionListOut],
)
async def list_candidate_source_rejections(
    candidate_id: str,
    service: SourceRejectionServiceDep,
):
    return _ok(await service.list_for_candidate(candidate_id))


@router.post(
    "/candidates/{candidate_id}/source-rejections/"
    "{rejection_id}/restore",
    response_model=ApiEnvelope[SourceRejectionActionOut],
)
async def restore_candidate_source_rejection(
    candidate_id: str,
    rejection_id: str,
    service: SourceRejectionServiceDep,
):
    return _ok(
        await service.restore_candidate(
            candidate_id, rejection_id
        )
    )


@router.post(
    "/candidates/{candidate_id}/source-rejections/"
    "{rejection_id}/re-evaluate",
    response_model=ApiEnvelope[SourceRejectionActionOut],
)
async def reevaluate_candidate_source_rejection(
    candidate_id: str,
    rejection_id: str,
    service: SourceRejectionServiceDep,
):
    return _ok(
        await service.reevaluate_candidate(
            candidate_id, rejection_id
        )
    )


@router.patch(
    "/candidates/{candidate_id}",
    response_model=ApiEnvelope[CandidateOut],
)
async def patch_candidate(
    candidate_id: str,
    payload: CandidatePatchInput,
    service: CandidateServiceDep,
):
    return _ok(await service.patch_candidate(candidate_id, payload))


@router.post(
    "/candidates/{candidate_id}/rejudge",
    response_model=ApiEnvelope[CandidateRejudgeOut],
)
async def rejudge_candidate(
    candidate_id: str,
    service: CandidateServiceDep,
):
    job = await service.enqueue_rejudge(candidate_id)
    return _ok(
        CandidateRejudgeOut(
            candidate_id=candidate_id,
            job_id=job.get("job_id"),
            status=str(job.get("status") or "JUDGING"),
        )
    )


@router.post(
    "/candidates/{candidate_id}/source-review",
    response_model=ApiEnvelope[SourceReviewOut],
)
async def review_candidate_sources(
    candidate_id: str,
    service: SourceManagementServiceDep,
):
    job = await service.enqueue_candidate_discovery(
        candidate_id, trigger_source="MANUAL"
    )
    return _ok(
        SourceReviewOut(
            job_id=job["job_id"],
            status=job["status"],
            job_type=job["job_type"],
            candidate_id=candidate_id,
        )
    )


@router.post(
    "/candidates/{candidate_id}/promote",
    response_model=ApiEnvelope[CandidateOut],
)
async def promote_candidate_card(
    candidate_id: str,
    payload: CandidateCardPromoteInput,
    service: DomainProvisioningServiceDep,
):
    return _ok(
        await service.promote_candidate(
            candidate_id,
            create_active=payload.create_active,
            allow_no_sources=payload.allow_no_sources,
        )
    )


@router.delete(
    "/candidates/{candidate_id}",
    response_model=ApiEnvelope[CandidateDeleteOut],
)
async def delete_candidate(
    candidate_id: str,
    service: CandidateServiceDep,
):
    return _ok(await service.delete_candidate(candidate_id))
