from __future__ import annotations

from pathlib import Path

import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient

from app.config import Settings
from app.main import create_app
from app.providers.vault import InMemoryMasterKeyStore, SecretVault

TEST_KEY = "sk-test-1234567890abcd"


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        db_path=tmp_path / "techatlas-test.db",
        keyring_service="techatlas-test",
        keyring_username="test-master-key",
        # Scheduler ticks are driven explicitly in tests.
        source_scheduler_interval_sec=3600,
        extraction_scheduler_interval_sec=3600,
        background_job_interval_sec=3600,
        embedding_index_interval_sec=3600,
        briefing_scheduler_interval_sec=3600,
        briefing_reconcile_interval_sec=3600,
    )


@pytest.fixture
def vault() -> SecretVault:
    return SecretVault(InMemoryMasterKeyStore(b"k" * 32))


@pytest.fixture
async def app(settings: Settings, vault: SecretVault):
    return create_app(settings=settings, vault=vault)


@pytest.fixture
async def client(app):
    async with LifespanManager(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport,
            base_url="http://techatlas.test",
        ) as http_client:
            yield http_client


def provider_by_id(snapshot: dict, provider_id: str) -> dict:
    return next(
        item
        for item in snapshot["providers"]
        if item["provider_id"] == provider_id
    )
