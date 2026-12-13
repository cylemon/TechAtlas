from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import RetentionServiceDep
from app.schemas.common import ApiEnvelope
from app.schemas.sources import (
    SourceDeleteOut,
    SourceFavoriteOut,
    SourceFavoriteUpdate,
)

router = APIRouter(prefix="/sources", tags=["sources"])


def _ok(data) -> dict:
    return {"code": 0, "message": "ok", "data": data}


@router.patch(
    "/{source_id}/favorite",
    response_model=ApiEnvelope[SourceFavoriteOut],
)
async def set_source_favorite(
    source_id: str,
    payload: SourceFavoriteUpdate,
    service: RetentionServiceDep,
):
    return _ok(
        await service.set_favorite(source_id, payload.saved)
    )


@router.delete(
    "/{source_id}",
    response_model=ApiEnvelope[SourceDeleteOut],
)
async def delete_source(
    source_id: str,
    service: RetentionServiceDep,
):
    return _ok(await service.delete_source(source_id))
