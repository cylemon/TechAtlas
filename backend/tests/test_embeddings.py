from __future__ import annotations

import json

import pytest
import respx
from httpx import Response
from sqlalchemy import func, select

from app.db.base import utcnow
from app.db.models import (
    CandidateDomainPool,
    Entity,
    EntityEmbedding,
    LlmProvider,
)
from app.errors import ProviderCallError
from app.providers.ollama import OllamaProvider
from app.providers.openai_compatible import OpenAICompatibleProvider
from app.services.graph_search import search_graph_entities

OLLAMA_EMBED_URL = "http://localhost:11434/api/embed"
OLLAMA_LEGACY_URL = "http://localhost:11434/api/embeddings"


async def _stop_embedding_scheduler(app) -> None:
    await app.state.embedding_scheduler.stop()


async def _enable_ollama_embedding_model(app) -> None:
    async with app.state.session_factory() as session:
        provider = await session.get(LlmProvider, "ollama")
        assert provider is not None
        provider.connected = True
        await session.commit()


async def _create_entities(app) -> None:
    async with app.state.session_factory() as session:
        session.add(
            Entity(
                id="ent_agent",
                domain_id="dom_vec",
                name="Agent Runtime",
                normalized_name="agent runtime",
                aliases_json=json.dumps(["智能体运行时"]),
                entity_type="TECHNOLOGY",
                status="VERIFIED",
                confidence_score=0.9,
                is_inferred=False,
                is_orphan=False,
                created_at=utcnow(),
            )
        )
        session.add(
            Entity(
                id="ent_robot",
                domain_id="dom_vec",
                name="Robot Vision",
                normalized_name="robot vision",
                aliases_json="[]",
                entity_type="TECHNOLOGY",
                status="VERIFIED",
                confidence_score=0.8,
                is_inferred=False,
                is_orphan=False,
                created_at=utcnow(),
            )
        )
        await session.commit()


async def _create_domain(app) -> None:
    from app.db.models import SeedDomain

    async with app.state.session_factory() as session:
        session.add(
            SeedDomain(id="dom_vec", name="Vector Domain", is_active=True)
        )
        await session.commit()


async def _run_search(app, query: str, top_k: int = 5) -> dict:
    return await search_graph_entities(
        app.state.session_factory,
        app.state.provider_router,
        query=query,
        domain_id=None,
        top_k=top_k,
        embedding_timeout_sec=app.state.settings.embedding_timeout_sec,
    )


def _vector_handler(request) -> Response:
    payload = json.loads(request.content)
    vectors: list[list[float]] = []
    for text in payload.get("input") or []:
        if "智能体" in text or "Agent" in text:
            vectors.append([1.0, 0.0])
        else:
            vectors.append([0.0, 1.0])
    return Response(
        200,
        json={"embeddings": vectors, "model": payload.get("model")},
    )


async def test_openai_embed_preserves_input_order() -> None:
    provider = OpenAICompatibleProvider(
        endpoint="https://api.example.com/v1",
        api_key="sk-test-1234567890",
        timeout_sec=5,
    )
    try:
        with respx.mock(assert_all_called=True) as mock:
            route = mock.post(
                "https://api.example.com/v1/embeddings"
            ).mock(
                return_value=Response(
                    200,
                    json={
                        "data": [
                            {"index": 1, "embedding": [0.0, 2.0]},
                            {"index": 0, "embedding": [1.0, 0.0]},
                        ]
                    },
                )
            )
            vectors = await provider.embed(
                model="text-embedding-test",
                texts=["alpha", "beta"],
            )
    finally:
        await provider.aclose()

    assert vectors == [[1.0, 0.0], [0.0, 2.0]]
    request = route.calls[0].request
    assert request.headers["authorization"] == "Bearer sk-test-1234567890"
    body = json.loads(request.content)
    assert body["model"] == "text-embedding-test"
    assert body["input"] == ["alpha", "beta"]


async def test_openai_embed_returns_provider_usage() -> None:
    provider = OpenAICompatibleProvider(
        endpoint="https://api.example.com/v1",
        api_key="sk-test-1234567890",
        timeout_sec=5,
    )
    try:
        with respx.mock(assert_all_called=True) as mock:
            mock.post(
                "https://api.example.com/v1/embeddings"
            ).mock(
                return_value=Response(
                    200,
                    json={
                        "data": [
                            {"index": 0, "embedding": [1.0, 0.0]},
                        ],
                        "usage": {
                            "prompt_tokens": 7,
                            "total_tokens": 7,
                        },
                    },
                )
            )
            vectors, usage = await provider.embed_with_usage(
                model="text-embedding-test",
                texts=["alpha"],
            )
    finally:
        await provider.aclose()

    assert vectors == [[1.0, 0.0]]
    assert usage == {"prompt_tokens": 7, "total_tokens": 7}


async def test_openai_embed_rejects_malformed_vectors() -> None:
    provider = OpenAICompatibleProvider(
        endpoint="https://api.example.com/v1",
        api_key="sk-test-1234567890",
        timeout_sec=5,
    )
    try:
        with respx.mock(assert_all_called=True) as mock:
            mock.post("https://api.example.com/v1/embeddings").mock(
                return_value=Response(
                    200,
                    json={"data": [{"index": 0, "embedding": []}]},
                )
            )
            with pytest.raises(ProviderCallError):
                await provider.embed(model="bad", texts=["alpha"])
    finally:
        await provider.aclose()


async def test_ollama_embed_uses_batch_endpoint() -> None:
    provider = OllamaProvider(
        endpoint="http://localhost:11434", timeout_sec=5
    )
    try:
        with respx.mock(assert_all_called=True) as mock:
            route = mock.post(OLLAMA_EMBED_URL).mock(
                return_value=Response(
                    200,
                    json={"embeddings": [[1.0, 2.0], [3.0, 4.0]]},
                )
            )
            vectors = await provider.embed(
                model="bge-m3", texts=["alpha", "beta"]
            )
    finally:
        await provider.aclose()

    assert vectors == [[1.0, 2.0], [3.0, 4.0]]
    body = json.loads(route.calls[0].request.content)
    assert body == {"model": "bge-m3", "input": ["alpha", "beta"]}


async def test_ollama_embed_falls_back_to_legacy_endpoint() -> None:
    provider = OllamaProvider(
        endpoint="http://localhost:11434", timeout_sec=5
    )
    try:
        with respx.mock(assert_all_called=False) as mock:
            mock.post(OLLAMA_EMBED_URL).mock(
                return_value=Response(404)
            )
            legacy = mock.post(OLLAMA_LEGACY_URL).mock(
                return_value=Response(200, json={"embedding": [0.5, 0.5]})
            )
            vectors = await provider.embed(
                model="legacy-embed", texts=["alpha", "beta"]
            )
    finally:
        await provider.aclose()

    assert vectors == [[0.5, 0.5], [0.5, 0.5]]
    assert len(legacy.calls) == 2
    bodies = [json.loads(call.request.content) for call in legacy.calls]
    assert [body["prompt"] for body in bodies] == ["alpha", "beta"]


async def test_embedding_config_indexing_and_vector_search(
    client, app
) -> None:
    await _stop_embedding_scheduler(app)
    await _create_domain(app)
    await _create_entities(app)
    await _enable_ollama_embedding_model(app)

    response = await client.put(
        "/api/v1/embedding",
        json={
            "provider_id": "ollama",
            "model_id": "nomic-embed-text",
        },
    )
    assert response.status_code == 200, response.text
    configured = response.json()["data"]
    assert configured["configured"] is True
    assert configured["total_entity_count"] == 2
    assert configured["indexed_entity_count"] == 0

    with respx.mock(assert_all_called=False) as mock:
        mock.post(OLLAMA_EMBED_URL).mock(
            side_effect=_vector_handler
        )
        summary = await app.state.embedding_service.index_pending()
        assert summary["indexed_entity_count"] == 2
        assert summary["pending_entity_count"] == 0
        assert summary["dimension"] == 2
        assert summary["last_error"] is None

        result = await _run_search(app, "智能体运行时")

    assert result["degraded"] is False
    assert result["mode"] == "vector"
    assert result["note"] is None
    assert result["items"][0]["entity_id"] == "ent_agent"
    assert result["items"][0]["match_type"] == "vector"
    assert result["items"][0]["similarity_score"] == 1.0
    assert result["items"][0]["is_inferred"] is False
    assert result["items"][0]["is_orphan"] is False

    async with app.state.session_factory() as session:
        rows = (
            (await session.execute(select(EntityEmbedding)))
            .scalars()
            .all()
        )
        assert len(rows) == 2
        assert {row.model_id for row in rows} == {"nomic-embed-text"}
        assert all(row.dimension == 2 for row in rows)

    await app.state.execution_run_service.flush()
    usage_response = await client.get(
        "/api/v1/ops/execution-usage"
    )
    assert usage_response.status_code == 200
    items = {
        item["unit_key"]: item
        for item in usage_response.json()["data"]["items"]
    }
    embedding = items["embedding"]
    assert embedding["metrics_available"] is True
    assert embedding["runs"] >= 2
    assert embedding["succeeded"] >= 2
    assert embedding["usage_missing_runs"] == embedding["runs"]
    assert embedding["total_tokens"] is None


async def test_search_graph_degrades_without_embedding_config(
    client, app
) -> None:
    await _stop_embedding_scheduler(app)
    await _create_domain(app)
    await _create_entities(app)

    result = await _run_search(app, "Agent")

    assert result["degraded"] is True
    assert result["mode"] == "name_fallback"
    assert "未配置向量检索模型" in (result["note"] or "")
    assert result["items"][0]["entity_id"] == "ent_agent"
    assert result["items"][0]["match_type"] == "name"
    assert result["items"][0]["similarity_score"] == 0.9


async def test_search_graph_degrades_when_embedding_call_fails(
    client, app
) -> None:
    await _stop_embedding_scheduler(app)
    await _create_domain(app)
    await _create_entities(app)
    await _enable_ollama_embedding_model(app)
    response = await client.put(
        "/api/v1/embedding",
        json={
            "provider_id": "ollama",
            "model_id": "nomic-embed-text",
        },
    )
    assert response.status_code == 200, response.text

    with respx.mock(assert_all_called=False) as mock:
        mock.post(OLLAMA_EMBED_URL).mock(return_value=Response(500))
        failed = await app.state.embedding_service.index_pending()
        assert failed["last_error"]
        result = await _run_search(app, "Agent")

    assert result["degraded"] is True
    assert result["mode"] == "name_fallback"
    assert "向量模型调用失败" in (result["note"] or "")
    assert result["items"][0]["entity_id"] == "ent_agent"
    assert result["items"][0]["match_type"] == "name"


async def test_search_graph_degrades_when_index_is_missing(
    client, app
) -> None:
    await _stop_embedding_scheduler(app)
    await _create_domain(app)
    await _create_entities(app)
    await _enable_ollama_embedding_model(app)
    response = await client.put(
        "/api/v1/embedding",
        json={
            "provider_id": "ollama",
            "model_id": "nomic-embed-text",
        },
    )
    assert response.status_code == 200, response.text

    with respx.mock(assert_all_called=False) as mock:
        mock.post(OLLAMA_EMBED_URL).mock(
            side_effect=_vector_handler
        )
        result = await _run_search(app, "Agent")

    assert result["degraded"] is True
    assert result["mode"] == "name_fallback"
    assert "尚无向量索引" in (result["note"] or "")
    assert result["items"][0]["entity_id"] == "ent_agent"


async def test_embedding_api_validates_selection_and_clears_index(
    client, app
) -> None:
    await _stop_embedding_scheduler(app)
    status = (await client.get("/api/v1/embedding")).json()["data"]
    assert status["configured"] is False
    assert status["indexed_entity_count"] == 0

    invalid = await client.put(
        "/api/v1/embedding",
        json={"provider_id": "ollama", "model_id": "bge-m3"},
    )
    assert invalid.status_code == 422

    await _enable_ollama_embedding_model(app)
    valid = await client.put(
        "/api/v1/embedding",
        json={"provider_id": "ollama", "model_id": "bge-m3"},
    )
    assert valid.status_code == 200, valid.text
    assert valid.json()["data"]["model_id"] == "bge-m3"

    chat_model = await client.put(
        "/api/v1/embedding",
        json={"provider_id": "ollama", "model_id": "llama3.2"},
    )
    assert chat_model.status_code == 422
    assert "向量" in chat_model.json()["message"]

    await _create_domain(app)
    await _create_entities(app)
    with respx.mock(assert_all_called=False) as mock:
        mock.post(OLLAMA_EMBED_URL).mock(
            side_effect=_vector_handler
        )
        indexed = await app.state.embedding_service.index_pending()
    assert indexed["indexed_entity_count"] == 2

    async with app.state.session_factory() as session:
        session.add(
            CandidateDomainPool(
                id="cand_vec",
                candidate_name="Graph Retrieval",
                normalized_key="graphretrieval",
                embedding_model="ollama:nomic-embed-text",
                embedding_dim=2,
                embedding_json=json.dumps([1.0, 0.0]),
                supporting_source_ids_json="[]",
            )
        )
        await session.commit()

    cleared = await client.delete("/api/v1/embedding")
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["data"]["configured"] is False
    async with app.state.session_factory() as session:
        count = await session.scalar(
            select(func.count()).select_from(EntityEmbedding)
        )
        assert count == 0
        candidate = await session.get(
            CandidateDomainPool, "cand_vec"
        )
        assert candidate is not None
        assert candidate.embedding_json is None
        assert candidate.embedding_model is None
        assert candidate.embedding_dim is None


async def test_search_graph_truncates_to_tool_budget(
    client, app
) -> None:
    await _stop_embedding_scheduler(app)
    await _create_domain(app)
    suffix = "x" * 180
    async with app.state.session_factory() as session:
        for index in range(20):
            name = f"Agent Platform {index} {suffix}"
            session.add(
                Entity(
                    id=f"ent_long_{index}",
                    domain_id="dom_vec",
                    name=name,
                    normalized_name=f"agent platform {index} {suffix}",
                    aliases_json="[]",
                    entity_type="TECHNOLOGY",
                    status="VERIFIED",
                )
            )
        await session.commit()

    result = await _run_search(app, "Agent", top_k=20)

    assert result["truncated"] is True
    assert len(result["items"]) < 20
    assert len(json.dumps(result, ensure_ascii=False)) <= 4000


async def test_graph_search_api_uses_vectors_and_verified_entities(
    client, app
) -> None:
    await _stop_embedding_scheduler(app)
    await _create_domain(app)
    await _create_entities(app)
    await _enable_ollama_embedding_model(app)
    async with app.state.session_factory() as session:
        session.add(
            Entity(
                id="ent_agent_inferred",
                domain_id="dom_vec",
                name="Agent Inference",
                normalized_name="agent inference",
                aliases_json=json.dumps(["智能体推断"]),
                entity_type="CONCEPT",
                status="VERIFIED",
                confidence_score=0.7,
                is_inferred=True,
                is_orphan=True,
            )
        )
        session.add(
            Entity(
                id="ent_agent_rejected",
                domain_id="dom_vec",
                name="Agent Archive",
                normalized_name="agent archive",
                aliases_json=json.dumps(["智能体归档"]),
                entity_type="CONCEPT",
                status="REJECTED",
                confidence_score=0.4,
                is_inferred=False,
                is_orphan=False,
            )
        )
        await session.commit()

    response = await client.put(
        "/api/v1/embedding",
        json={
            "provider_id": "ollama",
            "model_id": "nomic-embed-text",
        },
    )
    assert response.status_code == 200, response.text

    with respx.mock(assert_all_called=False) as mock:
        mock.post(OLLAMA_EMBED_URL).mock(
            side_effect=_vector_handler
        )
        summary = await app.state.embedding_service.index_pending()
        assert summary["indexed_entity_count"] == 4

        search = await client.get(
            "/api/v1/graph/search",
            params={"q": "智能体", "domain_id": "dom_vec"},
        )

    assert search.status_code == 200, search.text
    data = search.json()["data"]
    assert data["degraded"] is False
    assert data["mode"] == "vector"
    assert data["note"] is None
    item_ids = {item["entity_id"] for item in data["items"]}
    assert item_ids == {"ent_agent", "ent_agent_inferred"}
    assert "ent_agent_rejected" not in item_ids
    for item in data["items"]:
        assert item["match_type"] == "vector"
        assert item["similarity_score"] == 1.0
        assert item["status"] == "VERIFIED"
    inferred = next(
        item
        for item in data["items"]
        if item["entity_id"] == "ent_agent_inferred"
    )
    assert inferred["is_inferred"] is True
    assert inferred["is_orphan"] is True


async def test_index_refreshes_changed_entity_text(
    client, app
) -> None:
    await _stop_embedding_scheduler(app)
    await _create_domain(app)
    await _create_entities(app)
    await _enable_ollama_embedding_model(app)
    response = await client.put(
        "/api/v1/embedding",
        json={
            "provider_id": "ollama",
            "model_id": "nomic-embed-text",
        },
    )
    assert response.status_code == 200, response.text

    with respx.mock(assert_all_called=False) as mock:
        mock.post(OLLAMA_EMBED_URL).mock(
            side_effect=_vector_handler
        )
        await app.state.embedding_service.index_pending()

    async with app.state.session_factory() as session:
        row = await session.get(EntityEmbedding, "ent_agent")
        assert row is not None
        old_hash = row.source_text_hash
        entity = await session.get(Entity, "ent_agent")
        assert entity is not None
        entity.name = "Agent Runtime v2"
        entity.normalized_name = "agent runtime v2"
        await session.commit()

    with respx.mock(assert_all_called=False) as mock:
        mock.post(OLLAMA_EMBED_URL).mock(
            side_effect=_vector_handler
        )
        await app.state.embedding_service.index_pending()

    async with app.state.session_factory() as session:
        row = await session.get(EntityEmbedding, "ent_agent")
        assert row is not None
        assert row.source_text_hash != old_hash
