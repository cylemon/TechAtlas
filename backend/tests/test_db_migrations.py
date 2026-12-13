from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from sqlalchemy import select

from app.db.models import (
    Briefing,
    BriefingEntry,
    CandidateDomainPool,
    DataSource,
    Entity,
    Relation,
    SeedDomain,
    Source,
    SourceMention,
    SourceRejection,
    SystemConfig,
)
from app.db.session import (
    create_engine,
    create_session_factory,
    init_models,
)

LEGACY_SEED_DOMAINS_DDL = """
CREATE TABLE seed_domains (
    id VARCHAR NOT NULL,
    name VARCHAR NOT NULL,
    description TEXT,
    keywords_json TEXT NOT NULL,
    core_questions_json TEXT NOT NULL,
    filter_weight FLOAT NOT NULL,
    is_active BOOLEAN NOT NULL,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (name)
)
"""


LEGACY_LLM_MODELS_DDL = """
CREATE TABLE llm_models (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider_id VARCHAR NOT NULL,
    model_id VARCHAR NOT NULL,
    display_name VARCHAR NOT NULL,
    is_custom BOOLEAN NOT NULL DEFAULT 0,
    enabled BOOLEAN NOT NULL DEFAULT 1,
    is_selected BOOLEAN NOT NULL DEFAULT 0,
    sort_order INTEGER NOT NULL DEFAULT 0,
    deleted_at DATETIME,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL
)
"""


LEGACY_BRIEFING_DDL = """
CREATE TABLE briefings (
    id VARCHAR NOT NULL,
    domain_id VARCHAR NOT NULL,
    briefing_date DATE NOT NULL,
    period_start DATETIME NOT NULL,
    period_end DATETIME NOT NULL,
    title TEXT NOT NULL,
    content_json TEXT NOT NULL,
    generated_by_model VARCHAR,
    trigger_source VARCHAR NOT NULL DEFAULT 'SCHEDULER',
    created_at DATETIME NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (domain_id, briefing_date)
)
"""


LEGACY_CANDIDATE_DDL = """
CREATE TABLE candidate_domain_pool (
    id VARCHAR NOT NULL,
    candidate_name TEXT NOT NULL,
    normalized_key TEXT NOT NULL,
    embedding_json TEXT,
    embedding_model VARCHAR,
    embedding_dim INTEGER,
    cross_domain_scenario TEXT,
    recommendation_level VARCHAR NOT NULL,
    scout_confidence FLOAT,
    scout_rationale TEXT,
    supporting_source_count INTEGER NOT NULL,
    supporting_source_ids_json TEXT NOT NULL,
    promotion_status VARCHAR NOT NULL,
    promoted_domain_id VARCHAR,
    first_seen_at DATETIME NOT NULL,
    last_seen_at DATETIME NOT NULL,
    last_scouted_at DATETIME,
    PRIMARY KEY (id),
    UNIQUE (normalized_key)
)
"""


async def test_init_models_backfills_legacy_candidate_cards(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "legacy-candidates.db"
    connection = sqlite3.connect(db_path)
    try:
        connection.execute(LEGACY_CANDIDATE_DDL)
        connection.executemany(
            "INSERT INTO candidate_domain_pool ("
            "id, candidate_name, normalized_key, recommendation_level, "
            "supporting_source_count, supporting_source_ids_json, "
            "promotion_status, first_seen_at, last_seen_at"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                (
                    "cand_legacy",
                    "Knowledge Graph",
                    "knowledgegraph",
                    "HIGH",
                    1,
                    '["src_legacy"]',
                    "CANDIDATE",
                    "2026-01-01 00:00:00",
                    "2026-01-01 00:00:00",
                ),
                (
                    "cand_promoted",
                    "Graph Retrieval",
                    "graphretrieval",
                    "MEDIUM",
                    0,
                    "[]",
                    "PROMOTED",
                    "2026-01-01 00:00:00",
                    "2026-01-01 00:00:00",
                ),
            ),
        )
        connection.commit()
    finally:
        connection.close()

    engine = create_engine(db_path)
    try:
        await init_models(engine)
        session_factory = create_session_factory(engine)
        async with session_factory() as session:
            legacy = await session.get(
                CandidateDomainPool, "cand_legacy"
            )
            promoted = await session.get(
                CandidateDomainPool, "cand_promoted"
            )
            assert legacy is not None
            assert legacy.origins_json == '["SCOUT"]'
            assert legacy.status == "PENDING_CONFIRMATION"
            assert legacy.source_plan_status == "NOT_REQUESTED"
            assert legacy.source_need_json == "{}"
            assert legacy.origin_context_json == "{}"
            assert promoted is not None
            assert promoted.status == "PROMOTED"
            assert promoted.source_plan_status == "NOT_REQUESTED"

        async with engine.begin() as raw_connection:
            result = await raw_connection.exec_driver_sql(
                "PRAGMA table_info(candidate_domain_pool)"
            )
            columns = {row[1] for row in result.fetchall()}
        assert "curation_status" not in columns
        assert "promotion_status" not in columns
        assert "status" in columns
    finally:
        await engine.dispose()


async def test_init_models_backfills_legacy_briefing_entries(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "legacy-briefing.db"
    content = {
        "digest": [
            {
                "text": "旧版摘要",
                "domain_id": "dom_legacy",
                "evidence_count": 2,
            }
        ],
        "core_progress": {
            "title": "核心进展",
            "summary": "",
            "factuality": "VERIFIED",
            "items": [
                {
                    "text": "旧版事实条目",
                    "citation": "entity:ent_legacy",
                }
            ],
            "citations": ["entity:ent_legacy"],
        },
    }
    connection = sqlite3.connect(db_path)
    try:
        connection.execute(LEGACY_BRIEFING_DDL)
        connection.execute(
            "INSERT INTO briefings ("
            "id, domain_id, briefing_date, period_start, period_end, "
            "title, content_json, generated_by_model, trigger_source, "
            "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "brf_legacy",
                "dom_legacy",
                "2026-01-01",
                "2026-01-01 00:00:00",
                "2026-01-01 12:00:00",
                "旧版简报",
                json.dumps(content, ensure_ascii=False),
                "fake/old",
                "SCHEDULER",
                "2026-01-01 12:00:00",
            ),
        )
        connection.commit()
    finally:
        connection.close()

    engine = create_engine(db_path)
    try:
        await init_models(engine)
        session_factory = create_session_factory(engine)
        async with session_factory() as session:
            briefing = await session.get(Briefing, "brf_legacy")
            assert briefing is not None
            assert briefing.status == "CLOSED"
            assert briefing.closed_at is not None
            assert briefing.digest_json != "[]"
            entry = await session.scalar(
                select(BriefingEntry).where(
                    BriefingEntry.briefing_id == "brf_legacy"
                )
            )
            assert entry is not None
            assert entry.kind == "VERIFIED_FACT"
            assert entry.factuality == "VERIFIED"
            assert entry.text == "旧版事实条目"
            assert entry.dedupe_key.startswith("legacy:")
            assert json.loads(entry.payload_json)["legacy"] is True
    finally:
        await engine.dispose()


async def test_init_models_drops_legacy_filter_weight(
    tmp_path: Path,
) -> None:
    """Legacy DBs must not make every domain insert fail.

    Older builds created ``seed_domains.filter_weight`` as NOT NULL without
    a default. The ORM no longer maps the column, so inserts failed and were
    reported as a duplicate domain name.
    """
    db_path = tmp_path / "legacy.db"
    connection = sqlite3.connect(db_path)
    try:
        connection.execute(LEGACY_SEED_DOMAINS_DDL)
        connection.execute(
            "INSERT INTO seed_domains ("
            "id, name, description, keywords_json, "
            "core_questions_json, filter_weight, is_active, "
            "created_at, updated_at"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "dom_legacy",
                "旧领域",
                None,
                "[]",
                "[]",
                1.0,
                1,
                "2026-01-01 00:00:00",
                "2026-01-01 00:00:00",
            ),
        )
        connection.commit()
    finally:
        connection.close()

    engine = create_engine(db_path)
    try:
        await init_models(engine)

        async with engine.begin() as raw_connection:
            result = await raw_connection.exec_driver_sql(
                "PRAGMA table_info(seed_domains)"
            )
            columns = {row[1] for row in result.fetchall()}
        assert "filter_weight" not in columns
        assert {
            "aliases_json",
            "scope_includes_json",
            "scope_excludes_json",
            "creation_source",
            "charter_version",
            "onboarding_status",
        }.issubset(columns)

        session_factory = create_session_factory(engine)
        async with session_factory() as session:
            legacy = await session.get(SeedDomain, "dom_legacy")
            assert legacy is not None
            assert legacy.name == "旧领域"
            assert legacy.creation_source == "MIGRATION"
            assert legacy.charter_version == 1
            assert legacy.onboarding_status == "PENDING_SOURCES"
            assert legacy.aliases_json == "[]"

            session.add(
                SeedDomain(
                    id="dom_new",
                    name="AI Agent",
                    description=None,
                    keywords_json="[]",
                    core_questions_json="[]",
                    is_active=True,
                )
            )
            await session.commit()

            names = (
                (
                    await session.execute(
                        select(SeedDomain.name)
                    )
                )
                .scalars()
                .all()
            )
            assert set(names) == {"旧领域", "AI Agent"}
    finally:
        await engine.dispose()


async def test_init_models_retypes_inferred_root_edges(
    tmp_path: Path,
) -> None:
    """Historical bridge edges to the domain root become IN_DOMAIN.

    The root is a domain anchor, not a technical object. Older builds wrote
    APPLIES_TO/other technical types when connecting an orphan to it; those
    edges must be repaired without touching evidence-backed facts.
    """
    db_path = tmp_path / "legacy-root-relations.db"
    engine = create_engine(db_path)
    try:
        await init_models(engine)
        session_factory = create_session_factory(engine)
        async with session_factory() as session:
            session.add(
                SeedDomain(
                    id="dom_root_fix",
                    name="区块链",
                    normalized_name="区块链",
                )
            )
            await session.flush()
            session.add(
                Entity(
                    id="ent_root_fix",
                    domain_id="dom_root_fix",
                    name="区块链",
                    normalized_name="区块链",
                    entity_type="CONCEPT",
                    is_root=True,
                    is_orphan=False,
                    status="VERIFIED",
                )
            )
            session.add(
                Entity(
                    id="ent_antchain_fix",
                    domain_id="dom_root_fix",
                    name="蚂蚁链",
                    normalized_name="蚂蚁链",
                    entity_type="TOOL",
                    is_orphan=False,
                    status="VERIFIED",
                )
            )
            await session.flush()
            session.add(
                Relation(
                    id="rel_bad_root",
                    domain_id="dom_root_fix",
                    source_entity_id="ent_antchain_fix",
                    target_entity_id="ent_root_fix",
                    relation_type="APPLIES_TO",
                    is_inferred=True,
                    inference_rationale="旧推断：蚂蚁链应用于区块链。",
                    status="VERIFIED",
                )
            )
            session.add(
                Relation(
                    id="rel_fact_root",
                    domain_id="dom_root_fix",
                    source_entity_id="ent_antchain_fix",
                    target_entity_id="ent_root_fix",
                    relation_type="IS_A",
                    is_inferred=False,
                    status="VERIFIED",
                )
            )
            await session.commit()

        await init_models(engine)

        async with session_factory() as session:
            inferred = await session.get(Relation, "rel_bad_root")
            fact = await session.get(Relation, "rel_fact_root")
            assert inferred is not None
            assert inferred.relation_type == "IN_DOMAIN"
            assert inferred.is_custom is False
            assert inferred.custom_label is None
            assert "IN_DOMAIN" in (
                inferred.inference_rationale or ""
            )
            assert fact is not None
            assert fact.relation_type == "IS_A"
    finally:
        await engine.dispose()


async def test_init_models_backfills_embedding_model_kind(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "legacy-models.db"
    connection = sqlite3.connect(db_path)
    try:
        connection.execute(LEGACY_LLM_MODELS_DDL)
        connection.executemany(
            "INSERT INTO llm_models ("
            "provider_id, model_id, display_name, is_custom, enabled, "
            "is_selected, sort_order, created_at, updated_at"
            ") VALUES (?, ?, ?, 1, 1, ?, 0, ?, ?)",
            (
                (
                    "ollama",
                    "nomic-embed-text",
                    "nomic-embed-text",
                    1,
                    "2026-01-01 00:00:00",
                    "2026-01-01 00:00:00",
                ),
                (
                    "deepseek",
                    "deepseek-chat",
                    "deepseek-chat",
                    1,
                    "2026-01-01 00:00:00",
                    "2026-01-01 00:00:00",
                ),
            ),
        )
        connection.commit()
    finally:
        connection.close()

    engine = create_engine(db_path)
    try:
        await init_models(engine)
        async with engine.begin() as raw_connection:
            rows = (
                await raw_connection.exec_driver_sql(
                    "SELECT model_id, model_kind, is_selected "
                    "FROM llm_models ORDER BY model_id"
                )
            ).fetchall()
        assert rows == [
            ("deepseek-chat", "CHAT", 1),
            ("nomic-embed-text", "EMBEDDING", 0),
        ]
    finally:
        await engine.dispose()


LEGACY_COVERAGE_SEED_DDL = """
CREATE TABLE seed_domains (
    id VARCHAR NOT NULL,
    name VARCHAR NOT NULL,
    description TEXT,
    keywords_json TEXT NOT NULL,
    core_questions_json TEXT NOT NULL,
    filter_weight FLOAT NOT NULL,
    is_active BOOLEAN NOT NULL,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL,
    source_rejections_json TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (id),
    UNIQUE (name)
)
"""

LEGACY_COVERAGE_SOURCE_DDL = """
CREATE TABLE data_sources (
    id VARCHAR NOT NULL,
    name TEXT NOT NULL,
    adapter_type VARCHAR NOT NULL,
    endpoint_or_query TEXT NOT NULL,
    adapter_config_json TEXT NOT NULL,
    fetch_interval_sec INTEGER NOT NULL,
    status VARCHAR NOT NULL,
    last_attempt_at DATETIME,
    last_fetched_at DATETIME,
    last_error TEXT,
    consecutive_failures INTEGER NOT NULL,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL,
    PRIMARY KEY (id)
)
"""

LEGACY_COVERAGE_EVIDENCE_DDL = """
CREATE TABLE sources (
    id VARCHAR NOT NULL,
    channel_id VARCHAR,
    source_kind VARCHAR NOT NULL,
    external_id VARCHAR,
    title TEXT,
    url TEXT,
    published_at DATETIME,
    raw_content_hash VARCHAR NOT NULL,
    raw_excerpt TEXT,
    fetched_at DATETIME NOT NULL,
    PRIMARY KEY (id)
)
"""

LEGACY_COVERAGE_CANDIDATE_DDL = """
CREATE TABLE candidate_domain_pool (
    id VARCHAR NOT NULL,
    candidate_name TEXT NOT NULL,
    normalized_key TEXT NOT NULL,
    embedding_json TEXT,
    embedding_model VARCHAR,
    embedding_dim INTEGER,
    cross_domain_scenario TEXT,
    recommendation_level VARCHAR NOT NULL,
    scout_confidence FLOAT,
    scout_rationale TEXT,
    supporting_source_count INTEGER NOT NULL,
    supporting_source_ids_json TEXT NOT NULL,
    promotion_status VARCHAR NOT NULL,
    promoted_domain_id VARCHAR,
    first_seen_at DATETIME NOT NULL,
    last_seen_at DATETIME NOT NULL,
    last_scouted_at DATETIME,
    user_rejected_source_ids_json TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (id),
    UNIQUE (normalized_key)
)
"""


async def test_source_coverage_migration_backfills_categories_and_rejections(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "legacy-coverage.db"
    connection = sqlite3.connect(db_path)
    try:
        connection.execute(LEGACY_COVERAGE_SEED_DDL)
        connection.execute(LEGACY_COVERAGE_SOURCE_DDL)
        connection.execute(LEGACY_COVERAGE_EVIDENCE_DDL)
        connection.execute(LEGACY_COVERAGE_CANDIDATE_DDL)
        connection.execute(
            "INSERT INTO seed_domains ("
            "id, name, keywords_json, core_questions_json, "
            "filter_weight, is_active, created_at, updated_at, "
            "source_rejections_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "dom_legacy",
                "AI Agent",
                "[]",
                "[]",
                0,
                1,
                "2026-01-01 00:00:00",
                "2026-01-01 00:00:00",
                '["sug_old"]',
            ),
        )
        connection.execute(
            "INSERT INTO data_sources ("
            "id, name, adapter_type, endpoint_or_query, "
            "adapter_config_json, fetch_interval_sec, status, "
            "consecutive_failures, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "ds_legacy",
                "OpenAI News",
                "RSS_ATOM",
                "https://openai.com/news/rss.xml",
                "{}",
                21600,
                "ACTIVE",
                0,
                "2026-01-01 00:00:00",
                "2026-01-01 00:00:00",
            ),
        )
        connection.execute(
            "INSERT INTO sources ("
            "id, channel_id, source_kind, external_id, title, url, "
            "raw_content_hash, fetched_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "src_legacy",
                "ds_legacy",
                "GITHUB_TOPIC",
                "release-1",
                "v1.2.3",
                "https://github.com/acme/tool/releases/tag/v1.2.3",
                "hash-legacy",
                "2026-01-01 00:00:00",
            ),
        )
        connection.execute(
            "INSERT INTO candidate_domain_pool ("
            "id, candidate_name, normalized_key, recommendation_level, "
            "supporting_source_count, supporting_source_ids_json, "
            "promotion_status, first_seen_at, last_seen_at, "
            "user_rejected_source_ids_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "cand_legacy",
                "Graph Retrieval",
                "graphretrieval",
                "EXPLORATORY",
                0,
                "[]",
                "CANDIDATE",
                "2026-01-01 00:00:00",
                "2026-01-01 00:00:00",
                '["sug_candidate"]',
            ),
        )
        connection.commit()
    finally:
        connection.close()

    engine = create_engine(db_path)
    try:
        await init_models(engine)
        await init_models(engine)
        session_factory = create_session_factory(engine)
        async with session_factory() as session:
            source = await session.get(DataSource, "ds_legacy")
            assert source is not None
            assert source.source_category == "OFFICIAL"
            assert source.authority_tier == "PRIMARY"
            assert source.topics_json == "[]"

            domain = await session.get(SeedDomain, "dom_legacy")
            assert domain is not None
            assert domain.required_categories_json == (
                '["OFFICIAL","CODE","MEDIA","COMMUNITY"]'
            )

            evidence = await session.get(Source, "src_legacy")
            assert evidence is not None
            assert evidence.release_level == "PATCH"
            mention = await session.get(
                SourceMention, ("src_legacy", "ds_legacy")
            )
            assert mention is not None

            rejections = (
                await session.execute(select(SourceRejection))
            ).scalars().all()
            assert {
                (item.domain_id, item.candidate_id, item.source_key)
                for item in rejections
            } == {
                ("dom_legacy", None, "sug_old"),
                (None, "cand_legacy", "sug_candidate"),
            }
            marker = await session.get(
                SystemConfig, "source.rejections_migrated_v1"
            )
            assert marker is not None
            assert marker.config_value == "true"
    finally:
        await engine.dispose()
