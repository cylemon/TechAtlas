from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.base import utcnow
from app.db.models import (
    BackgroundJob,
    CandidateDomainPool,
    ProposalJudgment,
)
from app.errors import ConflictError, NotFoundError
from app.normalization import normalize_name

JUDGMENT_NOT_FOUND = 40408


def new_judgment_id() -> str:
    return f"pj_{uuid.uuid4().hex[:12]}"


def _iso_utc(value: datetime | None) -> str | None:
    if value is None:
        return None
    return (
        value.replace(tzinfo=UTC)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _json_loads(value: str | None, fallback):
    if not value:
        return fallback
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return fallback
    return parsed if isinstance(parsed, type(fallback)) else fallback


def _dump(value) -> str:
    return json.dumps(value, ensure_ascii=False)


class ProposalJudgmentService:
    """Persistence and state transitions for ``proposal_judgments``."""

    def __init__(
        self, session_factory: async_sessionmaker[AsyncSession]
    ) -> None:
        self._session_factory = session_factory

    async def create(
        self,
        *,
        proposal_kind: str,
        origin: str,
        trust_mode: str,
        target_domain_id: str | None,
        origin_session_id: str | None,
        normalized_key: str,
        proposed_name: str,
        payload: dict,
        user_evidence: dict | None = None,
        web_verification: dict | None = None,
        status: str = "JUDGING",
    ) -> dict:
        now = utcnow()
        row = ProposalJudgment(
            id=new_judgment_id(),
            proposal_kind=proposal_kind,
            origin=origin,
            trust_mode=trust_mode,
            target_domain_id=target_domain_id,
            origin_session_id=origin_session_id,
            normalized_key=normalized_key,
            proposed_name=proposed_name,
            payload_json=_dump(payload),
            user_evidence_json=_dump(user_evidence or {}),
            web_verification_json=_dump(web_verification or {}),
            status=status,
            reasons_json="[]",
            validation_json="{}",
            created_at=now,
            updated_at=now,
        )
        async with self._session_factory() as session:
            session.add(row)
            await session.commit()
            await session.refresh(row)
            return self.serialize(row)

    async def enqueue_rejudge(
        self,
        candidate_id: str,
        *,
        trigger_source: str = "SYSTEM",
    ) -> dict:
        """Queue a background re-judgment for an existing candidate card."""

        async with self._session_factory() as session:
            candidate = await session.get(
                CandidateDomainPool, candidate_id
            )
            if candidate is None:
                raise LookupError(
                    "候选领域不存在或已被删除。"
                )
            if candidate.status == "PROMOTED":
                raise ValueError(
                    "候选已创建为正式领域，无需重新判断。"
                )
            validation = _json_loads(
                candidate.validation_json, {}
            )
            validation["rejudging"] = True
            validation["ready"] = False
            candidate.validation_json = _dump(validation)
            active = (
                await session.execute(
                    select(BackgroundJob)
                    .where(
                        BackgroundJob.job_type
                        == "PROPOSAL_JUDGMENT",
                        BackgroundJob.candidate_id
                        == candidate_id,
                        BackgroundJob.status.in_(
                            ("PENDING", "RUNNING")
                        ),
                    )
                    .order_by(
                        BackgroundJob.created_at.desc(),
                        BackgroundJob.id.desc(),
                    )
                    .limit(1)
                )
            ).scalars().first()
            if active is not None:
                await session.commit()
                return {
                    "job_id": active.id,
                    "status": active.status,
                    "candidate_id": candidate_id,
                }
            job = BackgroundJob(
                id=f"job_{uuid.uuid4().hex[:12]}",
                job_type="PROPOSAL_JUDGMENT",
                status="PENDING",
                candidate_id=candidate_id,
                trigger_source=trigger_source,
                input_json=json.dumps(
                    {
                        "kind": "DOMAIN_REJUDGE",
                        "candidate_id": candidate_id,
                    },
                    ensure_ascii=False,
                ),
                progress_json=json.dumps(
                    {
                        "stage": "QUEUED",
                        "percent": 0,
                        "message": "等待重新判断候选领域。",
                    },
                    ensure_ascii=False,
                ),
            )
            session.add(job)
            await session.commit()
            return {
                "job_id": job.id,
                "status": job.status,
                "candidate_id": candidate_id,
            }

    async def enqueue_scout_proposal(
        self,
        payload: dict,
        *,
        trigger_source: str = "SYSTEM",
    ) -> dict:
        """Queue a Scout proposal for domain judgment.

        Scout no longer creates candidate cards. One active job per
        normalized name is enough: the pipeline's precheck resolves an
        already-created candidate or judgment when the job runs.
        """

        name = " ".join(
            str(payload.get("name") or "").split()
        ).strip()
        if not name:
            raise ValueError("领域侦察候选缺少名称。")
        normalized_key = normalize_name(name)
        origin_domain_id = payload.get("origin_domain_id")
        async with self._session_factory() as session:
            active_jobs = list(
                (
                    await session.execute(
                        select(BackgroundJob).where(
                            BackgroundJob.job_type
                            == "PROPOSAL_JUDGMENT",
                            BackgroundJob.status.in_(
                                ("PENDING", "RUNNING")
                            ),
                        )
                    )
                )
                .scalars()
                .all()
            )
            for job in active_jobs:
                existing = _json_loads(job.input_json, {})
                if existing.get("kind") != "SCOUT":
                    continue
                existing_payload = (
                    existing.get("payload") or {}
                )
                existing_name = normalize_name(
                    str(existing_payload.get("name") or "")
                )
                if existing_name == normalized_key:
                    return {
                        "job_id": job.id,
                        "status": job.status,
                        "deduped": True,
                    }
            job = BackgroundJob(
                id=f"job_{uuid.uuid4().hex[:12]}",
                job_type="PROPOSAL_JUDGMENT",
                status="PENDING",
                domain_id=(
                    str(origin_domain_id)
                    if origin_domain_id
                    else None
                ),
                trigger_source=trigger_source,
                input_json=_dump(
                    {
                        "kind": "SCOUT",
                        "payload": {
                            **payload,
                            "name": name,
                            "origin": "SCOUT",
                        },
                        "selection": None,
                    }
                ),
                progress_json=_dump(
                    {
                        "stage": "QUEUED",
                        "percent": 0,
                        "message": "等待判断领域侦察候选。",
                    }
                ),
            )
            session.add(job)
            await session.commit()
            return {
                "job_id": job.id,
                "status": job.status,
                "deduped": False,
            }

    async def enqueue_retry(
        self, judgment_id: str
    ) -> dict:
        """Queue a fresh PROPOSAL_JUDGMENT for a failed/stuck judgment."""

        async with self._session_factory() as session:
            judgment = await session.get(
                ProposalJudgment, judgment_id
            )
            if judgment is None:
                raise NotFoundError(
                    "判断记录不存在或已被删除。",
                    code=JUDGMENT_NOT_FOUND,
                )
            active_jobs = list(
                (
                    await session.execute(
                        select(BackgroundJob).where(
                            BackgroundJob.job_type
                            == "PROPOSAL_JUDGMENT",
                            BackgroundJob.status.in_(
                                ("PENDING", "RUNNING")
                            ),
                        )
                    )
                )
                .scalars()
                .all()
            )
            for job in active_jobs:
                payload = _json_loads(job.input_json, {})
                if (
                    payload.get("judgment_id") == judgment_id
                    and judgment.status == "JUDGING"
                ):
                    return {
                        "judgment_id": judgment_id,
                        "status": "JUDGING",
                        "job_id": job.id,
                    }
            if judgment.status not in {"FAILED", "JUDGING"}:
                raise ConflictError(
                    "只有失败或尚未完成的判断可以重试。"
                )
            if judgment.pending_item_id:
                raise ConflictError(
                    "该判断已关联候选，请使用候选重新判断。"
                )
            judgment.status = "JUDGING"
            judgment.expires_at = None
            judgment.judged_at = None
            judgment.updated_at = utcnow()
            job = BackgroundJob(
                id=f"job_{uuid.uuid4().hex[:12]}",
                job_type="PROPOSAL_JUDGMENT",
                status="PENDING",
                domain_id=judgment.target_domain_id,
                trigger_source="MANUAL",
                input_json=_dump(
                    {
                        "judgment_id": judgment.id,
                        "kind": judgment.proposal_kind,
                        "payload": _json_loads(
                            judgment.payload_json, {}
                        ),
                        "web_verification": _json_loads(
                            judgment.web_verification_json, {}
                        ),
                        "selection": None,
                    }
                ),
                progress_json=_dump(
                    {
                        "stage": "QUEUED",
                        "percent": 0,
                        "message": "等待重试提案判断。",
                    }
                ),
            )
            session.add(job)
            await session.commit()
            return {
                "judgment_id": judgment_id,
                "status": "JUDGING",
                "job_id": job.id,
            }

    async def update(
        self,
        judgment_id: str,
        *,
        status: str | None = None,
        verdict: str | None = None,
        reasons: list[str] | None = None,
        validation: dict | None = None,
        web_verification: dict | None = None,
        pending_item_id: str | None = None,
        related_domain_id: str | None = None,
        related_candidate_id: str | None = None,
        related_judgment_id: str | None = None,
        judged_at: datetime | None = None,
        expires_at: datetime | None = None,
        proposed_name: str | None = None,
        normalized_key: str | None = None,
        target_domain_id: str | None = None,
    ) -> dict:
        async with self._session_factory() as session:
            row = await session.get(ProposalJudgment, judgment_id)
            if row is None:
                raise LookupError("判断记录不存在或已被删除。")
            if status is not None:
                row.status = status
            if verdict is not None:
                row.verdict = verdict
            if reasons is not None:
                row.reasons_json = _dump(reasons)
            if validation is not None:
                row.validation_json = _dump(validation)
            if web_verification is not None:
                row.web_verification_json = _dump(
                    web_verification
                )
            if pending_item_id is not None:
                row.pending_item_id = pending_item_id
            if related_domain_id is not None:
                row.related_domain_id = related_domain_id
            if related_candidate_id is not None:
                row.related_candidate_id = related_candidate_id
            if related_judgment_id is not None:
                row.related_judgment_id = related_judgment_id
            if judged_at is not None:
                row.judged_at = judged_at
            if expires_at is not None:
                row.expires_at = expires_at
            if proposed_name is not None:
                row.proposed_name = proposed_name
            if normalized_key is not None:
                row.normalized_key = normalized_key
            if target_domain_id is not None:
                row.target_domain_id = target_domain_id
            row.updated_at = utcnow()
            await session.commit()
            await session.refresh(row)
            return self.serialize(row)

    async def get(self, judgment_id: str) -> dict:
        async with self._session_factory() as session:
            row = await session.get(ProposalJudgment, judgment_id)
            if row is None:
                raise LookupError("判断记录不存在或已被删除。")
            return self.serialize(row)

    async def latest_active(
        self,
        *,
        proposal_kind: str,
        normalized_keys: list[str],
    ) -> dict | None:
        keys = [key for key in normalized_keys if key]
        if not keys:
            return None
        now = utcnow()
        async with self._session_factory() as session:
            row = (
                await session.execute(
                    select(ProposalJudgment)
                    .where(
                        ProposalJudgment.proposal_kind
                        == proposal_kind,
                        ProposalJudgment.normalized_key.in_(keys),
                        ProposalJudgment.status.in_(
                            (
                                "JUDGING",
                                "ACCEPTED",
                                "NEEDS_FIX",
                                "REJECTED",
                            )
                        ),
                    )
                    .order_by(
                        ProposalJudgment.created_at.desc(),
                        ProposalJudgment.id.desc(),
                    )
                    .limit(1)
                )
            ).scalars().first()
            if row is None:
                return None
            if row.expires_at is not None and row.expires_at < now:
                return None
            return self.serialize(row)

    async def for_pending_item(
        self, pending_item_id: str
    ) -> list[dict]:
        async with self._session_factory() as session:
            rows = (
                (
                    await session.execute(
                        select(ProposalJudgment)
                        .where(
                            ProposalJudgment.pending_item_id
                            == pending_item_id
                        )
                        .order_by(
                            ProposalJudgment.created_at,
                            ProposalJudgment.id,
                        )
                    )
                )
                .scalars()
                .all()
            )
            return [self.serialize(row) for row in rows]

    async def delete_for_pending_item(
        self, pending_item_id: str
    ) -> int:
        async with self._session_factory() as session:
            result = await session.execute(
                delete(ProposalJudgment).where(
                    ProposalJudgment.pending_item_id
                    == pending_item_id
                )
            )
            await session.commit()
            return int(result.rowcount or 0)

    async def mark_expired(
        self, *, now: datetime | None = None
    ) -> int:
        current = now or utcnow()
        async with self._session_factory() as session:
            rows = (
                (
                    await session.execute(
                        select(ProposalJudgment).where(
                            ProposalJudgment.status.in_(
                                (
                                    "REJECTED",
                                    "NEEDS_FIX",
                                    "RECLASSIFIED",
                                    "FAILED",
                                )
                            ),
                            ProposalJudgment.expires_at.is_not(
                                None
                            ),
                            ProposalJudgment.expires_at < current,
                        )
                    )
                )
                .scalars()
                .all()
            )
            for row in rows:
                row.status = "EXPIRED"
                row.updated_at = current
            if rows:
                await session.commit()
            return len(rows)

    async def delete_expired(
        self,
        *,
        retention_days: int,
        now: datetime | None = None,
    ) -> int:
        current = now or utcnow()
        cutoff = current - timedelta(days=max(0, retention_days))
        async with self._session_factory() as session:
            result = await session.execute(
                delete(ProposalJudgment).where(
                    ProposalJudgment.status.in_(
                        (
                            "REJECTED",
                            "NEEDS_FIX",
                            "RECLASSIFIED",
                            "FAILED",
                            "EXPIRED",
                        )
                    ),
                    ProposalJudgment.pending_item_id.is_(None),
                    ProposalJudgment.created_at < cutoff,
                )
            )
            await session.commit()
            return int(result.rowcount or 0)

    @staticmethod
    def serialize(row: ProposalJudgment) -> dict:
        return {
            "judgment_id": row.id,
            "proposal_kind": row.proposal_kind,
            "origin": row.origin,
            "trust_mode": row.trust_mode,
            "target_domain_id": row.target_domain_id,
            "origin_session_id": row.origin_session_id,
            "normalized_key": row.normalized_key,
            "proposed_name": row.proposed_name,
            "payload": _json_loads(row.payload_json, {}),
            "user_evidence": _json_loads(
                row.user_evidence_json, {}
            ),
            "web_verification": _json_loads(
                row.web_verification_json, {}
            ),
            "status": row.status,
            "verdict": row.verdict,
            "reasons": _json_loads(row.reasons_json, []),
            "related_domain_id": row.related_domain_id,
            "related_candidate_id": row.related_candidate_id,
            "related_judgment_id": row.related_judgment_id,
            "validation": _json_loads(row.validation_json, {}),
            "pending_item_id": row.pending_item_id,
            "judged_at": _iso_utc(row.judged_at),
            "expires_at": _iso_utc(row.expires_at),
            "created_at": _iso_utc(row.created_at),
            "updated_at": _iso_utc(row.updated_at),
        }
