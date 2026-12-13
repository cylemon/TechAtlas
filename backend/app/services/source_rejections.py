"""Source rejection records with origin and expiry.

The legacy JSON columns remain the compatibility fallback during P1. Every
user rejection is dual-written; workflow rejections only live in the table so
their expiry can be enforced when discovery reads rejection keys.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import utcnow
from app.db.models import (
    CandidateDomainPool,
    DataSource,
    SeedDomain,
    SourceRejection,
)


def _rejection_id() -> str:
    return f"rej_{uuid.uuid4().hex[:12]}"


def _json_list(value: str | None) -> list:
    if not value:
        return []
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return []
    return parsed if isinstance(parsed, list) else []


def _scope_filter(
    domain_id: str | None, candidate_id: str | None
) -> list:
    if domain_id is not None:
        return [SourceRejection.domain_id == domain_id]
    if candidate_id is not None:
        return [SourceRejection.candidate_id == candidate_id]
    return []


def active_filter(now: datetime) -> list:
    return [
        or_(
            SourceRejection.expires_at.is_(None),
            SourceRejection.expires_at > now,
        )
    ]


async def active_rejection_keys(
    session: AsyncSession,
    *,
    domain_id: str | None = None,
    candidate_id: str | None = None,
    now: datetime | None = None,
) -> set[str]:
    conditions = _scope_filter(domain_id, candidate_id)
    if not conditions:
        return set()
    rows = (
        await session.execute(
            select(SourceRejection.source_key).where(
                *conditions, *active_filter(now or utcnow())
            )
        )
    ).scalars().all()
    return {str(item) for item in rows}


async def rejection_keys(
    session: AsyncSession,
    *,
    domain_id: str | None = None,
    candidate_id: str | None = None,
    domain: SeedDomain | None = None,
    candidate: CandidateDomainPool | None = None,
    now: datetime | None = None,
) -> set[str]:
    """Return active table keys plus the legacy JSON keys."""
    keys = await active_rejection_keys(
        session,
        domain_id=domain_id,
        candidate_id=candidate_id,
        now=now,
    )
    if domain is not None:
        keys.update(
            str(item)
            for item in _json_list(domain.source_rejections_json)
        )
    if candidate is not None:
        keys.update(
            str(item)
            for item in _json_list(
                candidate.user_rejected_source_ids_json
            )
        )
    return keys


async def add_rejection(
    session: AsyncSession,
    *,
    source_key: str,
    domain_id: str | None = None,
    candidate_id: str | None = None,
    data_source_id: str | None = None,
    origin: str = "USER",
    reason: str | None = None,
    expires_at: datetime | None = None,
) -> SourceRejection:
    key = str(source_key).strip()
    if not key:
        raise ValueError("source_key must not be empty")
    if (domain_id is None) == (candidate_id is None):
        raise ValueError(
            "exactly one of domain_id or candidate_id is required"
        )
    conditions = [
        SourceRejection.source_key == key,
        *_scope_filter(domain_id, candidate_id),
    ]
    existing = (
        await session.execute(
            select(SourceRejection)
            .where(*conditions)
            .limit(1)
        )
    ).scalars().first()
    if existing is not None:
        # A user decision always outranks a workflow guess.
        if origin == "USER" or existing.origin != "USER":
            existing.origin = origin
            existing.expires_at = expires_at
        if reason:
            existing.reason = reason
        if data_source_id:
            existing.data_source_id = data_source_id
        return existing
    row = SourceRejection(
        id=_rejection_id(),
        domain_id=domain_id,
        candidate_id=candidate_id,
        source_key=key,
        data_source_id=data_source_id,
        origin=origin,
        reason=reason,
        created_at=utcnow(),
        expires_at=expires_at,
    )
    session.add(row)
    return row


async def add_user_rejection_rows(
    session: AsyncSession,
    *,
    domain_id: str,
    keys: list[str],
) -> None:
    for key in keys:
        await add_rejection(
            session,
            domain_id=domain_id,
            source_key=key,
            origin="USER",
            reason="用户拒绝的信源。",
        )


async def clear_rejection_keys(
    session: AsyncSession,
    *,
    keys: list[str],
    domain_id: str | None = None,
    candidate_id: str | None = None,
) -> None:
    conditions = _scope_filter(domain_id, candidate_id)
    if not conditions or not keys:
        return
    await session.execute(
        delete(SourceRejection).where(
            *conditions,
            SourceRejection.source_key.in_(
                [str(key) for key in keys]
            ),
        )
    )


async def list_rejections(
    session: AsyncSession,
    *,
    domain_id: str | None = None,
    candidate_id: str | None = None,
    now: datetime | None = None,
) -> list[dict]:
    conditions = _scope_filter(domain_id, candidate_id)
    if not conditions:
        return []
    rows = (
        await session.execute(
            select(
                SourceRejection,
                DataSource.name,
                DataSource.adapter_type,
                DataSource.endpoint_or_query,
            )
            .outerjoin(
                DataSource,
                DataSource.id == SourceRejection.data_source_id,
            )
            .where(*conditions, *active_filter(now or utcnow()))
            .order_by(
                SourceRejection.created_at.desc(),
                SourceRejection.id.desc(),
            )
        )
    ).all()
    return [
        {
            "rejection_id": row.id,
            "domain_id": row.domain_id,
            "candidate_id": row.candidate_id,
            "source_key": row.source_key,
            "data_source_id": row.data_source_id,
            "source_name": name,
            "adapter_type": adapter_type,
            "endpoint_or_query": endpoint,
            "origin": row.origin,
            "reason": row.reason,
            "created_at": row.created_at,
            "expires_at": row.expires_at,
        }
        for row, name, adapter_type, endpoint in rows
    ]


async def get_rejection(
    session: AsyncSession,
    rejection_id: str,
    *,
    domain_id: str | None = None,
    candidate_id: str | None = None,
) -> SourceRejection | None:
    conditions = _scope_filter(domain_id, candidate_id)
    if not conditions:
        return None
    return (
        await session.execute(
            select(SourceRejection)
            .where(
                SourceRejection.id == rejection_id,
                *conditions,
            )
            .limit(1)
        )
    ).scalars().first()


async def remove_rejection(
    session: AsyncSession, rejection: SourceRejection
) -> None:
    await session.delete(rejection)


async def sync_candidate_rejections(
    session: AsyncSession,
    *,
    candidate_id: str,
    keys: list[str],
) -> None:
    """Make table rows match the candidate's legacy user-rejection JSON."""
    await session.execute(
        delete(SourceRejection).where(
            SourceRejection.candidate_id == candidate_id
        )
    )
    for key in dict.fromkeys(str(item) for item in keys):
        if not key.strip():
            continue
        session.add(
            SourceRejection(
                id=_rejection_id(),
                candidate_id=candidate_id,
                source_key=key,
                origin="USER",
                reason="用户拒绝的信源。",
                created_at=utcnow(),
            )
        )


async def copy_candidate_rejections(
    session: AsyncSession,
    *,
    candidate_id: str,
    domain_id: str,
) -> None:
    rows = (
        await session.execute(
            select(SourceRejection).where(
                SourceRejection.candidate_id == candidate_id
            )
        )
    ).scalars().all()
    for row in rows:
        await add_rejection(
            session,
            domain_id=domain_id,
            source_key=row.source_key,
            data_source_id=row.data_source_id,
            origin=row.origin,
            reason=row.reason,
            expires_at=row.expires_at,
        )


def workflow_expiry(days: int, *, now: datetime | None = None) -> datetime:
    return (now or utcnow()) + timedelta(days=max(0, int(days)))
