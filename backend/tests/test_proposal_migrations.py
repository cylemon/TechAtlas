from __future__ import annotations

from pathlib import Path

import pytest

from app.db.models import (
    AtlasAction,
    AtlasSession,
    BackgroundJob,
    CandidateDomainPool,
    Entity,
    KnowledgeIntegration,
    Relation,
    SeedDomain,
)
from app.db.session import (
    create_engine,
    create_session_factory,
    init_models,
)
from app.normalization import normalize_name


async def _columns(engine, table: str) -> set[str]:
    async with engine.connect() as connection:
        result = await connection.exec_driver_sql(
            f"PRAGMA table_info({table})"
        )
        return {row[1] for row in result.fetchall()}


@pytest.mark.asyncio
async def test_proposal_schema_is_created(tmp_path: Path):
    engine = create_engine(tmp_path / "migrate.db")
    await init_models(engine)
    try:
        async with engine.connect() as connection:
            tables = {
                row[0]
                for row in (
                    await connection.exec_driver_sql(
                        "SELECT name FROM sqlite_master "
                        "WHERE type = 'table'"
                    )
                ).fetchall()
            }
        assert "proposal_judgments" in tables
        assert "knowledge_integrations" in tables
        assert "status" in await _columns(
            engine, "candidate_domain_pool"
        )
        assert "judgment_id" in await _columns(engine, "entities")
        assert "judgment_id" in await _columns(engine, "relations")
        assert "pending_item_id" in await _columns(
            engine, "background_jobs"
        )
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_retired_work_is_cancelled_and_integrations_backfilled(
    tmp_path: Path,
):
    engine = create_engine(tmp_path / "migrate2.db")
    await init_models(engine)
    factory = create_session_factory(engine)
    try:
        async with factory() as session:
            domain = SeedDomain(
                id="dom_migrate",
                name="RAG",
                normalized_name=normalize_name("RAG"),
                description="test",
                is_active=True,
            )
            session.add(domain)
            await session.flush()
            session.add(
                Entity(
                    id="ent_pending",
                    domain_id=domain.id,
                    name="Reranking",
                    normalized_name=normalize_name("Reranking"),
                    aliases_json="[]",
                    entity_type="TECHNIQUE",
                    status="PENDING_ADMISSION",
                )
            )
            session.add(
                Entity(
                    id="ent_pending_target",
                    domain_id=domain.id,
                    name="Retrieval",
                    normalized_name=normalize_name("Retrieval"),
                    aliases_json="[]",
                    entity_type="CONCEPT",
                    status="PENDING_ADMISSION",
                )
            )
            await session.flush()
            session.add(
                Relation(
                    id="rel_pending",
                    domain_id=domain.id,
                    source_entity_id="ent_pending",
                    target_entity_id="ent_pending_target",
                    relation_type="USES",
                    status="PENDING_ADMISSION",
                )
            )
            await session.flush()
            session.add(
                BackgroundJob(
                    id="job_curation",
                    job_type="DOMAIN_CURATION",
                    status="PENDING",
                    domain_id=domain.id,
                    trigger_source="MANUAL",
                )
            )
            conversation = AtlasSession(
                id="sess_migrate", title="migration"
            )
            session.add(conversation)
            await session.flush()
            session.add(
                AtlasAction(
                    id="act_intel",
                    session_id=conversation.id,
                    action_type="INTEL_SUBMISSION",
                    status="AWAITING_CONFIRMATION",
                )
            )
            await session.commit()

        await init_models(engine)

        async with factory() as session:
            job = await session.get(
                BackgroundJob, "job_curation"
            )
            action = await session.get(AtlasAction, "act_intel")
            integration = await session.get(
                KnowledgeIntegration, "ent_pending"
            )
            relation_integration = await session.get(
                KnowledgeIntegration, "rel_pending"
            )
            assert job is not None
            assert job.status == "CANCELLED"
            assert action is not None
            assert action.status == "CANCELLED"
            assert integration is not None
            assert integration.item_type == "ENTITY"
            assert integration.status == "NOT_STARTED"
            assert relation_integration is not None
            assert relation_integration.item_type == "RELATION"
            assert relation_integration.status == "NOT_STARTED"

        async with factory() as session:
            candidate = CandidateDomainPool(
                id="cand_legacy",
                candidate_name="Graph Retrieval",
                normalized_key=normalize_name(
                    "Graph Retrieval"
                ),
                origins_json='["CONVERSATION"]',
                status="",
            )
            session.add(candidate)
            await session.commit()

        await init_models(engine)
        async with factory() as session:
            saved = await session.get(
                CandidateDomainPool, "cand_legacy"
            )
            assert saved is not None
            assert saved.status == "PENDING_CONFIRMATION"
    finally:
        await engine.dispose()
