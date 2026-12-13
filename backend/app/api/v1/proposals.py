from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import ProposalJudgmentServiceDep
from app.errors import NotFoundError
from app.schemas.admission import (
    ProposalJudgmentOut,
    ProposalJudgmentRetryOut,
)
from app.schemas.common import ApiEnvelope

router = APIRouter(prefix="/proposals", tags=["proposals"])


def _ok(data) -> dict:
    return {"code": 0, "message": "ok", "data": data}


@router.get(
    "/judgments/{judgment_id}",
    response_model=ApiEnvelope[ProposalJudgmentOut],
)
async def get_proposal_judgment(
    judgment_id: str,
    service: ProposalJudgmentServiceDep,
):
    try:
        return _ok(await service.get(judgment_id))
    except LookupError as exc:
        raise NotFoundError(str(exc)) from exc


@router.post(
    "/judgments/{judgment_id}/retry",
    response_model=ApiEnvelope[ProposalJudgmentRetryOut],
)
async def retry_proposal_judgment(
    judgment_id: str,
    service: ProposalJudgmentServiceDep,
):
    return _ok(await service.enqueue_retry(judgment_id))


