from __future__ import annotations

import asyncio
import json
import logging

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask

from app.api.deps import (
    ActiveActionRegistryDep,
    ActiveChatRegistryDep,
    AtlasSessionServiceDep,
    ProviderRouterDep,
    SearchToolServiceDep,
    SessionFactoryDep,
    SettingsDep,
    ToolRegistryDep,
)
from app.capabilities.base import CapabilityContext
from app.capabilities.enrichment import ExecuteDomainEnrichmentInput
from app.capabilities.graph_edits import ExecuteGraphEditInput
from app.db.models import SeedDomain
from app.errors import AppError, ConflictError, ValidationError
from app.schemas.atlas import (
    ActionExecuteRequest,
    AtlasActionOut,
    AtlasChatRequest,
    AtlasPendingActionsResponse,
    AtlasSessionDetailResponse,
    AtlasSessionsResponse,
)
from app.schemas.common import ApiEnvelope
from app.services.atlas import session_payload
from app.services.execution_runs import track_execution_unit
from app.workflows.atlas_runner import AtlasRunner
from app.workflows.prompts import ATLAS_SYSTEM_PROMPT
from app.workflows.social_replies import (
    classify_social_message,
    social_reply,
)

router = APIRouter(prefix="/atlas", tags=["atlas"])
logger = logging.getLogger("techatlas.atlas")


def _ok(data) -> dict:
    return {"code": 0, "message": "ok", "data": data}


def _sse(event: str, data: dict) -> str:
    return (
        f"event: {event}\n"
        f"data: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"
    )


async def _domain_header_context(
    session_factory,
    domain_id: str | None,
) -> str:
    """Inject only the current domain identity.

    Everything else about a domain (stats, nodes, sources) lives in the UI
    and must not be copied into every chat turn.
    """

    if not domain_id:
        return ""
    try:
        async with session_factory() as session:
            domain = await session.get(SeedDomain, domain_id)
            if domain is None:
                return ""
            return (
                "\n\n# 当前领域（只读）\n"
                f"- 领域 ID：{domain.id}\n"
                f"- 领域名称：{domain.name}\n"
                "仅用于理解用户所说的“这个领域”和解析动作目标。"
                "页面可见信息请引导用户查看对应页面。"
            )
    except Exception as exc:  # noqa: BLE001 - context is best effort
        logger.warning(
            "Atlas 当前领域读取失败：%s",
            type(exc).__name__,
        )
        return ""


@router.post("/chat")
async def atlas_chat(
    payload: AtlasChatRequest,
    provider_router: ProviderRouterDep,
    tool_registry: ToolRegistryDep,
    session_service: AtlasSessionServiceDep,
    active_chats: ActiveChatRegistryDep,
    session_factory: SessionFactoryDep,
    settings: SettingsDep,
    search_service: SearchToolServiceDep,
):
    selection = (
        payload.model_override.model_dump()
        if payload.model_override is not None
        else None
    )
    social_intent = classify_social_message(payload.message)
    runtime = None
    if social_intent is None:
        # Validate the model before creating a session or user message.
        # Social turns are answered deterministically and need no model.
        runtime = await provider_router.resolve_runtime(selection)

    if payload.session_id:
        if not active_chats.acquire(payload.session_id):
            raise ConflictError("该会话已有进行中的对话，请等待当前回答结束。")
        try:
            conversation, user_message = await session_service.prepare_chat(
                payload.session_id, payload.message
            )
        except Exception:
            active_chats.release(payload.session_id)
            raise
    else:
        conversation, user_message = await session_service.prepare_chat(
            None, payload.message
        )
        if not active_chats.acquire(conversation.id):
            active_chats.release(conversation.id)
            raise ConflictError("该会话已有进行中的对话，请等待当前回答结束。")

    session_id = conversation.id

    if social_intent is not None:
        reply_text = social_reply(social_intent, payload.message)

        async def social_event_stream():
            try:
                if payload.session_id is None:
                    yield _sse(
                        "session.created",
                        session_payload(conversation),
                    )
                yield _sse("answer.delta", {"text": reply_text})
                try:
                    saved = await session_service.append_assistant_message(
                        session_id,
                        reply_text,
                        provider_id=None,
                        model_id=None,
                        model_display_name=None,
                    )
                except Exception:
                    logger.exception(
                        "Atlas 社交回复持久化失败 session=%s", session_id
                    )
                    yield _sse(
                        "error",
                        {
                            "code": 50000,
                            "message": "对话处理失败，请稍后重试。",
                        },
                    )
                    return
                yield _sse(
                    "answer.completed",
                    {
                        "message_id": saved["message_id"],
                        "model_id": None,
                        "model_display_name": None,
                        "usage": None,
                    },
                )
            except AppError as exc:
                yield _sse(
                    "error",
                    {"code": exc.code, "message": exc.message},
                )
            except Exception:
                logger.exception(
                    "Atlas 社交回复失败 session=%s", session_id
                )
                yield _sse(
                    "error",
                    {
                        "code": 50000,
                        "message": "对话处理失败，请稍后重试。",
                    },
                )
            finally:
                active_chats.release(session_id)

        return StreamingResponse(
            social_event_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
            background=BackgroundTask(
                active_chats.release, session_id
            ),
        )

    assert runtime is not None
    try:
        ctx = CapabilityContext(
            session_factory=session_factory,
            provider_router=provider_router,
            settings=settings,
            session_id=session_id,
            selection=selection,
            domain_id=payload.domain_id,
            search_service=search_service,
        )
        history, domain_header = await asyncio.gather(
            session_service.recent_chat_messages(
                session_id, before_message_id=user_message.id
            ),
            _domain_header_context(
                session_factory, payload.domain_id
            ),
        )
        system_prompt = ATLAS_SYSTEM_PROMPT + domain_header

        runner = AtlasRunner(
            provider_router,
            tool_registry,
            max_seconds=settings.chat_request_timeout_sec,
        )
    except Exception:
        active_chats.release(session_id)
        raise

    async def event_body(run):
        try:
            if payload.session_id is None:
                yield _sse(
                    "session.created",
                    session_payload(conversation),
                )
            async for event in runner.run(
                messages=[
                    *history,
                    {"role": "user", "content": payload.message},
                ],
                system_prompt=system_prompt,
                selection=selection,
                ctx=ctx,
            ):
                event_type = event.get("type")
                data = event.get("data") or {}
                if event_type == "proposal.created":
                    receipt = dict(data)
                    try:
                        saved = (
                            await session_service
                            .append_proposal_receipt(
                                session_id,
                                receipt,
                                provider_id=runtime.provider_id,
                                model_id=runtime.model_id,
                                model_display_name=(
                                    runtime.model_display_name
                                ),
                            )
                        )
                        data = {
                            **data,
                            "message_id": saved["message_id"],
                        }
                    except Exception:  # noqa: BLE001, S110
                        # The receipt is still delivered live; a reload can
                        # recover history from the judgment/candidate center.
                        pass
                    yield _sse("proposal.created", data)
                elif event_type == "action.proposed":
                    action_id = data.get("action_id")
                    if action_id:
                        content = (
                            data.get("summary")
                            or data.get("title")
                            or "已生成待确认动作。"
                        )
                        try:
                            saved = await session_service.append_action_message(
                                session_id,
                                action_id,
                                str(content),
                                provider_id=runtime.provider_id,
                                model_id=runtime.model_id,
                                model_display_name=runtime.model_display_name,
                            )
                            action_snapshot = (
                                await session_service.get_action(
                                    action_id
                                )
                            )
                            data = {
                                **data,
                                "message_id": saved["message_id"],
                                "action": action_snapshot,
                            }
                        except Exception:  # noqa: BLE001, S110
                            # The action card is still delivered; history
                            # persistence can be repaired by reloading.
                            pass
                    yield _sse("action.proposed", data)
                elif event_type == "final":
                    if data.get("degraded"):
                        run.mark_degraded("Atlas 达到最大步数。")
                    content = str(data.get("content") or "")
                    message_id = None
                    if content.strip():
                        saved = await session_service.append_assistant_message(
                            session_id,
                            content,
                            provider_id=runtime.provider_id,
                            model_id=runtime.model_id,
                            model_display_name=runtime.model_display_name,
                        )
                        message_id = saved["message_id"]
                    yield _sse(
                        "answer.completed",
                        {
                            "message_id": message_id,
                            "model_id": runtime.model_id,
                            "model_display_name": runtime.model_display_name,
                            "usage": data.get("usage"),
                        },
                    )
                elif event_type == "error":
                    run.mark_failed(
                        str(data.get("message") or "对话处理失败。")
                    )
                    yield _sse("error", data)
                else:
                    yield _sse(str(event_type), data)
        except GeneratorExit:
            run.mark_cancelled("客户端断开连接。")
            raise
        except AppError as exc:
            run.mark_failed(exc.message)
            yield _sse(
                "error",
                {"code": exc.code, "message": exc.message},
            )
        except Exception:  # noqa: BLE001
            run.mark_failed("对话处理失败。")
            yield _sse(
                "error",
                {
                    "code": 50000,
                    "message": "对话处理失败，请稍后重试。",
                },
            )
        finally:
            active_chats.release(session_id)

    async def event_stream():
        async with track_execution_unit(
            "atlas",
            trigger_source="AGENT",
            run_ref_type="SESSION",
            run_ref_id=session_id,
        ) as run:
            async for chunk in event_body(run):
                yield chunk

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
        background=BackgroundTask(active_chats.release, session_id),
    )


@router.get(
    "/sessions",
    response_model=ApiEnvelope[AtlasSessionsResponse],
)
async def list_sessions(
    session_service: AtlasSessionServiceDep,
    limit: int = 50,
):
    safe_limit = max(1, min(limit, 200))
    return _ok(
        AtlasSessionsResponse(
            sessions=await session_service.list_sessions(safe_limit)
        )
    )


@router.get(
    "/sessions/{session_id}",
    response_model=ApiEnvelope[AtlasSessionDetailResponse],
)
async def get_session(
    session_id: str,
    session_service: AtlasSessionServiceDep,
):
    detail = await session_service.get_detail(session_id)
    return _ok(AtlasSessionDetailResponse(**detail))


@router.delete("/sessions/{session_id}")
async def delete_session(
    session_id: str,
    session_service: AtlasSessionServiceDep,
    active_chats: ActiveChatRegistryDep,
):
    if active_chats.is_active(session_id):
        raise ConflictError("会话正在生成回答，暂时不能删除。")
    await session_service.delete_session(session_id)
    return _ok({"deleted": True})


@router.get(
    "/actions/pending",
    response_model=ApiEnvelope[AtlasPendingActionsResponse],
)
async def list_pending_actions(
    session_service: AtlasSessionServiceDep,
    limit: int = 50,
):
    return _ok(
        AtlasPendingActionsResponse(
            **await session_service.list_pending_actions(limit)
        )
    )


@router.get(
    "/actions/{action_id}",
    response_model=ApiEnvelope[AtlasActionOut],
)
async def get_action(
    action_id: str,
    session_service: AtlasSessionServiceDep,
):
    return _ok(AtlasActionOut(**await session_service.get_action(action_id)))


@router.post(
    "/actions/{action_id}/execute",
    response_model=ApiEnvelope[AtlasActionOut],
)
async def execute_action(
    action_id: str,
    payload: ActionExecuteRequest,
    tool_registry: ToolRegistryDep,
    provider_router: ProviderRouterDep,
    session_service: AtlasSessionServiceDep,
    active_actions: ActiveActionRegistryDep,
    session_factory: SessionFactoryDep,
    settings: SettingsDep,
    search_service: SearchToolServiceDep,
):
    snapshot = await session_service.get_action(action_id)
    action_type = snapshot["action_type"]
    if action_type == "GRAPH_EDIT":
        if payload.active_domain_ids is not None:
            raise ValidationError(
                "该动作不支持目标领域选择。"
            )
        if payload.decision not in {"CONFIRM", "CANCEL"}:
            raise ValidationError(
                "图谱编辑动作仅支持 CONFIRM 或 CANCEL。"
            )
        capability_name = "execute_graph_edit"
        capability_input = ExecuteGraphEditInput(
            action_id=action_id,
            decision=payload.decision,
        )
    elif action_type == "DOMAIN_ENRICHMENT":
        if payload.active_domain_ids is not None:
            raise ValidationError(
                "该动作不支持目标领域选择。"
            )
        if payload.decision not in {"CONFIRM", "CANCEL"}:
            raise ValidationError("领域补全动作仅支持 CONFIRM 或 CANCEL。")
        capability_name = "execute_domain_enrichment"
        capability_input = ExecuteDomainEnrichmentInput(
            action_id=action_id,
            decision=payload.decision,
        )
    else:
        raise ValidationError("该动作类型暂不支持执行。")

    if not active_actions.acquire(action_id):
        raise ConflictError("该动作正在执行，请等待当前执行结束。")
    ctx = CapabilityContext(
        session_factory=session_factory,
        provider_router=provider_router,
        settings=settings,
        action_id=action_id,
        search_service=search_service,
    )
    try:
        await tool_registry.run_capability(
            capability_name,
            capability_input,
            ctx,
        )
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc
    finally:
        active_actions.release(action_id)
    return _ok(AtlasActionOut(**await session_service.get_action(action_id)))
