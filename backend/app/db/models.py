from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    event,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, utcnow
from app.normalization import normalize_name


class SystemConfig(Base):
    __tablename__ = "system_configs"

    config_key: Mapped[str] = mapped_column(String, primary_key=True)
    config_value: Mapped[str] = mapped_column(Text, nullable=False)
    value_type: Mapped[str] = mapped_column(String, nullable=False)
    category: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow, onupdate=utcnow
    )


class LlmProvider(Base):
    __tablename__ = "llm_providers"

    provider_id: Mapped[str] = mapped_column(String, primary_key=True)
    endpoint: Mapped[str] = mapped_column(Text, nullable=False)
    api_key_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    api_key_hint: Mapped[str | None] = mapped_column(String, nullable=True)
    key_updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    connected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    needs_retest: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_test_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    last_test_latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_test_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_test_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow, onupdate=utcnow
    )

    models: Mapped[list[LlmModel]] = relationship(
        back_populates="provider",
        cascade="all, delete-orphan",
        order_by=lambda: (LlmModel.sort_order, LlmModel.id),
    )


class LlmModel(Base):
    __tablename__ = "llm_models"
    __table_args__ = (
        UniqueConstraint(
            "provider_id",
            "model_id",
            name="ux_llm_models_provider_model",
        ),
        Index(
            "idx_llm_models_provider_active",
            "provider_id",
            "deleted_at",
        ),
        Index(
            "idx_llm_models_selected",
            "is_selected",
            "deleted_at",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    provider_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("llm_providers.provider_id", ondelete="CASCADE"),
        nullable=False,
    )
    model_id: Mapped[str] = mapped_column(String, nullable=False)
    display_name: Mapped[str] = mapped_column(String, nullable=False)
    is_custom: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    model_kind: Mapped[str] = mapped_column(
        String, nullable=False, default="CHAT"
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_selected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow, onupdate=utcnow
    )

    provider: Mapped[LlmProvider] = relationship(back_populates="models")


class SearchTool(Base):
    """External search API used by Atlas and the HITL gate.

    Search tools are deliberately separate from ``data_sources``: they are
    never scheduled, never bound to domains, and only answer ad-hoc search
    queries. API keys follow the same AES-GCM vault rules as LLM providers.
    """

    __tablename__ = "search_tools"
    __table_args__ = (
        Index(
            "idx_search_tools_provider",
            "provider_type",
            "endpoint",
            unique=True,
        ),
        Index("idx_search_tools_status", "status"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    provider_type: Mapped[str] = mapped_column(String, nullable=False)
    endpoint: Mapped[str] = mapped_column(Text, nullable=False)
    api_key_ciphertext: Mapped[bytes | None] = mapped_column(
        LargeBinary, nullable=True
    )
    api_key_hint: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(
        String, nullable=False, default="UNTESTED"
    )
    last_test_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    last_latency_ms: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow, onupdate=utcnow
    )


class SeedDomain(Base):
    __tablename__ = "seed_domains"
    __table_args__ = (
        Index(
            "idx_seed_domains_normalized_name",
            "normalized_name",
            unique=True,
        ),
        Index(
            "idx_seed_domains_onboarding",
            "onboarding_status",
            "is_active",
        ),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    normalized_name: Mapped[str] = mapped_column(
        Text, nullable=False, default=""
    )
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    keywords_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    core_questions_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    aliases_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="[]"
    )
    scope_includes_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="[]"
    )
    scope_excludes_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="[]"
    )
    name_basis: Mapped[str | None] = mapped_column(Text, nullable=True)
    creation_source: Mapped[str] = mapped_column(
        String, nullable=False, default="MIGRATION"
    )
    created_from_candidate_id: Mapped[str | None] = mapped_column(
        String, nullable=True
    )
    # Source suggestions the user explicitly rejected for this domain.
    # Candidate rejections are copied here on promotion, and manual unbinds
    # add the source key so background discovery does not re-add it.
    source_rejections_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="[]"
    )
    required_categories_json: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default='["OFFICIAL","CODE","MEDIA","COMMUNITY"]',
        server_default=text(
            "'[\"OFFICIAL\",\"CODE\",\"MEDIA\",\"COMMUNITY\"]'"
        ),
    )
    charter_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    onboarding_status: Mapped[str] = mapped_column(
        String, nullable=False, default="READY"
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Stable palette color used by the briefing entry bars and the graph
    # domain switcher. Candidate domains receive a color before promotion;
    # promoting copies it here so the visual identity survives the transition.
    accent_color: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow, onupdate=utcnow
    )


class GraphLayout(Base):
    """User-arranged canvas coordinates for one domain's graph.

    The whole per-domain map is stored as JSON because positions are pure view
    state: they reference entity ids but do not participate in graph queries.
    """

    __tablename__ = "graph_layouts"

    domain_id: Mapped[str] = mapped_column(
        String, ForeignKey("seed_domains.id"), primary_key=True
    )
    positions_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="{}"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow, onupdate=utcnow
    )


class Source(Base):
    __tablename__ = "sources"
    __table_args__ = (
        Index("idx_sources_url", "url"),
        Index(
            "idx_sources_kind_ext",
            "source_kind",
            "external_id",
            unique=True,
            sqlite_where=text("external_id IS NOT NULL"),
        ),
        Index(
            "idx_sources_kind_url",
            "source_kind",
            "url",
            unique=True,
            sqlite_where=text(
                "external_id IS NULL AND url IS NOT NULL"
            ),
        ),
        Index(
            "idx_sources_kind_hash",
            "source_kind",
            "raw_content_hash",
            unique=True,
        ),
        Index("idx_sources_channel", "channel_id"),
        Index(
            "idx_sources_retention",
            "retention_state",
            "saved_by_user",
        ),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    channel_id: Mapped[str | None] = mapped_column(String, nullable=True)
    source_kind: Mapped[str] = mapped_column(String, nullable=False)
    external_id: Mapped[str | None] = mapped_column(String, nullable=True)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Parsed from GitHub release titles; None for non-release items or
    # titles that do not contain a version.
    release_level: Mapped[str | None] = mapped_column(
        String, nullable=True
    )
    raw_content_hash: Mapped[str] = mapped_column(
        String, nullable=False
    )
    raw_excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    retention_state: Mapped[str] = mapped_column(
        String, nullable=False, default="ACTIVE"
    )
    excerpt_purged_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    saved_by_user: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )


class Entity(Base):
    __tablename__ = "entities"
    __table_args__ = (
        Index(
            "idx_entities_domain_norm_name",
            "domain_id",
            "normalized_name",
            unique=True,
        ),
        Index("idx_entities_domain_status", "domain_id", "status"),
        Index("idx_entities_orphan", "domain_id", "is_orphan"),
        Index("idx_entities_judgment", "judgment_id"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    domain_id: Mapped[str] = mapped_column(
        String, ForeignKey("seed_domains.id"), nullable=False
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_name: Mapped[str] = mapped_column(
        Text, nullable=False, default=""
    )
    aliases_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    entity_type: Mapped[str] = mapped_column(String, nullable=False)
    is_custom: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    custom_label: Mapped[str | None] = mapped_column(Text, nullable=True)
    custom_definition: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_inferred: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    inference_rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    proposed_by: Mapped[str] = mapped_column(
        String, nullable=False, default="MIGRATION"
    )
    is_orphan: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_root: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    judgment_id: Mapped[str | None] = mapped_column(
        String, nullable=True
    )
    confidence_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    self_consistency: Mapped[float | None] = mapped_column(Float, nullable=True)
    evidence_grounding: Mapped[float | None] = mapped_column(Float, nullable=True)
    ontology_alignment: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(
        String, nullable=False, default="VERIFIED"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow, onupdate=utcnow
    )


class DomainEmbedding(Base):
    """Cached semantic vector for one seed domain under an embedding model."""

    __tablename__ = "domain_embeddings"
    __table_args__ = (
        Index(
            "idx_domain_embeddings_model",
            "provider_id",
            "model_id",
        ),
    )

    domain_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("seed_domains.id", ondelete="CASCADE"),
        primary_key=True,
    )
    provider_id: Mapped[str] = mapped_column(String, nullable=False)
    model_id: Mapped[str] = mapped_column(String, nullable=False)
    dimension: Mapped[int] = mapped_column(Integer, nullable=False)
    vector_json: Mapped[str] = mapped_column(Text, nullable=False)
    source_text_hash: Mapped[str] = mapped_column(
        String, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow, onupdate=utcnow
    )


class EntityEmbedding(Base):
    """Cached semantic vector for one entity under an embedding model.

    Vectors are stored as JSON text so the local SQLite file stays portable.
    The cache is rebuildable: the indexer compares ``source_text_hash`` and
    the selected provider/model, and search only reads rows for the current
    selection.
    """

    __tablename__ = "entity_embeddings"
    __table_args__ = (
        Index(
            "idx_entity_embeddings_model",
            "provider_id",
            "model_id",
        ),
    )

    entity_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("entities.id", ondelete="CASCADE"),
        primary_key=True,
    )
    provider_id: Mapped[str] = mapped_column(String, nullable=False)
    model_id: Mapped[str] = mapped_column(String, nullable=False)
    dimension: Mapped[int] = mapped_column(Integer, nullable=False)
    vector_json: Mapped[str] = mapped_column(Text, nullable=False)
    source_text_hash: Mapped[str] = mapped_column(
        String, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow, onupdate=utcnow
    )


class Relation(Base):
    __tablename__ = "relations"
    __table_args__ = (
        Index(
            "idx_relations_unique_edge",
            "domain_id",
            "source_entity_id",
            "relation_type",
            "target_entity_id",
            text("COALESCE(custom_label, '')"),
            unique=True,
        ),
        Index("idx_relations_src_dst", "source_entity_id", "target_entity_id"),
        Index("idx_relations_domain_status", "domain_id", "status"),
        Index("idx_relations_judgment", "judgment_id"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    domain_id: Mapped[str] = mapped_column(
        String, ForeignKey("seed_domains.id"), nullable=False
    )
    source_entity_id: Mapped[str] = mapped_column(
        String, ForeignKey("entities.id", ondelete="CASCADE"), nullable=False
    )
    target_entity_id: Mapped[str] = mapped_column(
        String, ForeignKey("entities.id", ondelete="CASCADE"), nullable=False
    )
    relation_type: Mapped[str] = mapped_column(String, nullable=False)
    is_custom: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    custom_label: Mapped[str | None] = mapped_column(Text, nullable=True)
    custom_definition: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_inferred: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    inference_rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    proposed_by: Mapped[str] = mapped_column(
        String, nullable=False, default="MIGRATION"
    )
    superseded_by_relation_id: Mapped[str | None] = mapped_column(
        String, nullable=True
    )
    superseded_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    judgment_id: Mapped[str | None] = mapped_column(
        String, nullable=True
    )
    confidence_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    self_consistency: Mapped[float | None] = mapped_column(Float, nullable=True)
    evidence_grounding: Mapped[float | None] = mapped_column(Float, nullable=True)
    ontology_alignment: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(
        String, nullable=False, default="VERIFIED"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow, onupdate=utcnow
    )


class EvidenceLink(Base):
    __tablename__ = "evidence_links"
    __table_args__ = (
        Index("idx_evidence_target", "target_type", "target_id"),
        Index("idx_evidence_source", "source_id"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    target_type: Mapped[str] = mapped_column(String, nullable=False)
    target_id: Mapped[str] = mapped_column(String, nullable=False)
    source_id: Mapped[str] = mapped_column(
        String, ForeignKey("sources.id", ondelete="CASCADE"), nullable=False
    )
    evidence_quote: Mapped[str | None] = mapped_column(Text, nullable=True)
    verification_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )


class AtlasSession(Base):
    __tablename__ = "atlas_sessions"
    __table_args__ = (Index("idx_atlas_sessions_recent", "updated_at"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow, onupdate=utcnow
    )


class FactCheckRecord(Base):
    __tablename__ = "fact_check_records"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    session_id: Mapped[str | None] = mapped_column(
        String,
        ForeignKey("atlas_sessions.id", ondelete="CASCADE"),
        nullable=True,
    )
    user_input_text: Mapped[str] = mapped_column(Text, nullable=False)
    source_id: Mapped[str | None] = mapped_column(
        String, ForeignKey("sources.id", ondelete="SET NULL"), nullable=True
    )
    fact_check_verdict: Mapped[str] = mapped_column(String, nullable=False)
    fact_check_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    value_verdict: Mapped[str] = mapped_column(String, nullable=False)
    value_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    decision_action: Mapped[str] = mapped_column(String, nullable=False)
    user_confirmed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )


class AtlasToolUsage(Base):
    """One Atlas tool invocation, used for adoption/observability metrics.

    Arguments and results are never stored; only the tool name, outcome,
    duration and a sanitized error are kept.
    """

    __tablename__ = "atlas_tool_usage"
    __table_args__ = (
        Index("idx_atlas_tool_usage_created", "created_at"),
        Index(
            "idx_atlas_tool_usage_tool_created",
            "tool_name",
            "created_at",
        ),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    tool_name: Mapped[str] = mapped_column(String, nullable=False)
    ok: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    degraded: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    duration_ms: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    error_message: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )
    session_id: Mapped[str | None] = mapped_column(
        String, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )


class ExecutionRun(Base):
    """One execution-unit run for observability.

    Only operational metadata is stored: unit key/type, status, timing,
    token counts and a sanitized error. Prompts, tool arguments and model
    outputs are deliberately excluded.
    """

    __tablename__ = "execution_runs"
    __table_args__ = (
        Index(
            "idx_execution_runs_unit_started",
            "unit_key",
            "started_at",
        ),
        Index("idx_execution_runs_started", "started_at"),
        Index(
            "idx_execution_runs_status_started",
            "status",
            "started_at",
        ),
        Index("idx_execution_runs_parent", "parent_run_id"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    unit_key: Mapped[str] = mapped_column(String, nullable=False)
    unit_type: Mapped[str] = mapped_column(String, nullable=False)
    display_name: Mapped[str] = mapped_column(String, nullable=False)
    trigger_source: Mapped[str] = mapped_column(
        String, nullable=False, default="EVENT"
    )
    status: Mapped[str] = mapped_column(
        String, nullable=False, default="RUNNING"
    )
    parent_run_id: Mapped[str | None] = mapped_column(
        String, nullable=True
    )
    run_ref_type: Mapped[str | None] = mapped_column(
        String, nullable=True
    )
    run_ref_id: Mapped[str | None] = mapped_column(
        String, nullable=True
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    duration_ms: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    model_duration_ms: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    prompt_tokens: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    completion_tokens: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    total_tokens: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    llm_calls: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    usage_missing: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    provider_id: Mapped[str | None] = mapped_column(
        String, nullable=True
    )
    model_id: Mapped[str | None] = mapped_column(
        String, nullable=True
    )
    error_message: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )


class AtlasAction(Base):
    __tablename__ = "atlas_actions"
    __table_args__ = (
        Index("idx_atlas_actions_session", "session_id", "id"),
        Index("idx_atlas_actions_status", "status"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    session_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("atlas_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    action_type: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(
        String, nullable=False, default="AWAITING_CONFIRMATION"
    )
    input_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    result_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    fact_check_record_id: Mapped[str | None] = mapped_column(
        String,
        ForeignKey("fact_check_records.id", ondelete="SET NULL"),
        nullable=True,
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow, onupdate=utcnow
    )


class BackgroundJob(Base):
    """Thin cross-module job record for enrichment and briefing generation.

    Jobs are not a second task system for ingestion: they only carry
    progress/result for long actions confirmed by the user or dispatched
    by the briefing scheduler. The unique partial index on ``action_id``
    makes action-confirmed jobs idempotent.
    """

    __tablename__ = "background_jobs"
    __table_args__ = (
        Index(
            "idx_background_jobs_action",
            "action_id",
            unique=True,
            sqlite_where=text("action_id IS NOT NULL"),
        ),
        Index(
            "idx_background_jobs_status", "status", "created_at"
        ),
        Index(
            "idx_background_jobs_domain",
            "domain_id",
            "job_type",
            "created_at",
        ),
        Index(
            "idx_background_jobs_active_briefing",
            "domain_id",
            unique=True,
            sqlite_where=text(
                "job_type = 'BRIEFING_GENERATION' "
                "AND status IN ('PENDING', 'RUNNING')"
            ),
        ),
        Index(
            "idx_background_jobs_active_refresh",
            "domain_id",
            unique=True,
            sqlite_where=text(
                "job_type = 'DOMAIN_REFRESH' "
                "AND status IN ('PENDING', 'RUNNING')"
            ),
        ),
        Index(
            "idx_background_jobs_candidate",
            "candidate_id",
            "job_type",
            "created_at",
        ),
        Index(
            "idx_background_jobs_pending_item",
            "pending_item_id",
            "job_type",
            "created_at",
        ),
        Index(
            "idx_background_jobs_active_integration",
            "pending_item_id",
            unique=True,
            sqlite_where=text(
                "job_type = 'KNOWLEDGE_INTEGRATION' "
                "AND pending_item_id IS NOT NULL "
                "AND status IN ('PENDING', 'RUNNING')"
            ),
        ),
        Index(
            "idx_background_jobs_active_proposal_judgment",
            "candidate_id",
            unique=True,
            sqlite_where=text(
                "job_type = 'PROPOSAL_JUDGMENT' "
                "AND candidate_id IS NOT NULL "
                "AND status IN ('PENDING', 'RUNNING')"
            ),
        ),
        Index(
            "idx_background_jobs_active_source_discovery_candidate",
            "candidate_id",
            unique=True,
            sqlite_where=text(
                "job_type = 'SOURCE_DISCOVERY' "
                "AND candidate_id IS NOT NULL "
                "AND status IN ('PENDING', 'RUNNING')"
            ),
        ),
        Index(
            "idx_background_jobs_active_source_discovery_domain",
            "domain_id",
            unique=True,
            sqlite_where=text(
                "job_type = 'SOURCE_DISCOVERY' "
                "AND domain_id IS NOT NULL "
                "AND status IN ('PENDING', 'RUNNING')"
            ),
        ),
        Index(
            "idx_background_jobs_active_source_audit_domain",
            "domain_id",
            unique=True,
            sqlite_where=text(
                "job_type = 'SOURCE_AUDIT' "
                "AND domain_id IS NOT NULL "
                "AND status IN ('PENDING', 'RUNNING')"
            ),
        ),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    job_type: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(
        String, nullable=False, default="PENDING"
    )
    action_id: Mapped[str | None] = mapped_column(
        String,
        ForeignKey("atlas_actions.id", ondelete="SET NULL"),
        nullable=True,
    )
    domain_id: Mapped[str | None] = mapped_column(
        String,
        ForeignKey("seed_domains.id", ondelete="SET NULL"),
        nullable=True,
    )
    candidate_id: Mapped[str | None] = mapped_column(
        String,
        ForeignKey("candidate_domain_pool.id", ondelete="CASCADE"),
        nullable=True,
    )
    pending_item_id: Mapped[str | None] = mapped_column(
        String, nullable=True
    )
    trigger_source: Mapped[str] = mapped_column(
        String, nullable=False, default="MANUAL"
    )
    input_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="{}"
    )
    progress_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="{}"
    )
    result_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )


class Briefing(Base):
    """One briefing edition per domain per local day.

    The edition is a container for append-only ``briefing_entries``. A LIVE
    edition accepts new entries; the scheduler freezes it to CLOSED after the
    local day ends. Legacy rows keep their ``content_json`` snapshot.
    """

    __tablename__ = "briefings"
    __table_args__ = (
        UniqueConstraint(
            "domain_id",
            "briefing_date",
            name="ux_briefings_domain_date",
        ),
        Index(
            "idx_briefings_domain_date", "domain_id", "briefing_date"
        ),
        CheckConstraint(
            "status IN ('LIVE', 'CLOSED')",
            name="ck_briefings_status",
        ),
        CheckConstraint(
            "opened_by IN ('SCHEDULER', 'MANUAL', 'EVENT')",
            name="ck_briefings_opened_by",
        ),
        CheckConstraint(
            "trigger_source IN ('SCHEDULER', 'MANUAL')",
            name="ck_briefings_trigger_source",
        ),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    domain_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("seed_domains.id", ondelete="CASCADE"),
        nullable=False,
    )
    briefing_date: Mapped[date] = mapped_column(
        Date, nullable=False
    )
    period_start: Mapped[datetime] = mapped_column(
        DateTime, nullable=False
    )
    period_end: Mapped[datetime] = mapped_column(
        DateTime, nullable=False
    )
    status: Mapped[str] = mapped_column(
        String, nullable=False, default="LIVE"
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    digest_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="[]"
    )
    digest_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    citation_index_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="{}"
    )
    meta_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="{}"
    )
    optional_commentary_json: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )
    content_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="{}"
    )
    generated_by_model: Mapped[str | None] = mapped_column(
        String, nullable=True
    )
    # Historical field; new editions record the first trigger in opened_by.
    trigger_source: Mapped[str] = mapped_column(
        String, nullable=False, default="SCHEDULER"
    )
    opened_by: Mapped[str] = mapped_column(
        String, nullable=False, default="EVENT"
    )
    opened_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    closed_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, default=utcnow, onupdate=utcnow
    )


class BriefingEntry(Base):
    """Append-only content item inside a briefing edition."""

    __tablename__ = "briefing_entries"
    __table_args__ = (
        UniqueConstraint(
            "briefing_id",
            "dedupe_key",
            name="ux_briefing_entries_dedupe",
        ),
        UniqueConstraint(
            "briefing_id",
            "seq",
            name="ux_briefing_entries_seq",
        ),
        Index(
            "idx_briefing_entries_feed",
            "briefing_id",
            "seq",
        ),
        Index(
            "idx_briefing_entries_kind",
            "briefing_id",
            "kind",
            "seq",
        ),
        Index(
            "idx_briefing_entries_target",
            "target_type",
            "target_id",
        ),
        Index(
            "idx_briefing_entries_event_key",
            "briefing_id",
            "event_key",
        ),
        CheckConstraint(
            "kind IN ('NEWS', 'VERIFIED_FACT', 'CANDIDATE', "
            "'PENDING', 'AI_INFERRED', 'SYSTEM')",
            name="ck_briefing_entries_kind",
        ),
        CheckConstraint(
            "factuality IN ('UNVERIFIED', 'VERIFIED', 'CANDIDATE', "
            "'PENDING', 'AI_INFERRED', 'SYSTEM')",
            name="ck_briefing_entries_factuality",
        ),
        CheckConstraint(
            "status IN ('ACTIVE', 'SUPERSEDED', 'DISMISSED')",
            name="ck_briefing_entries_status",
        ),
        CheckConstraint(
            "target_type IS NULL OR target_type IN ("
            "'SOURCE', 'ENTITY', 'RELATION', 'CANDIDATE', "
            "'JOB', 'SOURCE_EVENT', 'OTHER')",
            name="ck_briefing_entries_target_type",
        ),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    briefing_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("briefings.id", ondelete="CASCADE"),
        nullable=False,
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String, nullable=False)
    factuality: Mapped[str] = mapped_column(String, nullable=False)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    citation: Mapped[str | None] = mapped_column(String, nullable=True)
    target_type: Mapped[str | None] = mapped_column(
        String, nullable=True
    )
    target_id: Mapped[str | None] = mapped_column(
        String, nullable=True
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )
    generated_by_model: Mapped[str | None] = mapped_column(
        String, nullable=True
    )
    dedupe_key: Mapped[str] = mapped_column(
        String, nullable=False
    )
    status: Mapped[str] = mapped_column(
        String, nullable=False, default="ACTIVE"
    )
    superseded_by_id: Mapped[str | None] = mapped_column(
        String,
        ForeignKey("briefing_entries.id", ondelete="SET NULL"),
        nullable=True,
    )
    payload_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="{}"
    )
    event_key: Mapped[str | None] = mapped_column(
        String, nullable=True
    )
    resonance_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )
    resonance_level: Mapped[str] = mapped_column(
        String,
        nullable=False,
        default="NORMAL",
        server_default="NORMAL",
    )


class AtlasMessage(Base):
    __tablename__ = "atlas_messages"
    __table_args__ = (Index("idx_atlas_messages_session", "session_id", "id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("atlas_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    role: Mapped[str] = mapped_column(String, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(String, nullable=False, default="CHAT")
    action_id: Mapped[str | None] = mapped_column(
        String,
        ForeignKey("atlas_actions.id", ondelete="SET NULL"),
        nullable=True,
    )
    provider_id: Mapped[str | None] = mapped_column(String, nullable=True)
    model_id: Mapped[str | None] = mapped_column(String, nullable=True)
    model_display_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )


class DataSource(Base):
    __tablename__ = "data_sources"
    __table_args__ = (
        UniqueConstraint(
            "adapter_type",
            "endpoint_or_query",
            name="ux_datasources_endpoint",
        ),
        Index("idx_datasources_status", "status"),
        Index("idx_datasources_due", "status", "last_attempt_at"),
        Index(
            "idx_datasources_managed",
            "auto_managed",
            "validation_status",
        ),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    adapter_type: Mapped[str] = mapped_column(String, nullable=False)
    endpoint_or_query: Mapped[str] = mapped_column(Text, nullable=False)
    adapter_config_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="{}"
    )
    source_category: Mapped[str] = mapped_column(
        String,
        nullable=False,
        default="MEDIA",
        server_default="MEDIA",
    )
    authority_tier: Mapped[str] = mapped_column(
        String,
        nullable=False,
        default="NORMAL",
        server_default="NORMAL",
    )
    topics_json: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="[]",
        server_default=text("'[]'"),
    )
    fetch_interval_sec: Mapped[int] = mapped_column(
        Integer, nullable=False, default=21600
    )
    status: Mapped[str] = mapped_column(
        String, nullable=False, default="ACTIVE"
    )
    created_by: Mapped[str] = mapped_column(
        String, nullable=False, default="USER"
    )
    auto_managed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    validation_status: Mapped[str] = mapped_column(
        String, nullable=False, default="UNVERIFIED"
    )
    quality_score: Mapped[float | None] = mapped_column(
        Float, nullable=True
    )
    last_validated_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    retired_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    retire_reason: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )
    last_attempt_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    last_fetched_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    consecutive_failures: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    consecutive_empty_fetches: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow, onupdate=utcnow
    )

    subscriptions: Mapped[list[DomainSource]] = relationship(
        back_populates="data_source",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    jobs: Mapped[list[IngestionJob]] = relationship(
        back_populates="data_source",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class IngestionJob(Base):
    __tablename__ = "ingestion_jobs"
    __table_args__ = (
        Index(
            "idx_ingestion_jobs_active",
            "data_source_id",
            unique=True,
            sqlite_where=text("status IN ('PENDING', 'RUNNING')"),
        ),
        Index("idx_ingestion_jobs_status", "status", "created_at"),
        Index(
            "idx_ingestion_jobs_refresh_domain",
            "refresh_domain_id",
            "status",
        ),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    data_source_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("data_sources.id", ondelete="CASCADE"),
        nullable=False,
    )
    # Set by the on-demand domain refresh flow. When present, ingestion is
    # scoped to this domain and bypasses the subscription baseline so the
    # current source window can seed a new or empty graph. Scheduled jobs
    # leave this null and keep the usual baseline/dispatch semantics.
    refresh_domain_id: Mapped[str | None] = mapped_column(
        String,
        ForeignKey("seed_domains.id", ondelete="SET NULL"),
        nullable=True,
    )
    trigger_source: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(
        String, nullable=False, default="PENDING"
    )
    raw_item_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    new_source_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    dispatched_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )

    data_source: Mapped[DataSource] = relationship(back_populates="jobs")


class DomainSource(Base):
    __tablename__ = "domain_sources"
    __table_args__ = (
        Index("idx_domain_sources_data_source", "data_source_id"),
        Index(
            "idx_domain_sources_coverage",
            "domain_id",
            "coverage_status",
        ),
    )

    domain_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("seed_domains.id", ondelete="CASCADE"),
        primary_key=True,
    )
    data_source_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("data_sources.id", ondelete="CASCADE"),
        primary_key=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )
    baseline_completed_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    bound_by: Mapped[str] = mapped_column(
        String, nullable=False, default="WORKFLOW"
    )
    auto_managed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    last_relevant_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    relevant_item_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    zero_relevance_streak: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    coverage_status: Mapped[str] = mapped_column(
        String, nullable=False, default="PENDING"
    )
    briefing_hit_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )
    last_briefing_hit_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )

    data_source: Mapped[DataSource] = relationship(
        back_populates="subscriptions"
    )


class SourceDomainProcessing(Base):
    __tablename__ = "source_domain_processing"
    __table_args__ = (
        Index("idx_processing_status", "status", "next_retry_at"),
        Index("idx_processing_domain", "domain_id", "status"),
    )

    evidence_source_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("sources.id", ondelete="CASCADE"),
        primary_key=True,
    )
    domain_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("seed_domains.id", ondelete="CASCADE"),
        primary_key=True,
    )
    status: Mapped[str] = mapped_column(
        String, nullable=False, default="PENDING"
    )
    route_origin: Mapped[str] = mapped_column(
        String,
        nullable=False,
        default="BINDING",
        server_default="BINDING",
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    next_retry_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow, onupdate=utcnow
    )


class SourceMention(Base):
    """Which global data sources have carried one evidence row.

    ``sources.channel_id`` only records the first channel that fetched an
    item. Multi-source resonance needs the full set, so every ingestion
    upsert also records a mention here.
    """

    __tablename__ = "source_mentions"
    __table_args__ = (
        Index("idx_source_mentions_data_source", "data_source_id"),
    )

    source_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("sources.id", ondelete="CASCADE"),
        primary_key=True,
    )
    data_source_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("data_sources.id", ondelete="CASCADE"),
        primary_key=True,
    )
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )


class SourceDomainStats(Base):
    """Per-domain source value counters shared by core and pool routes.

    Pool routes deliberately do not create ``domain_sources`` rows; this table
    keeps their routed/processed/briefing-hit counters instead. Core bindings
    use the same table so the audit path has one read model.
    """

    __tablename__ = "source_domain_stats"
    __table_args__ = (
        Index(
            "idx_source_domain_stats_data_source",
            "data_source_id",
        ),
    )

    domain_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("seed_domains.id", ondelete="CASCADE"),
        primary_key=True,
    )
    data_source_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("data_sources.id", ondelete="CASCADE"),
        primary_key=True,
    )
    routed_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    processed_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    done_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    skipped_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    briefing_hit_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    last_briefing_hit_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    last_routed_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )


class SourceDomainRoute(Base):
    """One deterministic pool-routing decision for an evidence row.

    Shadow rows have ``selected=False`` and explain what would have happened
    without creating processing rows or briefing entries.
    """

    __tablename__ = "source_domain_routes"
    __table_args__ = (
        Index(
            "idx_source_routes_domain_created",
            "domain_id",
            "created_at",
        ),
        Index(
            "idx_source_routes_data_source",
            "data_source_id",
        ),
        Index(
            "idx_source_routes_selected",
            "domain_id",
            "selected",
        ),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    evidence_source_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("sources.id", ondelete="CASCADE"),
        nullable=False,
    )
    domain_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("seed_domains.id", ondelete="CASCADE"),
        nullable=False,
    )
    data_source_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("data_sources.id", ondelete="CASCADE"),
        nullable=False,
    )
    route_origin: Mapped[str] = mapped_column(
        String,
        nullable=False,
        default="POOL",
        server_default="POOL",
    )
    score: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        default=0.0,
        server_default="0",
    )
    reason_json: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="{}",
        server_default=text("'{}'"),
    )
    selected: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="0",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )


class SourceRejection(Base):
    """User or workflow rejection of a source suggestion.

    The legacy JSON rejection stores on ``seed_domains`` and
    ``candidate_domain_pool`` remain readable during the transition; this
    table adds origin, reason, timestamps and an expiry for workflow guesses.
    """

    __tablename__ = "source_rejections"
    __table_args__ = (
        Index(
            "ux_source_rejections_domain_key",
            "domain_id",
            "source_key",
            unique=True,
            sqlite_where=text("domain_id IS NOT NULL"),
        ),
        Index(
            "ux_source_rejections_candidate_key",
            "candidate_id",
            "source_key",
            unique=True,
            sqlite_where=text("candidate_id IS NOT NULL"),
        ),
        Index(
            "idx_source_rejections_data_source",
            "data_source_id",
        ),
        CheckConstraint(
            "origin IN ('USER', 'WORKFLOW')",
            name="ck_source_rejections_origin",
        ),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    domain_id: Mapped[str | None] = mapped_column(
        String,
        ForeignKey("seed_domains.id", ondelete="CASCADE"),
        nullable=True,
    )
    candidate_id: Mapped[str | None] = mapped_column(
        String,
        ForeignKey("candidate_domain_pool.id", ondelete="CASCADE"),
        nullable=True,
    )
    source_key: Mapped[str] = mapped_column(
        String, nullable=False
    )
    data_source_id: Mapped[str | None] = mapped_column(
        String,
        ForeignKey("data_sources.id", ondelete="SET NULL"),
        nullable=True,
    )
    origin: Mapped[str] = mapped_column(
        String,
        nullable=False,
        default="USER",
        server_default="USER",
    )
    reason: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )


class CandidateDomainPool(Base):
    """Editable domain proposal shared by conversation and domain scouting."""

    __tablename__ = "candidate_domain_pool"
    __table_args__ = (
        Index(
            "idx_candidate_pool_norm", "normalized_key", unique=True
        ),
        Index("idx_candidate_pool_lifecycle", "status"),
        Index(
            "idx_candidate_pool_source_plan",
            "source_plan_status",
        ),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    candidate_name: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_key: Mapped[str] = mapped_column(Text, nullable=False)
    embedding_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    embedding_model: Mapped[str | None] = mapped_column(
        String, nullable=True
    )
    embedding_dim: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    origins_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="[]"
    )
    origin_session_id: Mapped[str | None] = mapped_column(
        String, nullable=True
    )
    status: Mapped[str] = mapped_column(
        String, nullable=False, default="PENDING_CONFIRMATION"
    )
    # Assigned when the candidate card is created and copied to the seed
    # domain on promotion. Kept for the candidate's briefing entries even
    # after the proposal is no longer pending.
    accent_color: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )
    judgment_id: Mapped[str | None] = mapped_column(
        String, nullable=True
    )
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    aliases_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="[]"
    )
    scope_includes_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="[]"
    )
    scope_excludes_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="[]"
    )
    keywords_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="[]"
    )
    core_questions_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="[]"
    )
    name_basis: Mapped[str | None] = mapped_column(Text, nullable=True)
    curator_rationale: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )
    admission_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="{}"
    )
    validation_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="{}"
    )
    source_need_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="{}"
    )
    source_plan_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="{}"
    )
    source_plan_status: Mapped[str] = mapped_column(
        String, nullable=False, default="NOT_REQUESTED"
    )
    origin_context_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="{}"
    )
    user_rejected_source_ids_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="[]"
    )
    duplicate_domain_id: Mapped[str | None] = mapped_column(
        String, nullable=True
    )
    duplicate_candidate_id: Mapped[str | None] = mapped_column(
        String, nullable=True
    )
    charter_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    curated_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    cross_domain_scenario: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )
    recommendation_level: Mapped[str] = mapped_column(
        String, nullable=False, default="EXPLORATORY"
    )
    scout_confidence: Mapped[float | None] = mapped_column(
        Float, nullable=True
    )
    scout_rationale: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )
    supporting_source_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    supporting_source_ids_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="[]"
    )
    promoted_domain_id: Mapped[str | None] = mapped_column(
        String,
        ForeignKey("seed_domains.id", ondelete="SET NULL"),
        nullable=True,
    )
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )
    last_scouted_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )


class CandidateOriginDomain(Base):
    """Which seed domains contributed evidence to a candidate."""

    __tablename__ = "candidate_origin_domains"
    __table_args__ = (
        Index("idx_candidate_origin_domain", "domain_id"),
    )

    candidate_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("candidate_domain_pool.id", ondelete="CASCADE"),
        primary_key=True,
    )
    domain_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("seed_domains.id", ondelete="CASCADE"),
        primary_key=True,
    )
    scenario: Mapped[str | None] = mapped_column(Text, nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )


class ProposalJudgment(Base):
    """Immutable record of one domain/knowledge proposal judgment.

    Rejected and fix-needed proposals never create candidate rows; their
    record is the only durable trace. ``pending_item_id`` points at the
    candidate domain card or the PENDING_ADMISSION entity/relation created
    after an ACCEPT/OVERRIDE.
    """

    __tablename__ = "proposal_judgments"
    __table_args__ = (
        Index(
            "idx_proposal_judgments_key",
            "proposal_kind",
            "normalized_key",
        ),
        Index("idx_proposal_judgments_status", "status"),
        Index(
            "idx_proposal_judgments_session",
            "origin_session_id",
            "created_at",
        ),
        Index("idx_proposal_judgments_pending", "pending_item_id"),
        Index(
            "idx_proposal_judgments_pending_status",
            "pending_item_id",
            "status",
        ),
        Index("idx_proposal_judgments_created", "created_at"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    proposal_kind: Mapped[str] = mapped_column(String, nullable=False)
    origin: Mapped[str] = mapped_column(String, nullable=False)
    trust_mode: Mapped[str] = mapped_column(
        String, nullable=False, default="DECLARED"
    )
    target_domain_id: Mapped[str | None] = mapped_column(
        String, nullable=True
    )
    origin_session_id: Mapped[str | None] = mapped_column(
        String, nullable=True
    )
    normalized_key: Mapped[str] = mapped_column(
        Text, nullable=False, default=""
    )
    proposed_name: Mapped[str] = mapped_column(
        Text, nullable=False, default=""
    )
    payload_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="{}"
    )
    user_evidence_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="{}"
    )
    web_verification_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="{}"
    )
    status: Mapped[str] = mapped_column(
        String, nullable=False, default="JUDGING"
    )
    verdict: Mapped[str | None] = mapped_column(String, nullable=True)
    reasons_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="[]"
    )
    related_domain_id: Mapped[str | None] = mapped_column(
        String, nullable=True
    )
    related_candidate_id: Mapped[str | None] = mapped_column(
        String, nullable=True
    )
    related_judgment_id: Mapped[str | None] = mapped_column(
        String, nullable=True
    )
    validation_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="{}"
    )
    pending_item_id: Mapped[str | None] = mapped_column(
        String, nullable=True
    )
    judged_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow, onupdate=utcnow
    )


class KnowledgeIntegration(Base):
    """Relationship-integration preview for one candidate knowledge item.

    Planning only writes ``preview_json``. Graph rows are written by the
    confirmation service after the user accepts the preview.
    """

    __tablename__ = "knowledge_integrations"
    __table_args__ = (
        Index("idx_knowledge_integrations_status", "status"),
        Index(
            "idx_knowledge_integrations_domain_status",
            "domain_id",
            "status",
        ),
        Index("idx_knowledge_integrations_judgment", "judgment_id"),
    )

    item_id: Mapped[str] = mapped_column(String, primary_key=True)
    item_type: Mapped[str] = mapped_column(String, nullable=False)
    domain_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("seed_domains.id", ondelete="CASCADE"),
        nullable=False,
    )
    judgment_id: Mapped[str | None] = mapped_column(
        String, nullable=True
    )
    status: Mapped[str] = mapped_column(
        String, nullable=False, default="NOT_STARTED"
    )
    preview_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="{}"
    )
    generated_preview_json: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    error_message: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )
    generated_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow, onupdate=utcnow
    )


class SourceBindingEvent(Base):
    """Audit trail for source bind/unbind/create/pause/retire actions."""

    __tablename__ = "source_binding_events"
    __table_args__ = (
        Index(
            "idx_source_binding_events_domain",
            "domain_id",
            "created_at",
        ),
        Index(
            "idx_source_binding_events_candidate",
            "candidate_id",
            "created_at",
        ),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    domain_id: Mapped[str | None] = mapped_column(
        String,
        ForeignKey("seed_domains.id", ondelete="CASCADE"),
        nullable=True,
    )
    candidate_id: Mapped[str | None] = mapped_column(
        String,
        ForeignKey("candidate_domain_pool.id", ondelete="CASCADE"),
        nullable=True,
    )
    data_source_id: Mapped[str | None] = mapped_column(
        String,
        ForeignKey("data_sources.id", ondelete="SET NULL"),
        nullable=True,
    )
    action: Mapped[str] = mapped_column(String, nullable=False)
    actor: Mapped[str] = mapped_column(String, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )


@event.listens_for(SeedDomain, "before_insert")
def _fill_seed_domain_normalized_name(
    _mapper, _connection, target: SeedDomain
) -> None:
    if not target.normalized_name:
        target.normalized_name = (
            normalize_name(target.name)
            or " ".join(target.name.split()).casefold()
            or target.id
        )
