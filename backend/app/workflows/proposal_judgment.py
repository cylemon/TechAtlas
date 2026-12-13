from __future__ import annotations

import asyncio
import logging

from app.proposals.pipeline import ProposalPipeline
from app.services.background_jobs import BackgroundJobService

logger = logging.getLogger("techatlas.proposal_judgment")

DEFAULT_PENDING_LIMIT = 3


class ProposalJudgmentRunner:
    """Drain PROPOSAL_JUDGMENT jobs.

    Handles synchronous Atlas calls that timed out, domain re-judgment after
    substantive candidate edits, and knowledge judgments resumed after their
    sync wait elapsed.
    """

    def __init__(
        self,
        pipeline: ProposalPipeline,
        background_jobs: BackgroundJobService,
    ) -> None:
        self._pipeline = pipeline
        self._jobs = background_jobs

    async def run_pending(
        self, limit: int = DEFAULT_PENDING_LIMIT
    ) -> dict:
        job_ids = await self._jobs.pending_job_ids(
            job_type="PROPOSAL_JUDGMENT", limit=limit
        )
        summary = {
            "processed": 0,
            "completed": 0,
            "failed": 0,
        }
        for job_id in job_ids:
            summary["processed"] += 1
            try:
                status = await self.run_job(job_id)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception(
                    "提案判断任务失败 job=%s", job_id
                )
                await self._jobs.fail(
                    job_id,
                    message="提案判断失败，请重试。",
                )
                summary["failed"] += 1
                continue
            if status == "COMPLETED":
                summary["completed"] += 1
            elif status == "FAILED":
                summary["failed"] += 1
        return summary

    async def run_job(self, job_id: str) -> str:
        job = await self._jobs.mark_running(job_id)
        if job is None:
            return "IGNORED"
        payload = job.get("input") or {}
        kind = str(payload.get("kind") or "")
        candidate_id = ""
        judgment_id = ""
        try:
            if kind == "DOMAIN_REJUDGE":
                candidate_id = str(
                    payload.get("candidate_id")
                    or job.get("candidate_id")
                    or ""
                )
                if not candidate_id:
                    raise ValueError(
                        "重新判断任务缺少候选领域。"
                    )
                receipt = await self._pipeline.rejudge_candidate(
                    candidate_id,
                    enqueue_on_timeout=False,
                )
            elif kind == "DOMAIN":
                judgment_id = str(
                    payload.get("judgment_id") or ""
                )
                if not judgment_id:
                    raise ValueError(
                        "领域判断任务缺少判断记录。"
                    )
                receipt = (
                    await self._pipeline.resume_domain_judgment(
                        judgment_id=judgment_id,
                        payload=payload.get("payload") or {},
                        web_verification=payload.get(
                            "web_verification"
                        )
                        or {},
                        selection=payload.get("selection"),
                    )
                )
            elif kind in {"ENTITY", "RELATION"}:
                judgment_id = str(
                    payload.get("judgment_id") or ""
                )
                if not judgment_id:
                    raise ValueError(
                        "知识判断任务缺少判断记录。"
                    )
                receipt = (
                    await self._pipeline.resume_knowledge_judgment(
                        judgment_id=judgment_id,
                        payload=payload.get("payload") or {},
                        web_verification=payload.get(
                            "web_verification"
                        )
                        or {},
                        selection=payload.get("selection"),
                    )
                )
            elif kind == "SCOUT":
                receipt = await self._pipeline.submit_scout_domain(
                    payload.get("payload") or {},
                    selection=payload.get("selection"),
                )
            else:
                raise ValueError(
                    f"暂不支持的判断任务类型：{kind}"
                )
        except TimeoutError:
            await self._mark_failure(
                candidate_id,
                judgment_id,
                "提案判断超时，请重试。",
            )
            await self._jobs.fail(
                job_id,
                message="提案判断超时，请重试。",
            )
            return "FAILED"
        except Exception:
            logger.exception(
                "提案判断任务执行失败 job=%s", job_id
            )
            await self._mark_failure(
                candidate_id,
                judgment_id,
                "提案判断失败，请重试。",
            )
            await self._jobs.fail(
                job_id,
                message="提案判断失败，请重试。",
            )
            return "FAILED"

        judgment_id = judgment_id or (
            receipt.judgment_id or ""
        )
        candidate_id = candidate_id or (
            receipt.candidate_id or ""
        )
        result = receipt.as_dict()
        status = result.get("status")
        if status == "JUDGING":
            if kind == "SCOUT":
                # The Scout job handed the proposal to a follow-up DOMAIN
                # judgment job. Its work is complete even though the domain
                # judgment itself is still running.
                await self._jobs.complete(
                    job_id,
                    result=result,
                    progress={
                        "stage": "COMPLETED",
                        "percent": 100,
                        "message": "已转入后台领域判断。",
                    },
                    summary="领域侦察候选已转入后台判断。",
                )
                return "COMPLETED"
            await self._mark_failure(
                candidate_id,
                judgment_id,
                "提案判断仍未完成，请重试。",
            )
            await self._jobs.fail(
                job_id,
                message="提案判断仍未完成，请重试。",
            )
            return "FAILED"
        await self._jobs.complete(
            job_id,
            result=result,
            progress={
                "stage": "COMPLETED",
                "percent": 100,
                "message": "提案判断完成。",
            },
            summary=str(
                result.get("message") or "提案判断完成。"
            ),
        )
        return "COMPLETED"


    async def _mark_failure(
        self,
        candidate_id: str,
        judgment_id: str,
        message: str,
    ) -> None:
        if candidate_id:
            await self._pipeline.abort_rejudge(
                candidate_id, message=message
            )
        if judgment_id:
            await self._pipeline.fail_judgment(
                judgment_id, message=message
            )


class ProposalJudgmentScheduler:
    """Poll pending proposal judgments without blocking the API."""

    def __init__(
        self,
        runner: ProposalJudgmentRunner,
        interval_sec: float,
    ) -> None:
        self._runner = runner
        self._interval_sec = max(1.0, interval_sec)
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self._task is not None:
            return
        self._task = asyncio.create_task(
            self._loop(),
            name="techatlas-proposal-judgment-scheduler",
        )

    async def stop(self) -> None:
        task = self._task
        self._task = None
        if task is None:
            return
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def run_once(self) -> dict:
        return await self._runner.run_pending()

    async def _loop(self) -> None:
        while True:
            try:
                await asyncio.sleep(self._interval_sec)
                summary = await self.run_once()
                if summary.get("processed"):
                    logger.info(
                        "提案判断调度完成 processed=%s completed=%s "
                        "failed=%s",
                        summary.get("processed"),
                        summary.get("completed"),
                        summary.get("failed"),
                    )
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("提案判断调度器运行失败")
