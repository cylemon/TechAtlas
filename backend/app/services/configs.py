from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.base import utcnow
from app.db.models import SystemConfig
from app.schemas.configs import GovernanceConfigUpdate

SCOUT_MAX_CANDIDATES_KEY = "scout.max_candidates_per_item"
SCOUT_MAX_CANDIDATES_DEFAULT = 3
SCOUT_MAX_CANDIDATES_MIN = 1
SCOUT_MAX_CANDIDATES_MAX = 10
SCOUT_MAX_CANDIDATES_CATEGORY = "CANDIDATE_POOL"
SCOUT_MAX_CANDIDATES_DESCRIPTION = (
    "单条 RawItem 最多产出的候选领域数，防止候选领域刷屏。"
)

SOURCE_CATEGORY = "SOURCE_MANAGEMENT"

SOURCE_DEFAULTS = {
    "zero_relevance_unbind_threshold": 20,
    "no_relevant_days": 90,
    "min_quality_score": 0.6,
    "max_sources_per_domain": 15,
    "max_sources_per_category": 3,
    "cold_start_days": 45,
    "news_scan_include_patch": False,
    "max_new_sources_per_day": 10,
    "max_audits_per_day": 12,
    "audit_interval_hours": 24,
    "discovery_search_api_enabled": False,
}

SOURCE_RANGES = {
    "zero_relevance_unbind_threshold": (1, 200, "INT"),
    "no_relevant_days": (1, 730, "INT"),
    "min_quality_score": (0.0, 1.0, "FLOAT"),
    "max_sources_per_domain": (1, 30, "INT"),
    "max_sources_per_category": (1, 10, "INT"),
    "cold_start_days": (0, 365, "INT"),
    "news_scan_include_patch": (0, 1, "BOOL"),
    "max_new_sources_per_day": (0, 100, "INT"),
    "max_audits_per_day": (0, 200, "INT"),
    "audit_interval_hours": (1, 168, "INT"),
    "discovery_search_api_enabled": (0, 1, "BOOL"),
}

SOURCE_DESCRIPTIONS = {
    "zero_relevance_unbind_threshold": (
        "信源管理绑定的信源连续零相关达到该次数后可考虑解绑。"
    ),
    "no_relevant_days": (
        "长期无相关命中天数；仍需有足够处理样本才自动处理。"
    ),
    "min_quality_score": (
        "候选信源最低探测质量分；内部维护，不在设置页暴露。"
    ),
    "max_sources_per_domain": (
        "每个领域核心信源上限；超过后仍可由兜底池按需路由。"
    ),
    "max_sources_per_category": (
        "每个覆盖类别最多保留的核心信源数。"
    ),
    "cold_start_days": (
        "信源绑定后的冷启动保护天数；保护期内不因低产出自动解绑。"
    ),
    "news_scan_include_patch": (
        "简报“最新扫描资讯”是否包含纯 PATCH 版本发布；默认过滤。"
    ),
    "max_new_sources_per_day": (
        "信源管理每日最多创建的新信源数。"
    ),
    "max_audits_per_day": (
        "每日自动信源审计任务上限；0 表示关闭周期审计。"
    ),
    "audit_interval_hours": "领域信源审计周期（小时）。",
    "discovery_search_api_enabled": (
        "是否允许检索 API 参与 RSS/Atom 信源发现；默认关闭。"
    ),
}


def _config_key(name: str) -> str:
    return f"source.{name}"


def _parse_int(value: str | None) -> int | None:
    if value is None:
        return None
    try:
        return int(value.strip())
    except (TypeError, ValueError):
        return None


def _parse_float(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        return float(value.strip())
    except (TypeError, ValueError):
        return None


def _parse_bool(value: str | None) -> bool | None:
    if value is None:
        return None
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    return None


def _is_valid_cap(value: int | None) -> bool:
    return (
        value is not None
        and SCOUT_MAX_CANDIDATES_MIN <= value <= SCOUT_MAX_CANDIDATES_MAX
    )


async def read_source_bool(
    session,
    name: str,
    *,
    default: bool = False,
) -> bool:
    """Read one boolean source-governance value from an async session.

    Used by services that already own a session and should not construct a
    second ``SystemConfigService``.
    """
    config = await session.get(SystemConfig, _config_key(name))
    if config is None:
        return default
    parsed = _parse_bool(config.config_value)
    return parsed if isinstance(parsed, bool) else default


def _valid_source_value(name: str, value):
    if value is None:
        return False
    low, high, kind = SOURCE_RANGES[name]
    if kind == "BOOL":
        return isinstance(value, bool)
    if kind == "INT":
        return isinstance(value, int) and low <= value <= high
    return isinstance(value, (int, float)) and low <= value <= high


class SystemConfigService:
    """Read/write the user-adjustable governance parameters."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        self._session_factory = session_factory

    async def startup(self) -> None:
        """Seed defaults and repair invalid legacy values."""
        async with self._session_factory() as session:
            await self._ensure_scout(session)
            for name, default in SOURCE_DEFAULTS.items():
                await self._ensure_source_value(
                    session, name, default
                )
            await session.commit()

    async def get_governance(self) -> dict:
        async with self._session_factory() as session:
            return await self._governance_payload(session)

    async def update_governance(
        self, payload: GovernanceConfigUpdate
    ) -> dict:
        async with self._session_factory() as session:
            if payload.scout is not None:
                await self._write_config(
                    session,
                    SCOUT_MAX_CANDIDATES_KEY,
                    str(payload.scout.max_candidates_per_item),
                    "INT",
                    SCOUT_MAX_CANDIDATES_CATEGORY,
                    SCOUT_MAX_CANDIDATES_DESCRIPTION,
                )
            if payload.source is not None:
                values = payload.source.model_dump(
                    exclude_none=True
                )
                for name, value in values.items():
                    await self._write_config(
                        session,
                        _config_key(name),
                        self._serialize(name, value),
                        SOURCE_RANGES[name][2],
                        SOURCE_CATEGORY,
                        SOURCE_DESCRIPTIONS[name],
                    )
            await session.commit()
            return await self._governance_payload(session)

    # ------------------------------------------------------------- helpers
    async def _ensure_scout(self, session: AsyncSession) -> None:
        config = await session.get(
            SystemConfig, SCOUT_MAX_CANDIDATES_KEY
        )
        if config is None:
            session.add(
                SystemConfig(
                    config_key=SCOUT_MAX_CANDIDATES_KEY,
                    config_value=str(SCOUT_MAX_CANDIDATES_DEFAULT),
                    value_type="INT",
                    category=SCOUT_MAX_CANDIDATES_CATEGORY,
                    description=SCOUT_MAX_CANDIDATES_DESCRIPTION,
                )
            )
            return
        if not _is_valid_cap(_parse_int(config.config_value)):
            config.config_value = str(SCOUT_MAX_CANDIDATES_DEFAULT)
            config.value_type = "INT"
            config.category = SCOUT_MAX_CANDIDATES_CATEGORY
            config.description = SCOUT_MAX_CANDIDATES_DESCRIPTION
            config.updated_at = utcnow()

    async def _ensure_source_value(
        self, session: AsyncSession, name: str, default
    ) -> None:
        key = _config_key(name)
        config = await session.get(SystemConfig, key)
        kind = SOURCE_RANGES[name][2]
        if config is None:
            session.add(
                SystemConfig(
                    config_key=key,
                    config_value=self._serialize(name, default),
                    value_type=kind,
                    category=SOURCE_CATEGORY,
                    description=SOURCE_DESCRIPTIONS[name],
                )
            )
            return
        parsed = self._parse_stored(name, config.config_value)
        if not _valid_source_value(name, parsed):
            config.config_value = self._serialize(name, default)
            config.value_type = kind
            config.category = SOURCE_CATEGORY
            config.description = SOURCE_DESCRIPTIONS[name]
            config.updated_at = utcnow()

    async def _write_config(
        self,
        session: AsyncSession,
        key: str,
        value: str,
        value_type: str,
        category: str,
        description: str,
    ) -> None:
        config = await session.get(SystemConfig, key)
        if config is None:
            session.add(
                SystemConfig(
                    config_key=key,
                    config_value=value,
                    value_type=value_type,
                    category=category,
                    description=description,
                )
            )
            return
        config.config_value = value
        config.value_type = value_type
        config.category = category
        config.description = description
        config.updated_at = utcnow()

    async def _read_scout_cap(self, session: AsyncSession) -> int:
        config = await session.get(SystemConfig, SCOUT_MAX_CANDIDATES_KEY)
        if config is None:
            return SCOUT_MAX_CANDIDATES_DEFAULT
        value = _parse_int(config.config_value)
        if not _is_valid_cap(value):
            return SCOUT_MAX_CANDIDATES_DEFAULT
        return value

    async def _read_source(
        self, session: AsyncSession
    ) -> dict:
        values: dict = {}
        for name, default in SOURCE_DEFAULTS.items():
            config = await session.get(
                SystemConfig, _config_key(name)
            )
            parsed = (
                self._parse_stored(name, config.config_value)
                if config is not None
                else None
            )
            values[name] = (
                parsed
                if _valid_source_value(name, parsed)
                else default
            )
        return values

    def _parse_stored(self, name: str, raw: str | None):
        kind = SOURCE_RANGES[name][2]
        if kind == "BOOL":
            return _parse_bool(raw)
        if kind == "FLOAT":
            return _parse_float(raw)
        return _parse_int(raw)

    def _serialize(self, name: str, value) -> str:
        kind = SOURCE_RANGES[name][2]
        if kind == "BOOL":
            return "true" if bool(value) else "false"
        if kind == "FLOAT":
            return str(float(value))
        return str(int(value))

    async def _governance_payload(
        self, session: AsyncSession
    ) -> dict:
        return {
            "scout": {
                "max_candidates_per_item": (
                    await self._read_scout_cap(session)
                ),
            },
            "source": await self._read_source(session),
        }
