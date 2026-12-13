from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import EmbeddingServiceDep
from app.schemas.common import ApiEnvelope
from app.schemas.embeddings import (
    EmbeddingSelectionRequest,
    EmbeddingStatusOut,
)

router = APIRouter(prefix="/embedding", tags=["embedding"])


def _ok(data) -> dict:
    return {"code": 0, "message": "ok", "data": data}


@router.get("", response_model=ApiEnvelope[EmbeddingStatusOut])
async def get_embedding_status(service: EmbeddingServiceDep):
    return _ok(await service.get_status())


@router.put("", response_model=ApiEnvelope[EmbeddingStatusOut])
async def save_embedding_selection(
    payload: EmbeddingSelectionRequest,
    service: EmbeddingServiceDep,
):
    return _ok(
        await service.save_selection(
            payload.provider_id, payload.model_id
        )
    )


@router.delete("", response_model=ApiEnvelope[EmbeddingStatusOut])
async def clear_embedding_selection(service: EmbeddingServiceDep):
    return _ok(await service.clear_selection())
