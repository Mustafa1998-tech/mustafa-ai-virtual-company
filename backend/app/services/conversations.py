from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

from sqlalchemy import select

from app.database.db import SessionLocal
from app.database.models import Conversation, ConversationMessage, Employee, Task, utcnow

PublishFn = Callable[[dict[str, Any]], Awaitable[None]]

CONVERSATION_KINDS = {
    "ambient",
    "work_discussion",
    "meeting",
    "direct",
    "manager_announcement",
    "emergency_alert",
}
ACTIVE_STATUSES = {"active"}
MAX_ACTIVE_TOTAL = 3
MAX_ACTIVE_AMBIENT = 1
AMBIENT_COOLDOWN_SECONDS = 120
REPEAT_WINDOW = 6


def _json_list(raw: str) -> list[str]:
    try:
        value = json.loads(raw or "[]")
    except Exception:
        return []
    if not isinstance(value, list):
        return []
    return [str(item) for item in value if str(item).strip()]


def _dump_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


@dataclass(slots=True)
class ConversationPolicy:
    max_active_total: int = MAX_ACTIVE_TOTAL
    max_active_ambient: int = MAX_ACTIVE_AMBIENT
    ambient_cooldown_seconds: int = AMBIENT_COOLDOWN_SECONDS
    max_turns_default: int = 8


class ConversationEngine:
    """Text conversation orchestration (Phase 1).

    Manages conversation lifecycle and guards. It does NOT run TTS/STT and does
    NOT load models just because the office is open.
    """

    def __init__(self, publish: PublishFn | None = None, policy: ConversationPolicy | None = None) -> None:
        self.publish = publish
        self.policy = policy or ConversationPolicy()

    async def _emit(self, payload: dict[str, Any]) -> None:
        if self.publish is not None:
            await self.publish(payload)

    @staticmethod
    def _normalize_participants(raw: list[str]) -> list[str]:
        seen: set[str] = set()
        out: list[str] = []
        for item in raw:
            value = str(item or "").strip()
            if not value or value in seen:
                continue
            seen.add(value)
            out.append(value)
        return out

    @staticmethod
    def _employee_name_map(db, ids: list[str]) -> dict[str, str]:
        if not ids:
            return {}
        rows = db.scalars(select(Employee).where(Employee.id.in_(ids))).all()
        return {row.id: row.name for row in rows}

    def _dto(self, row: Conversation, names: dict[str, str] | None = None) -> dict[str, Any]:
        participants = _json_list(row.participants)
        name_map = names or {}
        return {
            "id": row.id,
            "kind": row.kind,
            "status": row.status,
            "topic": row.topic,
            "context": row.context,
            "task_id": row.task_id,
            "project_ref": row.project_ref,
            "participants": participants,
            "participant_names": [name_map.get(pid, pid) for pid in participants],
            "started_by": row.started_by,
            "turn_count": row.turn_count,
            "max_turns": row.max_turns,
            "last_message_at": row.last_message_at.isoformat() if row.last_message_at else None,
            "started_at": row.started_at.isoformat() if row.started_at else None,
            "ended_at": row.ended_at.isoformat() if row.ended_at else None,
            "end_reason": row.end_reason,
        }

    @staticmethod
    def _message_dto(row: ConversationMessage) -> dict[str, Any]:
        meta: dict[str, Any]
        try:
            meta = json.loads(row.meta or "{}")
        except Exception:
            meta = {}
        return {
            "id": row.id,
            "conversation_id": row.conversation_id,
            "speaker_id": row.speaker_id,
            "speaker_name": row.speaker_name,
            "content": row.content,
            "kind": row.kind,
            "meta": meta,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }

    def list_conversations(self, *, active_only: bool = False, limit: int = 50) -> list[dict[str, Any]]:
        with SessionLocal() as db:
            stmt = select(Conversation).order_by(Conversation.started_at.desc())
            if active_only:
                stmt = stmt.where(Conversation.status == "active")
            rows = db.scalars(stmt.limit(max(1, min(limit, 200)))).all()
            ids = [pid for row in rows for pid in _json_list(row.participants)]
            names = self._employee_name_map(db, ids)
            return [self._dto(row, names) for row in rows]

    def get_conversation(self, conversation_id: str) -> dict[str, Any] | None:
        with SessionLocal() as db:
            row = db.get(Conversation, conversation_id)
            if not row:
                return None
            names = self._employee_name_map(db, _json_list(row.participants))
            data = self._dto(row, names)
            msgs = db.scalars(
                select(ConversationMessage)
                .where(ConversationMessage.conversation_id == conversation_id)
                .order_by(ConversationMessage.created_at.asc())
            ).all()
            data["messages"] = [self._message_dto(m) for m in msgs]
            return data

    def _validate_participants(self, db, participants: list[str], *, require_online: bool) -> list[Employee]:
        if len(participants) < 2:
            raise ValueError("المحادثة تحتاج مشاركين اثنين على الأقل.")
        rows = db.scalars(select(Employee).where(Employee.id.in_(participants))).all()
        by_id = {row.id: row for row in rows}
        missing = [pid for pid in participants if pid not in by_id]
        if missing:
            raise ValueError(f"مشاركون غير موجودين: {', '.join(missing)}")
        employees = [by_id[pid] for pid in participants]
        archived = [e.id for e in employees if e.archived]
        if archived:
            raise ValueError("لا يمكن إشراك موظف مؤرشف في محادثة.")
        if require_online:
            offline = [e.name for e in employees if not e.online]
            if offline:
                raise ValueError("لا يمكن بدء محادثة تلقائية مع موظف خارج الدوام/غير متصل: " + ", ".join(offline))
        return employees

    def _assert_can_start(self, db, *, kind: str, participants: list[str], topic: str) -> None:
        active = db.scalars(select(Conversation).where(Conversation.status == "active")).all()
        if len(active) >= self.policy.max_active_total:
            raise ValueError("تم الوصول للحد الأقصى للمحادثات النشطة.")
        if kind == "ambient":
            ambient = [c for c in active if c.kind == "ambient"]
            if len(ambient) >= self.policy.max_active_ambient:
                raise ValueError("يوجد محادثة Ambient نشطة بالفعل.")
            # cooldown per participant pair/topic
            cutoff = utcnow() - timedelta(seconds=self.policy.ambient_cooldown_seconds)
            pset = set(participants)
            for row in active + db.scalars(
                select(Conversation).where(Conversation.started_at >= cutoff).order_by(Conversation.started_at.desc()).limit(20)
            ).all():
                old = set(_json_list(row.participants))
                if pset == old and (row.topic or "") == (topic or ""):
                    raise ValueError("تم بدء محادثة مشابهة مؤخرًا؛ فترة صمت مطلوبة.")

        # avoid same active pair duplicate
        pset = set(participants)
        for row in active:
            if set(_json_list(row.participants)) == pset and row.kind == kind and (row.topic or "") == (topic or ""):
                raise ValueError("توجد محادثة نشطة مماثلة بالفعل.")

    async def start_conversation(
        self,
        *,
        kind: str,
        topic: str = "",
        context: str = "",
        participants: list[str],
        started_by: str = "system",
        task_id: str | None = None,
        project_ref: str = "",
        max_turns: int | None = None,
        force: bool = False,
    ) -> dict[str, Any]:
        kind = (kind or "ambient").strip()
        if kind not in CONVERSATION_KINDS:
            raise ValueError("نوع المحادثة غير مدعوم.")
        participants = self._normalize_participants(participants)
        topic = (topic or "").strip()[:240]
        context = (context or "").strip()
        project_ref = (project_ref or "").strip()[:120]
        max_turns = max(2, min(int(max_turns or self.policy.max_turns_default), 20))

        with SessionLocal() as db:
            employees = self._validate_participants(db, participants, require_online=(kind == "ambient" and not force))
            if task_id:
                task = db.get(Task, task_id)
                if not task:
                    raise ValueError("المهمة المرتبطة غير موجودة.")
            if not force:
                self._assert_can_start(db, kind=kind, participants=participants, topic=topic)

            row = Conversation(
                kind=kind,
                status="active",
                topic=topic,
                context=context,
                task_id=task_id,
                project_ref=project_ref,
                participants=_dump_json(participants),
                started_by=started_by or "system",
                turn_count=0,
                max_turns=max_turns,
                last_message_at=None,
            )
            db.add(row)
            db.commit()
            db.refresh(row)
            names = {e.id: e.name for e in employees}
            dto = self._dto(row, names)

        await self._emit({
            "type": "conversation.started",
            "message": f"بدأت محادثة: {dto['topic'] or dto['kind']}",
            "data": {"conversation": dto},
        })
        return dto

    async def add_message(
        self,
        conversation_id: str,
        *,
        speaker_id: str,
        content: str,
        kind: str = "text",
        meta: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        content = (content or "").strip()
        if not content:
            raise ValueError("نص الرسالة مطلوب.")
        if len(content) > 2000:
            raise ValueError("نص الرسالة طويل جدًا.")
        meta = meta or {}

        with SessionLocal() as db:
            conv = db.get(Conversation, conversation_id)
            if not conv:
                raise ValueError("المحادثة غير موجودة.")
            if conv.status != "active":
                raise ValueError("المحادثة غير نشطة.")
            participants = _json_list(conv.participants)
            if speaker_id not in participants and speaker_id != "system":
                raise ValueError("المتحدث ليس ضمن المشاركين في المحادثة.")

            # prevent infinite/noisy loops
            if conv.turn_count >= conv.max_turns:
                conv.status = "ended"
                conv.ended_at = utcnow()
                conv.end_reason = "max_turns"
                db.commit()
                raise ValueError("تم إنهاء المحادثة: وصلت للحد الأقصى من الأدوار.")

            recent = db.scalars(
                select(ConversationMessage)
                .where(ConversationMessage.conversation_id == conversation_id)
                .order_by(ConversationMessage.created_at.desc())
                .limit(REPEAT_WINDOW)
            ).all()
            for prev in recent:
                if prev.speaker_id == speaker_id and prev.content.strip() == content:
                    raise ValueError("تم منع تكرار نفس الرسالة من نفس المتحدث.")

            speaker_name = "System"
            if speaker_id != "system":
                employee = db.get(Employee, speaker_id)
                if not employee:
                    raise ValueError("المتحدث غير موجود.")
                speaker_name = employee.name

            msg = ConversationMessage(
                conversation_id=conversation_id,
                speaker_id=speaker_id,
                speaker_name=speaker_name,
                content=content,
                kind=kind or "text",
                meta=_dump_json(meta),
            )
            db.add(msg)
            conv.turn_count += 1
            conv.last_message_at = utcnow()
            # natural end for simple announcement
            if conv.kind in {"manager_announcement", "emergency_alert"} and conv.turn_count >= 1:
                # announcements can still be ended explicitly; keep active for possible ack
                pass
            db.commit()
            db.refresh(msg)
            db.refresh(conv)
            dto = self._message_dto(msg)
            conv_dto = self._dto(conv, self._employee_name_map(db, participants))

        await self._emit({
            "type": "conversation.message",
            "employee_id": None if speaker_id == "system" else speaker_id,
            "message": f"{dto['speaker_name']}: {content[:120]}",
            "data": {"conversation_id": conversation_id, "message": dto, "conversation": conv_dto},
        })
        return dto

    async def end_conversation(self, conversation_id: str, *, reason: str = "completed") -> dict[str, Any]:
        reason = (reason or "completed").strip()[:120] or "completed"
        with SessionLocal() as db:
            conv = db.get(Conversation, conversation_id)
            if not conv:
                raise ValueError("المحادثة غير موجودة.")
            if conv.status != "active":
                names = self._employee_name_map(db, _json_list(conv.participants))
                return self._dto(conv, names)
            conv.status = "ended"
            conv.ended_at = utcnow()
            conv.end_reason = reason
            db.commit()
            db.refresh(conv)
            dto = self._dto(conv, self._employee_name_map(db, _json_list(conv.participants)))
        await self._emit({
            "type": "conversation.ended",
            "message": f"انتهت المحادثة: {dto['topic'] or dto['kind']}",
            "data": {"conversation": dto, "reason": reason},
        })
        return dto

    async def suggest_ambient_conversation(
        self,
        *,
        trigger: str,
        employee_ids: list[str],
        topic: str,
        context: str = "",
        task_id: str | None = None,
    ) -> dict[str, Any] | None:
        """Create an ambient/work discussion conversation from a real event.

        Conservative by design (Medium): refuses when guards fail.
        """
        participants = self._normalize_participants(employee_ids)[:3]
        if len(participants) < 2:
            return None
        try:
            conv = await self.start_conversation(
                kind="ambient",
                topic=topic[:240] or f"تحديث: {trigger}",
                context=context,
                participants=participants,
                started_by="system",
                task_id=task_id,
                max_turns=6,
            )
        except ValueError:
            return None

        # Seed one contextual system message (no LLM, no fake speech audio).
        await self.add_message(
            conv["id"],
            speaker_id="system",
            content=f"سياق المحادثة ({trigger}): {topic}".strip()[:500],
            kind="system",
            meta={"trigger": trigger},
        )
        return self.get_conversation(conv["id"])
