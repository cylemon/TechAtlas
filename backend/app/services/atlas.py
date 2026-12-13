from __future__ import annotations

import json
import uuid
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.base import utcnow
from app.db.models import AtlasAction, AtlasMessage, AtlasSession
from app.errors import NotFoundError


def _json_loads(value: str | None) -> dict:
    if not value:
        return {}
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _title_from_text(text: str) -> str:
    compact = " ".join(text.split()).strip()
    if not compact:
        return "新会话"
    return compact if len(compact) <= 22 else f"{compact[:22]}…"


def action_payload(action: AtlasAction) -> dict:
    result = _json_loads(action.result_json)
    options = (
        result.get("options", [])
        if action.status == "AWAITING_CONFIRMATION"
        else []
    )
    return {
        "action_id": action.id,
        "action_type": action.action_type,
        "status": action.status,
        "options": options,
        "input": _json_loads(action.input_json),
        "result": result,
        "fact_check_record_id": action.fact_check_record_id,
        "job_id": result.get("job_id"),
        "job_status": result.get("job_status"),
        "progress": result.get("progress"),
        "error_message": action.error_message,
        "created_at": _iso(action.created_at),
        "updated_at": _iso(action.updated_at),
    }


def message_payload(
    message: AtlasMessage, action: AtlasAction | None = None
) -> dict:
    return {
        "message_id": message.id,
        "role": message.role,
        "content": message.content,
        "kind": message.kind,
        "provider_id": message.provider_id,
        "model_id": message.model_id,
        "model_display_name": message.model_display_name,
        "created_at": _iso(message.created_at),
        "metadata": _json_loads(message.metadata_json),
        "action": action_payload(action) if action is not None else None,
    }


def session_payload(session: AtlasSession) -> dict:
    return {
        "session_id": session.id,
        "title": session.title,
        "created_at": _iso(session.created_at),
        "updated_at": _iso(session.updated_at),
    }


class ActiveChatRegistry:
    def __init__(self) -> None:
        self._active: set[str] = set()

    def acquire(self, session_id: str) -> bool:
        if session_id in self._active:
            return False
        self._active.add(session_id)
        return True

    def release(self, session_id: str) -> None:
        self._active.discard(session_id)

    def is_active(self, session_id: str) -> bool:
        return session_id in self._active


class ActiveActionRegistry:
    def __init__(self) -> None:
        self._active: set[str] = set()

    def acquire(self, action_id: str) -> bool:
        if action_id in self._active:
            return False
        self._active.add(action_id)
        return True

    def release(self, action_id: str) -> None:
        self._active.discard(action_id)


class AtlasSessionService:
    def __init__(
        self, session_factory: async_sessionmaker[AsyncSession]
    ) -> None:
        self._session_factory = session_factory

    async def list_sessions(self, limit: int = 50) -> list[dict]:
        async with self._session_factory() as session:
            sessions = (
                await session.execute(
                    select(AtlasSession)
                    .order_by(AtlasSession.updated_at.desc())
                    .limit(limit)
                )
            ).scalars().all()
            return [session_payload(item) for item in sessions]

    async def get_session(self, session_id: str) -> AtlasSession | None:
        async with self._session_factory() as session:
            return await session.get(AtlasSession, session_id)

    async def get_detail(self, session_id: str) -> dict:
        async with self._session_factory() as session:
            conversation = await session.get(AtlasSession, session_id)
            if conversation is None:
                raise NotFoundError("会话不存在或已被删除。")
            messages = (
                await session.execute(
                    select(AtlasMessage)
                    .where(AtlasMessage.session_id == session_id)
                    .order_by(AtlasMessage.id)
                )
            ).scalars().all()
            action_ids = [
                message.action_id
                for message in messages
                if message.action_id is not None
            ]
            actions: dict[str, AtlasAction] = {}
            if action_ids:
                rows = (
                    await session.execute(
                        select(AtlasAction).where(
                            AtlasAction.id.in_(action_ids)
                        )
                    )
                ).scalars().all()
                actions = {action.id: action for action in rows}
            return {
                "session": session_payload(conversation),
                "messages": [
                    message_payload(
                        message,
                        actions.get(message.action_id)
                        if message.action_id
                        else None,
                    )
                    for message in messages
                ],
            }

    async def prepare_chat(
        self, session_id: str | None, user_text: str
    ) -> tuple[AtlasSession, AtlasMessage]:
        async with self._session_factory() as session:
            if session_id:
                conversation = await session.get(AtlasSession, session_id)
                if conversation is None:
                    raise NotFoundError("会话不存在或已被删除。")
            else:
                conversation = AtlasSession(
                    id=f"sess_{uuid.uuid4().hex[:12]}",
                    title=_title_from_text(user_text),
                )
                session.add(conversation)
                await session.flush()
            message = AtlasMessage(
                session_id=conversation.id,
                role="user",
                content=user_text,
                kind="CHAT",
            )
            conversation.updated_at = utcnow()
            session.add(message)
            await session.commit()
            await session.refresh(conversation)
            await session.refresh(message)
            return conversation, message

    async def append_assistant_message(
        self,
        session_id: str,
        content: str,
        *,
        provider_id: str | None,
        model_id: str | None,
        model_display_name: str | None,
    ) -> dict:
        async with self._session_factory() as session:
            conversation = await session.get(AtlasSession, session_id)
            if conversation is None:
                raise NotFoundError("会话不存在或已被删除。")
            message = AtlasMessage(
                session_id=session_id,
                role="assistant",
                content=content,
                kind="CHAT",
                provider_id=provider_id,
                model_id=model_id,
                model_display_name=model_display_name,
            )
            conversation.updated_at = utcnow()
            session.add(message)
            await session.commit()
            await session.refresh(message)
            return message_payload(message)

    async def append_action_message(
        self,
        session_id: str,
        action_id: str,
        content: str,
        *,
        provider_id: str | None,
        model_id: str | None,
        model_display_name: str | None,
    ) -> dict:
        async with self._session_factory() as session:
            conversation = await session.get(AtlasSession, session_id)
            action = await session.get(AtlasAction, action_id)
            if conversation is None or action is None:
                raise NotFoundError("会话或动作不存在。")
            message = AtlasMessage(
                session_id=session_id,
                role="assistant",
                content=content,
                kind="ACTION",
                action_id=action_id,
                provider_id=provider_id,
                model_id=model_id,
                model_display_name=model_display_name,
            )
            conversation.updated_at = utcnow()
            session.add(message)
            await session.commit()
            await session.refresh(message)
            return message_payload(message, action)

    async def append_system_event(
        self,
        session_id: str,
        event_type: str,
        text: str,
        payload: dict | None = None,
    ) -> dict:
        """Persist a system event as a non-chat timeline message.

        ``recent_chat_messages`` only selects ``kind=CHAT``, so system events
        never enter model history and cannot be mistaken for an assistant
        reply.
        """

        return await self._append_auxiliary_message(
            session_id,
            role="system",
            kind="SYSTEM_EVENT",
            content=text,
            metadata={
                "event_type": event_type,
                "payload": payload or {},
            },
        )

    async def append_proposal_receipt(
        self,
        session_id: str,
        receipt: dict,
        *,
        provider_id: str | None,
        model_id: str | None,
        model_display_name: str | None,
    ) -> dict:
        content = str(
            receipt.get("message")
            or "提案已提交，等待候选中心确认。"
        )
        return await self._append_auxiliary_message(
            session_id,
            role="assistant",
            kind="PROPOSAL_RESULT",
            content=content,
            metadata={"receipt": receipt},
            provider_id=provider_id,
            model_id=model_id,
            model_display_name=model_display_name,
        )

    async def _append_auxiliary_message(
        self,
        session_id: str,
        *,
        role: str,
        kind: str,
        content: str,
        metadata: dict,
        provider_id: str | None = None,
        model_id: str | None = None,
        model_display_name: str | None = None,
    ) -> dict:
        async with self._session_factory() as session:
            conversation = await session.get(
                AtlasSession, session_id
            )
            if conversation is None:
                raise NotFoundError("会话不存在或已被删除。")
            message = AtlasMessage(
                session_id=session_id,
                role=role,
                content=content,
                kind=kind,
                provider_id=provider_id,
                model_id=model_id,
                model_display_name=model_display_name,
                metadata_json=json.dumps(
                    metadata, ensure_ascii=False
                ),
            )
            conversation.updated_at = utcnow()
            session.add(message)
            await session.commit()
            await session.refresh(message)
            return message_payload(message)

    async def recent_chat_messages(
        self,
        session_id: str,
        *,
        max_messages: int = 20,
        max_chars: int = 32768,
        before_message_id: int | None = None,
    ) -> list[dict]:
        async with self._session_factory() as session:
            stmt = select(AtlasMessage).where(
                AtlasMessage.session_id == session_id,
                AtlasMessage.kind == "CHAT",
            )
            if before_message_id is not None:
                stmt = stmt.where(AtlasMessage.id < before_message_id)
            rows = (
                await session.execute(
                    stmt.order_by(AtlasMessage.id.desc()).limit(max_messages)
                )
            ).scalars().all()
        selected: list[dict] = []
        used = 0
        for message in reversed(rows):
            content = message.content
            used += len(content)
            if used > max_chars:
                break
            selected.append({"role": message.role, "content": content})
        return selected

    async def list_pending_actions(self, limit: int = 50) -> dict:
        safe_limit = max(1, min(limit, 200))
        async with self._session_factory() as session:
            total = int(
                await session.scalar(
                    select(func.count())
                    .select_from(AtlasAction)
                    .where(
                        AtlasAction.status == "AWAITING_CONFIRMATION"
                    )
                )
                or 0
            )
            rows = (
                await session.execute(
                    select(AtlasAction, AtlasSession.title)
                    .join(
                        AtlasSession,
                        AtlasSession.id == AtlasAction.session_id,
                    )
                    .where(
                        AtlasAction.status == "AWAITING_CONFIRMATION"
                    )
                    .order_by(
                        AtlasAction.created_at.desc(),
                        AtlasAction.id.desc(),
                    )
                    .limit(safe_limit)
                )
            ).all()
        items = []
        for action, session_title in rows:
            result = _json_loads(action.result_json)
            summary = (
                result.get("summary")
                or result.get("fact_check_notes")
                or result.get("note")
                or result.get("error_message")
                or ""
            )
            items.append(
                {
                    "action_id": action.id,
                    "action_type": action.action_type,
                    "status": action.status,
                    "summary": str(summary)[:300],
                    "session_id": action.session_id,
                    "session_title": session_title or "未命名会话",
                    "created_at": _iso(action.created_at),
                    "updated_at": _iso(action.updated_at),
                }
            )
        return {"items": items, "total": total}

    async def get_action(self, action_id: str) -> dict:
        async with self._session_factory() as session:
            action = await session.get(AtlasAction, action_id)
            if action is None:
                raise NotFoundError("动作不存在或已随会话删除。")
            return action_payload(action)

    async def delete_session(self, session_id: str) -> None:
        async with self._session_factory() as session:
            conversation = await session.get(AtlasSession, session_id)
            if conversation is None:
                return
            await session.delete(conversation)
            await session.commit()
