from __future__ import annotations

import json
import uuid

from app.db.models import Entity, SeedDomain
from app.normalization import normalize_name
from app.services.source_registry import (
    bind_domain_source,
    recompute_onboarding_status,
)


async def create_domain_direct(
    app,
    *,
    name: str,
    channel_ids: list[str] | None = None,
    is_active: bool = True,
    description: str | None = None,
    aliases: list[str] | None = None,
    scope_includes: list[str] | None = None,
    scope_excludes: list[str] | None = None,
    keywords: list[str] | None = None,
    core_questions: list[str] | None = None,
    creation_source: str = "MIGRATION",
    enqueue_profile: bool = False,
) -> dict:
    """Create a domain row directly for tests that are not about creation."""
    domain_id = f"dom_{uuid.uuid4().hex[:12]}"
    async with app.state.session_factory() as session:
        domain = SeedDomain(
            id=domain_id,
            name=name,
            normalized_name=normalize_name(name) or name.casefold(),
            description=description,
            aliases_json=json.dumps(
                aliases or [], ensure_ascii=False
            ),
            scope_includes_json=json.dumps(
                scope_includes or [], ensure_ascii=False
            ),
            scope_excludes_json=json.dumps(
                scope_excludes or [], ensure_ascii=False
            ),
            keywords_json=json.dumps(
                keywords or [], ensure_ascii=False
            ),
            core_questions_json=json.dumps(
                core_questions or [], ensure_ascii=False
            ),
            creation_source=creation_source,
            charter_version=1,
            onboarding_status=(
                "READY" if channel_ids else "PENDING_SOURCES"
            ),
            is_active=is_active,
        )
        session.add(domain)
        await session.flush()
        session.add(
            Entity(
                id=f"ent_{uuid.uuid4().hex[:12]}",
                domain_id=domain.id,
                name=domain.name,
                normalized_name=domain.normalized_name,
                aliases_json="[]",
                entity_type="CONCEPT",
                is_root=True,
                is_orphan=False,
                confidence_score=1.0,
                status="VERIFIED",
            )
        )
        seen_channels: set[str] = set()
        for channel_id in channel_ids or []:
            if channel_id in seen_channels:
                continue
            seen_channels.add(channel_id)
            await bind_domain_source(
                session,
                domain_id=domain.id,
                data_source_id=channel_id,
                actor="USER",
                auto_managed=False,
                reason="测试直接创建领域时订阅信源。",
            )
        await recompute_onboarding_status(session, domain.id)
        await session.commit()
    if enqueue_profile:
        await app.state.domain_profile_service.enqueue(
            domain_id,
            hints={"origin": "TEST"},
            trigger_source="MANUAL",
        )
    return await app.state.domain_service.get_domain(domain_id)
