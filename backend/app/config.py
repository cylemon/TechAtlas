from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = BACKEND_ROOT / "data" / "techatlas.db"


class Settings(BaseSettings):
    """Runtime settings for the local TechAtlas backend.

    The backend is intentionally local-only: it binds to 127.0.0.1 and only
    accepts CORS requests from the local Vite dev server.
    """

    model_config = SettingsConfigDict(
        env_prefix="TECHATLAS_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "TechAtlas"
    api_prefix: str = "/api/v1"
    db_path: Path = DEFAULT_DB_PATH
    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
        ]
    )
    health_timeout_sec: float = 10.0
    llm_timeout_sec: float = 120.0
    chat_request_timeout_sec: float = 180.0
    keyring_service: str = "techatlas"
    keyring_username: str = "llm-master-key"
    source_scheduler_interval_sec: float = 30.0
    source_fetch_timeout_sec: float = 30.0
    extraction_scheduler_interval_sec: float = 15.0
    extraction_batch_size: int = 3
    extraction_sampling_runs: int = 3
    extraction_daily_row_limit_per_domain: int = 50
    extraction_daily_candidate_limit_per_domain: int = 30
    scout_max_new_candidates_per_day: int = 10
    scout_max_pending_candidates: int = 50
    extraction_max_excerpt_chars: int = 8000
    extraction_row_timeout_sec: float = 300.0
    # Semantic duplicate hints only. These thresholds never create, merge or
    # reject a candidate automatically; the user decides.
    dedupe_similarity_hint_threshold: float = 0.90
    dedupe_similarity_timeout_sec: float = 8.0
    # Proposal judgment / web verification. The pipeline tries to finish
    # synchronously for the Atlas tool call; when it exceeds the sync wait the
    # judgment continues as a PROPOSAL_JUDGMENT background job.
    proposal_judgment_timeout_sec: float = 90.0
    proposal_judgment_sync_wait_sec: float = 8.0
    proposal_judgment_ttl_days: int = 30
    proposal_web_timeout_sec: float = 9.0
    proposal_web_fetch_timeout_sec: float = 4.0
    proposal_web_max_queries: int = 3
    proposal_web_max_results: int = 8
    proposal_web_fetch_pages: int = 3
    proposal_web_cache_ttl_sec: int = 600
    proposal_web_max_page_chars: int = 8000
    # Candidate knowledge integration. Planning only writes a preview; graph
    # rows appear only after the user confirms. The scheduler enqueues missing
    # rows and drains at most ``knowledge_integration_concurrency`` jobs per
    # tick so one large extraction batch cannot monopolize the model.
    knowledge_integration_concurrency: int = 2
    knowledge_integration_enqueue_limit: int = 20
    # On-demand domain refresh: fetch a bounded window from the domain's
    # active sources, then analyze at most this many queued rows per click.
    # Remaining pending rows are left for later clicks or the scheduler.
    domain_refresh_items_per_source: int = 8
    domain_refresh_analysis_limit: int = 10
    scout_timeout_sec: float = 120.0
    orphan_resolver_timeout_sec: float = 90.0
    search_timeout_sec: float = 20.0
    search_max_results: int = 5
    background_job_interval_sec: float = 5.0
    domain_profile_timeout_sec: float = 60.0
    source_management_timeout_sec: float = 180.0
    source_probe_sample_size: int = 5
    source_probe_limit: int = 6
    source_audit_failure_threshold: int = 3
    # Consecutive successful fetches that return zero raw items before the
    # source is flagged in collection diagnostics.
    source_empty_fetch_alert_threshold: int = 3
    source_audit_failure_cooldown_min: int = 60
    source_management_candidates_per_tick: int = 3
    source_management_domains_per_tick: int = 3
    source_search_max_results: int = 5
    # P1 fallback pool. The pool is opt-in and starts in shadow mode: routes
    # are recorded, but no processing rows or briefing entries are created.
    source_pool_enabled: bool = False
    source_pool_fetch_all_active: bool = False
    source_pool_shadow_mode: bool = True
    source_pool_max_fetches_per_tick: int = 5
    source_pool_max_candidates_per_domain_per_day: int = 15
    source_pool_min_route_score: float = 0.35
    source_pool_max_item_age_days: int = 7
    source_resonance_enabled: bool = True
    source_workflow_rejection_ttl_days: int = 60
    domain_enrichment_timeout_sec: float = 90.0
    domain_enrichment_orphan_limit: int = 5
    # Weekly catch-up only for domains whose graph changed since the last
    # completed whole-domain review. Unchanged domains skip model calls.
    relation_review_sweep_enabled: bool = True
    relation_review_sweep_interval_sec: float = 604800.0
    relation_review_sweep_domain_limit: int = 3
    briefing_generation_timeout_sec: float = 150.0
    # Deprecated: the incremental briefing closes at the local day boundary.
    briefing_scheduler_hour_utc: int = 23
    briefing_timezone: str = "Asia/Shanghai"
    briefing_close_grace_min: int = 5
    briefing_scheduler_interval_sec: float = 60.0
    briefing_reconcile_interval_sec: float = 300.0
    briefing_reconcile_domain_limit: int = 20
    briefing_reconcile_items_per_domain: int = 40
    briefing_news_prefilter_enabled: bool = True
    briefing_news_max_per_edition: int = 100
    embedding_timeout_sec: float = 30.0
    embedding_index_interval_sec: float = 60.0
    embedding_index_batch_size: int = 16
    embedding_index_max_per_tick: int = 200
    retention_excerpt_days: int = 30
    execution_run_retention_days: int = 90
    source_route_retention_days: int = 90
    source_mention_retention_days: int = 180
    retention_cleanup_batch_size: int = 200
    retention_cleanup_interval_sec: float = 3600.0
    host: str = "127.0.0.1"
    port: int = 8000


@lru_cache
def get_settings() -> Settings:
    return Settings()
