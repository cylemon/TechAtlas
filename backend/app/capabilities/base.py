from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import async_sessionmaker, AsyncSession

    from app.config import Settings
    from app.providers.router import ProviderRouter
    from app.search.service import SearchToolService


@dataclass(frozen=True)
class CapabilitySpec:
    name: str
    description: str
    input_model: type[BaseModel]
    output_model: type[BaseModel] | None = None
    triggers: frozenset[str] = field(default_factory=lambda: frozenset({"AGENT"}))
    effect: str = "READ"
    execution: str = "SYNC"
    timeout_sec: float = 60.0
    max_result_chars: int = 4000
    idempotent: bool = True
    ui_renderer: str | None = None


@dataclass
class CapabilityContext:
    session_factory: "async_sessionmaker[AsyncSession]"
    provider_router: "ProviderRouter"
    settings: "Settings"
    session_id: str | None = None
    selection: dict[str, str] | None = None
    action_id: str | None = None
    domain_id: str | None = None
    search_service: "SearchToolService | None" = None


class Capability:
    spec: CapabilitySpec

    async def run(
        self, ctx: CapabilityContext, payload: BaseModel
    ) -> Any:
        raise NotImplementedError
