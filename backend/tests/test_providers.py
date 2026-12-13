from __future__ import annotations

import respx
from httpx import Response
from sqlalchemy import select

from app.db.models import LlmModel, LlmProvider
from app.main import create_app
from app.providers.vault import SecretVault
from tests.conftest import TEST_KEY, provider_by_id

DEEPSEEK_MODELS = "https://api.deepseek.com/models"
DEEPSEEK_CHAT = "https://api.deepseek.com/chat/completions"
KIMI_MODELS = "https://api.moonshot.cn/v1/models"
OLLAMA_TAGS = "http://localhost:11434/api/tags"


async def _save_key(client, provider_id: str = "deepseek") -> dict:
    with respx.mock(assert_all_called=False) as mock:
        if provider_id == "deepseek":
            mock.get(DEEPSEEK_MODELS).mock(
                return_value=Response(200, json={"data": []})
            )
        else:
            mock.get(KIMI_MODELS).mock(
                return_value=Response(200, json={"data": []})
            )
        response = await client.put(
            f"/api/v1/providers/{provider_id}/key",
            json={"api_key": TEST_KEY},
        )
    assert response.status_code == 200, response.text
    return response.json()["data"]["snapshot"]


async def _set_selection(
    client,
    provider_id: str,
    selection: dict[str, bool],
) -> dict:
    response = await client.patch(
        f"/api/v1/providers/{provider_id}",
        json={
            "models": [
                {"model_id": model_id, "is_selected": selected}
                for model_id, selected in selection.items()
            ]
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _model(snapshot: dict, provider_id: str, model_id: str) -> dict:
    provider = provider_by_id(snapshot, provider_id)
    return next(m for m in provider["models"] if m["model_id"] == model_id)


async def test_seed_creates_providers_without_selection(client) -> None:
    response = await client.get("/api/v1/providers")
    assert response.status_code == 200
    snapshot = response.json()["data"]

    assert [p["provider_id"] for p in snapshot["providers"]] == [
        "deepseek",
        "kimi",
        "minimax",
        "qwen",
        "zai",
        "siliconflow",
        "ollama",
    ]
    deepseek = provider_by_id(snapshot, "deepseek")
    assert deepseek["status"] == "NOT_CONFIGURED"
    assert [m["model_id"] for m in deepseek["models"]] == [
        "deepseek-chat",
        "deepseek-reasoner",
    ]
    assert all(m["is_selected"] is False for m in deepseek["models"])
    qwen = provider_by_id(snapshot, "qwen")
    assert [m["model_kind"] for m in qwen["models"]] == [
        "CHAT",
        "CHAT",
        "EMBEDDING",
        "EMBEDDING",
    ]
    assert [m["model_id"] for m in qwen["models"] if m["model_kind"] == "EMBEDDING"] == [
        "text-embedding-v4",
        "text-embedding-v3",
    ]
    siliconflow = provider_by_id(snapshot, "siliconflow")
    assert [
        m["model_id"]
        for m in siliconflow["models"]
        if m["model_kind"] == "EMBEDDING"
    ] == [
        "BAAI/bge-m3",
        "BAAI/bge-large-zh-v1.5",
        "Qwen/Qwen3-Embedding-0.6B",
        "Qwen/Qwen3-Embedding-8B",
    ]
    ollama = provider_by_id(snapshot, "ollama")
    assert [
        m["model_id"]
        for m in ollama["models"]
        if m["model_kind"] == "EMBEDDING"
    ] == ["nomic-embed-text", "bge-m3"]
    assert ollama["status"] == "NO_KEY_REQUIRED"
    # No provider is connected on a fresh install, so there is no startup
    # default and the Atlas selector must remain empty.
    assert snapshot["startup_default"] is None
    assert snapshot["available_models"] == []


async def test_embedding_models_cannot_enter_chat_selector(client) -> None:
    response = await client.patch(
        "/api/v1/providers/qwen",
        json={
            "models": [
                {"model_id": "text-embedding-v4", "is_selected": True}
            ]
        },
    )
    assert response.status_code == 422
    assert "向量模型" in response.json()["message"]

    response = await client.patch(
        "/api/v1/providers/qwen",
        json={
            "models": [
                {"model_id": "new-embedding-model", "is_selected": True}
            ]
        },
    )
    assert response.status_code == 422
    assert "向量模型" in response.json()["message"]


async def test_save_key_tests_then_encrypts_without_plaintext(client, app) -> None:
    snapshot = await _save_key(client)
    deepseek = provider_by_id(snapshot, "deepseek")

    assert deepseek["has_key"] is True
    assert deepseek["connected"] is True
    assert deepseek["status"] == "CONNECTED"
    assert deepseek["api_key_hint"].endswith("abcd")
    # A key alone does not expose any model: the user must check the model.
    assert snapshot["startup_default"] is None
    assert snapshot["available_models"] == []

    snapshot = await _set_selection(client, "deepseek", {"deepseek-chat": True})
    assert _model(snapshot, "deepseek", "deepseek-chat")["is_selected"] is True
    assert snapshot["startup_default"] == {
        "provider_id": "deepseek",
        "model_id": "deepseek-chat",
    }
    assert snapshot["available_models"] == [
        {
            "provider_id": "deepseek",
            "provider_name": "DeepSeek",
            "model_id": "deepseek-chat",
            "display_name": "deepseek-chat",
            "is_startup_default": True,
        }
    ]

    response = await client.get("/api/v1/providers")
    assert TEST_KEY not in response.text

    async with app.state.session_factory() as session:
        provider = await session.get(LlmProvider, "deepseek")
        assert provider.api_key_ciphertext
        assert TEST_KEY.encode() not in provider.api_key_ciphertext
        assert provider.api_key_hint.endswith("abcd")


async def test_failed_key_test_never_persists(client, app) -> None:
    with respx.mock(assert_all_called=False) as mock:
        mock.get(DEEPSEEK_MODELS).mock(return_value=Response(401, json={}))
        response = await client.put(
            "/api/v1/providers/deepseek/key",
            json={"api_key": TEST_KEY},
        )

    assert response.status_code == 502
    assert "密钥" in response.json()["message"]
    assert TEST_KEY not in response.text

    async with app.state.session_factory() as session:
        provider = await session.get(LlmProvider, "deepseek")
        assert provider.api_key_ciphertext is None
        assert provider.connected is False

    snapshot = (await client.get("/api/v1/providers")).json()["data"]
    assert provider_by_id(snapshot, "deepseek")["status"] == "NOT_CONFIGURED"


async def test_retest_failure_keeps_ciphertext_and_marks_failed(client, app) -> None:
    await _save_key(client)
    await _set_selection(client, "deepseek", {"deepseek-chat": True})
    with respx.mock(assert_all_called=False) as mock:
        mock.get(DEEPSEEK_MODELS).mock(return_value=Response(500, json={}))
        response = await client.post("/api/v1/providers/deepseek/test")

    assert response.status_code == 200
    body = response.json()["data"]
    assert body["result"]["ok"] is False
    deepseek = provider_by_id(body["snapshot"], "deepseek")
    assert deepseek["has_key"] is True
    assert deepseek["connected"] is False
    assert deepseek["status"] == "TEST_FAILED"
    assert deepseek["last_test_ok"] is False
    assert _model(body["snapshot"], "deepseek", "deepseek-chat")[
        "is_selected"
    ] is True
    assert body["snapshot"]["startup_default"] is None
    assert body["snapshot"]["available_models"] == []

    async with app.state.session_factory() as session:
        provider = await session.get(LlmProvider, "deepseek")
        assert provider.api_key_ciphertext is not None


async def test_endpoint_change_requires_retest(client) -> None:
    await _save_key(client)
    proxy_endpoint = "https://proxy.example.com/v1"
    response = await client.patch(
        "/api/v1/providers/deepseek",
        json={"endpoint": proxy_endpoint},
    )
    assert response.status_code == 200
    deepseek = provider_by_id(response.json()["data"], "deepseek")
    assert deepseek["endpoint"] == proxy_endpoint
    assert deepseek["status"] == "NEEDS_RETEST"
    assert deepseek["needs_retest"] is True

    with respx.mock(assert_all_called=False) as mock:
        mock.get(f"{proxy_endpoint}/models").mock(
            return_value=Response(200, json={"data": []})
        )
        tested = await client.post("/api/v1/providers/deepseek/test")
    deepseek = provider_by_id(tested.json()["data"]["snapshot"], "deepseek")
    assert deepseek["status"] == "CONNECTED"
    assert deepseek["needs_retest"] is False


async def test_remove_key_disconnects_and_clears_startup_default(client, app) -> None:
    await _save_key(client)
    await _set_selection(client, "deepseek", {"deepseek-chat": True})
    response = await client.delete("/api/v1/providers/deepseek/key")
    assert response.status_code == 200
    snapshot = response.json()["data"]
    deepseek = provider_by_id(snapshot, "deepseek")
    assert deepseek["has_key"] is False
    assert deepseek["connected"] is False
    assert deepseek["status"] == "NOT_CONFIGURED"
    assert _model(snapshot, "deepseek", "deepseek-chat")["is_selected"] is True
    assert snapshot["startup_default"] is None
    assert snapshot["available_models"] == []

    async with app.state.session_factory() as session:
        provider = await session.get(LlmProvider, "deepseek")
        assert provider.api_key_ciphertext is None


async def test_model_add_select_delete_and_repair(client) -> None:
    response = await client.patch(
        "/api/v1/providers/deepseek",
        json={
            "models": [
                {
                    "model_id": "my-model",
                    "display_name": "My Model",
                }
            ]
        },
    )
    assert response.status_code == 200
    snapshot = response.json()["data"]
    my_model = _model(snapshot, "deepseek", "my-model")
    assert my_model["is_custom"] is True
    assert my_model["display_name"] == "My Model"
    assert my_model["is_selected"] is False

    # Selecting models works without a key, but they stay out of the Atlas
    # selector until the provider is connected.
    snapshot = await _set_selection(client, "deepseek", {"my-model": True})
    assert _model(snapshot, "deepseek", "my-model")["is_selected"] is True
    assert snapshot["startup_default"] is None
    assert snapshot["available_models"] == []

    await _save_key(client)
    snapshot = (await client.get("/api/v1/providers")).json()["data"]
    assert snapshot["startup_default"] == {
        "provider_id": "deepseek",
        "model_id": "my-model",
    }

    # A second checked model joins the selector without stealing the startup
    # default, which stays on the first checked model.
    snapshot = await _set_selection(client, "deepseek", {"deepseek-chat": True})
    assert [m["model_id"] for m in snapshot["available_models"]] == [
        "deepseek-chat",
        "my-model",
    ]
    assert snapshot["startup_default"] == {
        "provider_id": "deepseek",
        "model_id": "my-model",
    }

    # Unchecking the startup model keeps the provider's next checked model.
    snapshot = await _set_selection(client, "deepseek", {"my-model": False})
    assert snapshot["startup_default"] == {
        "provider_id": "deepseek",
        "model_id": "deepseek-chat",
    }

    response = await client.patch(
        "/api/v1/providers/deepseek",
        json={"models": [{"model_id": "deepseek-chat", "deleted": True}]},
    )
    snapshot = response.json()["data"]
    assert all(
        m["model_id"] != "deepseek-chat" for m in provider_by_id(snapshot, "deepseek")["models"]
    )
    assert snapshot["startup_default"] is None
    assert snapshot["available_models"] == []


async def test_deleted_builtin_model_not_restored_by_reseed(
    client, app, settings, vault: SecretVault
) -> None:
    response = await client.patch(
        "/api/v1/providers/deepseek",
        json={"models": [{"model_id": "deepseek-reasoner", "deleted": True}]},
    )
    assert response.status_code == 200

    # Simulate a full process restart against the same SQLite file.
    restarted = create_app(settings=settings, vault=vault)
    from asgi_lifespan import LifespanManager
    from httpx import ASGITransport, AsyncClient

    async with LifespanManager(restarted):
        transport = ASGITransport(app=restarted)
        async with AsyncClient(
            transport=transport, base_url="http://techatlas.test"
        ) as restarted_client:
            snapshot = (await restarted_client.get("/api/v1/providers")).json()["data"]

    deepseek = provider_by_id(snapshot, "deepseek")
    assert all(m["model_id"] != "deepseek-reasoner" for m in deepseek["models"])

    # A manual re-add of the same model id revives the original row rather
    # than creating a duplicate, and it returns unchecked.
    response = await client.patch(
        "/api/v1/providers/deepseek",
        json={"models": [{"model_id": "deepseek-reasoner"}]},
    )
    snapshot = response.json()["data"]
    assert _model(snapshot, "deepseek", "deepseek-reasoner")["is_selected"] is False

    async with app.state.session_factory() as session:
        rows = (
            await session.execute(
                select(LlmModel).where(
                    LlmModel.provider_id == "deepseek",
                    LlmModel.model_id == "deepseek-reasoner",
                )
            )
        ).scalars().all()
        assert len(rows) == 1


async def test_startup_default_follows_checked_models_and_fallback(client) -> None:
    await _save_key(client, "deepseek")
    await _save_key(client, "kimi")
    await _set_selection(
        client,
        "deepseek",
        {"deepseek-chat": True},
    )
    await _set_selection(
        client,
        "kimi",
        {"kimi-k2-0905-preview": True},
    )

    response = await client.put(
        "/api/v1/providers/startup-default",
        json={
            "provider_id": "kimi",
            "model_id": "kimi-k2-0905-preview",
        },
    )
    assert response.status_code == 200
    assert response.json()["data"]["startup_default"] == {
        "provider_id": "kimi",
        "model_id": "kimi-k2-0905-preview",
    }

    # The startup model was removed: Kimi has no other checked model, so the
    # fallback moves to the first available checked model globally.
    response = await client.patch(
        "/api/v1/providers/kimi",
        json={"models": [{"model_id": "kimi-k2-0905-preview", "deleted": True}]},
    )
    assert response.status_code == 200
    assert response.json()["data"]["startup_default"] == {
        "provider_id": "deepseek",
        "model_id": "deepseek-chat",
    }

    response = await client.delete("/api/v1/providers/deepseek/key")
    assert response.status_code == 200
    assert response.json()["data"]["startup_default"] is None
    assert response.json()["data"]["available_models"] == []


async def test_startup_default_validation(client) -> None:
    await _save_key(client, "deepseek")
    response = await client.put(
        "/api/v1/providers/startup-default",
        json={
            "provider_id": "deepseek",
            "model_id": "deepseek-reasoner",
        },
    )
    assert response.status_code == 422

    response = await client.put(
        "/api/v1/providers/startup-default",
        json={"provider_id": "kimi", "model_id": "kimi-k2-0905-preview"},
    )
    assert response.status_code == 422

    await _set_selection(client, "deepseek", {"deepseek-reasoner": True})
    response = await client.put(
        "/api/v1/providers/startup-default",
        json={
            "provider_id": "deepseek",
            "model_id": "deepseek-reasoner",
        },
    )
    assert response.status_code == 200
    assert response.json()["data"]["startup_default"] == {
        "provider_id": "deepseek",
        "model_id": "deepseek-reasoner",
    }

    # An active but unchecked model cannot become the startup default.
    response = await client.put(
        "/api/v1/providers/startup-default",
        json={
            "provider_id": "deepseek",
            "model_id": "deepseek-chat",
        },
    )
    assert response.status_code == 422


async def test_ollama_health_check_and_failure_status(client) -> None:
    with respx.mock(assert_all_called=False) as mock:
        mock.get(OLLAMA_TAGS).mock(return_value=Response(200, json={"models": []}))
        response = await client.post("/api/v1/providers/ollama/test")
    assert response.status_code == 200
    body = response.json()["data"]
    ollama = provider_by_id(body["snapshot"], "ollama")
    assert body["result"]["ok"] is True
    assert ollama["status"] == "CONNECTED"
    assert body["snapshot"]["startup_default"] is None
    assert body["snapshot"]["available_models"] == []

    response = await client.patch(
        "/api/v1/providers/ollama",
        json={"models": [{"model_id": "llama3.2", "is_selected": True}]},
    )
    assert response.status_code == 200
    snapshot = response.json()["data"]
    assert snapshot["startup_default"] == {
        "provider_id": "ollama",
        "model_id": "llama3.2",
    }

    with respx.mock(assert_all_called=False) as mock:
        mock.get(OLLAMA_TAGS).mock(return_value=Response(500, json={}))
        response = await client.post("/api/v1/providers/ollama/test")
    body = response.json()["data"]
    ollama = provider_by_id(body["snapshot"], "ollama")
    assert ollama["status"] == "TEST_FAILED"
    assert ollama["connected"] is False
    assert body["snapshot"]["startup_default"] is None
    assert body["snapshot"]["available_models"] == []


async def test_no_available_models_returns_null_startup_default(client) -> None:
    snapshot = (await client.get("/api/v1/providers")).json()["data"]
    assert snapshot["startup_default"] is None
    assert snapshot["available_models"] == []


async def test_validation_errors_do_not_echo_api_keys(client) -> None:
    oversized = "sk-" + ("a" * 2000)
    response = await client.put(
        "/api/v1/providers/deepseek/key",
        json={"api_key": oversized},
    )
    assert response.status_code == 422
    assert oversized not in response.text
    assert "sk-aaaa" not in response.text


async def test_save_key_audits_model_names_without_inference(client) -> None:
    with respx.mock(assert_all_called=False) as mock:
        # No chat route is registered: auditing must stay on the metadata
        # endpoint and never spend tokens.
        mock.get(DEEPSEEK_MODELS).mock(
            return_value=Response(
                200,
                json={
                    "data": [
                        {"id": "deepseek-chat"},
                        {"id": "deepseek-flash"},
                    ]
                },
            )
        )
        response = await client.put(
            "/api/v1/providers/deepseek/key",
            json={"api_key": TEST_KEY},
        )

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    result = data["result"]
    assert result["ok"] is True
    audit = result["model_audit"]
    assert audit["performed"] is True
    assert audit["remote_models"] == ["deepseek-chat", "deepseek-flash"]
    assert [issue["model_id"] for issue in audit["issues"]] == [
        "deepseek-reasoner"
    ]
    assert "1 个模型名称不可用" in result["message"]

    deepseek = provider_by_id(data["snapshot"], "deepseek")
    assert deepseek["status"] == "CONNECTED"
    assert deepseek["last_test_message"] == result["message"]


async def test_test_reports_manual_model_name_and_suggestion(client) -> None:
    await _save_key(client)
    response = await client.patch(
        "/api/v1/providers/deepseek",
        json={
            "models": [
                {
                    "model_id": "DeepSeek V4 Flash",
                    "display_name": "DeepSeek V4 Flash",
                }
            ]
        },
    )
    assert response.status_code == 200

    with respx.mock(assert_all_called=False) as mock:
        mock.get(DEEPSEEK_MODELS).mock(
            return_value=Response(
                200,
                json={
                    "data": [
                        {"id": "deepseek-chat"},
                        {"id": "deepseek-reasoner"},
                        {"id": "deepseek-flash"},
                        {"id": "deepseek-v4-pro"},
                    ]
                },
            )
        )
        response = await client.post("/api/v1/providers/deepseek/test")

    assert response.status_code == 200, response.text
    body = response.json()["data"]
    result = body["result"]
    assert result["ok"] is True
    issues = result["model_audit"]["issues"]
    assert [issue["model_id"] for issue in issues] == [
        "DeepSeek V4 Flash"
    ]
    assert issues[0]["suggestion"] == "deepseek-flash"
    assert "DeepSeek V4 Flash" in result["message"]
    assert "deepseek-flash" in result["message"]
    # An invalid model name is a configuration warning, not an auth failure:
    # the provider remains connected so the user can fix the row.
    deepseek = provider_by_id(body["snapshot"], "deepseek")
    assert deepseek["status"] == "CONNECTED"


async def test_model_audit_requires_exact_official_case(client) -> None:
    await _save_key(client)
    response = await client.patch(
        "/api/v1/providers/deepseek",
        json={"models": [{"model_id": "DeepSeek-Chat"}]},
    )
    assert response.status_code == 200

    with respx.mock(assert_all_called=False) as mock:
        mock.get(DEEPSEEK_MODELS).mock(
            return_value=Response(
                200,
                json={
                    "data": [
                        {"id": "deepseek-chat"},
                        {"id": "deepseek-reasoner"},
                    ]
                },
            )
        )
        response = await client.post("/api/v1/providers/deepseek/test")

    issues = response.json()["data"]["result"]["model_audit"]["issues"]
    assert [issue["model_id"] for issue in issues] == ["DeepSeek-Chat"]
    assert issues[0]["suggestion"] == "deepseek-chat"


async def test_remote_models_endpoint_lists_live_catalog(client) -> None:
    # A key is required before the catalog can be fetched.
    response = await client.get("/api/v1/providers/deepseek/remote-models")
    assert response.status_code == 422
    assert "密钥" in response.json()["message"]

    await _save_key(client)
    with respx.mock(assert_all_called=False) as mock:
        mock.get(DEEPSEEK_MODELS).mock(
            return_value=Response(
                200,
                json={
                    "data": [
                        {"id": "deepseek-v4-pro"},
                        {"id": "deepseek-flash"},
                        {"id": "deepseek-flash"},
                    ]
                },
            )
        )
        response = await client.get(
            "/api/v1/providers/deepseek/remote-models"
        )

    assert response.status_code == 200, response.text
    assert response.json()["data"] == {
        "provider_id": "deepseek",
        "models": ["deepseek-flash", "deepseek-v4-pro"],
        "model_kinds": {
            "deepseek-flash": "CHAT",
            "deepseek-v4-pro": "CHAT",
        },
    }

    with respx.mock(assert_all_called=False) as mock:
        mock.get(DEEPSEEK_MODELS).mock(return_value=Response(404, json={}))
        response = await client.get(
            "/api/v1/providers/deepseek/remote-models"
        )
    assert response.status_code == 422
    assert "模型列表" in response.json()["message"]


async def test_health_check_fallback_skips_model_audit(client) -> None:
    with respx.mock(assert_all_called=False) as mock:
        mock.get(DEEPSEEK_MODELS).mock(return_value=Response(404, json={}))
        ping = mock.post(DEEPSEEK_CHAT).mock(
            return_value=Response(
                200, json={"choices": [{"message": {"content": ""}}]}
            )
        )
        response = await client.put(
            "/api/v1/providers/deepseek/key",
            json={"api_key": TEST_KEY},
        )

    assert response.status_code == 200, response.text
    result = response.json()["data"]["result"]
    assert result["ok"] is True
    assert ping.called
    assert result["model_audit"]["performed"] is False
    assert "未能校验模型名称" in result["message"]


async def test_ollama_model_audit_uses_installed_tags(client) -> None:
    with respx.mock(assert_all_called=False) as mock:
        mock.get(OLLAMA_TAGS).mock(
            return_value=Response(
                200, json={"models": [{"name": "llama3.2:latest"}]}
            )
        )
        response = await client.post("/api/v1/providers/ollama/test")
        catalog = await client.get(
            "/api/v1/providers/ollama/remote-models"
        )

    body = response.json()["data"]
    audit = body["result"]["model_audit"]
    assert audit["performed"] is True
    # ``llama3.2`` matches ``llama3.2:latest``; the other seeded models have
    # not been pulled in this test environment.
    assert [issue["model_id"] for issue in audit["issues"]] == [
        "qwen2.5",
        "nomic-embed-text",
        "bge-m3",
    ]
    assert catalog.status_code == 200
    assert catalog.json()["data"]["models"] == ["llama3.2:latest"]
