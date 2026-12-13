from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import BackgroundJobServiceDep
from app.schemas.background_jobs import BackgroundJobOut
from app.schemas.common import ApiEnvelope

router = APIRouter(prefix="/background-jobs", tags=["background-jobs"])


def _ok(data) -> dict:
    return {"code": 0, "message": "ok", "data": data}


@router.get(
    "/{job_id}", response_model=ApiEnvelope[BackgroundJobOut]
)
async def get_background_job(
    job_id: str,
    service: BackgroundJobServiceDep,
):
    return _ok(await service.get_job(job_id))


@router.post(
    "/{job_id}/retry", response_model=ApiEnvelope[BackgroundJobOut]
)
async def retry_background_job(
    job_id: str,
    service: BackgroundJobServiceDep,
):
    return _ok(await service.retry_job(job_id))


@router.post(
    "/{job_id}/cancel", response_model=ApiEnvelope[BackgroundJobOut]
)
async def cancel_background_job(
    job_id: str,
    service: BackgroundJobServiceDep,
):
    return _ok(await service.cancel_job(job_id))
