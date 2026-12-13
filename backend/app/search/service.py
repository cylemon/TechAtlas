from __future__ import annotations

import time
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.db.base import utcnow
from app.db.models import SearchTool
from app.errors import (
    AppError,
    ConflictError,
    MasterKeyUnavailableError,
    NotFoundError,
    ProviderConnectionError,
    SecretDecryptionError,
    ValidationError,
)
from app.providers.base import sanitize_message
from app.providers.vault import SecretVault
from app.search.base import (
    InvalidSearchEndpoint,
    normalize_search_endpoint,
)
from app.search.clients import run_search
from app.search.registry import (
    SEARCH_TOOL_SPECS,
    SearchToolSpec,
    get_search_tool_spec,
)

_STATUS_DISABLED = "DISABLED"
_STATUS_CONNECTED = "CONNECTED"
_STATUS_UNTESTED = "UNTESTED"
_STATUS_ERROR = "ERROR"
_TEST_QUERY = "TechAtlas search connectivity test"
_VAULT_SCOPE = "search-tool"


def _new_tool_id() -> str:
    return f"st_{uuid.uuid4().hex[:12]}"


class SearchToolService:
    """Manage external search APIs used by Atlas and Workflow 1."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        vault: SecretVault,
        settings: Settings,
    ) -> None:
        self._session_factory = session_factory
        self._vault = vault
        self._settings = settings

    # ------------------------------------------------------------- queries
    async def get_snapshot(self) -> dict:
        async with self._session_factory() as session:
            tools = (
                await session.execute(
                    select(SearchTool).order_by(
                        SearchTool.created_at, SearchTool.id
                    )
                )
            ).scalars().all()
        return {
            "items": [
                self._tool_out(tool, get_search_tool_spec(tool.provider_type))
                for tool in tools
            ],
            "providers": [
                self._spec_out(spec) for spec in SEARCH_TOOL_SPECS
            ],
        }

    async def _load_tool(
        self, session: AsyncSession, tool_id: str
    ) -> SearchTool:
        tool = await session.get(SearchTool, tool_id)
        if tool is None:
            raise NotFoundError(f"检索工具不存在：{tool_id}")
        return tool

    @staticmethod
    def _spec_out(spec: SearchToolSpec) -> dict:
        return {
            "provider_type": spec.provider_type,
            "name": spec.name,
            "default_endpoint": spec.default_endpoint,
            "requires_key": spec.requires_key,
            "apply_url": spec.apply_url,
            "apply_text": spec.apply_text,
            "description": spec.description,
            "endpoint_placeholder": spec.endpoint_placeholder,
        }

    @staticmethod
    def _tool_out(
        tool: SearchTool, spec: SearchToolSpec | None
    ) -> dict:
        return {
            "id": tool.id,
            "name": tool.name,
            "provider_type": tool.provider_type,
            "provider_name": spec.name if spec else tool.provider_type,
            "endpoint": tool.endpoint,
            "requires_key": spec.requires_key if spec else False,
            "has_key": tool.api_key_ciphertext is not None,
            "api_key_hint": tool.api_key_hint,
            "status": tool.status,
            "is_enabled": tool.status != _STATUS_DISABLED,
            "last_test_at": tool.last_test_at,
            "last_latency_ms": tool.last_latency_ms,
            "last_error": tool.last_error,
            "created_at": tool.created_at,
            "updated_at": tool.updated_at,
        }

    # ----------------------------------------------------------- mutations
    async def create_tool(
        self,
        *,
        provider_type: str,
        name: str | None,
        endpoint: str | None,
        api_key: str | None,
    ) -> dict:
        spec = get_search_tool_spec(provider_type)
        if spec is None:
            raise ValidationError(f"不支持的检索工具类型：{provider_type}")
        normalized_endpoint = self._normalize_endpoint(
            endpoint or spec.default_endpoint
        )
        display_name = (name or spec.name).strip() or spec.name
        key = (api_key or "").strip() or None
        if key is not None and len(key) < 8:
            raise ValidationError("API Key 长度异常，请检查后重试。")
        if spec.requires_key and key is None:
            raise ValidationError(
                f"{spec.name} 需要 API Key，请填写后测试并保存。"
            )

        async with self._session_factory() as session:
            duplicate = await session.scalar(
                select(SearchTool).where(
                    SearchTool.provider_type == provider_type,
                    SearchTool.endpoint == normalized_endpoint,
                )
            )
        if duplicate is not None:
            raise ConflictError("相同类型与端点的检索工具已存在。")

        probe = await self._probe(
            provider_type, normalized_endpoint, key
        )
        if key is not None and not probe["ok"]:
            raise ProviderConnectionError(
                f"连接测试失败，未保存：{probe['message']}"
            )

        tool_id = _new_tool_id()
        ciphertext = None
        if key is not None:
            try:
                ciphertext = self._vault.encrypt_scoped(
                    _VAULT_SCOPE, tool_id, key
                )
            except MasterKeyUnavailableError as exc:
                raise AppError(
                    "无法访问系统凭据管理器，密钥未保存。",
                    status_code=500,
                    code=50001,
                ) from exc

        tool = SearchTool(
            id=tool_id,
            name=display_name,
            provider_type=provider_type,
            endpoint=normalized_endpoint,
            api_key_ciphertext=ciphertext,
            api_key_hint=self._vault.hint(key) if key else None,
            status=(
                _STATUS_CONNECTED if probe["ok"] else _STATUS_ERROR
            ),
            last_test_at=utcnow(),
            last_latency_ms=probe["latency_ms"],
            last_error=None if probe["ok"] else probe["message"],
        )
        async with self._session_factory() as session:
            session.add(tool)
            await session.commit()
        return await self.get_snapshot()

    async def update_tool(
        self,
        tool_id: str,
        *,
        name: str | None,
        endpoint: str | None,
        api_key: str | None,
        status: str | None,
    ) -> dict:
        if status is not None and status not in {
            _STATUS_DISABLED,
            _STATUS_UNTESTED,
        }:
            raise ValidationError(
                "检索工具状态只能设置为 UNTESTED 或 DISABLED。"
            )

        async with self._session_factory() as session:
            tool = await self._load_tool(session, tool_id)
            spec = get_search_tool_spec(tool.provider_type)
            if spec is None:
                raise ValidationError(
                    f"不支持的检索工具类型：{tool.provider_type}"
                )
            target_endpoint = (
                self._normalize_endpoint(endpoint)
                if endpoint is not None
                else tool.endpoint
            )
            endpoint_changed = target_endpoint != tool.endpoint
            if endpoint_changed:
                duplicate = await session.scalar(
                    select(SearchTool).where(
                        SearchTool.provider_type == tool.provider_type,
                        SearchTool.endpoint == target_endpoint,
                        SearchTool.id != tool.id,
                    )
                )
                if duplicate is not None:
                    raise ConflictError(
                        "相同类型与端点的检索工具已存在。"
                    )

            key = (api_key or "").strip() or None
            if key is not None and len(key) < 8:
                raise ValidationError("API Key 长度异常，请检查后重试。")
            if (
                key is None
                and spec.requires_key
                and tool.api_key_ciphertext is None
            ):
                raise ValidationError(
                    f"{spec.name} 需要 API Key，请填写后测试并保存。"
                )
            provider_type = tool.provider_type
            display_name = (
                (name.strip() or spec.name) if name is not None else None
            )

        # Network probing happens outside the DB session.
        probe: dict | None = None
        if key is not None:
            probe = await self._probe(
                provider_type, target_endpoint, key
            )
            if not probe["ok"]:
                raise ProviderConnectionError(
                    f"连接测试失败，未保存：{probe['message']}"
                )

        async with self._session_factory() as session:
            tool = await self._load_tool(session, tool_id)
            if endpoint_changed:
                duplicate = await session.scalar(
                    select(SearchTool).where(
                        SearchTool.provider_type == tool.provider_type,
                        SearchTool.endpoint == target_endpoint,
                        SearchTool.id != tool.id,
                    )
                )
                if duplicate is not None:
                    raise ConflictError(
                        "相同类型与端点的检索工具已存在。"
                    )
            if display_name is not None:
                tool.name = display_name
            if endpoint_changed:
                tool.endpoint = target_endpoint
                tool.last_error = "端点已修改，请重新测试。"
                if tool.status != _STATUS_DISABLED:
                    tool.status = _STATUS_UNTESTED

            if key is not None:
                try:
                    tool.api_key_ciphertext = (
                        self._vault.encrypt_scoped(
                            _VAULT_SCOPE, tool.id, key
                        )
                    )
                except MasterKeyUnavailableError as exc:
                    raise AppError(
                        "无法访问系统凭据管理器，密钥未保存。",
                        status_code=500,
                        code=50001,
                    ) from exc
                tool.api_key_hint = self._vault.hint(key)
                tool.last_test_at = utcnow()
                tool.last_latency_ms = (
                    probe["latency_ms"] if probe else None
                )
                tool.last_error = None
                if tool.status != _STATUS_DISABLED:
                    tool.status = _STATUS_CONNECTED

            if status is not None:
                tool.status = status
                if status == _STATUS_UNTESTED:
                    tool.last_error = None
            tool.updated_at = utcnow()
            await session.commit()
        return await self.get_snapshot()

    async def delete_tool(self, tool_id: str) -> dict:
        async with self._session_factory() as session:
            tool = await self._load_tool(session, tool_id)
            await session.delete(tool)
            await session.commit()
        return await self.get_snapshot()

    async def test_tool(self, tool_id: str) -> dict:
        async with self._session_factory() as session:
            tool = await self._load_tool(session, tool_id)
            spec = get_search_tool_spec(tool.provider_type)
            provider_type = tool.provider_type
            endpoint = tool.endpoint
            blob = tool.api_key_ciphertext

        key: str | None = None
        if blob is not None:
            try:
                key = self._vault.decrypt_scoped(
                    _VAULT_SCOPE, tool_id, blob
                )
            except (
                SecretDecryptionError,
                MasterKeyUnavailableError,
            ) as exc:
                message = sanitize_message(str(exc))
                async with self._session_factory() as session:
                    tool = await self._load_tool(session, tool_id)
                    tool.last_test_at = utcnow()
                    tool.last_latency_ms = None
                    tool.last_error = message
                    if tool.status != _STATUS_DISABLED:
                        tool.status = _STATUS_ERROR
                    await session.commit()
                return {
                    "result": {
                        "ok": False,
                        "latency_ms": 0,
                        "message": message,
                    },
                    "snapshot": await self.get_snapshot(),
                }

        if spec is not None and spec.requires_key and key is None:
            message = "尚未保存 API Key。"
            async with self._session_factory() as session:
                tool = await self._load_tool(session, tool_id)
                tool.last_test_at = utcnow()
                tool.last_latency_ms = None
                tool.last_error = message
                if tool.status != _STATUS_DISABLED:
                    tool.status = _STATUS_ERROR
                await session.commit()
            return {
                "result": {
                    "ok": False,
                    "latency_ms": 0,
                    "message": message,
                },
                "snapshot": await self.get_snapshot(),
            }

        probe = await self._probe(provider_type, endpoint, key)
        async with self._session_factory() as session:
            tool = await self._load_tool(session, tool_id)
            tool.last_test_at = utcnow()
            tool.last_latency_ms = probe["latency_ms"]
            tool.last_error = None if probe["ok"] else probe["message"]
            if tool.status != _STATUS_DISABLED:
                tool.status = (
                    _STATUS_CONNECTED if probe["ok"] else _STATUS_ERROR
                )
            tool.updated_at = utcnow()
            await session.commit()
        return {
            "result": probe,
            "snapshot": await self.get_snapshot(),
        }

    # -------------------------------------------------------------- search
    async def availability(self) -> dict:
        """Report whether proposals can attempt an external verification.

        The proposal pipeline must distinguish "never configured" from
        "configured but turned off"; both skip verification, but the receipt
        text differs. A configured tool that is merely UNTESTED is not
        usable for verification either.
        """

        async with self._session_factory() as session:
            statuses = list(
                (
                    await session.execute(
                        select(SearchTool.status)
                    )
                )
                .scalars()
                .all()
            )
        configured = bool(statuses)
        enabled = any(
            status != _STATUS_DISABLED for status in statuses
        )
        connected = any(
            status == _STATUS_CONNECTED for status in statuses
        )
        return {
            "configured": configured,
            "enabled": enabled,
            "connected": connected,
        }

    async def search(
        self,
        *,
        query: str,
        max_results: int | None = None,
        include_domains: list[str] | None = None,
    ) -> dict:
        text = (query or "").strip()
        if not text:
            return {
                "provider": "none",
                "items": [],
                "degraded": True,
                "error_message": "检索关键词为空。",
                "latency_ms": 0,
            }
        async with self._session_factory() as session:
            tools = (
                await session.execute(
                    select(SearchTool)
                    .where(SearchTool.status == _STATUS_CONNECTED)
                    .order_by(
                        SearchTool.updated_at.desc(),
                        SearchTool.created_at.desc(),
                    )
                )
            ).scalars().all()
            candidates = [
                {
                    "id": tool.id,
                    "provider_type": tool.provider_type,
                    "endpoint": tool.endpoint,
                    "blob": tool.api_key_ciphertext,
                }
                for tool in tools
            ]

        if not candidates:
            return {
                "provider": "none",
                "items": [],
                "degraded": True,
                "error_message": (
                    "尚未配置可用的检索工具，请先在系统设置 → "
                    "检索与核验中配置并测试连接。"
                ),
                "latency_ms": 0,
            }

        last_error = "所有检索工具均不可用。"
        last_provider = candidates[0]["provider_type"].lower()
        # Bound fallback attempts by one shared deadline so a chain of
        # unreachable tools cannot exceed the capability/gate budget.
        deadline = time.monotonic() + self._settings.search_timeout_sec
        for candidate in candidates[:2]:
            remaining = deadline - time.monotonic()
            if remaining <= 0.2:
                break
            key: str | None = None
            if candidate["blob"] is not None:
                try:
                    key = self._vault.decrypt_scoped(
                        _VAULT_SCOPE,
                        candidate["id"],
                        candidate["blob"],
                    )
                except (
                    SecretDecryptionError,
                    MasterKeyUnavailableError,
                ):
                    last_error = (
                        "检索工具密钥无法解密，请在系统设置中重新保存。"
                    )
                    continue
            result = await run_search(
                provider_type=candidate["provider_type"],
                endpoint=candidate["endpoint"],
                api_key=key,
                query=text,
                max_results=(
                    max_results
                    if max_results is not None
                    else self._settings.search_max_results
                ),
                include_domains=include_domains,
                timeout_sec=min(
                    remaining, self._settings.search_timeout_sec
                ),
            )
            if not result.degraded:
                return result.as_dict()
            last_error = result.error_message or last_error
            last_provider = result.provider

        return {
            "provider": last_provider,
            "items": [],
            "degraded": True,
            "error_message": last_error,
            "latency_ms": 0,
        }

    # -------------------------------------------------------------- helpers
    async def _probe(
        self,
        provider_type: str,
        endpoint: str,
        api_key: str | None,
    ) -> dict:
        result = await run_search(
            provider_type=provider_type,
            endpoint=endpoint,
            api_key=api_key,
            query=_TEST_QUERY,
            max_results=1,
            include_domains=None,
            timeout_sec=self._settings.search_timeout_sec,
        )
        if result.degraded:
            return {
                "ok": False,
                "latency_ms": result.latency_ms,
                "message": result.error_message or "连接测试失败。",
            }
        return {
            "ok": True,
            "latency_ms": result.latency_ms,
            "message": (
                "连接成功，返回 "
                f"{len(result.items)} 条检索结果"
                f"（{result.latency_ms} ms）。"
            ),
        }

    @staticmethod
    def _normalize_endpoint(raw: str) -> str:
        try:
            return normalize_search_endpoint(raw)
        except InvalidSearchEndpoint as exc:
            raise ValidationError(str(exc)) from exc
