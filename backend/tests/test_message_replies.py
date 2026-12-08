from __future__ import annotations

import asyncio

from app.database.db import SessionLocal
from app.database.models import Employee, Message, Task
from app.services.company import company
from tests.conftest import client


def _make_message_task(
    sender: str, recipient: str, content: str, message_type: str = "direct"
) -> tuple[str, str, str]:
    """Create a real message + task pair, exactly like POST /api/messages does."""
    with SessionLocal() as db:
        task = Task(
            title=f"رسالة من {sender}: {content[:60]}",
            description=content,
            acceptance="الرد على الرسالة وتنفيذ المطلوب إن وُجد",
            assigned_to=recipient,
            created_by=sender,
            status="running",
        )
        db.add(task)
        db.flush()
        message = Message(
            sender_id=sender,
            recipient_id=recipient,
            task_id=task.id,
            content=content,
            message_type=message_type,
        )
        db.add(message)
        db.commit()
        return task.id, message.id, message.conversation_id


def _load(task_id: str, employee_id: str) -> tuple[Task, Employee]:
    with SessionLocal() as db:
        task = db.get(Task, task_id)
        employee = db.get(Employee, employee_id)
        assert task is not None and employee is not None
        return task, employee


async def _stop_reset_timers() -> None:
    runner = company.runner
    assert runner is not None
    timers = list(runner._reset_timers)
    for timer in timers:
        timer.cancel()
    await asyncio.gather(*timers, return_exceptions=True)


def test_completing_a_ceo_message_writes_a_real_reply() -> None:
    with client():
        task_id, _, conversation_id = _make_message_task(
            "ceo", "developer", "لماذا فشلت المهمة السابقة؟"
        )
        task, employee = _load(task_id, "developer")
        runner = company.runner
        assert runner is not None

        async def scenario() -> None:
            await runner._complete(
                task,
                employee,
                {
                    "summary": "فشلت بسبب خطأ في مسار الملف، وتم توضيح السبب.",
                    "deliverables": ["تقرير سبب الفشل"],
                    "verification": "تمت مراجعة سجل الأخطاء الفعلي.",
                },
            )
            await _stop_reset_timers()

        asyncio.run(scenario())

        with SessionLocal() as db:
            replies = (
                db.query(Message)
                .filter(Message.conversation_id == conversation_id)
                .order_by(Message.created_at.asc())
                .all()
            )
        assert len(replies) == 2
        reply = replies[-1]
        assert reply.sender_id == "developer"
        assert reply.recipient_id == "ceo"
        assert reply.message_type == "reply"
        assert reply.parent_message_id is not None
        assert "تم تنفيذ المطلوب" in reply.content


def test_failed_message_task_replies_with_the_failure_reason() -> None:
    with client():
        task_id, _, conversation_id = _make_message_task(
            "ceo", "developer", "أصلح المهمة الفاشلة"
        )
        task, employee = _load(task_id, "developer")
        runner = company.runner
        assert runner is not None

        async def scenario() -> None:
            await runner._fail(task, "تعذر الوصول إلى الملف المطلوب")

        asyncio.run(scenario())

        with SessionLocal() as db:
            reply = (
                db.query(Message)
                .filter(
                    Message.conversation_id == conversation_id,
                    Message.sender_id == "developer",
                )
                .one()
            )
        assert reply.message_type == "failure"
        assert "تعذر الوصول إلى الملف المطلوب" in reply.content


def test_question_message_can_finish_without_forcing_a_tool() -> None:
    with client():
        task_id, _, _ = _make_message_task(
            "ceo", "developer", "لماذا فشلت المهمة السابقة؟"
        )
        task, employee = _load(task_id, "developer")
        runner = company.runner
        assert runner is not None
        assert runner._validate_finish(task, employee, set(), []) == ""


def test_action_message_requires_evidence_before_finishing() -> None:
    with client():
        task_id, _, _ = _make_message_task(
            "ceo", "developer", "أصلح المهام الفاشلة وأعد الاختبار"
        )
        task, employee = _load(task_id, "developer")
        runner = company.runner
        assert runner is not None
        rejection = runner._validate_finish(task, employee, set(), [])
        assert "تنفيذاً فعلياً" in rejection
        accepted = runner._validate_finish(
            task, employee, set(), ["write_file: تمت كتابة fix.py"]
        )
        assert accepted == ""


def test_delegated_task_replies_to_the_requesting_colleague_once() -> None:
    with client():
        task_id, _, conversation_id = _make_message_task(
            "cto", "developer", "راجع عقدة API وأرسل النتيجة"
        )
        task, employee = _load(task_id, "developer")
        runner = company.runner
        assert runner is not None

        async def scenario() -> None:
            await runner._post_reply(
                task, employee, ok=True, summary="تمت المراجعة ولا توجد ملاحظات حاجزة."
            )
            await runner._post_reply(
                task, employee, ok=True, summary="محاولة تكرار يجب ألا تُسجَّل."
            )

        asyncio.run(scenario())

        with SessionLocal() as db:
            rows = (
                db.query(Message)
                .filter(Message.conversation_id == conversation_id)
                .order_by(Message.created_at.asc())
                .all()
            )
        assert len(rows) == 2
        reply = rows[-1]
        assert reply.sender_id == "developer"
        assert reply.recipient_id == "cto"
        assert reply.message_type == "reply"
