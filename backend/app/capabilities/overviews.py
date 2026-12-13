from __future__ import annotations

import json
from datetime import datetime, timedelta

from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_, select

from app.capabilities.base import (
    Capability,
    CapabilityContext,
    CapabilitySpec,
)
from app.db.base import utcnow
from app.db.models import (
    DataSource,
    DomainSource,
    IngestionJob,
    SeedDomain,
    Source,
    SourceDomainProcessing,
)

PROCESSING_STATUSES = (
    "PENDING",
    "RUNNING",
    "DONE",
    "SKIPPED",
    "FAILED",
)
ACTIVE_JOB_STATUSES = ("PENDING", "RUNNING")

MAX_SOURCE_TITLE_CHARS = 100
MAX_ERROR_CHARS = 120
RECENT_JOB_LIMIT = 3
FAILED_PROCESSING_LIMIT = 3
RESULT_BUDGET_CHARS = 3800

# At most one primary issue is reported per source. A pause is a deliberate
# user action, so a paused source is not treated as an active fetch failure.
ISSUE_SEVERITY_RANK = {"danger": 0, "warning": 1}
ISSUE_TYPE_RANK = {
    "FETCH_FAILED": 0,
    "EMPTY_FETCH": 1,
    "STALLED": 2,
    "PAUSED_WITH_ERROR": 3,
}
STUCK_PENDING_AFTER = timedelta(minutes=30)
STUCK_RUNNING_MIN_SEC = 600.0
STUCK_RUNNING_BUFFER_SEC = 60.0


def _json_size(value: dict) -> int:
    return len(json.dumps(value, ensure_ascii=False))


def _fit_budget(
    result: dict,
    *,
    trim_order: tuple[str, ...],
    flags: dict[str, tuple[str, ...]] | None = None,
    max_chars: int = RESULT_BUDGET_CHARS,
) -> dict:
    """Trim detail lists so the AtlasRunner does not cut valid JSON.

    The tool result budget is 4000 characters. Detail lists are optional;
    keeping the section counts and a smaller sample is safer than returning
    a truncated JSON preview.
    """
    if _json_size(result) <= max_chars:
        return result
    trimmed: list[str] = []
    for key in trim_order:
        while result.get(key) and _json_size(result) > max_chars:
            result[key].pop()
            if key not in trimmed:
                trimmed.append(key)
    if trimmed:
        result["truncated_sections"] = trimmed
        if flags:
            for key in trimmed:
                for flag in flags.get(key, ()):
                    result[flag] = True
    return result


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _clip(value: str | None, limit: int) -> tuple[str | None, bool]:
    if value is None:
        return None, False
    compact = " ".join(value.split())
    if len(compact) <= limit:
        return compact, False
    return f"{compact[: limit - 1].rstrip()}…", True


def _processing_counts(
    rows: list[tuple[str, int]],
) -> dict[str, int]:
    counts = {status: 0 for status in PROCESSING_STATUSES}
    for status, count in rows:
        if status in counts:
            counts[status] = int(count)
    return counts


def _schedule_reason(
    source: DataSource, active_domain_count: int
) -> str:
    if source.status == "PAUSED":
        return "PAUSED"
    if active_domain_count <= 0:
        return "NO_ACTIVE_DOMAIN"
    return "SCHEDULED"


def _source_issue(
    source: DataSource,
    *,
    active_domain_count: int,
    has_active_job: bool,
    last_error: str | None,
    now: datetime,
    scheduled_since: datetime | None = None,
    failure_threshold: int = 3,
    empty_fetch_threshold: int = 3,
) -> tuple[str, str, str] | None:
    """Return the primary actionable issue for a source, if any.

    Only sources that are actually scheduled (ACTIVE and bound to at least
    one enabled domain) are diagnosed. An unbound source is idle by design,
    not failing, so it never produces an issue. A paused source is a
    deliberate user action; it is only reported when a binding exists and
    the pause left an error behind.
    """
    if active_domain_count <= 0:
        return None

    if source.status == "PAUSED":
        if last_error:
            return (
                "PAUSED_WITH_ERROR",
                "warning",
                f"已暂停；最近错误：{last_error}",
            )
        return None
    if source.status != "ACTIVE":
        return None

    failures = int(source.consecutive_failures or 0)
    if failures >= max(1, failure_threshold):
        if last_error:
            message = f"连续失败 {failures} 次：{last_error}"
        else:
            message = (
                f"连续失败 {failures} 次，未记录错误原因。"
            )
        return "FETCH_FAILED", "danger", message

    empty_fetches = int(source.consecutive_empty_fetches or 0)
    if empty_fetches >= max(1, empty_fetch_threshold):
        return (
            "EMPTY_FETCH",
            "warning",
            f"连续 {empty_fetches} 次成功抓取均未获取到任何条目，"
            "请检查查询条件或信源地址是否仍然有效。",
        )

    if has_active_job:
        return None

    stale_after_sec = max(
        2 * int(source.fetch_interval_sec or 0), 3600
    )
    reference = max(
        [
            candidate
            for candidate in (
                source.last_attempt_at,
                scheduled_since,
            )
            if candidate is not None
        ]
        or [source.created_at]
    )
    if reference <= now - timedelta(seconds=stale_after_sec):
        stale_hours = max(
            1, int((stale_after_sec + 3599) // 3600)
        )
        if source.last_attempt_at is None:
            message = (
                "创建后尚未尝试抓取，且当前没有进行中的任务。"
            )
        else:
            message = (
                f"距上次抓取尝试已超过约 {stale_hours} 小时，"
                "且当前没有进行中的任务。"
            )
        return "STALLED", "warning", message
    return None


def _source_sort_key(item: dict) -> tuple:
    severity = item["issue_severity"]
    issue_type = item["issue_type"]
    return (
        ISSUE_SEVERITY_RANK.get(severity, 2),
        ISSUE_TYPE_RANK.get(issue_type, 9),
        0 if item["consecutive_failures"] > 0 else 1,
        0 if item["active_job_status"] else 1,
        0 if item["status"] == "ACTIVE" else 1,
        (item["name"] or "").casefold(),
        item["source_id"],
    )


class IngestionStatusInput(BaseModel):
    domain_id: str | None = Field(
        None,
        description=(
            "只统计该领域的处理账本与已订阅信源；省略时返回全局状态。"
        ),
    )
    limit: int = Field(
        4,
        ge=1,
        le=20,
        description="最多返回的信源条数。",
    )
    problems_only: bool = Field(
        False,
        description=(
            "只返回需要关注的异常信源；正常信源与成功任务不再占用"
            "返回条数。"
        ),
    )


class IngestionStatusCapability(Capability):
    spec = CapabilitySpec(
        name="ingestion_status",
        description=(
            "读取采集信源、最近抓取任务与分域抽取账本的状态，用于回答"
            "“采集是否正常、为什么没有新内容、失败原因是什么”。只读，"
            "不修改信源、不触发抓取；不返回信源端点、适配器配置或密钥。"
            "省略 domain_id 时返回全局状态；problems_only=true 时只返回"
            "需要关注的异常信源与已耗尽的失败处理。"
        ),
        input_model=IngestionStatusInput,
        triggers=frozenset({"AGENT"}),
        effect="READ",
        timeout_sec=15,
    )

    async def run(
        self,
        ctx: CapabilityContext,
        payload: IngestionStatusInput,
    ) -> dict:
        return await self.snapshot(
            ctx.session_factory,
            domain_id=payload.domain_id,
            limit=payload.limit,
            problems_only=payload.problems_only,
            extraction_row_timeout_sec=(
                ctx.settings.extraction_row_timeout_sec
            ),
            failure_threshold=(
                ctx.settings.source_audit_failure_threshold
            ),
            empty_fetch_threshold=(
                ctx.settings.source_empty_fetch_alert_threshold
            ),
        )

    async def snapshot(
        self,
        session_factory,
        *,
        domain_id: str | None,
        limit: int,
        problems_only: bool = False,
        extraction_row_timeout_sec: float = 300.0,
        max_chars: int = RESULT_BUDGET_CHARS,
        failure_threshold: int = 3,
        empty_fetch_threshold: int = 3,
    ) -> dict:
        now = utcnow()
        async with session_factory() as session:
            domain = None
            if domain_id:
                domain = await session.get(
                    SeedDomain, domain_id
                )
                if domain is None:
                    return {
                        "found": False,
                        "scope": {
                            "domain_id": domain_id,
                            "domain_name": None,
                        },
                        "note": "领域不存在或已被删除。",
                    }

            if domain is not None:
                scoped_source_ids: list[str] | None = list(
                    (
                        await session.execute(
                            select(DomainSource.data_source_id)
                            .where(
                                DomainSource.domain_id
                                == domain.id
                            )
                            .order_by(
                                DomainSource.data_source_id
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
            else:
                scoped_source_ids = None

            if scoped_source_ids is None:
                sources = (
                    (
                        await session.execute(
                            select(DataSource).order_by(
                                DataSource.name, DataSource.id
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
            elif scoped_source_ids:
                sources = (
                    (
                        await session.execute(
                            select(DataSource)
                            .where(
                                DataSource.id.in_(
                                    scoped_source_ids
                                )
                            )
                            .order_by(
                                DataSource.name, DataSource.id
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
            else:
                sources = []

            source_ids = [source.id for source in sources]
            active_domain_counts: dict[str, int] = {}
            active_bound_since: dict[str, datetime] = {}
            active_jobs: dict[str, IngestionJob] = {}
            last_failed_job_at: dict[str, datetime] = {}
            if source_ids:
                active_domain_rows = (
                    await session.execute(
                        select(
                            DomainSource.data_source_id,
                            func.count(),
                            func.max(DomainSource.created_at),
                        )
                        .join(
                            SeedDomain,
                            SeedDomain.id
                            == DomainSource.domain_id,
                        )
                        .where(
                            DomainSource.data_source_id.in_(
                                source_ids
                            ),
                            SeedDomain.is_active.is_(True),
                        )
                        .group_by(DomainSource.data_source_id)
                    )
                ).all()
                active_domain_counts = {
                    data_source_id: int(count)
                    for data_source_id, count, _bound_since in (
                        active_domain_rows
                    )
                }
                active_bound_since = {
                    data_source_id: bound_since
                    for data_source_id, _count, bound_since in (
                        active_domain_rows
                    )
                    if bound_since is not None
                }
                active_job_rows = (
                    (
                        await session.execute(
                            select(IngestionJob)
                            .where(
                                IngestionJob.data_source_id.in_(
                                    source_ids
                                ),
                                IngestionJob.status.in_(
                                    ACTIVE_JOB_STATUSES
                                ),
                            )
                            .order_by(
                                IngestionJob.created_at.desc(),
                                IngestionJob.id.desc(),
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                for job in active_job_rows:
                    active_jobs.setdefault(
                        job.data_source_id, job
                    )
                failed_job_rows = (
                    await session.execute(
                        select(
                            IngestionJob.data_source_id,
                            func.max(IngestionJob.created_at),
                        )
                        .where(
                            IngestionJob.data_source_id.in_(
                                source_ids
                            ),
                            IngestionJob.status == "FAILED",
                        )
                        .group_by(IngestionJob.data_source_id)
                    )
                ).all()
                last_failed_job_at = {
                    data_source_id: failed_at
                    for data_source_id, failed_at in (
                        failed_job_rows
                    )
                }

            source_items = []
            for source in sources:
                active_domain_count = active_domain_counts.get(
                    source.id, 0
                )
                active_job = active_jobs.get(source.id)
                last_error = _clip(
                    source.last_error, MAX_ERROR_CHARS
                )[0]
                issue = _source_issue(
                    source,
                    active_domain_count=active_domain_count,
                    has_active_job=active_job is not None,
                    last_error=last_error,
                    now=now,
                    scheduled_since=active_bound_since.get(
                        source.id
                    ),
                    failure_threshold=failure_threshold,
                    empty_fetch_threshold=empty_fetch_threshold,
                )
                source_items.append(
                    {
                        "source_id": source.id,
                        "name": _clip(source.name, 120)[0],
                        "adapter_type": source.adapter_type,
                        "status": source.status,
                        "last_attempt_at": _iso(
                            source.last_attempt_at
                        ),
                        "last_fetched_at": _iso(
                            source.last_fetched_at
                        ),
                        "last_failed_job_at": _iso(
                            last_failed_job_at.get(source.id)
                        ),
                        "last_error": last_error,
                        "consecutive_failures": (
                            source.consecutive_failures
                        ),
                        "consecutive_empty_fetches": int(
                            source.consecutive_empty_fetches or 0
                        ),
                        "schedule_reason": _schedule_reason(
                            source, active_domain_count
                        ),
                        "active_job_status": (
                            active_job.status
                            if active_job is not None
                            else None
                        ),
                        "issue_type": issue[0] if issue else None,
                        "issue_severity": (
                            issue[1] if issue else None
                        ),
                        "issue_message": (
                            issue[2] if issue else None
                        ),
                    }
                )
            source_items.sort(key=_source_sort_key)
            issue_items = [
                item
                for item in source_items
                if item["issue_type"] is not None
            ]
            candidate_sources = (
                issue_items if problems_only else source_items
            )
            issues_truncated = len(issue_items) > limit
            sources_truncated = (
                len(candidate_sources) > limit
            )
            visible_sources = candidate_sources[:limit]

            recent_jobs = []
            if scoped_source_ids is None or scoped_source_ids:
                jobs_stmt = (
                    select(IngestionJob, DataSource.name)
                    .join(
                        DataSource,
                        DataSource.id
                        == IngestionJob.data_source_id,
                    )
                    .order_by(
                        IngestionJob.created_at.desc(),
                        IngestionJob.id.desc(),
                    )
                    .limit(RECENT_JOB_LIMIT)
                )
                if scoped_source_ids is not None:
                    jobs_stmt = jobs_stmt.where(
                        IngestionJob.data_source_id.in_(
                            scoped_source_ids
                        )
                    )
                recent_jobs = (
                    await session.execute(jobs_stmt)
                ).all()

            processing_stmt = (
                select(
                    SourceDomainProcessing.status,
                    func.count(),
                )
                .group_by(SourceDomainProcessing.status)
            )
            if domain is not None:
                processing_stmt = processing_stmt.where(
                    SourceDomainProcessing.domain_id == domain.id
                )
            processing_rows = (
                await session.execute(processing_stmt)
            ).all()

            failed_stmt = (
                select(
                    SourceDomainProcessing,
                    SeedDomain.name,
                    Source.title,
                )
                .join(
                    SeedDomain,
                    SeedDomain.id
                    == SourceDomainProcessing.domain_id,
                )
                .join(
                    Source,
                    Source.id
                    == SourceDomainProcessing.evidence_source_id,
                )
                .where(
                    SourceDomainProcessing.status == "FAILED"
                )
                .order_by(
                    SourceDomainProcessing.updated_at.desc(),
                    SourceDomainProcessing.evidence_source_id,
                )
                .limit(FAILED_PROCESSING_LIMIT)
            )
            if domain is not None:
                failed_stmt = failed_stmt.where(
                    SourceDomainProcessing.domain_id == domain.id
                )
            if problems_only:
                failed_stmt = failed_stmt.where(
                    SourceDomainProcessing.next_retry_at.is_(
                        None
                    )
                )
            failed_rows = (
                await session.execute(failed_stmt)
            ).all()

            stuck_running_after_sec = max(
                float(extraction_row_timeout_sec)
                + STUCK_RUNNING_BUFFER_SEC,
                STUCK_RUNNING_MIN_SEC,
            )
            stuck_stmt = (
                select(func.count())
                .select_from(SourceDomainProcessing)
                .where(
                    or_(
                        and_(
                            SourceDomainProcessing.status
                            == "PENDING",
                            SourceDomainProcessing.updated_at
                            < now - STUCK_PENDING_AFTER,
                        ),
                        and_(
                            SourceDomainProcessing.status
                            == "RUNNING",
                            SourceDomainProcessing.updated_at
                            < now
                            - timedelta(
                                seconds=stuck_running_after_sec
                            ),
                        ),
                    )
                )
            )
            if domain is not None:
                stuck_stmt = stuck_stmt.where(
                    SourceDomainProcessing.domain_id == domain.id
                )
            stuck_processing_count = int(
                await session.scalar(stuck_stmt) or 0
            )

            retrying_stmt = (
                select(func.count())
                .select_from(SourceDomainProcessing)
                .where(
                    SourceDomainProcessing.status == "FAILED",
                    SourceDomainProcessing.next_retry_at.is_not(
                        None
                    ),
                )
            )
            exhausted_stmt = (
                select(func.count())
                .select_from(SourceDomainProcessing)
                .where(
                    SourceDomainProcessing.status == "FAILED",
                    SourceDomainProcessing.next_retry_at.is_(
                        None
                    ),
                )
            )
            if domain is not None:
                retrying_stmt = retrying_stmt.where(
                    SourceDomainProcessing.domain_id == domain.id
                )
                exhausted_stmt = exhausted_stmt.where(
                    SourceDomainProcessing.domain_id == domain.id
                )
            retrying_processing_count = int(
                await session.scalar(retrying_stmt) or 0
            )
            exhausted_processing_count = int(
                await session.scalar(exhausted_stmt) or 0
            )

        processing_counts = _processing_counts(
            list(processing_rows)
        )
        active_source_count = sum(
            1 for source in sources if source.status == "ACTIVE"
        )
        problem_source_count = len(issue_items)
        failed_source_count = sum(
            1
            for item in issue_items
            if item["issue_type"] == "FETCH_FAILED"
        )
        stalled_source_count = sum(
            1
            for item in issue_items
            if item["issue_type"] == "STALLED"
        )
        empty_fetch_source_count = sum(
            1
            for item in issue_items
            if item["issue_type"] == "EMPTY_FETCH"
        )
        retrying_source_count = sum(
            1
            for item in source_items
            if item["issue_type"] is None
            and item["consecutive_failures"] > 0
            and item["schedule_reason"] == "SCHEDULED"
        )
        paused_with_error_count = sum(
            1
            for item in issue_items
            if item["issue_type"] == "PAUSED_WITH_ERROR"
        )
        failed_processing_count = (
            exhausted_processing_count
            if problems_only
            else processing_counts["FAILED"]
        )
        failed_processing_truncated = (
            failed_processing_count > len(failed_rows)
        )
        if not sources and not any(processing_counts.values()):
            note = "当前范围内没有采集信源或处理记录。"
        elif (
            problem_source_count > 0
            or failed_processing_count > 0
        ):
            note = "存在需要关注的采集或处理异常；错误信息为截断摘要。"
        elif stuck_processing_count > 0:
            note = "存在超时未完成的处理任务。"
        else:
            note = None

        result = {
            "found": True,
            "problems_only": problems_only,
            "scope": {
                "domain_id": domain.id if domain else None,
                "domain_name": domain.name if domain else None,
            },
            "summary": {
                "data_source_count": len(sources),
                "active_source_count": active_source_count,
                "paused_source_count": (
                    len(sources) - active_source_count
                ),
                "failing_source_count": sum(
                    1
                    for source in sources
                    if source.consecutive_failures > 0
                ),
                "problem_source_count": problem_source_count,
                "healthy_source_count": (
                    len(sources) - problem_source_count
                ),
                "failed_source_count": failed_source_count,
                "empty_fetch_source_count": (
                    empty_fetch_source_count
                ),
                "stalled_source_count": stalled_source_count,
                "retrying_source_count": retrying_source_count,
                "paused_with_error_count": (
                    paused_with_error_count
                ),
                "active_job_count": len(active_jobs),
                "processing_counts": processing_counts,
                "stuck_processing_count": stuck_processing_count,
                "retrying_processing_count": (
                    retrying_processing_count
                ),
                "exhausted_processing_count": (
                    exhausted_processing_count
                ),
            },
            "sources": visible_sources,
            "sources_truncated": sources_truncated,
            "issues_truncated": issues_truncated,
            "failed_processing_truncated": (
                failed_processing_truncated
            ),
            "recent_jobs": [
                {
                    "job_id": job.id,
                    "source_id": job.data_source_id,
                    "source_name": _clip(
                        source_name, 120
                    )[0],
                    "trigger_source": job.trigger_source,
                    "status": job.status,
                    "raw_item_count": job.raw_item_count,
                    "new_source_count": job.new_source_count,
                    "dispatched_count": job.dispatched_count,
                    "error_message": _clip(
                        job.error_message, MAX_ERROR_CHARS
                    )[0],
                    "created_at": _iso(job.created_at),
                    "started_at": _iso(job.started_at),
                    "finished_at": _iso(job.finished_at),
                }
                for job, source_name in recent_jobs
            ],
            "failed_processing": [
                {
                    "domain_id": processing.domain_id,
                    "domain_name": domain_name,
                    "source_id": (
                        processing.evidence_source_id
                    ),
                    "source_title": _clip(
                        source_title
                        or "（无标题来源）",
                        MAX_SOURCE_TITLE_CHARS,
                    )[0],
                    "attempts": processing.attempts,
                    "last_error": _clip(
                        processing.last_error, MAX_ERROR_CHARS
                    )[0],
                    "next_retry_at": _iso(
                        processing.next_retry_at
                    ),
                    "retryable": (
                        processing.next_retry_at is not None
                    ),
                    "updated_at": _iso(processing.updated_at),
                }
                for processing, domain_name, source_title in (
                    failed_rows
                )
            ],
            "note": note,
        }
        return _fit_budget(
            result,
            trim_order=(
                "recent_jobs",
                "failed_processing",
                "sources",
            ),
            flags={
                "sources": (
                    ("sources_truncated", "issues_truncated")
                    if issue_items
                    else ("sources_truncated",)
                ),
                "failed_processing": (
                    "failed_processing_truncated",
                ),
            },
            max_chars=max_chars,
        )
