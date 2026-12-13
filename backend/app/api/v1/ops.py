from __future__ import annotations

from fastapi import APIRouter, Query

from app.api.deps import (
    BriefingQueryServiceDep,
    CapabilityRegistryDep,
    ExecutionRunServiceDep,
    SessionFactoryDep,
    SettingsDep,
    ToolUsageServiceDep,
)
from app.capabilities.overviews import IngestionStatusCapability
from app.schemas.common import ApiEnvelope
from app.schemas.ops import (
    ContentChangesOut,
    ExecutionRunListOut,
    ExecutionUsageOut,
    ToolUsageOut,
)
from app.services.briefing_kinds import SYSTEM_CHANGE_KINDS

router = APIRouter(prefix="/ops", tags=["ops"])


def _ok(data) -> dict:
    return {"code": 0, "message": "ok", "data": data}


@router.get(
    "/tool-usage",
    response_model=ApiEnvelope[ToolUsageOut],
)
async def get_tool_usage(
    service: ToolUsageServiceDep,
    capability_registry: CapabilityRegistryDep,
    days: int = Query(30, ge=1, le=365),
):
    known_tools = [
        capability.spec.name
        for capability in capability_registry.agent_capabilities()
    ]
    return _ok(
        await service.summary(
            days=days, known_tools=known_tools
        )
    )


@router.get(
    "/execution-usage",
    response_model=ApiEnvelope[ExecutionUsageOut],
)
async def get_execution_usage(
    service: ExecutionRunServiceDep,
    days: int = Query(30, ge=1, le=365),
):
    return _ok(await service.summary(days=days))


@router.get(
    "/execution-runs",
    response_model=ApiEnvelope[ExecutionRunListOut],
)
async def get_execution_runs(
    service: ExecutionRunServiceDep,
    unit_key: str | None = None,
    status: str = Query(
        "FAILED,DEGRADED",
        pattern=r"^(FAILED|DEGRADED)(,(FAILED|DEGRADED))*$",
    ),
    days: int = Query(30, ge=1, le=365),
    limit: int = Query(20, ge=1, le=50),
):
    statuses = tuple(
        item.strip()
        for item in status.split(",")
        if item.strip()
    )
    return _ok(
        await service.list_runs(
            unit_key=unit_key or None,
            statuses=statuses,
            days=days,
            limit=limit,
        )
    )


@router.get(
    "/content-changes",
    response_model=ApiEnvelope[ContentChangesOut],
)
async def get_content_changes(
    service: BriefingQueryServiceDep,
    domain_id: str | None = None,
    kind: str | None = None,
    days: int = Query(30, ge=1, le=365),
    status: str | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    kinds = (
        tuple(
            item.strip()
            for item in kind.split(",")
            if item.strip()
        )
        if kind
        else SYSTEM_CHANGE_KINDS
    )
    return _ok(
        await service.list_content_changes(
            domain_id=domain_id or None,
            kinds=kinds,
            days=days,
            status=status or None,
            limit=limit,
            offset=offset,
        )
    )


@router.get(
    "/ingestion-status",
    response_model=ApiEnvelope[dict],
)
async def get_ingestion_status(
    session_factory: SessionFactoryDep,
    settings: SettingsDep,
    domain_id: str | None = None,
    limit: int = Query(8, ge=1, le=50),
    problems_only: bool = Query(False),
):
    return _ok(
        await IngestionStatusCapability().snapshot(
            session_factory,
            domain_id=domain_id or None,
            limit=limit,
            problems_only=problems_only,
            extraction_row_timeout_sec=(
                settings.extraction_row_timeout_sec
            ),
            failure_threshold=(
                settings.source_audit_failure_threshold
            ),
            empty_fetch_threshold=(
                settings.source_empty_fetch_alert_threshold
            ),
            max_chars=20_000,
        )
    )
