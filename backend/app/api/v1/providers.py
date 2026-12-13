from __future__ import annotations

from fastapi import APIRouter, Body

from app.api.deps import ProviderServiceDep
from app.schemas.common import ApiEnvelope
from app.schemas.providers import (
    KeySaveRequest,
    ProviderPatch,
    ProviderTestRequest,
    ProvidersResponse,
    RemoteModelsResponse,
    StartupDefaultRequest,
    TestProviderResponse,
)

router = APIRouter(prefix="/providers", tags=["providers"])


def _ok(data) -> dict:
    return {"code": 0, "message": "ok", "data": data}


@router.get("", response_model=ApiEnvelope[ProvidersResponse])
async def list_providers(service: ProviderServiceDep):
    return _ok(await service.get_snapshot())


@router.put("/startup-default", response_model=ApiEnvelope[ProvidersResponse])
async def set_startup_default(
    payload: StartupDefaultRequest,
    service: ProviderServiceDep,
):
    return _ok(
        await service.set_startup_default(payload.provider_id, payload.model_id)
    )


@router.patch("/{provider_id}", response_model=ApiEnvelope[ProvidersResponse])
async def update_provider(
    provider_id: str,
    payload: ProviderPatch,
    service: ProviderServiceDep,
):
    return _ok(
        await service.update_provider(
            provider_id,
            payload.endpoint,
            payload.models,
        )
    )


@router.put(
    "/{provider_id}/key",
    response_model=ApiEnvelope[TestProviderResponse],
)
async def save_key(
    provider_id: str,
    payload: KeySaveRequest,
    service: ProviderServiceDep,
):
    return _ok(await service.save_key(provider_id, payload.api_key))


@router.delete(
    "/{provider_id}/key",
    response_model=ApiEnvelope[ProvidersResponse],
)
async def remove_key(provider_id: str, service: ProviderServiceDep):
    return _ok(await service.remove_key(provider_id))


@router.post(
    "/{provider_id}/test",
    response_model=ApiEnvelope[TestProviderResponse],
)
async def test_provider(
    provider_id: str,
    service: ProviderServiceDep,
    payload: ProviderTestRequest | None = Body(default=None),
):
    actual = payload or ProviderTestRequest()
    result = await service.test_provider(
        provider_id,
        transient_key=actual.api_key,
        endpoint_override=actual.endpoint,
    )
    return _ok(result)


@router.get(
    "/{provider_id}/remote-models",
    response_model=ApiEnvelope[RemoteModelsResponse],
)
async def fetch_remote_models(
    provider_id: str,
    service: ProviderServiceDep,
):
    return _ok(await service.fetch_remote_models(provider_id))
