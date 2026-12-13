from __future__ import annotations

import json
import logging

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import (
    BackgroundJob,
    CandidateDomainPool,
    Entity,
    KnowledgeIntegration,
    ProposalJudgment,
    Relation,
)
from app.services.atlas import AtlasSessionService

logger = logging.getLogger("techatlas.proposal_events")


def _json_loads(value: str | None) -> dict:
    if not value:
        return {}
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


class ProposalEventNotifier:
    """Turn asynchronous proposal jobs into Atlas system events.

    Only conversations that originated a proposal receive an event. Machine
    origins (scheduled extraction, Scout without a session) stay silent.
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        session_service: AtlasSessionService,
    ) -> None:
        self._session_factory = session_factory
        self._sessions = session_service

    async def notify_job_finished(self, job_id: str) -> None:
        try:
            async with self._session_factory() as session:
                job = await session.get(BackgroundJob, job_id)
                if job is None:
                    return
                if job.job_type == "PROPOSAL_JUDGMENT":
                    await self._notify_proposal_judgment(session, job)
                elif job.job_type == "KNOWLEDGE_INTEGRATION":
                    await self._notify_integration(session, job)
        except Exception:
            logger.exception(
                "提案系统事件通知失败 job=%s", job_id
            )

    async def _notify_proposal_judgment(
        self,
        session: AsyncSession,
        job: BackgroundJob,
    ) -> None:
        payload = _json_loads(job.input_json)
        result = _json_loads(job.result_json)
        judgment_id = str(
            payload.get("judgment_id")
            or result.get("judgment_id")
            or ""
        )
        if not judgment_id and job.candidate_id:
            candidate = await session.get(
                CandidateDomainPool, job.candidate_id
            )
            if candidate is not None:
                judgment_id = candidate.judgment_id or ""
        if not judgment_id:
            return
        judgment = await session.get(
            ProposalJudgment, judgment_id
        )
        if judgment is None or not judgment.origin_session_id:
            return
        if judgment.status == "JUDGING":
            # A Scout timeout hands the proposal to a follow-up DOMAIN job;
            # that job will notify when the actual judgment finishes.
            return
        accepted = judgment.status == "ACCEPTED"
        if accepted:
            text = "提案判断已完成，已进入候选中心。"
            event_type = "PROPOSAL_JUDGMENT_COMPLETED"
        elif judgment.status == "FAILED":
            text = "提案判断失败，可在候选中心查看原因后重试。"
            event_type = "PROPOSAL_JUDGMENT_FAILED"
        else:
            text = "提案判断已完成，但未通过或需要修正。"
            event_type = "PROPOSAL_JUDGMENT_COMPLETED"
        candidate_id = str(result.get("candidate_id") or "")
        item_ids = [
            str(item)
            for item in (result.get("item_ids") or [])
            if isinstance(item, str)
        ]
        await self._sessions.append_system_event(
            judgment.origin_session_id,
            event_type,
            text,
            {
                "judgment_id": judgment.id,
                "judgment_status": judgment.status,
                "proposal_kind": judgment.proposal_kind,
                "candidate_id": candidate_id or None,
                "item_ids": item_ids,
                "domain_id": (
                    judgment.target_domain_id
                    or judgment.related_domain_id
                ),
            },
        )

    async def _notify_integration(
        self,
        session: AsyncSession,
        job: BackgroundJob,
    ) -> None:
        payload = _json_loads(job.input_json)
        item_id = str(
            job.pending_item_id
            or payload.get("item_id")
            or ""
        )
        if not item_id:
            return
        integration = await session.get(
            KnowledgeIntegration, item_id
        )
        if integration is None:
            return
        if job.status == "COMPLETED":
            if integration.status != "READY":
                return
            event_type = "KNOWLEDGE_INTEGRATION_READY"
            text = "候选知识整合预览已生成，可确认加入图谱。"
        elif job.status == "FAILED":
            event_type = "KNOWLEDGE_INTEGRATION_FAILED"
            text = "候选知识整合失败，可重试或选择仅新增孤岛。"
        else:
            return
        judgment = (
            await session.get(
                ProposalJudgment, integration.judgment_id
            )
            if integration.judgment_id
            else None
        )
        if judgment is None and not integration.judgment_id:
            item = (
                await session.get(Entity, item_id)
                if integration.item_type == "ENTITY"
                else await session.get(Relation, item_id)
            )
            if item is not None and item.judgment_id:
                judgment = await session.get(
                    ProposalJudgment, item.judgment_id
                )
        if judgment is None or not judgment.origin_session_id:
            return
        item = (
            await session.get(Entity, item_id)
            if integration.item_type == "ENTITY"
            else await session.get(Relation, item_id)
        )
        item_name = (
            item.name
            if isinstance(item, Entity)
            else (
                f"{item.relation_type}"
                if isinstance(item, Relation)
                else None
            )
        )
        await self._sessions.append_system_event(
            judgment.origin_session_id,
            event_type,
            text,
            {
                "item_id": item_id,
                "item_type": integration.item_type,
                "item_name": item_name,
                "domain_id": integration.domain_id,
                "integration_status": integration.status,
            },
        )


__all__ = ["ProposalEventNotifier"]
