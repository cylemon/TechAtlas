from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import SystemConfigServiceDep
from app.schemas.common import ApiEnvelope
from app.schemas.configs import (
    GovernanceConfigOut,
    GovernanceConfigUpdate,
)

router = APIRouter(prefix="/configs", tags=["configs"])


def _ok(data) -> dict:
    return {"code": 0, "message": "ok", "data": data}


@router.get("", response_model=ApiEnvelope[GovernanceConfigOut])
async def get_configs(service: SystemConfigServiceDep):
    return _ok(await service.get_governance())


@router.patch("", response_model=ApiEnvelope[GovernanceConfigOut])
async def update_configs(
    payload: GovernanceConfigUpdate,
    service: SystemConfigServiceDep,
):
    return _ok(await service.update_governance(payload))
