from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import (
    DomainNameReviewServiceDep,
    DomainRefreshServiceDep,
    DomainServiceDep,
    SourceManagementServiceDep,
    SourceRejectionServiceDep,
)
from app.schemas.common import ApiEnvelope
from app.schemas.data_sources import (
    SourceBindingEventListOut,
    SourceReviewOut,
)
from app.schemas.domains import (
    DeleteDomainResultOut,
    DomainChannelsUpdate,
    DomainListOut,
    DomainNameReviewOut,
    DomainNameReviewRequest,
    DomainOut,
    DomainRefreshJobOut,
    DomainSourceCoverageOut,
    DomainUpdate,
    SourceEventUndoOut,
)
from app.schemas.source_rejections import (
    SourceRejectionActionOut,
    SourceRejectionListOut,
)

router = APIRouter(prefix="/domains", tags=["domains"])


def _ok(data) -> dict:
    return {"code": 0, "message": "ok", "data": data}


@router.get("", response_model=ApiEnvelope[DomainListOut])
async def list_domains(service: DomainServiceDep):
    return _ok(await service.list_domains())


@router.get("/{domain_id}", response_model=ApiEnvelope[DomainOut])
async def get_domain(domain_id: str, service: DomainServiceDep):
    return _ok(await service.get_domain(domain_id))


@router.get(
    "/{domain_id}/source-coverage",
    response_model=ApiEnvelope[DomainSourceCoverageOut],
)
async def get_domain_source_coverage(
    domain_id: str,
    service: DomainServiceDep,
):
    return _ok(await service.get_source_coverage(domain_id))


@router.get(
    "/{domain_id}/source-rejections",
    response_model=ApiEnvelope[SourceRejectionListOut],
)
async def list_domain_source_rejections(
    domain_id: str,
    service: SourceRejectionServiceDep,
):
    return _ok(await service.list_for_domain(domain_id))


@router.post(
    "/{domain_id}/source-rejections/{rejection_id}/restore",
    response_model=ApiEnvelope[SourceRejectionActionOut],
)
async def restore_domain_source_rejection(
    domain_id: str,
    rejection_id: str,
    service: SourceRejectionServiceDep,
):
    return _ok(
        await service.restore_domain(domain_id, rejection_id)
    )


@router.post(
    "/{domain_id}/source-rejections/{rejection_id}/re-evaluate",
    response_model=ApiEnvelope[SourceRejectionActionOut],
)
async def reevaluate_domain_source_rejection(
    domain_id: str,
    rejection_id: str,
    service: SourceRejectionServiceDep,
):
    return _ok(
        await service.reevaluate_domain(domain_id, rejection_id)
    )


@router.patch("/{domain_id}", response_model=ApiEnvelope[DomainOut])
async def update_domain(
    domain_id: str,
    payload: DomainUpdate,
    service: DomainServiceDep,
):
    return _ok(await service.update_domain(domain_id, payload))


@router.post(
    "/{domain_id}/name-review",
    response_model=ApiEnvelope[DomainNameReviewOut],
)
async def review_domain_name(
    domain_id: str,
    payload: DomainNameReviewRequest,
    service: DomainNameReviewServiceDep,
):
    return _ok(
        DomainNameReviewOut(
            **await service.review(domain_id, payload.name)
        )
    )


@router.put(
    "/{domain_id}/channels",
    response_model=ApiEnvelope[DomainOut],
)
async def replace_domain_channels(
    domain_id: str,
    payload: DomainChannelsUpdate,
    service: DomainServiceDep,
):
    return _ok(await service.replace_channels(domain_id, payload))


@router.post(
    "/{domain_id}/refresh",
    response_model=ApiEnvelope[DomainRefreshJobOut],
)
async def refresh_domain_knowledge(
    domain_id: str,
    service: DomainRefreshServiceDep,
):
    return _ok(await service.enqueue(domain_id))


@router.post(
    "/{domain_id}/source-review",
    response_model=ApiEnvelope[SourceReviewOut],
)
async def review_domain_sources(
    domain_id: str,
    service: SourceManagementServiceDep,
):
    job = await service.enqueue_domain_source_review(domain_id)
    return _ok(
        SourceReviewOut(
            job_id=job["job_id"],
            status=job["status"],
            job_type=job["job_type"],
            domain_id=domain_id,
        )
    )


@router.get(
    "/{domain_id}/source-events",
    response_model=ApiEnvelope[SourceBindingEventListOut],
)
async def list_domain_source_events(
    domain_id: str,
    service: DomainServiceDep,
    limit: int = 50,
):
    return _ok(
        await service.list_source_events(domain_id, limit=limit)
    )


@router.post(
    "/{domain_id}/source-events/{event_id}/undo",
    response_model=ApiEnvelope[SourceEventUndoOut],
)
async def undo_domain_source_event(
    domain_id: str,
    event_id: str,
    service: DomainServiceDep,
):
    return _ok(
        await service.undo_source_event(domain_id, event_id)
    )


@router.delete(
    "/{domain_id}",
    response_model=ApiEnvelope[DeleteDomainResultOut],
)
async def delete_domain(domain_id: str, service: DomainServiceDep):
    return _ok(await service.delete_domain(domain_id))
