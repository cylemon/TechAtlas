from __future__ import annotations

import json
import logging
import uuid
from pathlib import Path

from sqlalchemy import event
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.db.models import Base
from app.ingestion.release import parse_release_level
from app.normalization import normalize_name
from app.source_categories import (
    DEFAULT_REQUIRED_CATEGORIES,
    classify_source,
    default_authority_tier,
)

logger = logging.getLogger("techatlas.db")


def create_engine(db_path: Path | str) -> AsyncEngine:
    if str(db_path) != ":memory:":
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    db_str = db_path.as_posix() if isinstance(db_path, Path) else str(db_path)
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_str}",
        echo=False,
        pool_pre_ping=True,
    )

    @event.listens_for(engine.sync_engine, "connect")
    def _set_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()

    return engine


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


async def init_models(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
        await _migrate_seed_domain_schema(connection)
        await _migrate_seed_domain_normalized_name(connection)
        await _migrate_entity_root(connection)
        await _migrate_domain_source_baseline(connection)
        await _migrate_provider_model_selection(connection)
        await _migrate_provider_model_kind(connection)
        await _ensure_source_indexes(connection)
        await _migrate_review_status(connection)
        await _migrate_entity_normalized_name(connection)
        await _migrate_provenance_schema(connection)
        await _ensure_graph_indexes(connection)
        await _backfill_domain_roots(connection)
        await _migrate_inferred_root_membership(connection)
        await _migrate_source_retention(connection)
        await _migrate_domain_refresh(connection)
        await _migrate_domain_proposal_schema(connection)
        await _migrate_proposal_center_schema(connection)
        await _migrate_domain_color_schema(connection)
        await _migrate_briefing_incremental_schema(connection)
        await _migrate_legacy_execution_names(connection)
        await _drop_legacy_candidate_columns(connection)
        await _migrate_source_coverage_schema(connection)


async def _migrate_seed_domain_schema(
    connection: AsyncConnection,
) -> None:
    """Drop the retired ``filter_weight`` column from legacy databases.

    ``create_all`` never alters an existing table. Databases created by an
    earlier build still declare ``filter_weight FLOAT NOT NULL`` without a
    default, while the ORM no longer maps it: every domain insert failed with
    a NOT NULL IntegrityError that the service mislabeled as a duplicate name.
    """
    result = await connection.exec_driver_sql(
        "PRAGMA table_info(seed_domains)"
    )
    columns = {row[1] for row in result.fetchall()}
    if "filter_weight" not in columns:
        return
    await connection.exec_driver_sql(
        "ALTER TABLE seed_domains DROP COLUMN filter_weight"
    )
    logger.info("已移除 seed_domains 的废弃列 filter_weight。")


async def _migrate_review_status(connection: AsyncConnection) -> None:
    """Retire the removed human-review queue.

    Old builds could leave entities/relations in ``PENDING_REVIEW``. The new
    pipeline is binary: an uncertain item is rejected, so historical pending
    rows are marked ``REJECTED`` instead of being auto-admitted.
    """
    await connection.exec_driver_sql(
        "UPDATE entities SET status = 'REJECTED' "
        "WHERE status = 'PENDING_REVIEW'"
    )
    await connection.exec_driver_sql(
        "UPDATE relations SET status = 'REJECTED' "
        "WHERE status = 'PENDING_REVIEW'"
    )


async def _ensure_source_indexes(connection: AsyncConnection) -> None:
    """Bring existing ``sources`` indexes onto the dedupe schema."""
    await connection.exec_driver_sql(
        "DROP INDEX IF EXISTS idx_sources_kind_external"
    )
    await connection.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS idx_sources_url ON sources(url)"
    )
    await connection.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS idx_sources_channel "
        "ON sources(channel_id)"
    )
    unique_indexes = (
        ("CREATE UNIQUE INDEX IF NOT EXISTS idx_sources_kind_ext "
        "ON sources(source_kind, external_id) "
        "WHERE external_id IS NOT NULL"),
        ("CREATE UNIQUE INDEX IF NOT EXISTS idx_sources_kind_url "
        "ON sources(source_kind, url) "
        "WHERE external_id IS NULL AND url IS NOT NULL"),
        ("CREATE UNIQUE INDEX IF NOT EXISTS idx_sources_kind_hash "
        "ON sources(source_kind, raw_content_hash)"),
    )
    for statement in unique_indexes:
        try:
            await connection.exec_driver_sql(statement)
        except IntegrityError:
            # Legacy databases may already contain duplicates. Keep the app
            # usable; application-level dedupe still merges new writes.
            logger.warning(
                "跳过唯一索引创建：历史 sources 数据存在重复。"
            )


async def _migrate_entity_normalized_name(
    connection: AsyncConnection,
) -> None:
    """Add and backfill the entity dedupe key on legacy databases."""
    result = await connection.exec_driver_sql("PRAGMA table_info(entities)")
    columns = {row[1] for row in result.fetchall()}
    if "normalized_name" not in columns:
        await connection.exec_driver_sql(
            "ALTER TABLE entities "
            "ADD COLUMN normalized_name TEXT NOT NULL DEFAULT ''"
        )

    rows = (
        await connection.exec_driver_sql(
            "SELECT id, name FROM entities "
            "WHERE normalized_name IS NULL OR normalized_name = ''"
        )
    ).fetchall()
    for entity_id, name in rows:
        await connection.exec_driver_sql(
            "UPDATE entities SET normalized_name = ? WHERE id = ?",
            (normalize_name(name or ""), entity_id),
        )


async def _ensure_graph_indexes(connection: AsyncConnection) -> None:
    """Create graph uniqueness indexes that older databases lack.

    Historical duplicates can make the index creation fail; the application
    still merges by normalized key, so the warning is non-fatal.
    """
    statements = (
        ("CREATE UNIQUE INDEX IF NOT EXISTS idx_entities_domain_norm_name "
        "ON entities(domain_id, normalized_name)"),
        ("CREATE UNIQUE INDEX IF NOT EXISTS idx_relations_unique_edge "
        "ON relations(domain_id, source_entity_id, relation_type, "
        "target_entity_id, COALESCE(custom_label, ''))"),
    )
    for statement in statements:
        try:
            await connection.exec_driver_sql(statement)
        except IntegrityError:
            logger.warning(
                "跳过图谱唯一索引创建：历史数据存在重复。语句：%s",
                statement,
            )


async def _migrate_seed_domain_normalized_name(
    connection: AsyncConnection,
) -> None:
    """Add and backfill the seed-domain dedupe key."""
    result = await connection.exec_driver_sql(
        "PRAGMA table_info(seed_domains)"
    )
    columns = {row[1] for row in result.fetchall()}
    if "normalized_name" not in columns:
        await connection.exec_driver_sql(
            "ALTER TABLE seed_domains "
            "ADD COLUMN normalized_name TEXT NOT NULL DEFAULT ''"
        )

    rows = (
        await connection.exec_driver_sql(
            "SELECT id, name FROM seed_domains "
            "WHERE normalized_name IS NULL OR normalized_name = ''"
        )
    ).fetchall()
    for domain_id, name in rows:
        await connection.exec_driver_sql(
            "UPDATE seed_domains SET normalized_name = ? WHERE id = ?",
            (normalize_name(name or ""), domain_id),
        )

    try:
        await connection.exec_driver_sql(
            "CREATE UNIQUE INDEX IF NOT EXISTS "
            "idx_seed_domains_normalized_name "
            "ON seed_domains(normalized_name)"
        )
    except IntegrityError:
        # Existing databases may already contain duplicate names. The
        # application-level check still prevents new duplicates.
        logger.warning(
            "跳过领域归一化唯一索引创建：历史领域存在重复名称。"
        )


async def _migrate_entity_root(connection: AsyncConnection) -> None:
    """Add the domain-root marker to legacy entity tables."""
    result = await connection.exec_driver_sql("PRAGMA table_info(entities)")
    columns = {row[1] for row in result.fetchall()}
    if "is_root" not in columns:
        await connection.exec_driver_sql(
            "ALTER TABLE entities "
            "ADD COLUMN is_root BOOLEAN NOT NULL DEFAULT 0"
        )


async def _migrate_domain_source_baseline(
    connection: AsyncConnection,
) -> None:
    """Add the subscription baseline used to avoid historical backfill."""
    result = await connection.exec_driver_sql(
        "PRAGMA table_info(domain_sources)"
    )
    columns = {row[1] for row in result.fetchall()}
    if "baseline_completed_at" not in columns:
        await connection.exec_driver_sql(
            "ALTER TABLE domain_sources "
            "ADD COLUMN baseline_completed_at DATETIME"
        )
    await connection.exec_driver_sql(
        "UPDATE domain_sources SET baseline_completed_at = created_at "
        "WHERE baseline_completed_at IS NULL"
    )


async def _backfill_domain_roots(connection: AsyncConnection) -> None:
    """Ensure every existing domain has its anchor entity."""
    domains = (
        await connection.exec_driver_sql(
            "SELECT id, name, normalized_name FROM seed_domains"
        )
    ).fetchall()
    for domain_id, name, stored_key in domains:
        key = stored_key or normalize_name(name or "") or (
            " ".join((name or "").split()).casefold()
        )
        existing = (
            await connection.exec_driver_sql(
                "SELECT id FROM entities "
                "WHERE domain_id = ? AND normalized_name = ? LIMIT 1",
                (domain_id, key),
            )
        ).fetchone()
        if existing is not None:
            await connection.exec_driver_sql(
                "UPDATE entities SET is_root = 1, is_orphan = 0, "
                "is_inferred = 0, inference_rationale = NULL, "
                "proposed_by = 'SEED_ROOT', "
                "status = 'VERIFIED' WHERE id = ?",
                (existing[0],),
            )
            continue
        await connection.exec_driver_sql(
            "INSERT INTO entities ("
            "id, domain_id, name, normalized_name, aliases_json, "
            "entity_type, is_custom, is_inferred, is_orphan, is_root, "
            "proposed_by, confidence_score, status, created_at, updated_at"
            ") VALUES (?, ?, ?, ?, '[]', 'CONCEPT', 0, 0, 0, 1, "
            "'SEED_ROOT', 1.0, 'VERIFIED', CURRENT_TIMESTAMP, "
            "CURRENT_TIMESTAMP)",
            (
                f"ent_{uuid.uuid4().hex[:12]}",
                domain_id,
                name or domain_id,
                key,
            ),
        )


async def _migrate_inferred_root_membership(
    connection: AsyncConnection,
) -> None:
    """Retire technical relation types on AI-inferred domain-root edges.

    Early graph-bridge runs had no membership relation in the ontology, so
    they connected an orphan to the domain root with the closest technical
    type (typically ``APPLIES_TO``). The root is only a domain anchor; those
    edges express membership and are retyped to ``IN_DOMAIN``. Evidence-backed
    facts (``is_inferred = 0``) and user-confirmed graph edits
    (``confidence_score = 0.5``) are deliberately left untouched.
    """

    deleted = await connection.exec_driver_sql(
        "DELETE FROM relations "
        "WHERE is_inferred = 1 "
        "AND confidence_score = 0 "
        "AND relation_type != 'IN_DOMAIN' "
        "AND target_entity_id IN ("
        "SELECT id FROM entities WHERE is_root = 1"
        ") "
        "AND EXISTS ("
        "SELECT 1 FROM relations existing "
        "WHERE existing.domain_id = relations.domain_id "
        "AND existing.source_entity_id = relations.source_entity_id "
        "AND existing.target_entity_id = relations.target_entity_id "
        "AND existing.relation_type = 'IN_DOMAIN' "
        "AND COALESCE(existing.custom_label, '') = ''"
        ")"
    )
    updated = await connection.exec_driver_sql(
        "UPDATE OR IGNORE relations "
        "SET relation_type = 'IN_DOMAIN', "
        "is_custom = 0, "
        "custom_label = NULL, "
        "custom_definition = NULL, "
        "inference_rationale = CASE "
        "WHEN inference_rationale IS NULL "
        "OR inference_rationale = '' "
        "THEN '领域根节点连接统一记为 IN_DOMAIN（领域归属）。' "
        "ELSE inference_rationale || char(10) || "
        "'系统校正：领域根节点是领域锚点，推断连边统一记为 "
        "IN_DOMAIN（领域归属）。' END "
        "WHERE is_inferred = 1 "
        "AND confidence_score = 0 "
        "AND relation_type != 'IN_DOMAIN' "
        "AND target_entity_id IN ("
        "SELECT id FROM entities WHERE is_root = 1"
        ")"
    )
    # ``UPDATE OR IGNORE`` skips rows that would collide with an existing
    # IN_DOMAIN edge. A membership edge already exists for those pairs, so
    # the stale technical duplicate can be dropped safely.
    leftover = await connection.exec_driver_sql(
        "DELETE FROM relations "
        "WHERE is_inferred = 1 "
        "AND confidence_score = 0 "
        "AND relation_type != 'IN_DOMAIN' "
        "AND target_entity_id IN ("
        "SELECT id FROM entities WHERE is_root = 1"
        ")"
    )
    changed = sum(
        int(result.rowcount or 0)
        for result in (updated, deleted, leftover)
    )
    if changed:
        logger.info(
            "已将推断领域根节点连边改为 IN_DOMAIN：更新 %s 条，"
            "清理重复 %s 条。",
            updated.rowcount,
            int(deleted.rowcount or 0) + int(leftover.rowcount or 0),
        )


async def _migrate_provider_model_selection(
    connection: AsyncConnection,
) -> None:
    """Bring pre-checkbox databases onto the is_selected schema.

    Early builds stored a per-provider default in ``is_default``. The column
    is kept in old SQLite files (dropping it is not portable), so the former
    default selection is copied once into the new ``is_selected`` column.
    """
    result = await connection.exec_driver_sql("PRAGMA table_info(llm_models)")
    columns = {row[1] for row in result.fetchall()}
    if "is_selected" not in columns:
        await connection.exec_driver_sql(
            "ALTER TABLE llm_models "
            "ADD COLUMN is_selected BOOLEAN NOT NULL DEFAULT 0"
        )
        if "is_default" in columns:
            await connection.exec_driver_sql(
                "UPDATE llm_models SET is_selected = 1 "
                "WHERE is_default = 1 AND deleted_at IS NULL"
            )
    await connection.exec_driver_sql(
        "DROP INDEX IF EXISTS ux_llm_models_provider_default"
    )
    if "is_default" in columns:
        # SQLite keeps NOT NULL columns without a server default, which would
        # break inserts from the new model. Drop the retired column once the
        # index that referenced it is gone.
        await connection.exec_driver_sql(
            "ALTER TABLE llm_models DROP COLUMN is_default"
        )
    await connection.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS idx_llm_models_selected "
        "ON llm_models(is_selected, deleted_at)"
    )


async def _migrate_provider_model_kind(
    connection: AsyncConnection,
) -> None:
    """Add the chat/embedding用途 marker to ``llm_models``.

    Older databases only stored model ids. The backfill reuses the same
    naming conventions as ``classify_model_kind`` so embedding models that
    were imported manually become selectable for vector search, and drops any
    stale chat-selector checkbox from them.
    """
    result = await connection.exec_driver_sql("PRAGMA table_info(llm_models)")
    columns = {row[1] for row in result.fetchall()}
    if "model_kind" not in columns:
        await connection.exec_driver_sql(
            "ALTER TABLE llm_models "
            "ADD COLUMN model_kind VARCHAR NOT NULL DEFAULT 'CHAT'"
        )
        await connection.exec_driver_sql(
            "UPDATE llm_models SET model_kind = 'EMBEDDING' "
            "WHERE lower(model_id) LIKE '%embed%' "
            "OR lower(model_id) LIKE '%bge%' "
            "OR lower(model_id) LIKE '%nomic%' "
            "OR lower(model_id) LIKE '%mxbai%' "
            "OR lower(model_id) LIKE '%m3e%' "
            "OR lower(model_id) LIKE '%gte-%' "
            "OR lower(model_id) LIKE '%gte_%' "
            "OR lower(model_id) LIKE '%e5-%' "
            "OR lower(model_id) LIKE '%e5_%' "
            "OR lower(model_id) LIKE '%paraphrase%' "
            "OR lower(model_id) IN ('embo-01')"
        )
    await connection.exec_driver_sql(
        "UPDATE llm_models SET is_selected = 0 "
        "WHERE model_kind = 'EMBEDDING'"
    )


async def _migrate_source_retention(
    connection: AsyncConnection,
) -> None:
    """Add three-layer retention columns to legacy ``sources`` tables."""
    result = await connection.exec_driver_sql("PRAGMA table_info(sources)")
    columns = {row[1] for row in result.fetchall()}
    additions = (
        (
            "retention_state",
            ("ALTER TABLE sources ADD COLUMN retention_state "
            "TEXT NOT NULL DEFAULT 'ACTIVE'"),
        ),
        (
            "excerpt_purged_at",
            "ALTER TABLE sources ADD COLUMN excerpt_purged_at DATETIME",
        ),
        (
            "saved_by_user",
            ("ALTER TABLE sources ADD COLUMN saved_by_user "
            "BOOLEAN NOT NULL DEFAULT 0"),
        ),
    )
    for name, statement in additions:
        if name not in columns:
            await connection.exec_driver_sql(statement)
    await connection.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS idx_sources_retention "
        "ON sources(retention_state, saved_by_user)"
    )


async def _migrate_domain_refresh(
    connection: AsyncConnection,
) -> None:
    """Add the on-demand domain refresh scope and active-job guard.

    ``create_all`` does not alter existing tables, so an older database needs
    the new ``ingestion_jobs.refresh_domain_id`` column and the partial unique
    index that keeps at most one active refresh job per domain.
    """
    result = await connection.exec_driver_sql(
        "PRAGMA table_info(ingestion_jobs)"
    )
    columns = {row[1] for row in result.fetchall()}
    if "refresh_domain_id" not in columns:
        await connection.exec_driver_sql(
            "ALTER TABLE ingestion_jobs "
            "ADD COLUMN refresh_domain_id VARCHAR"
        )
    await connection.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS idx_ingestion_jobs_refresh_domain "
        "ON ingestion_jobs(refresh_domain_id, status)"
    )
    try:
        await connection.exec_driver_sql(
            "CREATE UNIQUE INDEX IF NOT EXISTS "
            "idx_background_jobs_active_refresh "
            "ON background_jobs(domain_id) "
            "WHERE job_type = 'DOMAIN_REFRESH' "
            "AND status IN ('PENDING', 'RUNNING')"
        )
    except IntegrityError:
        logger.warning(
            "跳过领域采集任务唯一索引创建：历史数据存在重复活动任务。"
        )


async def _add_columns(
    connection: AsyncConnection,
    table: str,
    additions: tuple[tuple[str, str], ...],
) -> set[str]:
    """Add missing columns to a legacy SQLite table.

    ``create_all`` never alters an existing table, so every additive schema
    change must be applied explicitly. The returned set contains the columns
    that were added by this run, which lets one-time backfills distinguish a
    fresh migration from a normal startup.
    """

    result = await connection.exec_driver_sql(
        f"PRAGMA table_info({table})"
    )
    existing = {row[1] for row in result.fetchall()}
    added: set[str] = set()
    for name, definition in additions:
        if name in existing:
            continue
        await connection.exec_driver_sql(
            f"ALTER TABLE {table} ADD COLUMN {name} {definition}"
        )
        added.add(name)
    return added


async def _migrate_domain_proposal_schema(
    connection: AsyncConnection,
) -> None:
    """Add the domain-proposal-center fields and backfill legacy rows.

    This migration is intentionally additive. It brings older databases onto
    the same schema as ``create_all`` without rebuilding tables, then fills
    the fields whose correct value depends on existing source bindings.
    """

    # Background source maintenance is a deterministic workflow, not an
    # Agent. Older databases store ``managed_by_agent``; rename it in place so
    # existing ownership flags survive the vocabulary change.
    columns = {
        row[1]
        for row in (
            await connection.exec_driver_sql(
                "PRAGMA table_info(data_sources)"
            )
        ).fetchall()
    }
    if "managed_by_agent" in columns and "auto_managed" not in columns:
        await connection.exec_driver_sql(
            "ALTER TABLE data_sources RENAME COLUMN "
            "managed_by_agent TO auto_managed"
        )
        logger.info(
            "已将 data_sources.managed_by_agent 重命名为 auto_managed。"
        )

    seed_added = await _add_columns(
        connection,
        "seed_domains",
        (
            ("aliases_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("scope_includes_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("scope_excludes_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("name_basis", "TEXT"),
            ("creation_source", "TEXT NOT NULL DEFAULT 'MIGRATION'"),
            ("created_from_candidate_id", "VARCHAR"),
            ("charter_version", "INTEGER NOT NULL DEFAULT 1"),
            ("onboarding_status", "TEXT NOT NULL DEFAULT 'READY'"),
            (
                "source_rejections_json",
                "TEXT NOT NULL DEFAULT '[]'",
            ),
        ),
    )

    await _add_columns(
        connection,
        "data_sources",
        (
            ("created_by", "TEXT NOT NULL DEFAULT 'USER'"),
            ("auto_managed", "BOOLEAN NOT NULL DEFAULT 0"),
            (
                "validation_status",
                "TEXT NOT NULL DEFAULT 'UNVERIFIED'",
            ),
            ("quality_score", "FLOAT"),
            ("last_validated_at", "DATETIME"),
            ("retired_at", "DATETIME"),
            ("retire_reason", "TEXT"),
            ("consecutive_empty_fetches", "INTEGER NOT NULL DEFAULT 0"),
        ),
    )

    await _add_columns(
        connection,
        "domain_sources",
        (
            ("bound_by", "TEXT NOT NULL DEFAULT 'USER'"),
            ("auto_managed", "BOOLEAN NOT NULL DEFAULT 0"),
            ("last_relevant_at", "DATETIME"),
            ("relevant_item_count", "INTEGER NOT NULL DEFAULT 0"),
            ("zero_relevance_streak", "INTEGER NOT NULL DEFAULT 0"),
            ("coverage_status", "TEXT NOT NULL DEFAULT 'PENDING'"),
        ),
    )

    await _add_columns(
        connection,
        "candidate_domain_pool",
        (
            ("origins_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("origin_session_id", "VARCHAR"),
            ("description", "TEXT"),
            ("aliases_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("scope_includes_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("scope_excludes_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("keywords_json", "TEXT NOT NULL DEFAULT '[]'"),
            (
                "core_questions_json",
                "TEXT NOT NULL DEFAULT '[]'",
            ),
            ("name_basis", "TEXT"),
            ("curator_rationale", "TEXT"),
            ("admission_json", "TEXT NOT NULL DEFAULT '{}'"),
            ("validation_json", "TEXT NOT NULL DEFAULT '{}'"),
            ("source_need_json", "TEXT NOT NULL DEFAULT '{}'"),
            ("source_plan_json", "TEXT NOT NULL DEFAULT '{}'"),
            (
                "source_plan_status",
                "TEXT NOT NULL DEFAULT 'NOT_REQUESTED'",
            ),
            ("origin_context_json", "TEXT NOT NULL DEFAULT '{}'"),
            (
                "user_rejected_source_ids_json",
                "TEXT NOT NULL DEFAULT '[]'",
            ),
            ("duplicate_domain_id", "VARCHAR"),
            ("duplicate_candidate_id", "VARCHAR"),
            ("charter_version", "INTEGER NOT NULL DEFAULT 1"),
            ("curated_at", "DATETIME"),
        ),
    )

    await _add_columns(
        connection,
        "background_jobs",
        (
            (
                "candidate_id",
                "VARCHAR REFERENCES candidate_domain_pool(id) "
                "ON DELETE CASCADE",
            ),
        ),
    )

    await connection.exec_driver_sql(
        "UPDATE data_sources SET created_by = 'WORKFLOW' "
        "WHERE created_by = 'AGENT'"
    )
    await connection.exec_driver_sql(
        "UPDATE domain_sources SET bound_by = 'WORKFLOW' "
        "WHERE bound_by = 'AGENT'"
    )
    await connection.exec_driver_sql(
        "UPDATE source_binding_events SET actor = 'WORKFLOW' "
        "WHERE actor = 'AGENT'"
    )
    await connection.exec_driver_sql(
        "UPDATE candidate_domain_pool SET source_plan_json = "
        "REPLACE(REPLACE(source_plan_json, "
        "'\"origin\": \"AGENT\"', '\"origin\": \"WORKFLOW\"'), "
        "'\"origin\":\"AGENT\"', '\"origin\":\"WORKFLOW\"') "
        "WHERE source_plan_json LIKE '%AGENT%'"
    )

    await connection.exec_driver_sql(
        "UPDATE candidate_domain_pool SET origins_json = '[\"SCOUT\"]' "
        "WHERE origins_json IS NULL OR origins_json = '' "
        "OR origins_json = '[]'"
    )
    await connection.exec_driver_sql(
        "UPDATE candidate_domain_pool "
        "SET source_plan_status = 'NOT_REQUESTED' "
        "WHERE source_plan_status IS NULL OR source_plan_status = ''"
    )

    if "onboarding_status" in seed_added:
        await connection.exec_driver_sql(
            "UPDATE seed_domains SET onboarding_status = CASE "
            "WHEN EXISTS ("
            "SELECT 1 FROM domain_sources ds "
            "JOIN data_sources s ON s.id = ds.data_source_id "
            "WHERE ds.domain_id = seed_domains.id "
            "AND s.status = 'ACTIVE' AND s.retired_at IS NULL"
            ") THEN 'READY' ELSE 'PENDING_SOURCES' END"
        )

    # Legacy candidates are re-curated when opened; pending curation jobs
    # must not be duplicated by the startup process.
    await connection.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS idx_seed_domains_onboarding "
        "ON seed_domains(onboarding_status, is_active)"
    )
    await connection.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS idx_datasources_managed "
        "ON data_sources(auto_managed, validation_status)"
    )
    await connection.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS idx_domain_sources_coverage "
        "ON domain_sources(domain_id, coverage_status)"
    )
    await connection.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS idx_candidate_pool_source_plan "
        "ON candidate_domain_pool(source_plan_status)"
    )
    await connection.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS idx_background_jobs_candidate "
        "ON background_jobs(candidate_id, job_type, created_at)"
    )
    await connection.exec_driver_sql(
        "DROP INDEX IF EXISTS idx_background_jobs_active_curation"
    )
    for index_name, column, job_type in (
        (
            "idx_background_jobs_active_source_discovery_candidate",
            "candidate_id",
            "SOURCE_DISCOVERY",
        ),
        (
            "idx_background_jobs_active_source_discovery_domain",
            "domain_id",
            "SOURCE_DISCOVERY",
        ),
        (
            "idx_background_jobs_active_source_audit_domain",
            "domain_id",
            "SOURCE_AUDIT",
        ),
    ):
        try:
            await connection.exec_driver_sql(
                f"CREATE UNIQUE INDEX IF NOT EXISTS {index_name} "
                f"ON background_jobs({column}) "
                f"WHERE job_type = '{job_type}' "
                f"AND {column} IS NOT NULL "
                "AND status IN ('PENDING', 'RUNNING')"
            )
        except IntegrityError:
            logger.warning(
                "跳过后台信源任务唯一索引创建：%s 存在重复活动任务。",
                index_name,
            )
    # The landscape review feature was removed. Drop its partial index and
    # close any jobs left behind by an older build.
    await connection.exec_driver_sql(
        "DROP INDEX IF EXISTS idx_background_jobs_active_landscape"
    )
    await connection.exec_driver_sql(
        "UPDATE background_jobs "
        "SET status = 'CANCELLED', finished_at = CURRENT_TIMESTAMP "
        "WHERE job_type = 'LANDSCAPE_REVIEW' "
        "AND status IN ('PENDING', 'RUNNING')"
    )
    await connection.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS idx_source_binding_events_domain "
        "ON source_binding_events(domain_id, created_at)"
    )
    await connection.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS idx_source_binding_events_candidate "
        "ON source_binding_events(candidate_id, created_at)"
    )


async def _migrate_proposal_center_schema(
    connection: AsyncConnection,
) -> None:
    """Add the unified proposal-center tables and lifecycle columns.

    ``create_all`` creates ``proposal_judgments`` and
    ``knowledge_integrations`` on fresh databases. Existing databases need the
    additive columns, a one-time candidate status backfill, cancellation of
    retired curation/intel work, and integration placeholders for knowledge
    items already waiting for admission.
    """

    candidate_added = await _add_columns(
        connection,
        "candidate_domain_pool",
        (
            (
                "status",
                "TEXT NOT NULL DEFAULT 'PENDING_CONFIRMATION'",
            ),
            ("judgment_id", "VARCHAR"),
        ),
    )
    await _add_columns(
        connection,
        "entities",
        (("judgment_id", "VARCHAR"),),
    )
    await _add_columns(
        connection,
        "relations",
        (("judgment_id", "VARCHAR"),),
    )
    await _add_columns(
        connection,
        "background_jobs",
        (("pending_item_id", "VARCHAR"),),
    )
    await _add_columns(
        connection,
        "atlas_messages",
        (("metadata_json", "TEXT NOT NULL DEFAULT '{}'"),),
    )

    if "status" in candidate_added:
        legacy_columns = {
            row[1]
            for row in (
                await connection.exec_driver_sql(
                    "PRAGMA table_info(candidate_domain_pool)"
                )
            ).fetchall()
        }
        if "promotion_status" in legacy_columns:
            await connection.exec_driver_sql(
                "UPDATE candidate_domain_pool SET status = CASE "
                "WHEN promotion_status = 'PROMOTED' THEN 'PROMOTED' "
                "ELSE 'PENDING_CONFIRMATION' END"
            )
            if "curation_status" in legacy_columns:
                where_clause = (
                    "promotion_status = 'CANDIDATE' "
                    "AND COALESCE(curation_status, '') != 'READY'"
                )
            else:
                where_clause = "promotion_status = 'CANDIDATE'"
            rows = (
                await connection.exec_driver_sql(
                    "SELECT id, validation_json "
                    "FROM candidate_domain_pool "
                    f"WHERE {where_clause}"
                )
            ).fetchall()
        else:
            rows = []
        for candidate_id, raw_validation in rows:
            try:
                validation = json.loads(raw_validation or "{}")
            except (TypeError, ValueError):
                validation = {}
            if not isinstance(validation, dict):
                validation = {}
            validation["needs_rejudge"] = True
            await connection.exec_driver_sql(
                "UPDATE candidate_domain_pool "
                "SET validation_json = ? WHERE id = ?",
                (
                    json.dumps(validation, ensure_ascii=False),
                    candidate_id,
                ),
            )

    await connection.exec_driver_sql(
        "UPDATE candidate_domain_pool "
        "SET status = 'PENDING_CONFIRMATION' "
        "WHERE status IS NULL OR status = ''"
    )

    # The curation state machine and the standalone intel route are retired.
    # Keeping their queued work would leave cards that no current code can
    # advance, so close them explicitly.
    await connection.exec_driver_sql(
        "UPDATE background_jobs SET status = 'CANCELLED', "
        "finished_at = COALESCE(finished_at, CURRENT_TIMESTAMP), "
        "error_message = COALESCE("
        "error_message, '领域策展已并入统一提案判断，旧任务已取消。') "
        "WHERE job_type = 'DOMAIN_CURATION' "
        "AND status IN ('PENDING', 'RUNNING')"
    )
    await connection.exec_driver_sql(
        "UPDATE atlas_actions SET status = 'CANCELLED', "
        "error_message = COALESCE("
        "error_message, '情报投喂已并入知识提案，旧动作已取消。') "
        "WHERE action_type = 'INTEL_SUBMISSION' "
        "AND status = 'AWAITING_CONFIRMATION'"
    )

    # Existing PENDING_ADMISSION rows were produced before the integration
    # preview existed. Give each a placeholder so the Phase-3 scheduler can
    # pick it up without re-admitting the item.
    await connection.exec_driver_sql(
        "INSERT OR IGNORE INTO knowledge_integrations ("
        "item_id, item_type, domain_id, judgment_id, status, "
        "preview_json, attempts, created_at, updated_at"
        ") SELECT id, 'ENTITY', domain_id, judgment_id, "
        "'NOT_STARTED', '{}', 0, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP "
        "FROM entities WHERE status = 'PENDING_ADMISSION'"
    )
    await connection.exec_driver_sql(
        "INSERT OR IGNORE INTO knowledge_integrations ("
        "item_id, item_type, domain_id, judgment_id, status, "
        "preview_json, attempts, created_at, updated_at"
        ") SELECT id, 'RELATION', domain_id, judgment_id, "
        "'NOT_STARTED', '{}', 0, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP "
        "FROM relations WHERE status = 'PENDING_ADMISSION'"
    )

    statements = (
        "CREATE INDEX IF NOT EXISTS idx_candidate_pool_lifecycle "
        "ON candidate_domain_pool(status)",
        "CREATE INDEX IF NOT EXISTS idx_entities_judgment "
        "ON entities(judgment_id)",
        "CREATE INDEX IF NOT EXISTS idx_relations_judgment "
        "ON relations(judgment_id)",
        "CREATE INDEX IF NOT EXISTS idx_background_jobs_pending_item "
        "ON background_jobs(pending_item_id, job_type, created_at)",
        "CREATE INDEX IF NOT EXISTS idx_proposal_judgments_key "
        "ON proposal_judgments(proposal_kind, normalized_key)",
        "CREATE INDEX IF NOT EXISTS idx_proposal_judgments_status "
        "ON proposal_judgments(status)",
        "CREATE INDEX IF NOT EXISTS idx_proposal_judgments_session "
        "ON proposal_judgments(origin_session_id, created_at)",
        "CREATE INDEX IF NOT EXISTS idx_proposal_judgments_pending "
        "ON proposal_judgments(pending_item_id)",
        "CREATE INDEX IF NOT EXISTS idx_proposal_judgments_pending_status "
        "ON proposal_judgments(pending_item_id, status)",
        "CREATE INDEX IF NOT EXISTS idx_proposal_judgments_created "
        "ON proposal_judgments(created_at)",
        "CREATE INDEX IF NOT EXISTS idx_knowledge_integrations_status "
        "ON knowledge_integrations(status)",
        "CREATE INDEX IF NOT EXISTS idx_knowledge_integrations_domain_status "
        "ON knowledge_integrations(domain_id, status)",
        "CREATE INDEX IF NOT EXISTS idx_knowledge_integrations_judgment "
        "ON knowledge_integrations(judgment_id)",
    )
    for statement in statements:
        await connection.exec_driver_sql(statement)

    partial_indexes = (
        (
            "idx_background_jobs_active_integration",
            "CREATE UNIQUE INDEX IF NOT EXISTS "
            "idx_background_jobs_active_integration "
            "ON background_jobs(pending_item_id) "
            "WHERE job_type = 'KNOWLEDGE_INTEGRATION' "
            "AND pending_item_id IS NOT NULL "
            "AND status IN ('PENDING', 'RUNNING')",
        ),
        (
            "idx_background_jobs_active_proposal_judgment",
            "CREATE UNIQUE INDEX IF NOT EXISTS "
            "idx_background_jobs_active_proposal_judgment "
            "ON background_jobs(candidate_id) "
            "WHERE job_type = 'PROPOSAL_JUDGMENT' "
            "AND candidate_id IS NOT NULL "
            "AND status IN ('PENDING', 'RUNNING')",
        ),
    )
    for index_name, statement in partial_indexes:
        try:
            await connection.exec_driver_sql(statement)
        except IntegrityError:
            logger.warning(
                "跳过提案中心唯一索引创建：%s 存在重复活动任务。",
                index_name,
            )


async def _drop_legacy_candidate_columns(
    connection: AsyncConnection,
) -> None:
    """Drop the retired curation/promotion vocabulary from candidate cards.

    The lifecycle now lives only in ``status``. Earlier migrations read the
    legacy columns to backfill it; once the backfill is done the columns and
    their indexes are removed so new code cannot depend on them again.
    """

    columns = {
        row[1]
        for row in (
            await connection.exec_driver_sql(
                "PRAGMA table_info(candidate_domain_pool)"
            )
        ).fetchall()
    }
    legacy = {
        name
        for name in ("curation_status", "promotion_status")
        if name in columns
    }
    if not legacy:
        return
    for index_name in (
        "idx_candidate_pool_status",
        "idx_candidate_pool_curation",
    ):
        await connection.exec_driver_sql(
            f"DROP INDEX IF EXISTS {index_name}"
        )
    dropped: list[str] = []
    for column in ("curation_status", "promotion_status"):
        if column not in legacy:
            continue
        try:
            await connection.exec_driver_sql(
                f"ALTER TABLE candidate_domain_pool "
                f"DROP COLUMN {column}"
            )
            dropped.append(column)
        except OperationalError:
            logger.warning(
                "当前 SQLite 不支持删除候选列 %s，已保留为只读。",
                column,
            )
    if dropped:
        logger.info(
            "已移除 candidate_domain_pool 的废弃列：%s。",
            ", ".join(dropped),
        )


async def _migrate_provenance_schema(
    connection: AsyncConnection,
) -> None:
    """Add proposal provenance and inferred-edge supersede markers.

    ``is_inferred`` describes evidence status, not who proposed the node or
    relation. The new ``proposed_by`` column drives the UI distinction between
    user-proposed nodes (no AI badge) and AI-generated completion nodes.
    """
    entity_rows = await connection.exec_driver_sql(
        "PRAGMA table_info(entities)"
    )
    entity_columns = {row[1] for row in entity_rows.fetchall()}
    if "proposed_by" not in entity_columns:
        await connection.exec_driver_sql(
            "ALTER TABLE entities ADD COLUMN proposed_by "
            "TEXT NOT NULL DEFAULT 'MIGRATION'"
        )

    relation_rows = await connection.exec_driver_sql(
        "PRAGMA table_info(relations)"
    )
    relation_columns = {row[1] for row in relation_rows.fetchall()}
    relation_additions = (
        (
            "proposed_by",
            "ALTER TABLE relations ADD COLUMN proposed_by "
            "TEXT NOT NULL DEFAULT 'MIGRATION'",
        ),
        (
            "superseded_by_relation_id",
            "ALTER TABLE relations ADD COLUMN "
            "superseded_by_relation_id TEXT",
        ),
        (
            "superseded_at",
            "ALTER TABLE relations ADD COLUMN superseded_at DATETIME",
        ),
    )
    for name, statement in relation_additions:
        if name not in relation_columns:
            await connection.exec_driver_sql(statement)

    # Backfill only untouched legacy rows; explicit values written by the
    # current code must survive every startup.
    await connection.exec_driver_sql(
        "UPDATE entities SET proposed_by = 'SEED_ROOT' "
        "WHERE proposed_by = 'MIGRATION' AND is_root = 1"
    )
    await connection.exec_driver_sql(
        "UPDATE entities SET proposed_by = 'USER_DIALOGUE' "
        "WHERE proposed_by = 'MIGRATION' "
        "AND inference_rationale LIKE 'Atlas 图谱编辑%'"
    )
    await connection.exec_driver_sql(
        "UPDATE entities SET proposed_by = 'EXTRACTION' "
        "WHERE proposed_by = 'MIGRATION' AND is_inferred = 0 "
        "AND id IN (SELECT target_id FROM evidence_links "
        "WHERE target_type = 'ENTITY')"
    )
    await connection.exec_driver_sql(
        "UPDATE entities SET proposed_by = 'ATLAS_AI' "
        "WHERE proposed_by = 'MIGRATION' AND is_inferred = 1"
    )

    await connection.exec_driver_sql(
        "UPDATE relations SET proposed_by = 'USER_DIALOGUE' "
        "WHERE proposed_by = 'MIGRATION' "
        "AND inference_rationale LIKE 'Atlas 图谱编辑%'"
    )
    await connection.exec_driver_sql(
        "UPDATE relations SET proposed_by = 'EXTRACTION' "
        "WHERE proposed_by = 'MIGRATION' AND is_inferred = 0 "
        "AND id IN (SELECT target_id FROM evidence_links "
        "WHERE target_type = 'RELATION')"
    )
    await connection.exec_driver_sql(
        "UPDATE relations SET proposed_by = 'ATLAS_AI' "
        "WHERE proposed_by = 'MIGRATION' AND is_inferred = 1"
    )


async def _migrate_domain_color_schema(
    connection: AsyncConnection,
) -> None:
    """Add and backfill stable domain accent colors.

    Candidate cards receive a color before promotion; a seed domain created
    from a candidate copies that color so the domain switcher dot and briefing
    bars keep the same identity across promotion.
    """

    await _add_columns(
        connection,
        "seed_domains",
        (("accent_color", "TEXT"),),
    )
    await _add_columns(
        connection,
        "candidate_domain_pool",
        (("accent_color", "TEXT"),),
    )

    from app.services.domain_colors import DOMAIN_COLOR_PALETTE

    palette = list(DOMAIN_COLOR_PALETTE)
    candidate_rows = (
        await connection.exec_driver_sql(
            "SELECT id, accent_color FROM candidate_domain_pool "
            "ORDER BY first_seen_at, id"
        )
    ).fetchall()
    seed_rows = (
        await connection.exec_driver_sql(
            "SELECT id, accent_color, created_from_candidate_id "
            "FROM seed_domains ORDER BY created_at, id"
        )
    ).fetchall()

    used: set[str] = set()
    for _, color in candidate_rows:
        if isinstance(color, str) and color.strip():
            used.add(color.strip().upper())
    for _, color, _ in seed_rows:
        if isinstance(color, str) and color.strip():
            used.add(color.strip().upper())

    cursor = 0

    def choose_color() -> str:
        nonlocal cursor
        for _ in range(len(palette)):
            color = palette[cursor % len(palette)]
            cursor += 1
            if color not in used:
                used.add(color)
                return color
        # More domains than palette entries: reuse the least disruptive
        # option instead of leaving the row without a color.
        color = palette[cursor % len(palette)]
        cursor += 1
        used.add(color)
        return color

    candidate_colors: dict[str, str] = {}
    for candidate_id, color in candidate_rows:
        normalized = (
            color.strip().upper()
            if isinstance(color, str) and color.strip()
            else None
        )
        if normalized:
            candidate_colors[candidate_id] = normalized
            continue
        assigned = choose_color()
        candidate_colors[candidate_id] = assigned
        await connection.exec_driver_sql(
            "UPDATE candidate_domain_pool SET accent_color = ? "
            "WHERE id = ?",
            (assigned, candidate_id),
        )

    for domain_id, color, candidate_id in seed_rows:
        if isinstance(color, str) and color.strip():
            continue
        assigned = candidate_colors.get(candidate_id or "")
        if not assigned:
            assigned = choose_color()
        await connection.exec_driver_sql(
            "UPDATE seed_domains SET accent_color = ? WHERE id = ?",
            (assigned, domain_id),
        )


async def _migrate_briefing_incremental_schema(
    connection: AsyncConnection,
) -> None:
    """Add the incremental briefing columns and backfill legacy snapshots.

    New databases get ``briefing_entries`` from ``create_all``. Existing
    databases need the additive columns plus a one-time conversion of the old
    ``content_json`` snapshot into edition-level fields and entries.
    """

    await _add_columns(
        connection,
        "briefings",
        (
            ("status", "TEXT NOT NULL DEFAULT 'CLOSED'"),
            ("digest_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("digest_updated_at", "DATETIME"),
            ("citation_index_json", "TEXT NOT NULL DEFAULT '{}'"),
            ("meta_json", "TEXT NOT NULL DEFAULT '{}'"),
            ("optional_commentary_json", "TEXT"),
            ("opened_by", "TEXT NOT NULL DEFAULT 'SCHEDULER'"),
            ("opened_at", "DATETIME"),
            ("closed_at", "DATETIME"),
            ("updated_at", "DATETIME"),
        ),
    )

    await connection.exec_driver_sql(
        "UPDATE briefings SET status = 'CLOSED' "
        "WHERE status IS NULL OR status = ''"
    )
    await connection.exec_driver_sql(
        "UPDATE briefings SET opened_at = created_at "
        "WHERE opened_at IS NULL"
    )
    await connection.exec_driver_sql(
        "UPDATE briefings SET closed_at = created_at "
        "WHERE closed_at IS NULL AND status = 'CLOSED'"
    )
    await connection.exec_driver_sql(
        "UPDATE briefings SET updated_at = created_at "
        "WHERE updated_at IS NULL"
    )
    await connection.exec_driver_sql(
        "UPDATE briefings SET opened_by = 'MANUAL' "
        "WHERE opened_by = 'SCHEDULER' AND trigger_source = 'MANUAL'"
    )

    # Legacy generation jobs are no longer drained by any runner. Closing
    # them keeps the background-job surface truthful after the cutover.
    await connection.exec_driver_sql(
        "UPDATE background_jobs SET status = 'CANCELLED', "
        "error_message = '简报已改为增量模式，旧生成任务已取消。', "
        "finished_at = COALESCE(finished_at, CURRENT_TIMESTAMP) "
        "WHERE job_type = 'BRIEFING_GENERATION' "
        "AND status IN ('PENDING', 'RUNNING')"
    )

    rows = (
        await connection.exec_driver_sql(
            "SELECT id, content_json, generated_by_model, created_at, "
            "period_end, status, digest_json, citation_index_json, "
            "meta_json, optional_commentary_json "
            "FROM briefings"
        )
    ).fetchall()

    for (
        briefing_id,
        raw_content,
        generated_by_model,
        created_at,
        period_end,
        status,
        digest_json,
        citation_index_json,
        meta_json,
        optional_commentary_json,
    ) in rows:
        content = _json_object(raw_content)
        if not content:
            continue
        if content.get("digest") and digest_json in (None, "", "[]"):
            await connection.exec_driver_sql(
                "UPDATE briefings SET digest_json = ?, "
                "digest_updated_at = COALESCE(digest_updated_at, ?) "
                "WHERE id = ?",
                (
                    json.dumps(
                        content.get("digest"), ensure_ascii=False
                    ),
                    created_at,
                    briefing_id,
                ),
            )
        if content.get("citation_index") and citation_index_json in (
            None,
            "",
            "{}",
        ):
            await connection.exec_driver_sql(
                "UPDATE briefings SET citation_index_json = ? "
                "WHERE id = ?",
                (
                    json.dumps(
                        content.get("citation_index"),
                        ensure_ascii=False,
                    ),
                    briefing_id,
                ),
            )
        if content.get("meta") and meta_json in (None, "", "{}"):
            await connection.exec_driver_sql(
                "UPDATE briefings SET meta_json = ? WHERE id = ?",
                (
                    json.dumps(
                        content.get("meta"), ensure_ascii=False
                    ),
                    briefing_id,
                ),
            )
        if (
            isinstance(content.get("optional_commentary"), dict)
            and optional_commentary_json in (None, "")
        ):
            await connection.exec_driver_sql(
                "UPDATE briefings SET optional_commentary_json = ? "
                "WHERE id = ?",
                (
                    json.dumps(
                        content.get("optional_commentary"),
                        ensure_ascii=False,
                    ),
                    briefing_id,
                ),
            )

        existing = await connection.exec_driver_sql(
            "SELECT COUNT(*) FROM briefing_entries WHERE briefing_id = ?",
            (briefing_id,),
        )
        if int(existing.scalar_one() or 0) > 0:
            continue

        seq = 0
        for section_key in (
            "core_progress",
            "cross_domain",
            "automation_changes",
            "islands_inferred",
        ):
            section = content.get(section_key)
            if not isinstance(section, dict):
                continue
            items = section.get("items")
            if not isinstance(items, list):
                continue
            for item in items:
                if not isinstance(item, dict):
                    continue
                text = " ".join(
                    str(item.get("text") or "").split()
                ).strip()
                if not text:
                    continue
                citation = item.get("citation")
                citation = (
                    str(citation) if citation is not None else None
                )
                kind, factuality = _legacy_section_kind(
                    section_key, citation
                )
                target_type, target_id = _citation_target(citation)
                seq += 1
                await connection.exec_driver_sql(
                    "INSERT INTO briefing_entries ("
                    "id, briefing_id, seq, kind, factuality, title, "
                    "text, citation, target_type, target_id, "
                    "occurred_at, created_at, generated_by_model, "
                    "dedupe_key, status, superseded_by_id, payload_json"
                    ") VALUES (?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, "
                    "?, ?, 'ACTIVE', NULL, ?)",
                    (
                        f"ben_{uuid.uuid4().hex[:12]}",
                        briefing_id,
                        seq,
                        kind,
                        factuality,
                        text[:800],
                        citation,
                        target_type,
                        target_id,
                        created_at or period_end,
                        created_at,
                        generated_by_model,
                        f"legacy:{briefing_id}:{seq}",
                        json.dumps(
                            {
                                "legacy": True,
                                "section": section_key,
                            },
                            ensure_ascii=False,
                        ),
                    ),
                )
        if seq:
            await connection.exec_driver_sql(
                "UPDATE briefings SET digest_json = ? "
                "WHERE id = ? AND digest_json = '[]'",
                (
                    json.dumps(
                        _legacy_digest(content, briefing_id),
                        ensure_ascii=False,
                    ),
                    briefing_id,
                ),
            )


def _json_object(value: object) -> dict:
    if not isinstance(value, str) or not value:
        return {}
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _legacy_section_kind(
    section_key: str, citation: str | None
) -> tuple[str, str]:
    if section_key == "core_progress":
        return "VERIFIED_FACT", "VERIFIED"
    if section_key == "cross_domain":
        return "CANDIDATE", "CANDIDATE"
    if section_key == "islands_inferred":
        return "AI_INFERRED", "AI_INFERRED"
    if citation and citation.startswith(
        ("job:", "source_event:")
    ):
        return "SYSTEM", "SYSTEM"
    return "PENDING", "PENDING"


def _citation_target(
    citation: str | None,
) -> tuple[str | None, str | None]:
    if not citation or ":" not in citation:
        return None, None
    prefix, target_id = citation.split(":", 1)
    mapping = {
        "source": "SOURCE",
        "entity": "ENTITY",
        "relation": "RELATION",
        "candidate": "CANDIDATE",
        "job": "JOB",
        "source_event": "SOURCE_EVENT",
    }
    return mapping.get(prefix, "OTHER"), target_id


def _legacy_digest(
    content: dict, briefing_id: str
) -> list[dict]:
    raw = content.get("digest")
    if not isinstance(raw, list):
        return []
    digest: list[dict] = []
    for index, item in enumerate(raw[:5]):
        if not isinstance(item, dict):
            continue
        text = " ".join(str(item.get("text") or "").split())
        if not text:
            continue
        try:
            evidence_count = int(item.get("evidence_count") or 0)
        except (TypeError, ValueError):
            evidence_count = 0
        digest.append(
            {
                "entry_id": f"legacy:{briefing_id}:{index + 1}",
                "text": text[:300],
                "domain_id": str(item.get("domain_id") or ""),
                "evidence_count": max(0, evidence_count),
            }
        )
    return digest


async def _migrate_source_coverage_schema(
    connection: AsyncConnection,
) -> None:
    """Add source coverage fields and backfill legacy rows.

    The migration is additive and idempotent. Category classification only
    runs for rows in the same startup that added the column, so a later user
    edit is never overwritten. Rejection JSON is copied once into the new
    table and guarded by a config marker.
    """
    data_source_added = await _add_columns(
        connection,
        "data_sources",
        (
            ("source_category", "TEXT NOT NULL DEFAULT 'MEDIA'"),
            ("authority_tier", "TEXT NOT NULL DEFAULT 'NORMAL'"),
            ("topics_json", "TEXT NOT NULL DEFAULT '[]'"),
        ),
    )
    await _add_columns(
        connection,
        "seed_domains",
        (
            (
                "required_categories_json",
                "TEXT NOT NULL DEFAULT '"
                + json.dumps(
                    DEFAULT_REQUIRED_CATEGORIES,
                    separators=(",", ":"),
                ).replace("'", "''")
                + "'",
            ),
        ),
    )
    await _add_columns(
        connection,
        "domain_sources",
        (
            (
                "briefing_hit_count",
                "INTEGER NOT NULL DEFAULT 0",
            ),
            ("last_briefing_hit_at", "DATETIME"),
        ),
    )
    await _add_columns(
        connection,
        "source_domain_processing",
        (("route_origin", "TEXT NOT NULL DEFAULT 'BINDING'"),),
    )
    sources_added = await _add_columns(
        connection,
        "sources",
        (("release_level", "TEXT"),),
    )
    await _add_columns(
        connection,
        "briefing_entries",
        (
            ("event_key", "TEXT"),
            ("resonance_count", "INTEGER NOT NULL DEFAULT 0"),
            (
                "resonance_level",
                "TEXT NOT NULL DEFAULT 'NORMAL'",
            ),
        ),
    )

    await connection.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS idx_datasources_category "
        "ON data_sources(source_category, authority_tier)"
    )
    await connection.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS idx_briefing_entries_event_key "
        "ON briefing_entries(briefing_id, event_key)"
    )
    await connection.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS idx_source_mentions_data_source "
        "ON source_mentions(data_source_id)"
    )

    if "source_category" in data_source_added:
        rows = (
            await connection.exec_driver_sql(
                "SELECT id, adapter_type, endpoint_or_query, name, "
                "adapter_config_json FROM data_sources"
            )
        ).fetchall()
        for (
            source_id,
            adapter_type,
            endpoint,
            name,
            config_json,
        ) in rows:
            category = classify_source(
                adapter_type or "",
                endpoint or "",
                name or "",
                _json_object(config_json),
            )
            await connection.exec_driver_sql(
                "UPDATE data_sources SET source_category = ?, "
                "authority_tier = ? WHERE id = ?",
                (
                    category,
                    default_authority_tier(category),
                    source_id,
                ),
            )
    elif "authority_tier" in data_source_added:
        rows = (
            await connection.exec_driver_sql(
                "SELECT id, source_category FROM data_sources"
            )
        ).fetchall()
        for source_id, category in rows:
            await connection.exec_driver_sql(
                "UPDATE data_sources SET authority_tier = ? "
                "WHERE id = ?",
                (
                    default_authority_tier(
                        str(category or "MEDIA")
                    ),
                    source_id,
                ),
            )

    default_required = json.dumps(
        DEFAULT_REQUIRED_CATEGORIES, ensure_ascii=False
    )
    await connection.exec_driver_sql(
        "UPDATE seed_domains SET required_categories_json = ? "
        "WHERE required_categories_json IS NULL "
        "OR required_categories_json = ''",
        (default_required,),
    )
    await connection.exec_driver_sql(
        "UPDATE source_domain_processing SET route_origin = "
        "'BINDING' WHERE route_origin IS NULL OR route_origin = ''"
    )

    # ``sources.channel_id`` only retains the first channel; seed the new
    # mention ledger so old evidence still contributes to resonance counts.
    await connection.exec_driver_sql(
        "INSERT OR IGNORE INTO source_mentions "
        "(source_id, data_source_id, first_seen_at, last_seen_at) "
        "SELECT id, channel_id, fetched_at, fetched_at FROM sources "
        "WHERE channel_id IS NOT NULL AND channel_id IN "
        "(SELECT id FROM data_sources)"
    )

    marker = (
        await connection.exec_driver_sql(
            "SELECT config_value FROM system_configs "
            "WHERE config_key = 'source.rejections_migrated_v1'"
        )
    ).fetchone()
    if marker is None:
        domain_rows = (
            await connection.exec_driver_sql(
                "SELECT id, source_rejections_json FROM seed_domains "
                "WHERE source_rejections_json IS NOT NULL "
                "AND source_rejections_json != '[]'"
            )
        ).fetchall()
        for domain_id, raw in domain_rows:
            for key in _json_list(raw):
                text = str(key).strip()
                if not text:
                    continue
                await connection.exec_driver_sql(
                    "INSERT OR IGNORE INTO source_rejections "
                    "(id, domain_id, source_key, origin, reason, "
                    "created_at) VALUES (?, ?, ?, 'USER', 'legacy', "
                    "CURRENT_TIMESTAMP)",
                    (
                        f"rej_{uuid.uuid4().hex[:12]}",
                        domain_id,
                        text,
                    ),
                )
        candidate_rows = (
            await connection.exec_driver_sql(
                "SELECT id, user_rejected_source_ids_json "
                "FROM candidate_domain_pool "
                "WHERE user_rejected_source_ids_json IS NOT NULL "
                "AND user_rejected_source_ids_json != '[]'"
            )
        ).fetchall()
        for candidate_id, raw in candidate_rows:
            for key in _json_list(raw):
                text = str(key).strip()
                if not text:
                    continue
                await connection.exec_driver_sql(
                    "INSERT OR IGNORE INTO source_rejections "
                    "(id, candidate_id, source_key, origin, reason, "
                    "created_at) VALUES (?, ?, ?, 'USER', 'legacy', "
                    "CURRENT_TIMESTAMP)",
                    (
                        f"rej_{uuid.uuid4().hex[:12]}",
                        candidate_id,
                        text,
                    ),
                )
        await connection.exec_driver_sql(
            "INSERT OR IGNORE INTO system_configs "
            "(config_key, config_value, value_type, category, "
            "description, updated_at) VALUES "
            "('source.rejections_migrated_v1', 'true', 'BOOL', "
            "'SOURCE_MANAGEMENT', "
            "'旧版拒绝记录已迁移到 source_rejections。', "
            "CURRENT_TIMESTAMP)"
        )

    if "release_level" in sources_added:
        rows = (
            await connection.exec_driver_sql(
                "SELECT s.id, s.title, s.source_kind, s.url, "
                "ds.adapter_type, ds.endpoint_or_query FROM sources s "
                "LEFT JOIN data_sources ds ON ds.id = s.channel_id "
                "WHERE s.release_level IS NULL AND s.title IS NOT NULL"
            )
        ).fetchall()
        for (
            source_id,
            title,
            source_kind,
            source_url,
            adapter_type,
            endpoint,
        ) in rows:
            adapter = str(adapter_type or "").upper()
            kind = str(source_kind or "").upper()
            haystack = " ".join(
                str(part or "").casefold()
                for part in (source_url, endpoint)
            )
            if (
                adapter != "GITHUB_TOPIC"
                and kind != "GITHUB_TOPIC"
                and "releases.atom" not in haystack
                and "/releases/tag/" not in haystack
            ):
                continue
            level = parse_release_level(title)
            if level:
                await connection.exec_driver_sql(
                    "UPDATE sources SET release_level = ? "
                    "WHERE id = ?",
                    (level, source_id),
                )


def _json_list(value: object) -> list:
    if not isinstance(value, str) or not value:
        return []
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return []
    return parsed if isinstance(parsed, list) else []


_LEGACY_EXECUTION_NAMES = (
    ("DomainScoutAgent", "领域侦察"),
    ("KnowledgeExtractionAgent", "知识抽取"),
    ("DomainCuratorAgent", "领域策展"),
    ("SourceManagerAgent", "信源管理"),
    ("GraphCompletionAgent", "图谱补全"),
    ("BriefingAgent", "简报生成"),
    ("GatekeeperAgent", "事实核查"),
    ("DomainProfiler", "领域画像补齐"),
)

_LEGACY_NAME_COLUMNS = (
    ("execution_runs", "display_name"),
    ("source_binding_events", "reason"),
    ("briefing_entries", "title"),
    ("briefing_entries", "text"),
    ("candidate_domain_pool", "name_basis"),
    ("candidate_domain_pool", "curator_rationale"),
    ("candidate_domain_pool", "source_plan_json"),
    ("background_jobs", "result_json"),
    ("background_jobs", "error_message"),
)


async def _migrate_legacy_execution_names(
    connection: AsyncConnection,
) -> None:
    """Rewrite historical rows that still carry legacy product names.

    New code only uses the single canonical name of each execution unit.
    System-generated historical text (run labels, audit reasons, briefing
    entries, candidate plans and job results) is rewritten as well so an
    upgraded database does not keep showing retired names. User-authored chat
    messages are left untouched; assistant messages are system-generated and
    are updated.
    """
    for old, new in _LEGACY_EXECUTION_NAMES:
        for table, column in _LEGACY_NAME_COLUMNS:
            await connection.exec_driver_sql(
                f'UPDATE "{table}" SET "{column}" = '
                f'REPLACE("{column}", ?, ?) '
                f'WHERE "{column}" LIKE ?',
                (old, new, f"%{old}%"),
            )
        await connection.exec_driver_sql(
            "UPDATE atlas_messages SET content = REPLACE(content, ?, ?) "
            "WHERE role = 'assistant' AND content LIKE ?",
            (old, new, f"%{old}%"),
        )
        await connection.exec_driver_sql(
            "UPDATE system_configs SET description = "
            "REPLACE(description, ?, ?) WHERE description LIKE ?",
            (old, new, f"%{old}%"),
        )

    for table, column in (
        ("candidate_domain_pool", "source_plan_json"),
        ("background_jobs", "result_json"),
    ):
        await connection.exec_driver_sql(
            f'UPDATE "{table}" SET "{column}" = '
            f'REPLACE(REPLACE("{column}", ?, ?), ?, ?) '
            f'WHERE "{column}" LIKE ?',
            (
                '"origin": "AGENT"',
                '"origin": "WORKFLOW"',
                '"origin":"AGENT"',
                '"origin":"WORKFLOW"',
                "%AGENT%",
            ),
        )
