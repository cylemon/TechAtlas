from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import DataSourceServiceDep
from app.schemas.common import ApiEnvelope
from app.schemas.data_sources import (
    DataSourceCreate,
    DataSourceListOut,
    DataSourceOut,
    DataSourceUpdate,
    DeleteSourceResultOut,
    IngestionJobOut,
    SourceBindingEventListOut,
)

router = APIRouter(prefix="/data-sources", tags=["data-sources"])


def _ok(data) -> dict:
    return {"code": 0, "message": "ok", "data": data}


@router.get("", response_model=ApiEnvelope[DataSourceListOut])
async def list_data_sources(service: DataSourceServiceDep):
    return _ok(await service.list_sources())


@router.post("", response_model=ApiEnvelope[DataSourceOut])
async def create_data_source(
    payload: DataSourceCreate,
    service: DataSourceServiceDep,
):
    return _ok(await service.create_source(payload))


@router.get(
    "/jobs/{job_id}",
    response_model=ApiEnvelope[IngestionJobOut],
)
async def get_ingestion_job(
    job_id: str,
    service: DataSourceServiceDep,
):
    return _ok(await service.get_job(job_id))


@router.get(
    "/{source_id}/binding-events",
    response_model=ApiEnvelope[SourceBindingEventListOut],
)
async def list_binding_events(
    source_id: str,
    service: DataSourceServiceDep,
    domain_id: str | None = None,
    limit: int = 50,
):
    return _ok(
        await service.list_binding_events(
            source_id, domain_id=domain_id, limit=limit
        )
    )


@router.patch(
    "/{source_id}",
    response_model=ApiEnvelope[DataSourceOut],
)
async def update_data_source(
    source_id: str,
    payload: DataSourceUpdate,
    service: DataSourceServiceDep,
):
    return _ok(await service.update_source(source_id, payload))


@router.delete(
    "/{source_id}",
    response_model=ApiEnvelope[DeleteSourceResultOut],
)
async def delete_data_source(
    source_id: str,
    service: DataSourceServiceDep,
):
    return _ok(await service.delete_source(source_id))
