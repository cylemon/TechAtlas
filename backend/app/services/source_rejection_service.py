"""Application service for rejecting, restoring and re-evaluating sources."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import CandidateDomainPool, SeedDomain
from app.errors import NotFoundError
from app.services.source_rejections import (
    get_rejection,
    list_rejections,
    remove_rejection,
)

REJECTION_NOT_FOUND = 40410

Enqueue = Callable[..., Awaitable[dict]]


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return (
        value.replace(tzinfo=UTC)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _json_list(value: str | None) -> list:
    if not value:
        return []
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return []
    return parsed if isinstance(parsed, list) else []


def _rejection_payload(row: dict) -> dict:
    return {
        **row,
        "created_at": _iso(row.get("created_at")),
        "expires_at": _iso(row.get("expires_at")),
    }


class SourceRejectionService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        domain_enqueuer: Enqueue,
        candidate_enqueuer: Enqueue,
    ) -> None:
        self._session_factory = session_factory
        self._domain_enqueuer = domain_enqueuer
        self._candidate_enqueuer = candidate_enqueuer

    async def list_for_domain(self, domain_id: str) -> dict:
        async with self._session_factory() as session:
            if await session.get(SeedDomain, domain_id) is None:
                raise NotFoundError(
                    "领域不存在或已删除。",
                    code=REJECTION_NOT_FOUND,
                )
            rows = await list_rejections(
                session, domain_id=domain_id
            )
        return {"items": [_rejection_payload(row) for row in rows]}

    async def list_for_candidate(self, candidate_id: str) -> dict:
        async with self._session_factory() as session:
            if (
                await session.get(
                    CandidateDomainPool, candidate_id
                )
                is None
            ):
                raise NotFoundError(
                    "候选领域不存在或已被删除。",
                    code=REJECTION_NOT_FOUND,
                )
            rows = await list_rejections(
                session, candidate_id=candidate_id
            )
        return {"items": [_rejection_payload(row) for row in rows]}

    async def restore_domain(
        self, domain_id: str, rejection_id: str
    ) -> dict:
        return await self._restore(
            domain_id=domain_id,
            candidate_id=None,
            rejection_id=rejection_id,
            reevaluate=False,
        )

    async def reevaluate_domain(
        self, domain_id: str, rejection_id: str
    ) -> dict:
        return await self._restore(
            domain_id=domain_id,
            candidate_id=None,
            rejection_id=rejection_id,
            reevaluate=True,
        )

    async def restore_candidate(
        self, candidate_id: str, rejection_id: str
    ) -> dict:
        return await self._restore(
            domain_id=None,
            candidate_id=candidate_id,
            rejection_id=rejection_id,
            reevaluate=False,
        )

    async def reevaluate_candidate(
        self, candidate_id: str, rejection_id: str
    ) -> dict:
        return await self._restore(
            domain_id=None,
            candidate_id=candidate_id,
            rejection_id=rejection_id,
            reevaluate=True,
        )

    async def _restore(
        self,
        *,
        domain_id: str | None,
        candidate_id: str | None,
        rejection_id: str,
        reevaluate: bool,
    ) -> dict:
        async with self._session_factory() as session:
            rejection = await get_rejection(
                session,
                rejection_id,
                domain_id=domain_id,
                candidate_id=candidate_id,
            )
            if rejection is None:
                raise NotFoundError(
                    "拒绝记录不存在或已失效。",
                    code=REJECTION_NOT_FOUND,
                )
            source_key = rejection.source_key
            data_source_id = rejection.data_source_id
            if domain_id is not None:
                domain = await session.get(SeedDomain, domain_id)
                if domain is None:
                    raise NotFoundError(
                        "领域不存在或已删除。",
                        code=REJECTION_NOT_FOUND,
                    )
                domain.source_rejections_json = json.dumps(
                    [
                        item
                        for item in _json_list(
                            domain.source_rejections_json
                        )
                        if str(item) != source_key
                    ],
                    ensure_ascii=False,
                )
            else:
                candidate = await session.get(
                    CandidateDomainPool, candidate_id
                )
                if candidate is None:
                    raise NotFoundError(
                        "候选领域不存在或已被删除。",
                        code=REJECTION_NOT_FOUND,
                    )
                candidate.user_rejected_source_ids_json = (
                    json.dumps(
                        [
                            item
                            for item in _json_list(
                                candidate
                                .user_rejected_source_ids_json
                            )
                            if str(item) != source_key
                        ],
                        ensure_ascii=False,
                    )
                )
            await remove_rejection(session, rejection)
            await session.commit()

        result = {
            "rejection_id": rejection_id,
            "source_key": source_key,
            "data_source_id": data_source_id,
            "restored": True,
            "re_evaluated": reevaluate,
            "job_id": None,
            "job_status": None,
        }
        if not reevaluate:
            return result
        job = (
            await self._domain_enqueuer(
                domain_id, trigger_source="MANUAL"
            )
            if domain_id is not None
            else await self._candidate_enqueuer(
                candidate_id, trigger_source="MANUAL"
            )
        )
        result["job_id"] = job.get("job_id")
        result["job_status"] = job.get("status")
        return result
