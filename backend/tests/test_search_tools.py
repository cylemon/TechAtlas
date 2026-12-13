from __future__ import annotations

import json

import pytest
import respx
from asgi_lifespan import LifespanManager
from httpx import Response
from sqlalchemy import select

from app.capabilities.base import CapabilityContext
from app.capabilities.builtin import WebSearchInput
from app.db.models import SearchTool
from tests.conftest import TEST_KEY

TAVILY_URL = "https://api.tavily.com/search"
SEARXNG_URL = "http://localhost:8080/search"


@pytest.fixture
async def running_app(app):
    async with LifespanManager(app):
        yield app


def _tavily_body(results: list[dict] | None = None) -> dict:
    return {
        "results": results
        if results is not None
        else [
            {
                "title": "GRPO paper",
                "url": "https://example.com/grpo",
                "content": "GRPO is a reinforcement learning method.",
                "published_date": "2025-01-02",
            }
        ]
    }


async def _create_tavily(client, *, endpoint: str = TAVILY_URL):
    return await client.post(
        "/api/v1/search-tools",
        json={
            "provider_type": "TAVILY",
            "name": "Primary Tavily",
            "endpoint": endpoint,
            "api_key": TEST_KEY,
        },
    )


async def test_search_tool_crud_masks_key_and_persists_encrypted(
    client, app
) -> None:
    with respx.mock(assert_all_called=False) as mock:
        mock.post(TAVILY_URL).mock(
            return_value=Response(200, json=_tavily_body())
        )
        response = await _create_tavily(client)

    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert len(payload["items"]) == 1
    item = payload["items"][0]
    assert item["status"] == "CONNECTED"
    assert item["has_key"] is True
    assert item["api_key_hint"] == "••••abcd"
    assert TEST_KEY not in response.text

    async with app.state.session_factory() as session:
        tool = (
            await session.execute(select(SearchTool))
        ).scalar_one()
    assert tool.api_key_ciphertext is not None
    assert TEST_KEY.encode() not in tool.api_key_ciphertext

    with respx.mock(assert_all_called=False) as mock:
        mock.post(TAVILY_URL).mock(
            return_value=Response(200, json=_tavily_body())
        )
        tested = await client.post(
            f"/api/v1/search-tools/{item['id']}/test"
        )
    assert tested.status_code == 200, tested.text
    assert tested.json()["data"]["result"]["ok"] is True

    disabled = await client.patch(
        f"/api/v1/search-tools/{item['id']}",
        json={"status": "DISABLED"},
    )
    assert disabled.status_code == 200, disabled.text
    assert disabled.json()["data"]["items"][0]["status"] == "DISABLED"
    degraded = await app.state.search_tool_service.search(
        query="anything"
    )
    assert degraded["degraded"] is True
    assert degraded["items"] == []

    deleted = await client.delete(
        f"/api/v1/search-tools/{item['id']}"
    )
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["data"]["items"] == []


async def test_failed_key_test_is_not_saved(client) -> None:
    with respx.mock(assert_all_called=False) as mock:
        mock.post(TAVILY_URL).mock(
            return_value=Response(401, json={"detail": "bad key"})
        )
        response = await _create_tavily(client)

    assert response.status_code == 502, response.text
    listing = await client.get("/api/v1/search-tools")
    assert listing.json()["data"]["items"] == []


async def test_searxng_keyless_tool_can_be_saved_and_tested(client) -> None:
    with respx.mock(assert_all_called=False) as mock:
        mock.get(SEARXNG_URL).mock(
            return_value=Response(
                200,
                json={
                    "results": [
                        {
                            "title": "SearXNG result",
                            "url": "https://example.org/result",
                            "content": "snippet",
                        }
                    ]
                },
            )
        )
        response = await client.post(
            "/api/v1/search-tools",
            json={
                "provider_type": "SEARXNG",
                "endpoint": "http://localhost:8080",
            },
        )

    assert response.status_code == 200, response.text
    item = response.json()["data"]["items"][0]
    assert item["status"] == "CONNECTED"
    assert item["has_key"] is False
    assert item["provider_name"] == "SearXNG"


async def test_web_search_capability_uses_connected_tool(
    running_app,
) -> None:
    app = running_app
    async with app.state.session_factory() as session:
        session.add(
            SearchTool(
                id="st_web",
                name="Tavily",
                provider_type="TAVILY",
                endpoint="https://api.tavily.com",
                api_key_ciphertext=app.state.vault.encrypt_scoped(
                    "search-tool", "st_web", TEST_KEY
                ),
                api_key_hint="••••abcd",
                status="CONNECTED",
            )
        )
        await session.commit()

    with respx.mock(assert_all_called=True) as mock:
        route = mock.post(TAVILY_URL).mock(
            return_value=Response(
                200,
                json=_tavily_body(
                    [
                        {
                            "title": "A paper",
                            "url": "https://arxiv.org/abs/2601.00001",
                            "content": "Agent reasoning results.",
                        },
                        {
                            "title": "Unsafe",
                            "url": "javascript:alert(1)",
                            "content": "ignored",
                        },
                    ]
                ),
            )
        )
        ctx = CapabilityContext(
            session_factory=app.state.session_factory,
            provider_router=app.state.provider_router,
            settings=app.state.settings,
            search_service=app.state.search_tool_service,
        )
        result = await app.state.tool_registry.run_capability(
            "web_search",
            WebSearchInput(query="agent reasoning", max_results=5),
            ctx,
        )

    assert route.called
    assert result["provider"] == "tavily"
    assert result["degraded"] is False
    assert len(result["items"]) == 1
    assert result["items"][0]["source_type"] == "arxiv"
    assert TEST_KEY not in json.dumps(result)


async def test_web_search_without_tools_is_degraded(running_app) -> None:
    app = running_app
    ctx = CapabilityContext(
        session_factory=app.state.session_factory,
        provider_router=app.state.provider_router,
        settings=app.state.settings,
        search_service=app.state.search_tool_service,
    )
    result = await app.state.tool_registry.run_capability(
        "web_search",
        WebSearchInput(query="anything"),
        ctx,
    )
    assert result["degraded"] is True
    assert result["items"] == []
    assert "尚未配置" in result["error_message"]
