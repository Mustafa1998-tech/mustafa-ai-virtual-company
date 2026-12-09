from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

from sqlalchemy import select

from app.database.db import SessionLocal
from app.database.models import Conversation, ConversationMessage, Employee, Task, utcnow
from app.services.ollama import OllamaError, ollama

logger = logging.getLogger(__name__)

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

DIALOGUE_ARABIC = re.compile(r"[\u0600-\u06FF]")
DIALOGUE_MARKUP = re.compile(r"[*_#`>\[\]{}]|https?://\S+")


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
    max_generated_turns: int = 6
    # Spoken dialogue feels natural with a short pause between turns. Tests set
    # this to 0 to stay fast.
    turn_delay_seconds: float = 0.55


class ConversationEngine:
    """Text conversation orchestration (Phase 1).

    Manages conversation lifecycle and guards. It does NOT run TTS/STT and does
    NOT load models just because the office is open.
    """

    def __init__(self, publish: PublishFn | None = None, policy: ConversationPolicy | None = None) -> None:
        self.publish = publish
        self.policy = policy or ConversationPolicy()
        self._last_generated_at: dict[str, float] = {}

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

    # ---------------------------------------------------- generated dialogue
    @staticmethod
    def _line_language(text: str) -> str:
        return "ar" if len(DIALOGUE_ARABIC.findall(text)) >= 2 else "en"

    @staticmethod
    def _clean_line(text: str) -> str:
        value = DIALOGUE_MARKUP.sub(" ", str(text or ""))
        value = re.sub(r"\s+", " ", value).strip()
        return value[:320].strip()

    def _dialogue_prompt(
        self,
        people: list[dict[str, str]],
        *,
        topic: str,
        context: str,
        trigger: str,
        language: str,
        style: str,
        max_turns: int,
    ) -> tuple[str, str]:
        language_rule = {
            "ar": "اكتب كل الرسائل بالعربية الفصحى المبسطة.",
            "en": "Write every message in English.",
            "mixed": "اكتب غالباً بالعربية مع السماح بمصطلح تقني إنجليزي قصير عند الحاجة.",
        }.get(language, "اكتب بالعربية.")
        style_rule = {
            "professional": "أسلوب مهني مختصر ومركّز على العمل.",
            "natural": "أسلوب طبيعي ودود، مع لمسة إنسانية خفيفة، دون خروج عن الموضوع.",
            "mixed": "أسلوب طبيعي متنوع: مهني عند الحاجة وودّي في الافتتاح/الختام.",
        }.get(style, "أسلوب طبيعي.")
        roster = "\n".join(f"- {p['id']}: {p['name']} — {p['title']}" for p in people)
        upper_turns = max(3, max_turns)
        order = " ثم ".join(
            people[index % len(people)]["id"] for index in range(min(upper_turns, 6))
        )
        system = (
            "أنت منسق حوار واقعي داخل شركة برمجيات محلية. تكتب محادثة قصيرة بين الموظفين المذكورين فقط.\n"
            "قواعد صارمة لا تُخالَف:\n"
            "- استند حصراً إلى السياق الحقيقي المرفق. لا تختلق أسماء أشخاص أو مشاريع أو أرقامًا أو نتائج أو وعودًا غير موجودة.\n"
            "- لا تدّعِ إنجاز عمل لم يُذكر في السياق، ولا تخترع اجتماعات أو مهام.\n"
            "- تبادل الأدوار: لا يتحدث نفس الموظف مرتين متتاليتين.\n"
            "- كل رسالة تضيف معلومة أو سؤالاً محدداً؛ لا تستخدم ردود مجاملة فارغة مثل «شكراً لك» وحدها.\n"
            f"- اكتب {min(upper_turns, 6)} رسائل على الأقل، بتبادل أدوار بهذا الترتيب: {order}.\n"
            f"- من 3 إلى {upper_turns} رسائل قصيرة (5–30 كلمة)، بلا تكرار وبلا Markdown أو رموز أو إيموجي.\n"
            "- يمكن أن تكون البداية أو النهاية ودّية باختصار، لكن جوهر الحوار مرتبط بالسياق.\n"
            '- أعد JSON فقط بالشكل: {"messages":[{"speaker":"<employee id>","content":"<النص>"}]}\n'
        )
        user = (
            f"الحدث/المُشغّل: {trigger}\n"
            f"الموضوع: {topic}\n"
            f"السياق الحقيقي:\n{context or 'لا يوجد سياق إضافي.'}\n\n"
            f"الموظفون المشاركون (استخدم المعرّف id حرفياً):\n{roster}\n\n"
            f"اللغة: {language_rule}\nالأسلوب: {style_rule}\n"
            "اكتب المحادثة الآن."
        )
        return system, user

    def _parse_dialogue(
        self,
        raw: str,
        *,
        allowed: list[str],
        language: str,
        max_turns: int,
    ) -> list[dict[str, str]]:
        try:
            data = json.loads(raw)
        except Exception:
            start = raw.find("{")
            end = raw.rfind("}")
            if start == -1 or end <= start:
                return []
            try:
                data = json.loads(raw[start : end + 1])
            except Exception:
                return []
        items = data.get("messages") if isinstance(data, dict) else data
        if not isinstance(items, list):
            return []
        allowed_set = set(allowed)
        out: list[dict[str, str]] = []
        seen: set[str] = set()
        last_speaker = ""
        for item in items:
            if not isinstance(item, dict):
                continue
            speaker = str(item.get("speaker") or item.get("id") or "").strip()
            content = self._clean_line(item.get("content") or item.get("text") or "")
            if speaker not in allowed_set or len(content) < 2:
                continue
            if speaker == last_speaker:
                continue
            if language in {"ar", "en"} and self._line_language(content) != language:
                continue
            key = content.casefold()
            if key in seen:
                continue
            seen.add(key)
            out.append({"speaker": speaker, "content": content})
            last_speaker = speaker
            if len(out) >= max_turns:
                break
        if len(out) < 2 or len({item["speaker"] for item in out}) < 2:
            return []
        return out

    async def generate_dialogue(
        self,
        people: list[dict[str, str]],
        *,
        topic: str,
        context: str,
        trigger: str,
        language: str,
        style: str,
        model: str,
        max_turns: int,
    ) -> list[dict[str, str]]:
        """Ask the local model for a short grounded dialogue, then validate it."""
        system, user = self._dialogue_prompt(
            people,
            topic=topic,
            context=context,
            trigger=trigger,
            language=language,
            style=style,
            max_turns=max_turns,
        )
        parsed: list[dict[str, str]] = []
        best: list[dict[str, str]] = []
        # One retry when the model returns a too-short exchange: dialogue with a
        # single reply is rarely useful, and silence is better than filler.
        for attempt in range(2):
            raw = await ollama.chat(
                model=model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                json_mode=True,
                temperature=0.55 + 0.1 * attempt,
                num_ctx=4096,
            )
            parsed = self._parse_dialogue(
                raw, allowed=[p["id"] for p in people], language=language, max_turns=max_turns
            )
            if len(parsed) > len(best):
                best = parsed
            if len(parsed) >= 3:
                return parsed
        return best

    async def generate_conversation(
        self,
        *,
        trigger: str,
        employee_ids: list[str],
        topic: str,
        context: str = "",
        task_id: str | None = None,
        kind: str = "ambient",
        language: str = "mixed",
        style: str = "natural",
        model: str = "",
        max_turns: int | None = None,
    ) -> dict[str, Any] | None:
        """Generate and record a real short dialogue grounded in a real event.

        Returns the full conversation on success, or ``None`` when the model is
        unavailable, the guards reject it, or the output fails validation. It
        never fabricates a fallback conversation: silence is the honest result.
        """
        if kind not in CONVERSATION_KINDS:
            raise ValueError("نوع المحادثة غير مدعوم.")
        model = (model or "").strip()
        if not model:
            return None
        participants = self._normalize_participants(employee_ids)[:3]
        if len(participants) < 2:
            return None
        topic = (topic or "").strip()[:240]
        context = (context or "").strip()[:2000]
        turns = max(2, min(int(max_turns or self.policy.max_generated_turns), 8))
        if kind == "ambient":
            last = self._last_generated_at.get("ambient", 0.0)
            if time.monotonic() - last < self.policy.ambient_cooldown_seconds:
                return None

        with SessionLocal() as db:
            rows = db.scalars(select(Employee).where(Employee.id.in_(participants))).all()
            by_id = {row.id: row for row in rows}
            people = [
                {"id": pid, "name": by_id[pid].name, "title": by_id[pid].title or ""}
                for pid in participants
                if pid in by_id
            ]
            if len(people) < 2 or any(by_id[p["id"]].archived for p in people):
                return None
            if kind == "ambient" and any(not by_id[p["id"]].online for p in people):
                return None
            try:
                self._assert_can_start(db, kind=kind, participants=participants, topic=topic)
            except ValueError:
                return None

        try:
            messages = await self.generate_dialogue(
                people,
                topic=topic,
                context=context,
                trigger=trigger,
                language=language,
                style=style,
                model=model,
                max_turns=turns,
            )
        except (OllamaError, ValueError) as exc:
            logger.debug("conversation generation skipped: %s", exc)
            return None
        except Exception as exc:  # defensive: never break the caller's task
            logger.debug("conversation generation failed: %s", exc)
            return None
        if len(messages) < 2:
            return None

        try:
            conv = await self.start_conversation(
                kind=kind,
                topic=topic,
                context=context,
                participants=participants,
                started_by="system",
                task_id=task_id,
                max_turns=turns + 1,
            )
        except ValueError:
            return None

        self._last_generated_at[kind] = time.monotonic()
        posted = 0
        for message in messages:
            try:
                await self.add_message(
                    conv["id"],
                    speaker_id=message["speaker"],
                    content=message["content"],
                    kind="text",
                    meta={"generated": True, "trigger": trigger, "style": style},
                )
                posted += 1
            except ValueError:
                break
            if self.policy.turn_delay_seconds > 0:
                await asyncio.sleep(self.policy.turn_delay_seconds)
        await self.end_conversation(
            conv["id"], reason="natural_end" if posted >= 2 else "generation_failed"
        )
        if posted < 2:
            return None
        return self.get_conversation(conv["id"])

    async def suggest_ambient_conversation(
        self,
        *,
        trigger: str,
        employee_ids: list[str],
        topic: str,
        context: str = "",
        task_id: str | None = None,
        model: str = "",
        language: str = "mixed",
        style: str = "natural",
    ) -> dict[str, Any] | None:
        """Backward-compatible entry point for event-driven work chat.

        With a model supplied this produces a real grounded dialogue. Without
        one it records only an honest contextual seed (no spoken audio) and
        ends the conversation so it cannot block future ambient conversations.
        """
        if (model or "").strip():
            return await self.generate_conversation(
                trigger=trigger,
                employee_ids=employee_ids,
                topic=topic,
                context=context,
                task_id=task_id,
                kind="ambient",
                language=language,
                style=style,
                model=model,
            )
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
        await self.add_message(
            conv["id"],
            speaker_id="system",
            content=f"سياق المحادثة ({trigger}): {topic}".strip()[:500],
            kind="system",
            meta={"trigger": trigger},
        )
        await self.end_conversation(conv["id"], reason="seed_only")
        return self.get_conversation(conv["id"])
