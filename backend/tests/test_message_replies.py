from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from app.agents import runner as runner_module
from app.agents.runner import AgentFailure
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
        assert "رد على رسالتك" in reply.content
        assert "خطأ في مسار الملف" in reply.content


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


def test_direct_question_salvage_uses_the_agent_answer() -> None:
    with client():
        task_id, _, _ = _make_message_task("ceo", "developer", "ما دورك في الشركة؟")
        task, employee = _load(task_id, "developer")
        runner = company.runner
        assert runner is not None
        origin = runner._origin_message(task, employee.id)
        outcome = runner._salvage(
            employee=employee,
            allowed=set(),
            tool_results=[],
            wrote_file=False,
            tests_ok=False,
            delegated=False,
            origin=origin,
            last_say="اسمي مهندس البرمجيات وأعمل على تطوير واجهات API.",
        )
        assert outcome.finished is True
        assert "مهندس البرمجيات" in outcome.final["summary"]


def test_generic_self_intro_is_rejected_when_the_sender_asked_a_real_question() -> None:
    with client():
        runner = company.runner
        assert runner is not None
        intro = (
            "اسمي مهندس البرمجيات. دوري في الشركة هو تطوير واجهات API "
            "وأنا مسؤول عن ضمان جودة المنتجات."
        )
        rejection = runner._direct_answer_violation("اين نظام اداره المهام؟", intro)
        assert "تعريفي" in rejection

        real_answer = (
            "نظام إدارة المهام موجود في مساحة عملي: schema.sql وbackend_app.py "
            "وindex.html، وواجهته الخلفية /api/tasks في هذا المشروع."
        )
        assert runner._direct_answer_violation("اين نظام اداره المهام؟", real_answer) == ""

        # A statement about the reply itself is not an answer either.
        meta = runner._direct_answer_violation(
            "اين نظام اداره المهام؟", "ردت على السؤال مباشرة."
        )
        assert "إجابة" in meta

        # Copied tool-log dumps and mechanical repetition are not answers.
        dump = "تم عرض نظام إدارة المهام على الشاشة. " + (
            "- [ok] write_file على [task_x]: تمت كتابة workspace/README.md (334 حرفاً) " * 4
        )
        assert runner._direct_answer_violation(
            "اين نظام اداره المهام الطلبته منك اعرضه علي شاشه العرض", dump
        )
        repeated_segment = "نظام إدارة المهام موجود في مساحة عملي في الملفات التالية ذات الصلة بالمشروع. "
        assert runner._direct_answer_violation(
            "اين نظام اداره المهام؟", repeated_segment * 4
        )

        # Unrelated filler is rejected by keyword overlap.
        filler = runner._direct_answer_violation(
            "اين نظام اداره المهام؟", "كل شيء تمام وشكراً لك."
        )
        assert filler

        # Identity questions may legitimately be answered with an introduction.
        assert runner._direct_answer_violation("ما اسمك وما دورك؟", intro) == ""
        # Ordinary chat is not policed.
        assert runner._direct_answer_violation("مرحباً", intro) == ""


def test_salvage_uses_grounded_answer_when_model_dodges(monkeypatch) -> None:
    with client():
        task_id, _, _ = _make_message_task("ceo", "developer", "اين نظام اداره المهام؟")
        task, employee = _load(task_id, "developer")
        runner = company.runner
        assert runner is not None
        grounded_text = (
            "الإجابة من حالة النظام الفعلية الآن:\nملفات مساحة عملي: schema.sql."
        )
        monkeypatch.setattr(
            runner,
            "_grounded_answer",
            lambda emp, origin: (grounded_text, ["schema.sql"]),
        )
        origin = runner._origin_message(task, employee.id)
        outcome = runner._salvage(
            employee=employee,
            allowed=set(),
            tool_results=[],
            wrote_file=False,
            tests_ok=False,
            delegated=False,
            origin=origin,
            last_say="ردت على السؤال مباشرة.",
        )
        assert outcome.finished is True
        assert outcome.final["summary"] == grounded_text
        assert "حالة النظام الفعلية" in outcome.final["verification"]


def test_salvage_fails_honestly_when_no_grounding_available(monkeypatch) -> None:
    with client():
        task_id, _, _ = _make_message_task("ceo", "developer", "اين نظام اداره المهام؟")
        task, employee = _load(task_id, "developer")
        runner = company.runner
        assert runner is not None
        monkeypatch.setattr(runner, "_grounded_answer", lambda emp, origin: ("", []))
        origin = runner._origin_message(task, employee.id)
        with pytest.raises(AgentFailure):
            runner._salvage(
                employee=employee,
                allowed=set(),
                tool_results=[],
                wrote_file=False,
                tests_ok=False,
                delegated=False,
                origin=origin,
                last_say="ردت على السؤال مباشرة.",
            )


def test_grounded_answer_uses_real_workspace_listing(monkeypatch) -> None:
    with client():
        task_id, _, _ = _make_message_task("ceo", "developer", "اين نظام اداره المهام؟")
        task, employee = _load(task_id, "developer")
        runner = company.runner
        assert runner is not None
        origin = runner._origin_message(task, employee.id)

        def fake_list(relative=".", root=None):
            if relative == ".":
                return SimpleNamespace(ok=True, output="DIR workspace")
            return SimpleNamespace(
                ok=True,
                output="FILE workspace/schema.sql\nFILE workspace/index.html",
            )

        monkeypatch.setattr(runner_module.workspace, "list_files", fake_list)
        text, files = runner._grounded_answer(employee, origin)
        assert "schema.sql" in text
        assert any("schema.sql" in name for name in files)


def test_reply_to_ceo_is_redirected_to_finish_task() -> None:
    with client():
        task_id, _, _ = _make_message_task("ceo", "developer", "ما اسمك؟")
        task, employee = _load(task_id, "developer")
        runner = company.runner
        assert runner is not None

        async def scenario() -> str:
            return await runner._send_message(
                task, employee, {"to": "ceo", "content": "اسمي مهندس البرمجيات."}
            )

        text = asyncio.run(scenario())
        assert "finish_task" in text


def test_agent_loop_answers_direct_question_and_replies_without_tools() -> None:
    """Regression: the loop must resolve the origin message and answer it."""
    with client():
        task_id, message_id, conversation_id = _make_message_task(
            "ceo", "developer", "ما اسمك وما دورك في الشركة؟ أجب باختصار."
        )
        task, employee = _load(task_id, "developer")
        runner = company.runner
        assert runner is not None
        answer = "اسمي مهندس البرمجيات وأطوّر واجهات API وأصلح الأعطال."

        calls = {"count": 0}

        async def fake_model(**_kwargs):
            calls["count"] += 1
            return {
                "say": answer,
                "action": {"tool": "finish_task", "args": {"summary": answer}},
            }

        runner._call_model = fake_model  # type: ignore[method-assign]

        async def scenario() -> None:
            try:
                await runner._run_agent(task, employee)
            finally:
                del runner._call_model  # restore the real method
                await _stop_reset_timers()

        asyncio.run(scenario())

        with SessionLocal() as db:
            stored = db.get(Task, task_id)
            assert stored is not None
            assert stored.status == "completed", stored.error
            assert answer in (stored.result or "")
            reply = (
                db.query(Message)
                .filter(
                    Message.conversation_id == conversation_id,
                    Message.sender_id == "developer",
                )
                .one()
            )
        assert reply.recipient_id == "ceo"
        assert reply.message_type == "reply"
        assert reply.parent_message_id == message_id
        assert answer in reply.content
        assert calls["count"] >= 1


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
