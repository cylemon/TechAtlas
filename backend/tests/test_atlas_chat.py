from __future__ import annotations

import json

import pytest
import respx
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient, Response

from app.db.models import Entity, SeedDomain
from app.main import create_app
from app.proposals.types import ProposalReceipt
from app.providers.service import ResolvedRuntime
from tests.conftest import TEST_KEY


class FakeProviderRouter:
    """Scripted provider used to exercise the manager loop without HTTP."""

    def __init__(self) -> None:
        self.calls = 0
        self.mode = "text"
        self.tool_schemas_seen: list[list[dict]] = []
        self.system_prompts: list[str] = []
        self.messages_seen: list[list[dict]] = []

    async def resolve_runtime(self, selection):
        return ResolvedRuntime(
            provider_id="fake",
            provider_type="openai_compatible",
            model_id="fake-model",
            model_display_name="Fake Model",
            endpoint="http://fake.invalid",
            timeout_sec=10,
            config_revision="fake-revision",
        )

    async def stream_chat_with_tools(
        self,
        *,
        messages,
        tools,
        temperature=0.2,
        selection=None,
        model=None,
    ):
        self.calls += 1
        self.tool_schemas_seen.append(list(tools))
        self.messages_seen.append([dict(item) for item in messages])
        self.system_prompts.append(
            str(messages[0].get("content") or "") if messages else ""
        )
        if self.mode in {"tool", "tool_ignoring_gate"} and self.calls == 1:
            yield {
                "type": "done",
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "name": "propose_intel_submission",
                        "arguments": {
                            "text": "GRPO 是一种强化学习算法。"
                        },
                    }
                ],
                "finish_reason": "tool_calls",
                "usage": None,
            }
            return
        if self.mode == "proposal" and self.calls == 1:
            yield {
                "type": "done",
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_proposal",
                        "name": "propose_domain",
                        "arguments": {
                            "candidate_name": "Graph Retrieval"
                        },
                    }
                ],
                "finish_reason": "tool_calls",
                "usage": None,
            }
            return
        final_text = (
            "已提交候选领域，请到候选中心确认。"
            if self.mode == "proposal"
            else "该工具已下线，请改用知识提案。"
        )
        yield {"type": "text_delta", "text": final_text}
        yield {
            "type": "done",
            "content": final_text,
            "tool_calls": [],
            "finish_reason": "stop",
            "usage": None,
        }


def _events(text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in text.split("\n\n"):
        if not block.strip():
            continue
        name = "message"
        data_lines: list[str] = []
        for line in block.splitlines():
            if line.startswith("event:"):
                name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if data_lines:
            events.append((name, json.loads("\n".join(data_lines))))
    return events


@pytest.fixture
async def chat_app(settings, vault):
    app = create_app(settings=settings, vault=vault)
    async with LifespanManager(app):
        app.state.provider_router = FakeProviderRouter()
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport,
            base_url="http://techatlas.test",
        ) as client:
            yield app, client


def _chat_payload(message: str, session_id: str | None = None) -> dict:
    return {
        "session_id": session_id,
        "message": message,
        "model_override": {
            "provider_id": "fake",
            "model_id": "fake-model",
        },
    }


async def test_chat_creates_session_and_streams_answer(chat_app):
    _app, client = chat_app
    response = await client.post(
        "/api/v1/atlas/chat", json=_chat_payload("你好，Atlas")
    )
    assert response.status_code == 200, response.text
    events = _events(response.text)
    names = [name for name, _ in events]
    assert "session.created" in names
    assert "answer.completed" in names

    sessions = (await client.get("/api/v1/atlas/sessions")).json()["data"][
        "sessions"
    ]
    assert len(sessions) == 1
    session_id = sessions[0]["session_id"]
    detail = (
        await client.get(f"/api/v1/atlas/sessions/{session_id}")
    ).json()["data"]
    roles = [message["role"] for message in detail["messages"]]
    assert roles == ["user", "assistant"]


async def test_chat_sends_current_user_message_to_model(chat_app):
    app, client = chat_app
    response = await client.post(
        "/api/v1/atlas/chat",
        json=_chat_payload("帮我创建一个AI Agent领域"),
    )
    assert response.status_code == 200, response.text
    first_messages = [
        message
        for message in app.state.provider_router.messages_seen[0]
        if message.get("role") != "system"
    ]
    assert first_messages == [
        {"role": "user", "content": "帮我创建一个AI Agent领域"}
    ]


async def test_followup_chat_appends_new_user_message_after_history(chat_app):
    app, client = chat_app
    first = await client.post(
        "/api/v1/atlas/chat", json=_chat_payload("你好")
    )
    assert first.status_code == 200, first.text
    session_id = next(
        data["session_id"]
        for name, data in _events(first.text)
        if name == "session.created"
    )
    second = await client.post(
        "/api/v1/atlas/chat",
        json=_chat_payload("帮我创建一个AI Agent领域", session_id),
    )
    assert second.status_code == 200, second.text
    followup_messages = [
        message
        for message in app.state.provider_router.messages_seen[0]
        if message.get("role") != "system"
    ]
    assert [message["role"] for message in followup_messages] == [
        "user",
        "assistant",
        "user",
    ]
    assert followup_messages[0]["content"] == "你好"
    assert followup_messages[-1] == {
        "role": "user",
        "content": "帮我创建一个AI Agent领域",
    }


async def test_social_message_uses_deterministic_reply(chat_app):
    app, client = chat_app
    response = await client.post(
        "/api/v1/atlas/chat", json=_chat_payload("你好")
    )
    assert response.status_code == 200, response.text
    assert app.state.provider_router.calls == 0
    events = _events(response.text)
    names = [name for name, _ in events]
    assert "answer.delta" in names
    assert "answer.completed" in names
    reply = "".join(
        str(data.get("text") or "")
        for name, data in events
        if name == "answer.delta"
    )
    for term in ("TechAtlas", "图谱", "领域", "信源", "查询", "整理"):
        assert term not in reply


async def test_social_capability_question_uses_short_reply(chat_app):
    app, client = chat_app
    response = await client.post(
        "/api/v1/atlas/chat", json=_chat_payload("你能做什么")
    )
    assert response.status_code == 200, response.text
    assert app.state.provider_router.calls == 0
    reply = "".join(
        str(data.get("text") or "")
        for name, data in _events(response.text)
        if name == "answer.delta"
    )
    assert "聊天" in reply
    assert "系统态势" not in reply


async def test_composite_message_still_uses_provider(chat_app):
    app, client = chat_app
    response = await client.post(
        "/api/v1/atlas/chat",
        json=_chat_payload("你好，帮我查一下 GRPO"),
    )
    assert response.status_code == 200, response.text
    assert app.state.provider_router.calls == 1


async def test_social_message_never_executes_tool_calls(chat_app):
    app, client = chat_app
    app.state.provider_router.mode = "tool_ignoring_gate"
    response = await client.post(
        "/api/v1/atlas/chat", json=_chat_payload("你好")
    )
    assert response.status_code == 200, response.text
    names = [name for name, _ in _events(response.text)]
    assert "tool.start" not in names
    assert "action.proposed" not in names
    assert "answer.completed" in names

    sessions = (await client.get("/api/v1/atlas/sessions")).json()["data"][
        "sessions"
    ]
    detail = (
        await client.get(
            f"/api/v1/atlas/sessions/{sessions[0]['session_id']}"
        )
    ).json()["data"]
    assert all(message["kind"] != "ACTION" for message in detail["messages"])


async def test_chat_does_not_inject_dashboard_context(chat_app):
    app, client = chat_app
    async with app.state.session_factory() as session:
        session.add(
            SeedDomain(
                id="dom_dashboard",
                name="Dashboard Domain",
                description="页面可见的领域描述。",
            )
        )
        await session.commit()

    response = await client.post(
        "/api/v1/atlas/chat",
        json=_chat_payload("现在系统里有哪些领域？"),
    )
    assert response.status_code == 200, response.text
    prompt = app.state.provider_router.system_prompts[0]
    assert "# 当前系统态势" not in prompt
    assert "# 当前画布节点索引" not in prompt
    assert "# 最近能力动作" not in prompt
    assert "Dashboard Domain" not in prompt
    assert "页面可见的领域描述。" not in prompt


async def test_chat_injects_only_domain_header(chat_app):
    app, client = chat_app
    async with app.state.session_factory() as session:
        session.add(
            SeedDomain(
                id="dom_focus",
                name="Focus Domain",
                description="领域聚焦描述。",
                keywords_json=json.dumps(["focus", "memory"]),
            )
        )
        await session.flush()
        session.add_all(
            [
                Entity(
                    id="ent_focus_root",
                    domain_id="dom_focus",
                    name="Focus Domain",
                    normalized_name="focusdomain",
                    entity_type="CONCEPT",
                    is_root=True,
                    status="VERIFIED",
                ),
                Entity(
                    id="ent_focus_rl",
                    domain_id="dom_focus",
                    name="强化学习",
                    normalized_name="强化学习",
                    entity_type="CONCEPT",
                    aliases_json=json.dumps(
                        ["Reinforcement Learning"]
                    ),
                    is_orphan=True,
                    status="VERIFIED",
                ),
            ]
        )
        await session.commit()

    payload = _chat_payload("这个领域怎么补充知识？")
    payload["domain_id"] = "dom_focus"
    response = await client.post("/api/v1/atlas/chat", json=payload)
    assert response.status_code == 200, response.text
    prompt = app.state.provider_router.system_prompts[0]
    assert "# 当前领域（只读）" in prompt
    assert "dom_focus" in prompt
    assert "Focus Domain" in prompt
    assert "领域聚焦描述。" not in prompt
    assert "focus、memory" not in prompt
    assert "# 当前画布节点索引" not in prompt
    assert "强化学习" not in prompt
    assert "ent_focus_rl" not in prompt
    assert "Reinforcement Learning" not in prompt

    missing = _chat_payload("继续")
    missing["domain_id"] = "dom_missing"
    response = await client.post(
        "/api/v1/atlas/chat", json=missing
    )
    assert response.status_code == 200, response.text
    assert "dom_missing" not in (
        app.state.provider_router.system_prompts[-1]
    )


async def test_chat_uses_real_provider_router_with_mocked_http(client):
    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://api.deepseek.com/models").mock(
            return_value=Response(200, json={"data": []})
        )
        saved = await client.put(
            "/api/v1/providers/deepseek/key",
            json={"api_key": TEST_KEY},
        )
        assert saved.status_code == 200, saved.text
        selected = await client.patch(
            "/api/v1/providers/deepseek",
            json={
                "models": [
                    {"model_id": "deepseek-chat", "is_selected": True}
                ]
            },
        )
        assert selected.status_code == 200, selected.text
        mock.post("https://api.deepseek.com/chat/completions").mock(
            return_value=Response(
                200,
                text=(
                    'data: {"choices":[{"delta":{"content":"你好"}}]}\n\n'
                    'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
                    "data: [DONE]\n\n"
                ),
            )
        )
        response = await client.post(
            "/api/v1/atlas/chat",
            json={
                "message": "解释一下 GRPO",
                "model_override": {
                    "provider_id": "deepseek",
                    "model_id": "deepseek-chat",
                },
            },
        )
    assert response.status_code == 200, response.text
    events = _events(response.text)
    names = [name for name, _ in events]
    assert "answer.delta" in names
    assert "answer.completed" in names


async def test_agent_tool_list_only_contains_proposal_tools(
    chat_app,
) -> None:
    app, client = chat_app
    response = await client.post(
        "/api/v1/atlas/chat",
        json=_chat_payload("解释一下 GRPO"),
    )
    assert response.status_code == 200, response.text
    tool_names = {
        item["function"]["name"]
        for item in app.state.provider_router.tool_schemas_seen[0]
    }
    assert tool_names == {
        "web_search",
        "propose_domain",
        "propose_knowledge",
        "propose_domain_enrichment",
    }
    prompt = app.state.provider_router.system_prompts[0]
    assert "propose_knowledge" in prompt
    assert "propose_intel_submission" not in prompt
    assert "propose_graph_create" not in prompt


async def test_retired_intel_tool_call_is_rejected(chat_app):
    app, client = chat_app
    app.state.provider_router.mode = "tool"
    response = await client.post(
        "/api/v1/atlas/chat",
        json=_chat_payload("把 GRPO 这个技术点记入图谱"),
    )
    assert response.status_code == 200, response.text
    events = _events(response.text)
    assert not [
        data for name, data in events if name == "action.proposed"
    ]
    tool_ends = [
        data for name, data in events if name == "tool.end"
    ]
    assert len(tool_ends) == 1
    assert tool_ends[0]["tool_name"] == "propose_intel_submission"
    assert tool_ends[0]["status"] == "error"
    assert tool_ends[0]["action_id"] is None

    sessions = (await client.get("/api/v1/atlas/sessions")).json()["data"][
        "sessions"
    ]
    detail = (
        await client.get(
            f"/api/v1/atlas/sessions/{sessions[0]['session_id']}"
        )
    ).json()["data"]
    assert all(
        message["kind"] != "ACTION" for message in detail["messages"]
    )


async def test_proposal_tool_result_persists_receipt_message(
    chat_app,
):
    app, client = chat_app

    async def fake_submit(request, **kwargs):
        return ProposalReceipt(
            status="CREATED",
            judgment_id="pj_chat",
            judgment_status="ACCEPTED",
            candidate_id="cand_chat",
            message="候选领域已创建。",
        )

    app.state.proposal_pipeline.submit_domain = fake_submit
    app.state.provider_router.mode = "proposal"
    response = await client.post(
        "/api/v1/atlas/chat",
        json=_chat_payload("帮我创建 Graph Retrieval 领域"),
    )
    assert response.status_code == 200, response.text
    events = _events(response.text)
    proposal_events = [
        data
        for name, data in events
        if name == "proposal.created"
    ]
    assert len(proposal_events) == 1
    receipt = proposal_events[0]
    assert receipt["candidate_id"] == "cand_chat"
    assert receipt["judgment_id"] == "pj_chat"
    assert receipt["tool_name"] == "propose_domain"
    assert isinstance(receipt["message_id"], int)

    sessions = (await client.get("/api/v1/atlas/sessions")).json()["data"][
        "sessions"
    ]
    detail = (
        await client.get(
            f"/api/v1/atlas/sessions/{sessions[0]['session_id']}"
        )
    ).json()["data"]
    receipts = [
        message
        for message in detail["messages"]
        if message["kind"] == "PROPOSAL_RESULT"
    ]
    assert len(receipts) == 1
    assert receipts[0]["role"] == "assistant"
    assert receipts[0]["metadata"]["receipt"]["candidate_id"] == (
        "cand_chat"
    )
