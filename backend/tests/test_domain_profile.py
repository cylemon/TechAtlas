from __future__ import annotations

import json

from sqlalchemy import func, select

from app.db.models import BackgroundJob, SeedDomain
from app.workflows.domain_profile import DomainProfileService
from tests.helpers import create_domain_direct


class FakeProfileRouter:
    def __init__(
        self,
        output: dict | None = None,
        error: Exception | None = None,
    ) -> None:
        self.output = output
        self.error = error
        self.calls: list[dict] = []

    async def chat_with_tools(
        self,
        *,
        messages,
        tools,
        temperature=0.4,
        selection=None,
        model=None,
    ):
        self.calls.append(
            {
                "messages": messages,
                "temperature": temperature,
            }
        )
        if self.error is not None:
            raise self.error
        return {
            "content": json.dumps(
                self.output or {}, ensure_ascii=False
            ),
            "tool_calls": [],
            "finish_reason": "stop",
            "usage": None,
        }


def _profile_output() -> dict:
    return {
        "description": (
            "关注智能体系统的推理、规划、协同与工程化落地，"
            "覆盖单智能体能力边界与多智能体协作机制。"
        ),
        "keywords": [
            "AI Agent",
            "多智能体",
            "推理",
            "工具调用",
            "规划",
            "记忆",
        ],
        "core_questions": [
            "多智能体协同的主要瓶颈是什么？",
            "如何评估智能体的长期规划能力？",
            "工具调用应如何与推理过程结合？",
        ],
        "rationale": "根据领域名称与订阅信源生成。",
    }


def _service(app, router) -> DomainProfileService:
    return DomainProfileService(
        app.state.session_factory,
        router,
        app.state.settings,
        app.state.background_job_service,
    )


async def test_profile_job_writes_agent_owned_metadata(
    client, app
) -> None:
    domain = await create_domain_direct(
        app, name="AI Agent", enqueue_profile=True
    )
    job_id = domain["profile_job"]["job_id"]

    router = FakeProfileRouter(output=_profile_output())
    service = _service(app, router)
    status = await service.run_job(job_id)
    assert status == "COMPLETED"
    assert len(router.calls) == 1

    response = await client.get(
        f"/api/v1/domains/{domain['id']}"
    )
    assert response.status_code == 200, response.text
    updated = response.json()["data"]
    assert updated["description"] == _profile_output()["description"]
    assert updated["keywords"] == _profile_output()["keywords"]
    assert updated["core_questions"] == _profile_output()[
        "core_questions"
    ]
    assert updated["profile_job"]["status"] == "COMPLETED"

    async with app.state.session_factory() as session:
        job = await session.get(BackgroundJob, job_id)
        assert job is not None
        result = json.loads(job.result_json or "{}")
        assert result["keywords"] == _profile_output()["keywords"]


async def test_profile_job_failure_keeps_domain_unchanged(
    client, app
) -> None:
    domain = await create_domain_direct(
        app, name="具身智能", enqueue_profile=True
    )
    job_id = domain["profile_job"]["job_id"]

    service = _service(
        app, FakeProfileRouter(error=RuntimeError("模型不可用"))
    )
    status = await service.run_job(job_id)
    assert status == "FAILED"

    response = await client.get(
        f"/api/v1/domains/{domain['id']}"
    )
    unchanged = response.json()["data"]
    assert unchanged["description"] is None
    assert unchanged["keywords"] == []
    assert unchanged["core_questions"] == []
    assert unchanged["profile_job"]["status"] == "FAILED"
    assert "模型不可用" in (
        unchanged["profile_job"]["error_message"] or ""
    )

    # 失败任务可重试；成功后写入画像。
    retry = await client.post(
        f"/api/v1/background-jobs/{job_id}/retry"
    )
    assert retry.status_code == 200, retry.text
    service = _service(
        app, FakeProfileRouter(output=_profile_output())
    )
    assert await service.run_job(job_id) == "COMPLETED"


async def test_profile_job_rejects_degenerate_output(
    client, app
) -> None:
    domain = await create_domain_direct(
        app, name="Neuromorphic", enqueue_profile=True
    )
    job_id = domain["profile_job"]["job_id"]

    service = _service(
        app,
        FakeProfileRouter(
            output={
                "description": "过于单薄的描述。",
                "keywords": ["neuromorphic"],
                "core_questions": ["只有一个问题？"],
                "rationale": "",
            }
        ),
    )
    assert await service.run_job(job_id) == "FAILED"


async def test_enqueue_is_idempotent_while_active(
    client, app
) -> None:
    domain = await create_domain_direct(
        app, name="Knowledge Graph", enqueue_profile=True
    )
    service = _service(
        app, FakeProfileRouter(output=_profile_output())
    )

    queued = await service.enqueue(domain["id"])
    assert queued["job_id"] == domain["profile_job"]["job_id"]

    async with app.state.session_factory() as session:
        count = await session.scalar(
            select(func.count())
            .select_from(BackgroundJob)
            .where(
                BackgroundJob.domain_id == domain["id"],
                BackgroundJob.job_type == "DOMAIN_PROFILE",
            )
        )
    assert count == 1


async def test_backfill_queues_only_empty_domains_without_jobs(
    client, app
) -> None:
    async with app.state.session_factory() as session:
        session.add(
            SeedDomain(
                id="dom_profile_backfill",
                name="Backfill Domain",
                description=None,
                keywords_json="[]",
                core_questions_json="[]",
                is_active=True,
            )
        )
        session.add(
            SeedDomain(
                id="dom_profile_existing",
                name="Existing Profile",
                description="已有用户或历史画像。",
                keywords_json='["已有词"]',
                core_questions_json='["已有问题？"]',
                is_active=True,
            )
        )
        await session.commit()

    service = _service(
        app, FakeProfileRouter(output=_profile_output())
    )
    assert await service.backfill_missing() == 1
    assert await service.backfill_missing() == 0

    async with app.state.session_factory() as session:
        jobs = (
            (
                await session.execute(
                    select(BackgroundJob).where(
                        BackgroundJob.job_type
                        == "DOMAIN_PROFILE"
                    )
                )
            )
            .scalars()
            .all()
        )
    assert len(jobs) == 1
    assert jobs[0].domain_id == "dom_profile_backfill"
    assert jobs[0].status == "PENDING"
