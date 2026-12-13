from __future__ import annotations

from fastapi import APIRouter, Query

from app.api.deps import BriefingQueryServiceDep
from app.schemas.briefings import (
    BriefingDeleteOut,
    BriefingEntriesOut,
    BriefingListOut,
    BriefingOut,
    CurrentBriefingOut,
    LatestBriefingOut,
)
from app.schemas.common import ApiEnvelope

router = APIRouter(prefix="/briefings", tags=["briefings"])


def _ok(data) -> dict:
    return {"code": 0, "message": "ok", "data": data}


@router.get(
    "/latest", response_model=ApiEnvelope[LatestBriefingOut]
)
async def latest_briefing(
    service: BriefingQueryServiceDep,
    domain_id: str = Query(..., min_length=1),
):
    return _ok(
        LatestBriefingOut(
            briefing=await service.latest(domain_id)
        )
    )


@router.get(
    "/current", response_model=ApiEnvelope[CurrentBriefingOut]
)
async def current_briefing(
    service: BriefingQueryServiceDep,
    domain_id: str = Query(..., min_length=1),
):
    return _ok(
        CurrentBriefingOut(
            day=service.today_iso(),
            timezone=service.timezone,
            briefing=await service.current(domain_id),
        )
    )


@router.get(
    "", response_model=ApiEnvelope[BriefingListOut]
)
async def list_briefings(
    service: BriefingQueryServiceDep,
    domain_id: str | None = Query(None, min_length=1),
    limit: int = Query(20, ge=1, le=100),
):
    return _ok(
        BriefingListOut(
            briefings=await service.list_briefings(
                domain_id=domain_id, limit=limit
            )
        )
    )


@router.get(
    "/{briefing_id}/entries",
    response_model=ApiEnvelope[BriefingEntriesOut],
)
async def list_briefing_entries(
    briefing_id: str,
    service: BriefingQueryServiceDep,
    after_seq: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    kind: str | None = Query(None, min_length=1),
):
    return _ok(
        BriefingEntriesOut(
            **await service.list_entries(
                briefing_id,
                after_seq=after_seq,
                limit=limit,
                kind=kind,
            )
        )
    )


@router.get(
    "/{briefing_id}", response_model=ApiEnvelope[BriefingOut]
)
async def get_briefing(
    briefing_id: str,
    service: BriefingQueryServiceDep,
    after_seq: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
):
    return _ok(
        BriefingOut(
            **await service.get_briefing(
                briefing_id,
                after_seq=after_seq,
                limit=limit,
            )
        )
    )


@router.delete(
    "/{briefing_id}", response_model=ApiEnvelope[BriefingDeleteOut]
)
async def delete_briefing(
    briefing_id: str,
    service: BriefingQueryServiceDep,
):
    return _ok(await service.delete_briefing(briefing_id))
