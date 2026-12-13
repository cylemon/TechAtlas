from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.base import utcnow
from app.db.models import AtlasToolUsage


def _new_usage_id() -> str:
    return f"tu_{uuid.uuid4().hex[:12]}"


class ToolUsageService:
    """Persist and aggregate Atlas tool invocations.

    Only operational metadata is stored: tool name, success/degraded state,
    latency and a sanitized error. Arguments and tool results may contain user
    content and are deliberately excluded.
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        self._session_factory = session_factory

    async def record(
        self,
        *,
        tool_name: str,
        ok: bool,
        degraded: bool,
        duration_ms: int,
        error_message: str | None = None,
        session_id: str | None = None,
    ) -> None:
        async with self._session_factory() as session:
            session.add(
                AtlasToolUsage(
                    id=_new_usage_id(),
                    tool_name=tool_name[:100],
                    ok=ok,
                    degraded=degraded,
                    duration_ms=max(0, int(duration_ms)),
                    error_message=(
                        error_message[:300]
                        if error_message
                        else None
                    ),
                    session_id=session_id,
                )
            )
            await session.commit()

    async def summary(
        self,
        *,
        days: int = 30,
        known_tools: list[str] | None = None,
    ) -> dict:
        days = max(1, min(int(days), 365))
        since = utcnow() - timedelta(days=days)
        async with self._session_factory() as session:
            rows = (
                await session.execute(
                    select(
                        AtlasToolUsage.tool_name,
                        func.count(AtlasToolUsage.id),
                        func.sum(
                            case(
                                (AtlasToolUsage.ok.is_(True), 1),
                                else_=0,
                            )
                        ),
                        func.avg(AtlasToolUsage.duration_ms),
                        func.max(AtlasToolUsage.created_at),
                        func.sum(
                            case(
                                (
                                    AtlasToolUsage.degraded.is_(True),
                                    1,
                                ),
                                else_=0,
                            )
                        ),
                    )
                    .where(AtlasToolUsage.created_at >= since)
                    .group_by(AtlasToolUsage.tool_name)
                )
            ).all()

        by_tool = {
            tool_name: {
                "tool_name": tool_name,
                "calls": int(calls or 0),
                "successes": int(successes or 0),
                "failures": int((calls or 0) - (successes or 0)),
                "degraded_count": int(degraded_count or 0),
                "avg_duration_ms": (
                    round(float(avg_duration or 0.0), 1)
                    if calls
                    else 0.0
                ),
                "last_used_at": (
                    last_used.isoformat()
                    if last_used is not None
                    else None
                ),
            }
            for (
                tool_name,
                calls,
                successes,
                avg_duration,
                last_used,
                degraded_count,
            ) in rows
        }
        for name in known_tools or []:
            by_tool.setdefault(
                name,
                {
                    "tool_name": name,
                    "calls": 0,
                    "successes": 0,
                    "failures": 0,
                    "degraded_count": 0,
                    "avg_duration_ms": 0.0,
                    "last_used_at": None,
                },
            )
        items = sorted(
            by_tool.values(),
            key=lambda item: (
                -int(item["calls"]),
                str(item["tool_name"]),
            ),
        )
        for item in items:
            calls = int(item["calls"])
            item["success_rate"] = (
                round(int(item["successes"]) / calls, 3)
                if calls
                else None
            )
        total_calls = sum(int(item["calls"]) for item in items)
        return {
            "days": days,
            "since": since.isoformat(),
            "total_calls": total_calls,
            "items": items,
        }
