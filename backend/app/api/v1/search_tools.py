from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import SearchToolServiceDep
from app.schemas.common import ApiEnvelope
from app.schemas.search_tools import (
    SearchToolCreate,
    SearchToolsResponse,
    SearchToolTestResponse,
    SearchToolUpdate,
)

router = APIRouter(prefix="/search-tools", tags=["search-tools"])


def _ok(data) -> dict:
    return {"code": 0, "message": "ok", "data": data}


@router.get("", response_model=ApiEnvelope[SearchToolsResponse])
async def list_search_tools(service: SearchToolServiceDep):
    return _ok(await service.get_snapshot())


@router.post("", response_model=ApiEnvelope[SearchToolsResponse])
async def create_search_tool(
    payload: SearchToolCreate,
    service: SearchToolServiceDep,
):
    return _ok(
        await service.create_tool(
            provider_type=payload.provider_type,
            name=payload.name,
            endpoint=payload.endpoint,
            api_key=payload.api_key,
        )
    )


@router.patch(
    "/{tool_id}", response_model=ApiEnvelope[SearchToolsResponse]
)
async def update_search_tool(
    tool_id: str,
    payload: SearchToolUpdate,
    service: SearchToolServiceDep,
):
    return _ok(
        await service.update_tool(
            tool_id,
            name=payload.name,
            endpoint=payload.endpoint,
            api_key=payload.api_key,
            status=payload.status,
        )
    )


@router.delete(
    "/{tool_id}", response_model=ApiEnvelope[SearchToolsResponse]
)
async def delete_search_tool(
    tool_id: str,
    service: SearchToolServiceDep,
):
    return _ok(await service.delete_tool(tool_id))


@router.post(
    "/{tool_id}/test",
    response_model=ApiEnvelope[SearchToolTestResponse],
)
async def test_search_tool(
    tool_id: str,
    service: SearchToolServiceDep,
):
    return _ok(await service.test_tool(tool_id))
