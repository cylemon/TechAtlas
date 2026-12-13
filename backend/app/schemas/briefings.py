from __future__ import annotations

from pydantic import BaseModel, Field


class BriefingDigestItemOut(BaseModel):
    entry_id: str = ""
    text: str
    domain_id: str
    evidence_count: int = 0


class BriefingSectionOut(BaseModel):
    title: str
    summary: str
    factuality: str | None = None
    items: list[dict] = Field(default_factory=list)
    citations: list[str] = Field(default_factory=list)


class BriefingSummaryOut(BaseModel):
    briefing_id: str
    domain_id: str
    domain_name: str | None = None
    briefing_date: str
    period_start: str
    period_end: str
    status: str = "LIVE"
    title: str
    digest: list[BriefingDigestItemOut] = Field(default_factory=list)
    entry_count: int = 0
    tech_entry_count: int = 0
    system_entry_count: int = 0
    created_at: str | None = None
    updated_at: str | None = None
    digest_updated_at: str | None = None
    closed_at: str | None = None


class BriefingEntryOut(BaseModel):
    entry_id: str
    seq: int
    kind: str
    factuality: str
    title: str | None = None
    text: str
    citation: str | None = None
    target_type: str | None = None
    target_id: str | None = None
    occurred_at: str | None = None
    created_at: str | None = None
    status: str = "ACTIVE"
    generated_by_model: str | None = None
    event_key: str | None = None
    resonance_count: int = 0
    resonance_level: str = "NORMAL"
    accent_color: str | None = None
    subject_domain_name: str | None = None
    payload: dict = Field(default_factory=dict)


class BriefingOut(BriefingSummaryOut):
    news_scan: BriefingSectionOut
    core_progress: BriefingSectionOut
    cross_domain: BriefingSectionOut
    optional_commentary: BriefingSectionOut | None = None
    entries: list[BriefingEntryOut] = Field(default_factory=list)
    next_seq: int = 0
    has_more: bool = False
    citation_index: dict = Field(default_factory=dict)
    meta: dict = Field(default_factory=dict)
    generated_by_model: str | None = None
    opened_by: str | None = None
    trigger_source: str | None = None


class BriefingListOut(BaseModel):
    briefings: list[BriefingSummaryOut]


class LatestBriefingOut(BaseModel):
    briefing: BriefingOut | None = None


class CurrentBriefingOut(BaseModel):
    day: str
    timezone: str
    briefing: BriefingOut | None = None


class BriefingEntriesOut(BaseModel):
    entries: list[BriefingEntryOut] = Field(default_factory=list)
    next_seq: int = 0
    has_more: bool = False
    briefing: dict = Field(default_factory=dict)


class BriefingDeleteOut(BaseModel):
    briefing_id: str
    domain_id: str
    briefing_date: str
    deleted: bool = True
