from __future__ import annotations

import hashlib
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from difflib import get_close_matches
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from app.config import Settings
from app.db.base import utcnow
from app.db.models import LlmModel, LlmProvider, SystemConfig
from app.errors import (
    AppError,
    MasterKeyUnavailableError,
    NotFoundError,
    ProviderConnectionError,
    SecretDecryptionError,
    ValidationError,
)
from app.providers.base import BaseLLMProvider, sanitize_message
from app.providers.clients import build_provider_client
from app.providers.registry import (
    MODEL_KIND_CHAT,
    MODEL_KIND_EMBEDDING,
    PROVIDER_SPECS,
    ProviderSpec,
    classify_model_kind,
)
from app.providers.vault import SecretVault
from app.schemas.providers import (
    AvailableModelOut,
    ModelAuditOut,
    ModelDelta,
    ModelIssueOut,
    ModelOut,
    ProviderOut,
    ProvidersResponse,
    RemoteModelsResponse,
    StartupDefaultOut,
    TestProviderResponse,
    TestResultOut,
)

STARTUP_DEFAULT_KEY = "model.startup_default"
STARTUP_DEFAULT_DESCRIPTION = (
    "全局启动默认模型；须为某已连接供应商中已勾选的可用模型，启动时Atlas默认选中"
)

# Model-name suggestions are advisory, so only reasonably similar ids are
# offered instead of guessing for every mismatch.
_SUGGESTION_CUTOFF = 0.45
_MESSAGE_ISSUE_LIMIT = 3


@dataclass(frozen=True)
class ResolvedRuntime:
    provider_id: str
    provider_type: str
    model_id: str
    model_display_name: str
    endpoint: str
    timeout_sec: float
    config_revision: str


class ProviderService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        vault: SecretVault,
        settings: Settings,
        specs: tuple[ProviderSpec, ...] = PROVIDER_SPECS,
        client_factory: Callable[..., BaseLLMProvider] = build_provider_client,
    ) -> None:
        self._session_factory = session_factory
        self._vault = vault
        self._settings = settings
        self._specs = specs
        self._spec_map = {spec.provider_id: spec for spec in specs}
        self._client_factory = client_factory
        self._config_listener: Callable[[str], Awaitable[None]] | None = None

    def set_config_listener(
        self, listener: Callable[[str], Awaitable[None]] | None
    ) -> None:
        self._config_listener = listener

    async def _notify_config_changed(self, provider_id: str) -> None:
        if self._config_listener is not None:
            await self._config_listener(provider_id)

    # ------------------------------------------------------------------ seed
    async def startup(self) -> None:
        async with self._session_factory() as session:
            await self._seed_registry(session)
            await self._repair_startup_default(session)
            await session.commit()

    async def _seed_registry(self, session: AsyncSession) -> None:
        for spec in self._specs:
            provider = await session.get(LlmProvider, spec.provider_id)
            if provider is None:
                provider = LlmProvider(
                    provider_id=spec.provider_id,
                    endpoint=spec.default_endpoint,
                    connected=False,
                    needs_retest=False,
                )
                session.add(provider)
                await session.flush()

            existing_result = await session.execute(
                select(LlmModel).where(LlmModel.provider_id == spec.provider_id)
            )
            existing = {
                model.model_id: model for model in existing_result.scalars().all()
            }
            for model_spec in spec.models:
                if model_spec.model_id in existing:
                    continue
                session.add(
                    LlmModel(
                        provider_id=spec.provider_id,
                        model_id=model_spec.model_id,
                        display_name=model_spec.display_name,
                        is_custom=False,
                        model_kind=model_spec.kind,
                        enabled=True,
                        is_selected=False,
                        sort_order=model_spec.sort_order,
                    )
                )
            await session.flush()

        config = await session.get(SystemConfig, STARTUP_DEFAULT_KEY)
        if config is None:
            session.add(
                SystemConfig(
                    config_key=STARTUP_DEFAULT_KEY,
                    config_value=json.dumps(None),
                    value_type="JSON",
                    category="MODEL_PROVIDER",
                    description=STARTUP_DEFAULT_DESCRIPTION,
                )
            )
            await session.flush()

    # --------------------------------------------------------------- queries
    async def get_snapshot(self) -> ProvidersResponse:
        async with self._session_factory() as session:
            providers = await self._load_providers(session)
            stored = await self._read_startup_value(session)
            return self._build_snapshot(providers, stored)

    async def _load_providers(self, session: AsyncSession) -> list[LlmProvider]:
        result = await session.execute(
            select(LlmProvider)
            .options(selectinload(LlmProvider.models))
            .where(
                LlmProvider.provider_id.in_(
                    [spec.provider_id for spec in self._specs]
                )
            )
        )
        by_id = {provider.provider_id: provider for provider in result.scalars()}
        return [
            by_id[spec.provider_id]
            for spec in self._specs
            if spec.provider_id in by_id
        ]

    async def _load_provider(
        self, session: AsyncSession, provider_id: str
    ) -> LlmProvider:
        spec = self._spec_map.get(provider_id)
        if spec is None:
            raise NotFoundError(f"未知的模型供应商：{provider_id}")
        result = await session.execute(
            select(LlmProvider)
            .options(selectinload(LlmProvider.models))
            .where(LlmProvider.provider_id == provider_id)
        )
        provider = result.scalar_one_or_none()
        if provider is None:
            raise NotFoundError(f"模型供应商不存在：{provider_id}")
        return provider

    async def resolve_runtime(
        self, selection: dict[str, str] | None
    ) -> ResolvedRuntime:
        """Resolve a validated provider/model pair without exposing secrets.

        Explicit selections must point at a connected provider's selected,
        enabled, non-deleted model. Omitted selections follow the startup
        default fallback rules. Secret decryption happens separately, only
        when a runtime client is actually created.
        """
        async with self._session_factory() as session:
            providers = await self._load_providers(session)
            stored = await self._read_startup_value(session)

        by_id = {provider.provider_id: provider for provider in providers}
        if selection is not None:
            provider_id = selection.get("provider_id")
            model_id = selection.get("model_id")
            if not provider_id or not model_id:
                raise ValidationError(
                    "模型选择必须同时提供 provider_id 与 model_id。"
                )
            provider = by_id.get(provider_id)
            if provider is None:
                raise NotFoundError(f"未知的模型供应商：{provider_id}")
            if not self._is_connected_provider(provider):
                raise ValidationError(
                    "所选供应商尚未连接，请先完成密钥配置或连接测试。"
                )
            model = next(
                (
                    item
                    for item in self._selected_models(provider)
                    if item.model_id == model_id
                ),
                None,
            )
            if model is None:
                active = next(
                    (
                        item
                        for item in self._active_models(provider)
                        if item.model_id == model_id
                    ),
                    None,
                )
                if active is not None and active.model_kind != MODEL_KIND_CHAT:
                    raise ValidationError(
                        "所选模型是向量模型，不能用于对话。"
                    )
                raise ValidationError(
                    "所选模型不可用：必须属于已连接供应商、已勾选、启用且未删除。"
                )
        else:
            effective = self._resolve_startup_default(providers, stored)
            if effective is None:
                raise ValidationError(
                    "没有可用模型，请先在系统设置中连接供应商并勾选模型。"
                )
            provider = by_id[effective["provider_id"]]
            model = next(
                item
                for item in self._selected_models(provider)
                if item.model_id == effective["model_id"]
            )

        spec = self._spec_map[provider.provider_id]
        return self._runtime(provider, spec, model)

    async def resolve_embedding_runtime(
        self, provider_id: str, model_id: str
    ) -> ResolvedRuntime:
        """Resolve a provider/model pair for embeddings.

        Embedding models do not appear in the chat selector, so this path
        requires an enabled, non-deleted model but deliberately does not
        require ``is_selected`` or a startup-default entry.
        """
        async with self._session_factory() as session:
            provider = await self._load_provider(session, provider_id)
            if not self._is_connected_provider(provider):
                raise ValidationError(
                    "所选供应商尚未连接，请先完成密钥配置或连接测试。"
                )
            model = next(
                (
                    item
                    for item in self._active_models(
                        provider, kind=MODEL_KIND_EMBEDDING
                    )
                    if item.model_id == model_id
                ),
                None,
            )
            if model is None:
                raise ValidationError(
                    "所选向量模型不可用：必须属于已连接供应商、"
                    "用途为向量、已启用且未删除。"
                )
            spec = self._spec_map[provider.provider_id]
            return self._runtime(provider, spec, model)

    def _runtime(
        self,
        provider: LlmProvider,
        spec: ProviderSpec,
        model: LlmModel,
    ) -> ResolvedRuntime:
        cipher = provider.api_key_ciphertext or b""
        key_updated = (
            provider.key_updated_at.isoformat()
            if provider.key_updated_at is not None
            else ""
        )
        revision = hashlib.sha256(
            f"{spec.provider_type}|{provider.endpoint}|{key_updated}|"
            f"{cipher.hex()}".encode()
        ).hexdigest()[:16]
        return ResolvedRuntime(
            provider_id=provider.provider_id,
            provider_type=spec.provider_type,
            model_id=model.model_id,
            model_display_name=model.display_name,
            endpoint=provider.endpoint,
            timeout_sec=self._settings.llm_timeout_sec,
            config_revision=revision,
        )

    async def get_api_key(self, provider_id: str) -> str | None:
        spec = self._spec_map.get(provider_id)
        if spec is None:
            raise NotFoundError(f"未知的模型供应商：{provider_id}")
        async with self._session_factory() as session:
            provider = await self._load_provider(session, provider_id)
            blob = provider.api_key_ciphertext
        if blob is None:
            if spec.requires_key:
                raise ValidationError("尚未保存 API 密钥。")
            return None
        try:
            return self._vault.decrypt(provider_id, blob)
        except (SecretDecryptionError, MasterKeyUnavailableError) as exc:
            raise AppError(str(exc), status_code=409, code=40901) from exc

    # ---------------------------------------------------------- mutations
    async def update_provider(
        self, provider_id: str, payload_endpoint: str | None, deltas: list[ModelDelta] | None
    ) -> ProvidersResponse:
        endpoint_changed = False
        async with self._session_factory() as session:
            provider = await self._load_provider(session, provider_id)

            if payload_endpoint is not None:
                endpoint = self._normalize_endpoint(payload_endpoint)
                if endpoint != provider.endpoint:
                    provider.endpoint = endpoint
                    provider.needs_retest = True
                    endpoint_changed = True

            if deltas is not None:
                await self._apply_model_deltas(session, provider, deltas)

            await self._repair_startup_default(session)
            await session.commit()
        if endpoint_changed:
            await self._notify_config_changed(provider_id)
        return await self.get_snapshot()

    async def _apply_model_deltas(
        self, session: AsyncSession, provider: LlmProvider, deltas: list[ModelDelta]
    ) -> None:
        seen: set[str] = set()
        for delta in deltas:
            model_id = delta.model_id.strip()
            if not model_id:
                raise ValidationError("模型 ID 不能为空。")
            if model_id in seen:
                raise ValidationError(f"模型增量中重复出现：{model_id}")
            seen.add(model_id)
            if delta.deleted and delta.is_selected:
                raise ValidationError("不能勾选已删除的模型。")
            if delta.is_selected and delta.enabled is False:
                raise ValidationError("勾选的模型必须处于启用状态。")
            if delta.is_selected and delta.model_kind == MODEL_KIND_EMBEDDING:
                raise ValidationError(
                    "向量模型不能勾选到输入框模型选择器。"
                )

        existing = {model.model_id: model for model in provider.models}
        next_sort = max((model.sort_order for model in provider.models), default=-1) + 1

        for delta in deltas:
            model_id = delta.model_id.strip()
            model = existing.get(model_id)

            if delta.deleted:
                if model is not None and model.deleted_at is None:
                    model.deleted_at = utcnow()
                    model.is_selected = False
                continue

            if model is None:
                model = LlmModel(
                    provider_id=provider.provider_id,
                    model_id=model_id,
                    display_name=delta.display_name or model_id,
                    is_custom=True,
                    model_kind=delta.model_kind
                    or classify_model_kind(model_id),
                    enabled=delta.enabled is not False,
                    is_selected=False,
                    sort_order=next_sort,
                )
                next_sort += 1
                provider.models.append(model)
                existing[model_id] = model
            else:
                if model.deleted_at is not None:
                    model.deleted_at = None
                if delta.display_name is not None:
                    model.display_name = delta.display_name
                if delta.model_kind is not None:
                    model.model_kind = delta.model_kind
                if delta.enabled is not None:
                    model.enabled = delta.enabled
                    if not model.enabled:
                        model.is_selected = False

            if delta.is_selected is not None:
                model.is_selected = delta.is_selected
            if model.model_kind != MODEL_KIND_CHAT:
                if delta.is_selected:
                    raise ValidationError(
                        "向量模型不能勾选到输入框模型选择器。"
                    )
                model.is_selected = False
            if model.is_selected and (not model.enabled or model.deleted_at is not None):
                raise ValidationError("勾选的模型必须处于启用状态且未被删除。")

        await session.flush()

    async def save_key(
        self, provider_id: str, api_key: str
    ) -> TestProviderResponse:
        spec = self._spec_map.get(provider_id)
        if spec is None:
            raise NotFoundError(f"未知的模型供应商：{provider_id}")
        if not spec.requires_key:
            raise ValidationError("该供应商无需 API 密钥。")

        key = api_key.strip()
        if len(key) < 8:
            raise ValidationError("密钥长度异常，请检查后重试。")

        async with self._session_factory() as session:
            provider = await self._load_provider(session, provider_id)
            endpoint = provider.endpoint
            probe_model = self._probe_model(provider, spec)
            local_models = self._active_model_ids(provider)

        client = self._client_factory(
            spec=spec,
            endpoint=endpoint,
            api_key=key,
            probe_model=probe_model,
            timeout_sec=self._settings.health_timeout_sec,
        )
        try:
            result = await client.health_check()
        finally:
            await client.aclose()

        if not result.ok:
            raise ProviderConnectionError(result.message)

        audit = self._audit_models(local_models, result.remote_models)
        message = self._compose_test_message(
            result.message, audit, len(local_models), result.remote_models
        )

        try:
            ciphertext = self._vault.encrypt(provider_id, key)
        except MasterKeyUnavailableError as exc:
            raise AppError(
                "无法访问系统凭据管理器，密钥未保存。",
                status_code=500,
                code=50001,
            ) from exc

        async with self._session_factory() as session:
            provider = await self._load_provider(session, provider_id)
            provider.api_key_ciphertext = ciphertext
            provider.api_key_hint = self._vault.hint(key)
            provider.key_updated_at = utcnow()
            provider.connected = True
            provider.needs_retest = False
            provider.last_test_ok = True
            provider.last_test_latency_ms = result.latency_ms
            provider.last_test_message = message
            provider.last_test_at = utcnow()
            await self._repair_startup_default(session)
            await session.commit()

        await self._notify_config_changed(provider_id)
        return TestProviderResponse(
            result=self._test_result_out(result, audit, message),
            snapshot=await self.get_snapshot(),
        )

    async def test_provider(
        self,
        provider_id: str,
        transient_key: str | None = None,
        endpoint_override: str | None = None,
    ) -> TestProviderResponse:
        spec = self._spec_map.get(provider_id)
        if spec is None:
            raise NotFoundError(f"未知的模型供应商：{provider_id}")

        transient = transient_key.strip() if transient_key else None
        if transient is not None and len(transient) < 8:
            raise ValidationError("密钥长度异常，请检查后重试。")

        async with self._session_factory() as session:
            provider = await self._load_provider(session, provider_id)
            endpoint = (
                self._normalize_endpoint(endpoint_override)
                if endpoint_override
                else provider.endpoint
            )
            probe_model = self._probe_model(provider, spec)
            local_models = self._active_model_ids(provider)
            stored_key: str | None = None
            if transient is None and spec.requires_key:
                if not provider.api_key_ciphertext:
                    raise ValidationError("尚未保存 API 密钥。")
                try:
                    stored_key = self._vault.decrypt(
                        provider_id, provider.api_key_ciphertext
                    )
                except (SecretDecryptionError, MasterKeyUnavailableError) as exc:
                    raise AppError(str(exc), status_code=409, code=40901) from exc

        effective_key = transient if transient is not None else stored_key
        client = self._client_factory(
            spec=spec,
            endpoint=endpoint,
            api_key=effective_key,
            probe_model=probe_model,
            timeout_sec=self._settings.health_timeout_sec,
        )
        try:
            result = await client.health_check()
        finally:
            await client.aclose()

        audit = self._audit_models(
            local_models, result.remote_models if result.ok else None
        )
        message = (
            self._compose_test_message(
                result.message,
                audit,
                len(local_models),
                result.remote_models,
            )
            if result.ok
            else result.message
        )

        # A transient key is only tested; saving it remains an explicit PUT.
        if transient is not None:
            snapshot = await self.get_snapshot()
            return TestProviderResponse(
                result=self._test_result_out(result, audit, message),
                snapshot=snapshot,
            )

        endpoint_changed = False
        async with self._session_factory() as session:
            provider = await self._load_provider(session, provider_id)
            if endpoint_override:
                normalized = self._normalize_endpoint(endpoint_override)
                if normalized != provider.endpoint:
                    provider.endpoint = normalized
                    endpoint_changed = True
            provider.connected = result.ok
            provider.needs_retest = False
            provider.last_test_ok = result.ok
            provider.last_test_latency_ms = result.latency_ms
            provider.last_test_message = message
            provider.last_test_at = utcnow()
            await self._repair_startup_default(session)
            await session.commit()

        if endpoint_changed:
            await self._notify_config_changed(provider_id)
        return TestProviderResponse(
            result=self._test_result_out(result, audit, message),
            snapshot=await self.get_snapshot(),
        )

    async def fetch_remote_models(
        self, provider_id: str
    ) -> RemoteModelsResponse:
        """Fetch the provider's live model catalog without spending tokens."""
        spec = self._spec_map.get(provider_id)
        if spec is None:
            raise NotFoundError(f"未知的模型供应商：{provider_id}")

        async with self._session_factory() as session:
            provider = await self._load_provider(session, provider_id)
            endpoint = provider.endpoint
            probe_model = self._probe_model(provider, spec)

        api_key = await self.get_api_key(provider_id)
        client = self._client_factory(
            spec=spec,
            endpoint=endpoint,
            api_key=api_key,
            probe_model=probe_model,
            timeout_sec=self._settings.health_timeout_sec,
        )
        try:
            models = await client.list_models()
        finally:
            await client.aclose()

        if models is None:
            raise ValidationError(
                "该服务端点未提供模型列表接口，无法自动获取模型名称，请手动输入。"
            )
        return RemoteModelsResponse(
            provider_id=provider_id,
            models=models,
            model_kinds={
                name: classify_model_kind(name) for name in models
            },
        )

    async def remove_key(self, provider_id: str) -> ProvidersResponse:
        spec = self._spec_map.get(provider_id)
        if spec is None:
            raise NotFoundError(f"未知的模型供应商：{provider_id}")
        if not spec.requires_key:
            raise ValidationError("该供应商无需 API 密钥。")

        async with self._session_factory() as session:
            provider = await self._load_provider(session, provider_id)
            provider.api_key_ciphertext = None
            provider.api_key_hint = None
            provider.key_updated_at = None
            provider.connected = False
            provider.needs_retest = False
            provider.last_test_ok = None
            provider.last_test_latency_ms = None
            provider.last_test_message = None
            provider.last_test_at = None
            await self._repair_startup_default(session)
            await session.commit()
        await self._notify_config_changed(provider_id)
        return await self.get_snapshot()

    async def set_startup_default(
        self, provider_id: str, model_id: str
    ) -> ProvidersResponse:
        async with self._session_factory() as session:
            providers = await self._load_providers(session)
            provider = next(
                (item for item in providers if item.provider_id == provider_id),
                None,
            )
            if provider is None:
                raise NotFoundError(f"未知的模型供应商：{provider_id}")
            if not self._is_connected_provider(provider):
                raise ValidationError("启动默认模型必须属于已连接的供应商。")
            selected_model = next(
                (
                    model
                    for model in self._selected_models(provider)
                    if model.model_id == model_id
                ),
                None,
            )
            if selected_model is None:
                raise ValidationError("启动默认模型必须是该供应商中已勾选的可用模型。")

            await self._write_startup_value(
                session, {"provider_id": provider_id, "model_id": model_id}
            )
            await session.commit()
        return await self.get_snapshot()

    # ---------------------------------------------------------- state helpers
    async def _repair_startup_default(self, session: AsyncSession) -> None:
        providers = await self._load_providers(session)
        stored = await self._read_startup_value(session)
        effective = self._resolve_startup_default(providers, stored)
        if effective != stored:
            await self._write_startup_value(session, effective)

    async def _read_startup_value(
        self, session: AsyncSession
    ) -> dict[str, str] | None:
        config = await session.get(SystemConfig, STARTUP_DEFAULT_KEY)
        if config is None:
            return None
        try:
            payload = json.loads(config.config_value)
        except (TypeError, json.JSONDecodeError):
            return None
        if (
            isinstance(payload, dict)
            and isinstance(payload.get("provider_id"), str)
            and isinstance(payload.get("model_id"), str)
        ):
            return {
                "provider_id": payload["provider_id"],
                "model_id": payload["model_id"],
            }
        return None

    async def _write_startup_value(
        self, session: AsyncSession, value: dict[str, str] | None
    ) -> None:
        config = await session.get(SystemConfig, STARTUP_DEFAULT_KEY)
        serialized = json.dumps(value, ensure_ascii=False)
        if config is None:
            session.add(
                SystemConfig(
                    config_key=STARTUP_DEFAULT_KEY,
                    config_value=serialized,
                    value_type="JSON",
                    category="MODEL_PROVIDER",
                    description=STARTUP_DEFAULT_DESCRIPTION,
                )
            )
        else:
            config.config_value = serialized
            config.value_type = "JSON"
            config.category = "MODEL_PROVIDER"
            config.description = STARTUP_DEFAULT_DESCRIPTION
            config.updated_at = utcnow()
        await session.flush()

    def _resolve_startup_default(
        self, providers: list[LlmProvider], stored: dict[str, str] | None
    ) -> dict[str, str] | None:
        by_id = {provider.provider_id: provider for provider in providers}

        if stored:
            provider = by_id.get(stored["provider_id"])
            if provider is not None and self._is_connected_provider(provider):
                selected = self._selected_models(provider)
                if any(model.model_id == stored["model_id"] for model in selected):
                    return {
                        "provider_id": provider.provider_id,
                        "model_id": stored["model_id"],
                    }
                if selected:
                    # Keep the startup model on the same provider when one of
                    # its other checked models is still available.
                    return {
                        "provider_id": provider.provider_id,
                        "model_id": selected[0].model_id,
                    }

        for provider in providers:
            if not self._is_connected_provider(provider):
                continue
            selected = self._selected_models(provider)
            if selected:
                return {
                    "provider_id": provider.provider_id,
                    "model_id": selected[0].model_id,
                }
        return None

    def _build_snapshot(
        self, providers: list[LlmProvider], stored: dict[str, str] | None
    ) -> ProvidersResponse:
        effective = self._resolve_startup_default(providers, stored)
        startup_default = (
            StartupDefaultOut(**effective) if effective is not None else None
        )

        provider_dtos = []
        available = []
        for provider in providers:
            spec = self._spec_map[provider.provider_id]
            provider_dtos.append(self._provider_dto(provider, spec))
            if not self._is_connected_provider(provider):
                continue
            for selected_model in self._selected_models(provider):
                available.append(
                    AvailableModelOut(
                        provider_id=provider.provider_id,
                        provider_name=spec.name,
                        model_id=selected_model.model_id,
                        display_name=selected_model.display_name,
                        is_startup_default=(
                            effective is not None
                            and effective["provider_id"] == provider.provider_id
                            and effective["model_id"] == selected_model.model_id
                        ),
                    )
                )

        return ProvidersResponse(
            providers=provider_dtos,
            startup_default=startup_default,
            available_models=available,
        )

    def _provider_dto(
        self, provider: LlmProvider, spec: ProviderSpec
    ) -> ProviderOut:
        has_key = bool(provider.api_key_ciphertext)
        return ProviderOut(
            provider_id=provider.provider_id,
            name=spec.name,
            provider_type=spec.provider_type,
            requires_key=spec.requires_key,
            apply_url=spec.apply_url,
            apply_text=spec.apply_text,
            endpoint=provider.endpoint,
            has_key=has_key,
            api_key_hint=provider.api_key_hint if has_key else None,
            connected=provider.connected,
            needs_retest=provider.needs_retest,
            last_test_ok=provider.last_test_ok,
            last_test_latency_ms=provider.last_test_latency_ms,
            last_test_message=provider.last_test_message,
            last_test_at=provider.last_test_at,
            status=self._status(provider, spec),
            models=[
                ModelOut(
                    model_id=model.model_id,
                    display_name=model.display_name,
                    is_custom=model.is_custom,
                    model_kind=model.model_kind,
                    enabled=model.enabled,
                    is_selected=model.is_selected,
                    sort_order=model.sort_order,
                )
                for model in self._active_models(provider)
            ],
        )

    @staticmethod
    def _status(provider: LlmProvider, spec: ProviderSpec) -> str:
        if spec.requires_key and not provider.api_key_ciphertext:
            return "NOT_CONFIGURED"
        if provider.needs_retest:
            return "NEEDS_RETEST"
        if provider.last_test_ok is False:
            return "TEST_FAILED"
        if provider.connected:
            return "CONNECTED"
        if not spec.requires_key:
            return "NO_KEY_REQUIRED"
        return "NOT_CONFIGURED"

    def _is_connected_provider(self, provider: LlmProvider) -> bool:
        spec = self._spec_map.get(provider.provider_id)
        if spec is None:
            return False
        return provider.connected and (
            not spec.requires_key
            or provider.api_key_ciphertext is not None
        )

    @staticmethod
    def _active_models(
        provider: LlmProvider, *, kind: str | None = None
    ) -> list[LlmModel]:
        return sorted(
            (
                model
                for model in provider.models
                if model.deleted_at is None
                and model.enabled
                and (kind is None or model.model_kind == kind)
            ),
            key=lambda model: (model.sort_order, model.id or 0),
        )

    @staticmethod
    def _selected_models(provider: LlmProvider) -> list[LlmModel]:
        return [
            model
            for model in ProviderService._active_models(
                provider, kind=MODEL_KIND_CHAT
            )
            if model.is_selected
        ]

    @staticmethod
    def _active_model_ids(provider: LlmProvider) -> list[str]:
        return [
            model.model_id for model in ProviderService._active_models(provider)
        ]

    @staticmethod
    def _model_match_key(model_id: str) -> str:
        """Exact-name comparison key; Ollama's implicit ``:latest`` is equal.

        Case is intentionally preserved: provider model ids are generally
        case-sensitive, and an ill-cased id would still fail at chat time.
        """
        normalized = model_id.strip()
        if normalized.lower().endswith(":latest"):
            normalized = normalized[: -len(":latest")]
        return normalized

    @classmethod
    def _audit_models(
        cls,
        local_models: list[str],
        remote_models: list[str] | None,
    ) -> ModelAuditOut:
        """Match enabled local model ids against the provider catalog."""
        if remote_models is None:
            return ModelAuditOut(performed=False)
        remote = [name.strip() for name in remote_models if name.strip()]
        if not remote:
            return ModelAuditOut(performed=False)

        exact_names = {cls._model_match_key(name) for name in remote}
        by_lower = {
            cls._model_match_key(name).lower(): name for name in remote
        }
        # Prefer suggesting an equivalent id that already exists locally, so
        # fixing a typo reuses the configured row instead of adding a
        # near-duplicate such as ``qwen2.5`` plus ``qwen2.5:latest``.
        valid_local: dict[str, str] = {}
        for name in local_models:
            if cls._model_match_key(name) not in exact_names:
                continue
            key = cls._model_match_key(name).lower()
            current = valid_local.get(key)
            if current is None or (
                current.lower().endswith(":latest")
                and not name.lower().endswith(":latest")
            ):
                valid_local[key] = name
        issues: list[ModelIssueOut] = []
        for model_id in local_models:
            if cls._model_match_key(model_id) in exact_names:
                continue
            issues.append(
                ModelIssueOut(
                    model_id=model_id,
                    suggestion=cls._suggest_model(
                        model_id, by_lower, valid_local
                    ),
                )
            )
        return ModelAuditOut(
            performed=True,
            remote_models=remote,
            model_kinds={
                name: classify_model_kind(name) for name in remote
            },
            issues=issues,
        )

    @classmethod
    def _suggest_model(
        cls,
        model_id: str,
        remote_by_lower: dict[str, str],
        valid_local: dict[str, str],
    ) -> str | None:
        matches = get_close_matches(
            cls._model_match_key(model_id).lower(),
            list(remote_by_lower),
            n=1,
            cutoff=_SUGGESTION_CUTOFF,
        )
        if not matches:
            return None
        candidate = remote_by_lower[matches[0]]
        equivalent = valid_local.get(cls._model_match_key(candidate).lower())
        return equivalent or candidate

    @classmethod
    def _compose_test_message(
        cls,
        base: str,
        audit: ModelAuditOut,
        local_count: int,
        remote_models: list[str] | None,
    ) -> str:
        if not audit.performed:
            reason = (
                "该服务端点未提供模型列表接口，未能校验模型名称。"
                if remote_models is None
                else "服务端未返回任何模型，未能校验模型名称。"
            )
            return sanitize_message(f"{base}；{reason}")

        if audit.issues:
            parts: list[str] = []
            for issue in audit.issues[:_MESSAGE_ISSUE_LIMIT]:
                if issue.suggestion:
                    parts.append(f"{issue.model_id}（建议 {issue.suggestion}）")
                else:
                    parts.append(issue.model_id)
            suffix = "等" if len(audit.issues) > _MESSAGE_ISSUE_LIMIT else ""
            return sanitize_message(
                f"{base}；{len(audit.issues)} 个模型名称不可用："
                f"{'、'.join(parts)}{suffix}。"
            )

        if local_count == 0:
            return sanitize_message(
                f"{base}；服务端返回 {len(audit.remote_models)} 个模型，"
                "可在「获取可用模型」中挑选。"
            )
        return sanitize_message(f"{base}；已校验 {local_count} 个模型名称，均可用。")

    @staticmethod
    def _test_result_out(
        result, audit: ModelAuditOut, message: str
    ) -> TestResultOut:
        return TestResultOut(
            ok=result.ok,
            latency_ms=result.latency_ms,
            message=message,
            model_audit=audit if result.ok else None,
        )

    @staticmethod
    def _probe_model(provider: LlmProvider, spec: ProviderSpec) -> str | None:
        active = ProviderService._active_models(
            provider, kind=MODEL_KIND_CHAT
        )
        if active:
            return active[0].model_id
        fallback = spec.default_chat_model()
        return fallback.model_id if fallback else None

    @staticmethod
    def _normalize_endpoint(value: str) -> str:
        endpoint = value.strip()
        if not endpoint:
            raise ValidationError("服务端点不能为空。")
        parts = urlsplit(endpoint)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise ValidationError("服务端点需以 http:// 或 https:// 开头。")
        return endpoint.rstrip("/")
