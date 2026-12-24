from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from app.agents.prompts import ALLOWED_TOOLS, build_system_prompt, build_user_prompt
from app.agents.visual_state import tool_visual_state
from app.agents.tooling import (
    build_profile,
    dump_pending_action,
    normalize_tool_name,
    parse_pending_action,
    resolve_assignee,
    tools_for_employee,
)
from app.config import (
    AGENT_MAX_CONCURRENCY,
    AGENT_MAX_STEPS,
    AGENT_NUM_CTX,
    AGENT_TEMPERATURE,
)
from app.database.db import SessionLocal
from app.database.models import Employee, Message, Presentation, Task, ToolExecution, utcnow
from app.events.bus import event
from app.services.markdown_memory import markdown_memory
from app.services.ollama import OllamaError, ollama
from app.services.permissions import PermissionEngine
from app.tools import workspace

if TYPE_CHECKING:  # pragma: no cover
    from app.services.company import Company

logger = logging.getLogger(__name__)


class AgentFailure(RuntimeError):
    pass


class ApprovalPending(RuntimeError):
    """Raised when a sensitive action needs a real CEO decision."""

    def __init__(self, approval_task_id: str, action: str) -> None:
        super().__init__(action)
        self.approval_task_id = approval_task_id
        self.action = action


class ConcurrencyLimiter:
    """Semaphore whose limit can change at runtime from company settings."""

    def __init__(self, limit: int = AGENT_MAX_CONCURRENCY) -> None:
        self._limit = max(1, int(limit))
        self._active = 0
        self._condition: asyncio.Condition | None = None

    def _cond(self) -> asyncio.Condition:
        if self._condition is None:
            self._condition = asyncio.Condition()
        return self._condition

    @property
    def limit(self) -> int:
        return self._limit

    @property
    def active(self) -> int:
        return self._active

    async def acquire(self) -> None:
        cond = self._cond()
        async with cond:
            await cond.wait_for(lambda: self._active < self._limit)
            self._active += 1

    async def release(self) -> None:
        cond = self._cond()
        async with cond:
            self._active = max(0, self._active - 1)
            cond.notify()

    async def set_limit(self, limit: int) -> None:
        cond = self._cond()
        async with cond:
            self._limit = max(1, min(8, int(limit)))
            cond.notify_all()

    async def __aenter__(self) -> "ConcurrencyLimiter":
        await self.acquire()
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        await self.release()



@dataclass
class ToolOutcome:
    text: str
    finished: bool = False
    final: dict[str, Any] = field(default_factory=dict)


def extract_json(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        value = json.loads(cleaned)
        if isinstance(value, dict):
            return value
    except json.JSONDecodeError:
        pass
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        try:
            value = json.loads(cleaned[start : end + 1])
            if isinstance(value, dict):
                return value
        except json.JSONDecodeError:
            pass
    raise AgentFailure("رد النموذج ليس JSON صالحاً")


class AgentRunner:
    def __init__(self, company: "Company") -> None:
        self.company = company
        self.limiter = ConcurrencyLimiter(
            int(company.setting("max_concurrency", AGENT_MAX_CONCURRENCY))
        )
        self._tasks: dict[str, asyncio.Task[Any]] = {}
        self._reset_timers: set[asyncio.Task[Any]] = set()
        from app.agents.harness.runtime import AgentHarness

        self.harness = AgentHarness(self)

    async def set_concurrency(self, limit: int) -> None:
        await self.limiter.set_limit(limit)

    # ---------------------------------------------------------------- scheduling
    def schedule(self, task_id: str) -> None:
        if self.company.stopped:
            return
        existing = self._tasks.get(task_id)
        if existing and not existing.done():
            return
        job = asyncio.create_task(self._run(task_id), name=f"agent-task-{task_id}")
        self._tasks[task_id] = job
        job.add_done_callback(lambda _job, tid=task_id: self._tasks.pop(tid, None))

    async def cancel_all(self) -> None:
        jobs = [job for job in self._tasks.values() if not job.done()]
        for job in jobs:
            job.cancel()
        if jobs:
            await asyncio.gather(*jobs, return_exceptions=True)
        self._tasks.clear()

    # ------------------------------------------------------------------- helpers
    @staticmethod
    def _load(task_id: str) -> tuple[Task | None, Employee | None]:
        with SessionLocal() as db:
            task = db.get(Task, task_id)
            employee = db.get(Employee, task.assigned_to) if task and task.assigned_to else None
            return task, employee

    async def _wait_if_paused(self, task: Task) -> None:
        if not self.company.paused:
            return
        if task.assigned_to:
            await self.company.set_state(task.assigned_to, status="waiting", animation="idle")
            await self.company.publish(
                event(
                    "agent.waiting",
                    employee_id=task.assigned_to,
                    task_id=task.id,
                    message="بانتظار استئناف المدير التنفيذي",
                )
            )
        await self.company.pause_event.wait()
        if task.assigned_to and not self.company.stopped:
            await self.company.set_state(task.assigned_to, status="thinking", animation="thinking")

    @staticmethod
    def _workspace_root(employee: Employee):
        """Isolated workspace root for one employee (never the shared root)."""
        return workspace.employee_root(employee.id, employee.workspace_path)

    @staticmethod
    def _tests_approved(task: Task) -> bool:
        """True when the CEO already approved a run_tests action for this task."""
        with SessionLocal() as db:
            rows = db.scalars(
                select(Task).where(Task.parent_task_id == task.id, Task.status == "completed")
            ).all()
        for row in rows:
            pending = parse_pending_action(row.pending_action)
            if normalize_tool_name(str(pending.get("tool") or "")) == "run_tests":
                return True
        return False

    def _context_block(self, task: Task, employee: Employee) -> str:
        with SessionLocal() as db:
            related = db.scalars(
                select(Task)
                .where(
                    (Task.parent_task_id == task.id)
                    | (Task.id == task.parent_task_id)
                    | (Task.created_by == employee.id)
                    | (Task.assigned_to == employee.id)
                )
                .order_by(Task.created_at.desc())
                .limit(12)
            ).all()
            messages = db.scalars(
                select(Message)
                .where((Message.sender_id == employee.id) | (Message.recipient_id == employee.id))
                .order_by(Message.created_at.desc())
                .limit(8)
            ).all()
            related_ids = [item.id for item in related]
            if task.parent_task_id:
                related_ids.append(task.parent_task_id)
            tool_rows = (
                db.scalars(
                    select(ToolExecution)
                    .where(ToolExecution.task_id.in_(related_ids))
                    .order_by(ToolExecution.created_at.desc())
                    .limit(10)
                ).all()
                if related_ids
                else []
            )
            approvals = (
                db.scalars(
                    select(Task)
                    .where(
                        (Task.status == "awaiting_approval")
                        & (
                            (Task.assigned_to == employee.id)
                            | (Task.parent_task_id == task.id)
                            | (Task.parent_task_id == task.parent_task_id)
                        )
                    )
                    .order_by(Task.created_at.desc())
                    .limit(5)
                ).all()
                if task.parent_task_id
                else db.scalars(
                    select(Task)
                    .where((Task.status == "awaiting_approval") & (Task.assigned_to == employee.id))
                    .order_by(Task.created_at.desc())
                    .limit(5)
                ).all()
            )
            lines = ["المهام ذات الصلة:"]
            for item in related:
                lines.append(
                    f"- [{item.id}] {item.title} | الحالة: {item.status} | مُسندة إلى: {item.assigned_to or '—'}"
                    f" | النتيجة: {(item.result or item.error or '—')[:320]}"
                )
            if messages:
                lines.append("")
                lines.append("آخر رسائل العمل:")
                for message in messages:
                    lines.append(f"- {message.sender_id} → {message.recipient_id}: {message.content[:260]}")
            origin = db.scalars(
                select(Message)
                .where(Message.task_id == task.id, Message.sender_id != employee.id)
                .order_by(Message.created_at)
                .limit(1)
            ).first()
            if origin is not None:
                lines.append("")
                lines.append(f"هذه المهمة رسالة مباشرة واردة من {origin.sender_id}.")
                lines.append(f"نص الرسالة: {origin.content[:1200]}")
                lines.append(
                    "الرد النهائي على المرسل يجب أن يكون ملخصاً واضحاً عبر finish_task. "
                    "إذا طلبت الرسالة تنفيذاً أو إصلاحاً، نفّذ الأدوات الفعلية أولاً ولا تدّعِ إنجازاً بلا دليل. "
                    "وإذا كانت الرسالة سؤالاً فأجب عنه مباشرة بمعلومة حقيقية (استخدم list_files/read_file عند الحاجة)، "
                    "ولا تعرّف بنفسك ولا بمنصبك إلا إذا طُلب ذلك صراحة. "
                    "ممنوع منعاً باتاً أن يصف الرد نفسه (مثل «ردت على السؤال مباشرة») أو أن يكرر عبارة من هذه التعليمات؛ "
                    "يجب أن يذكر الرد النهائي معلومة محددة من السياق أدناه: اسم ملف فعلي من قائمة الملفات، "
                    "أو عنوان مهمة وحالتها، أو عنوان عرض ومعرّفه."
                )
            if tool_rows:
                lines.append("")
                lines.append("آخر أدوات نُفّذت فعلياً في هذه المهمة أو مهامها الفرعية:")
                for row in reversed(tool_rows):
                    lines.append(
                        f"- [{row.status}] {row.tool} على [{row.task_id}]: {(row.result or '')[:240]}"
                    )
            if approvals:
                lines.append("")
                lines.append("طلبات موافقة معلّقة:")
                for approval in approvals:
                    lines.append(
                        f"- [{approval.id}] {approval.title} | الحالة: {approval.status}"
                    )
            approved_children = [
                item
                for item in related
                if item.status == "completed" and item.parent_task_id in {task.id, task.parent_task_id}
                and (item.result or "").startswith("{")
            ]
            if approved_children:
                lines.append("")
                lines.append("عمليات تمت الموافقة عليها ونُفّذت (لا تطلب موافقة عليها مرة أخرى):")
                for item in approved_children[:3]:
                    lines.append(f"- {item.title}: {(item.result or '')[:240]}")
            lines.append("")
            lines.append("ملفات مساحة العمل:")
            listing = workspace.list_files(".", self._workspace_root(employee))
            lines.append(listing.output[:1200])
        return "\n".join(lines)[:7000]

    async def _log_tool(
        self,
        *,
        employee_id: str,
        task_id: str,
        tool: str,
        args: dict[str, Any],
        result: str,
        status: str = "ok",
        requires_approval: bool = False,
        approved: bool = False,
    ) -> None:
        with SessionLocal() as db:
            db.add(
                ToolExecution(
                    agent_id=employee_id,
                    task_id=task_id,
                    tool=tool,
                    args=json.dumps(args, ensure_ascii=False, default=str)[:8000],
                    result=result[:8000],
                    status=status,
                    requires_approval=requires_approval,
                    approved=approved,
                )
            )
            db.commit()

    async def _call_model(
        self,
        *,
        employee: Employee,
        task: Task,
        messages: list[dict[str, str]],
        context_block: str,
        tool_results: list[str],
    ) -> dict[str, Any]:
        with SessionLocal() as db:
            profile = build_profile(db, employee)
        max_steps = int(self.company.setting("max_steps", AGENT_MAX_STEPS))
        # Retrieve real long-term memory (tasks/meetings) for this step.
        try:
            memory_block = await self.company.memory.recall_for_prompt(
                f"{task.title}\n{task.description}",
                employee_id=employee.id,
                limit=4,
            )
            if memory_block:
                context_block = (
                    f"{context_block}\n\nذاكرة طويلة المدى (مهام واجتماعات حقيقية سابقة):\n"
                    f"{memory_block}"
                )
        except Exception:  # retrieval must never block execution
            logger.debug("memory recall skipped", exc_info=True)
        try:
            md_summary = markdown_memory.summary_for_prompt(employee.id)
            if md_summary:
                context_block = (
                    f"{context_block}\n\nذاكرة الوكيل الدائمة (MEMORY.md — أهداف ومهام ودروس سابقة):\n"
                    f"{md_summary}"
                )
        except Exception:
            logger.debug("markdown memory recall skipped", exc_info=True)
        system = build_system_prompt(
            employee,
            allowed=profile.allowed,
            directory=profile.directory,
            skills=profile.skills,
        )
        user = build_user_prompt(
            task,
            employee_id=employee.id,
            context_block=context_block,
            tool_results=tool_results,
            max_steps=max_steps,
        )
        conversation = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        content = await ollama.chat(
            model=employee.model,
            messages=conversation,
            json_mode=True,
            temperature=float(self.company.setting("temperature", AGENT_TEMPERATURE)),
            num_ctx=int(self.company.setting("num_ctx", AGENT_NUM_CTX)),
        )
        try:
            return extract_json(content)
        except AgentFailure:
            repair = (
                "الرد السابق لم يكن JSON صالحاً. أعد الآن JSON فقط وفق المخطط، دون أي نص خارج JSON.\n"
                f"الرد السابق:\n{content[:2000]}"
            )
            content2 = await ollama.chat(
                model=employee.model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                    {"role": "assistant", "content": content},
                    {"role": "user", "content": repair},
                ],
                json_mode=True,
                temperature=0.1,
                num_ctx=AGENT_NUM_CTX,
            )
            return extract_json(content2)

    # ---------------------------------------------------------------------- run
    async def _run(self, task_id: str) -> None:
        async with self.limiter:
            if self.company.stopped:
                return
            task, employee = self._load(task_id)
            if not task or not employee:
                return
            if task.status != "queued":
                return
            # Respect CEO pause before any state change: a paused company
            # must not mark tasks running/failed (e.g. missing model).
            await self._wait_if_paused(task)
            if self.company.stopped:
                return
            task, employee = self._load(task_id)
            if not task or not employee or task.status != "queued":
                return
            if not employee.online:
                await self._fail(task, "الموظف غير متصل؛ لم تُنفَّذ المهمة")
                return
            if not employee.model:
                await self._fail(task, "لا يوجد نموذج Ollama محدد لهذا الموظف")
                return

            with SessionLocal() as db:
                db_task = db.get(Task, task_id)
                db_task.status = "running"
                db_task.started_at = utcnow()
                db.commit()

            await self.company.set_state(
                employee.id,
                status="walking",
                animation="walking",
                location="desk",
                current_task_id=task.id,
            )
            await self.company.publish(
                event(
                    "agent.task_started",
                    employee_id=employee.id,
                    task_id=task.id,
                    message=f"بدأ تنفيذ المهمة: {task.title}",
                    data={"title": task.title, "animation": "walking", "model": employee.model},
                )
            )
            await asyncio.sleep(0.9)
            await self.company.set_state(employee.id, status="thinking", animation="thinking")
            await self.harness.run(task, employee)

    async def _run_agent(self, task: Task, employee: Employee) -> None:
        """Execute one loaded task (Harness seam, behavior-preserving)."""
        try:
            outcome = await self._agent_loop(task, employee)
            await self._complete(task, employee, outcome.final)
        except ApprovalPending as exc:
            await self._pause_for_approval(task, employee, exc)
        except asyncio.CancelledError:
            raise
        except (AgentFailure, OllamaError, ValueError) as exc:
            logger.warning("Task %s failed: %s", task.id, exc)
            await self._fail(task, str(exc))
        except Exception as exc:  # pragma: no cover - defensive
            logger.exception("Unexpected task failure")
            await self._fail(task, f"خطأ غير متوقع: {exc}")

    async def _agent_loop(self, task: Task, employee: Employee) -> ToolOutcome:
        context_block = self._context_block(task, employee)
        tool_results: list[str] = []
        task_id = task.id
        wrote_file = False
        tests_ok = False
        delegated = False
        last_say = ""
        blocked_tools = 0
        origin = self._origin_message(task, employee.id)
        direct_answer = origin is not None and not self._message_requires_action(origin.content)
        max_steps = int(self.company.setting("max_steps", AGENT_MAX_STEPS))

        for step in range(max_steps):
            await self._wait_if_paused(task)
            if self.company.stopped:
                raise AgentFailure("تم إيقاف الوكلاء")

            # refresh model selection in case the CEO changed it between steps
            with SessionLocal() as db:
                fresh = db.get(Employee, employee.id)
                if fresh:
                    employee.model = fresh.model
                    employee.is_manager = fresh.is_manager
                    employee.title = fresh.title
                    employee.department = fresh.department
                profile = build_profile(db, employee)
                allowed = profile.allowed

            await self.company.set_state(employee.id, status="thinking", animation="thinking")
            await self.company.publish(
                event(
                    "agent.thinking",
                    employee_id=employee.id,
                    task_id=task_id,
                    message=f"يحلل المهمة (خطوة {step + 1})",
                    data={"animation": "thinking", "step": step + 1},
                )
            )

            data = await self._call_model(
                employee=employee,
                task=task,
                messages=[],
                context_block=context_block,
                tool_results=tool_results,
            )
            action = data.get("action") or {}
            if not isinstance(action, dict):
                action = {}
            tool_name = normalize_tool_name(str(action.get("tool") or ""))
            args = action.get("args") or {}
            if not isinstance(args, dict):
                args = {}
            say = str(data.get("say") or "").strip()

            if say:
                last_say = say
                await self.company.publish(
                    event(
                        "agent.message_sent",
                        employee_id=employee.id,
                        task_id=task_id,
                        message=say[:500],
                        data={"to": "team", "internal": True},
                    )
                )

            if tool_name == "finish_task":
                violation = self._validate_finish(task, employee, allowed, tool_results)
                if violation:
                    tool_results.append(f"finish_task مرفوض: {violation}")
                    continue
                if direct_answer and origin is not None:
                    answer_violation = self._direct_answer_violation(
                        origin.content, str(args.get("summary") or last_say or "")
                    )
                    if answer_violation:
                        tool_results.append(f"finish_task مرفوض: {answer_violation}")
                        continue
                return ToolOutcome(text="finished", finished=True, final=self._finish_payload(args, tool_results))

            if not tool_name:
                tool_results.append(
                    "لم تحدد أداة صالحة في action.tool. أعد JSON يتضمن action.tool وargs، ولا تُنهِ المهمة دون تنفيذ."
                )
                continue

            if direct_answer and tool_name in {
                "send_message",
                "write_file",
                "delegate_task",
                "run_tests",
                "http_check",
                "request_approval",
            }:
                blocked_tools += 1
                tool_results.append(
                    "هذه رسالة سؤال مباشرة من المرسل؛ لا تنفّذ أدوات ولا ترسل رسائل. "
                    "أعد finish_task الآن واجعل summary هو الرد النهائي الواضح على السؤال."
                )
                if blocked_tools >= 2:
                    break
                continue

            outcome = await self._execute_tool(
                task=task,
                employee=employee,
                tool=tool_name,
                args=args,
                tool_results=tool_results,
            )
            tool_results.append(f"{tool_name}: {outcome.text[:2400]}")
            if tool_name == "write_file" and "تمت كتابة" in outcome.text:
                wrote_file = True
            if tool_name == "run_tests":
                lowered = outcome.text.lower()
                tests_ok = ("passed" in lowered or "نجح" in outcome.text) and "failed" not in lowered
                if "no module named" in lowered:
                    tool_results.append(
                        "ملاحظة إلزامية: اختبارك يعتمد على مكتبة غير مثبتة. استخدم urllib أو httpx أو stdlib فقط، ثم أعد تشغيل الاختبار."
                    )
            if tool_name == "delegate_task" and "تم إنشاء المهمة" in outcome.text:
                delegated = True
                tool_results.append(
                    "تعليمات إلزامية: تمت الإحالة بنجاح. لا تنفّذ أي أداة أخرى. الخطوة التالية يجب أن تكون finish_task مع ملخص الإحالة."
                )
            with SessionLocal() as db:
                db_task = db.get(Task, task_id)
                if db_task:
                    db_task.steps = step + 1
                    db.commit()
            if outcome.finished:
                return outcome

        # Step budget exhausted: finalize only when the work itself is verifiably done.
        return self._salvage(
            employee=employee,
            allowed=allowed,
            tool_results=tool_results,
            wrote_file=wrote_file,
            tests_ok=tests_ok,
            delegated=delegated,
            origin=origin,
            last_say=last_say,
        )

    def _salvage(
        self,
        *,
        employee: Employee,
        allowed: set[str],
        tool_results: list[str],
        wrote_file: bool,
        tests_ok: bool,
        delegated: bool,
        origin: Message | None = None,
        last_say: str = "",
    ) -> ToolOutcome:
        joined = "\n".join(tool_results)
        if origin is not None and last_say.strip():
            violation = self._direct_answer_violation(origin.content, last_say)
            if violation:
                grounded, grounded_files = self._grounded_answer(employee, origin)
                if grounded:
                    return ToolOutcome(
                        finished=True,
                        text="grounded-answer",
                        final={
                            "summary": grounded[:6000],
                            "deliverables": grounded_files,
                            "verification": (
                                "رُفض رد الوكيل لعدم كفايته (لا إجابة فعلية)، "
                                "فجُمّعت الإجابة من حالة النظام الفعلية: "
                                "ملفات مساحة العمل والمهام والعروض المسجلة."
                            ),
                            "tool_results": tool_results[-3:],
                        },
                    )
                raise AgentFailure(
                    "لم يقدّم الوكيل إجابة حقيقية عن رسالة المرسل: " + violation
                )
            return ToolOutcome(
                finished=True,
                text="salvaged",
                final={
                    "summary": last_say.strip()[:6000],
                    "deliverables": [],
                    "verification": "رد مباشر مسجل على الرسالة الواردة.",
                    "tool_results": tool_results[-3:],
                },
            )
        if origin is not None and not self._message_requires_action(origin.content):
            grounded, grounded_files = self._grounded_answer(employee, origin)
            if grounded:
                return ToolOutcome(
                    finished=True,
                    text="grounded-answer",
                    final={
                        "summary": grounded[:6000],
                        "deliverables": grounded_files,
                        "verification": (
                            "لم يقدّم الوكيل نص إجابة، "
                            "فجُمّعت الإجابة من حالة النظام الفعلية: "
                            "ملفات مساحة العمل والمهام والعروض المسجلة."
                        ),
                        "tool_results": tool_results[-3:],
                    },
                )
        files = sorted(set(re.findall(r"write_file: تمت كتابة ([^\s(]+)", joined)))[:10]
        if delegated:
            return ToolOutcome(
                finished=True,
                text="salvaged",
                final={
                    "summary": "تم تحليل المهمة وإحالة الأعمال إلى الفريق عبر مهام حقيقية مسجلة. التفاصيل في سجل الإحالات.",
                    "deliverables": files or ["مهام مُسندة إلى الموظفين المختصين"],
                    "verification": "تم إنشاء المهام في قاعدة البيانات وبدأ تنفيذها في قائمة الانتظار.",
                    "tool_results": tool_results[-3:],
                },
            )
        if wrote_file:
            return ToolOutcome(
                finished=True,
                text="salvaged",
                final={
                    "summary": f"أنجز {employee.name} الملفات المطلوبة داخل مساحة العمل.",
                    "deliverables": files,
                    "verification": (
                        "تم تشغيل pytest داخل مساحة العمل وكانت النتيجة ناجحة."
                        if tests_ok
                        else "كُتبت الملفات فعلياً، ولم تُسجَّل نتيجة اختبار ناجحة."
                    ),
                    "tool_results": tool_results[-3:],
                },
            )
        if any(key in joined for key in ("run_tests:", "http_check:", "read_file:")):
            return ToolOutcome(
                finished=True,
                text="salvaged",
                final={
                    "summary": f"نفّذ {employee.name} فحوصات فعلية داخل مساحة العمل قبل انتهاء ميزانية الخطوات.",
                    "deliverables": ["تقرير فحص"],
                    "verification": "تمت قراءة الملفات و/أو تشغيل الاختبارات فعلياً.",
                    "tool_results": tool_results[-3:],
                },
            )
        raise AgentFailure("تجاوز الوكيل الحد الأقصى للخطوات دون إغلاق المهمة عبر finish_task")

    def _finish_payload(
        self, args: dict[str, Any], tool_results: list[str], fallback: str = ""
    ) -> dict[str, Any]:
        summary = str(args.get("summary") or fallback or "").strip()
        if not summary:
            raise AgentFailure("finish_task يتطلب ملخصاً حقيقياً للعمل")
        deliverables = args.get("deliverables") or []
        if isinstance(deliverables, str):
            deliverables = [deliverables]
        verification = str(args.get("verification") or "").strip()
        return {
            "summary": summary[:6000],
            "deliverables": [str(d)[:500] for d in deliverables][:12],
            "verification": verification[:2000],
            "tool_results": tool_results[-4:],
        }

    def _grounded_answer(
        self, employee: Employee, origin: Message | None
    ) -> tuple[str, list[str]]:
        """Assemble a factual answer from real system state (last resort).

        Used only when the model's own replies were rejected as non-answers,
        so the sender still receives a truthful, evidence-based response
        instead of a fake success or a bare failure. Returns ("", []) when
        there is nothing grounded to say.
        """
        files: list[str] = []
        try:
            root = self._workspace_root(employee)
            for relative in (".", "workspace"):
                try:
                    listing = workspace.list_files(relative, root)
                except Exception:
                    continue
                if not listing.ok:
                    continue
                for line in listing.output.splitlines():
                    cleaned = line.strip()
                    if cleaned.startswith("FILE "):
                        name = cleaned[5:].strip()
                        if name and name not in files:
                            files.append(name)
        except Exception:
            files = []
        with SessionLocal() as db:
            task_rows = db.scalars(
                select(Task)
                .where(Task.assigned_to == employee.id)
                .order_by(Task.created_at.desc())
                .limit(10)
            ).all()
            presentations = db.scalars(
                select(Presentation)
                .where(Presentation.presenter_employee_id == employee.id)
                .order_by(Presentation.created_at.desc())
                .limit(3)
            ).all()
        origin_task_id = origin.task_id if origin is not None else None
        tasks = [row for row in task_rows if row.id != origin_task_id][:5]
        if not files and not tasks and not presentations:
            return "", []
        parts = ["الإجابة من حالة النظام الفعلية الآن:"]
        question = (origin.content if origin is not None else "") or ""
        if any(
            marker in question.lower()
            for marker in ("اسمك", "دورك", "من انت", "من أنت", "your name", "your role", "who are you")
        ):
            parts.append(
                f"اسمي {employee.name} ({employee.title_en}). دوري: {employee.title}."
            )
        if files:
            parts.append("ملفات مساحة عملي: " + "، ".join(files[:12]) + ".")
        if tasks:
            parts.append(
                "أحدث مهامي: "
                + "؛ ".join(f"{row.title} ({row.status})" for row in tasks)
                + "."
            )
        if presentations:
            rendered = "؛ ".join(
                f"{row.title} [{row.id}] ({row.status})" for row in presentations
            )
            parts.append(
                f"عروضي: {rendered}. "
                "العروض تظهر على شاشة الشركة في المكتب ثلاثي الأبعاد وفي صفحة شاشة العرض في المتصفح."
            )
        return "\n".join(parts), files[:12]

    @staticmethod
    def _origin_message(task: Task, employee_id: str) -> Message | None:
        """Return the incoming message that created this task, if any.

        A task can originate from a CEO/colleague message or from a delegated
        handoff. In both cases the assignee must answer the sender when done.
        """
        with SessionLocal() as db:
            return db.scalars(
                select(Message)
                .where(Message.task_id == task.id, Message.sender_id != employee_id)
                .order_by(Message.created_at)
                .limit(1)
            ).first()

    @staticmethod
    def _message_requires_action(content: str) -> bool:
        lowered = (content or "").lower()
        hints = (
            "أصلح", "اصلح", "نفّذ", "نفذ", "أنشئ", "انشئ", "عدّل", "عدل",
            "راجع", "اختبر", "اكتب", "شغّل", "شغل", "أضف", "اضف", "احذف",
            "fix", "implement", "create", "update", "review", "test", "write",
            "run", "build", "deploy",
        )
        return any(hint in lowered for hint in hints)

    @staticmethod
    def _answer_tokens(text: str) -> set[str]:
        tokens: set[str] = set()
        for raw in re.split(r"[^\w\u0600-\u06FF]+", (text or "").lower()):
            token = raw.strip()
            if not token:
                continue
            token = token.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
            token = token.replace("ة", "ه").replace("ى", "ي")
            token = token.strip("؟?،؛:«»\"'()[]")
            if token.startswith("ال") and len(token) > 4:
                token = token[2:]
            if len(token) > 2 and token not in AgentRunner.QUESTION_STOPWORDS:
                tokens.add(token)
        return tokens

    QUESTION_STOPWORDS = {
        "هل", "ما", "ماذا", "اين", "كيف", "لماذا", "متي", "في", "من", "علي",
        "عن", "الي", "هذا", "هذه", "ذلك", "التي", "الذي", "هو", "هي", "هم",
        "مع", "او", "ثم", "قد", "كان", "تكون", "يا", "اذا", "ان", "لا", "نعم",
        "لي", "لك", "به", "بها", "فيه", "فيها", "كل", "شي",
        "where", "what", "how", "why", "who", "when", "the", "is", "are", "you",
    }

    @staticmethod
    def _direct_answer_violation(origin_content: str, summary: str) -> str:
        """Reject generic non-answers when the sender asked a question.

        Small local models tend to answer a question with "my name is ..." or
        "I answered directly". Neither carries information, so the loop asks
        once more with an explicit correction instead of completing the task
        with a dodge.
        """
        text = (summary or "").strip()
        question = (origin_content or "").strip()
        if not text:
            return "الرد النهائي فارغ؛ أجب عن رسالة المرسل بمعلومة حقيقية."
        lowered = text.lower()
        is_question = (
            "؟" in question
            or "?" in question
            or question.lower().startswith(
                ("اين", "أين", "ما ", "ماذا", "كيف", "هل", "لماذا", "where", "what", "how", "why", "who")
            )
        )
        if not is_question:
            return ""
        about_self = any(
            marker in question.lower()
            for marker in (
                "اسمك",
                "دورك",
                "من انت",
                "من أنت",
                "your name",
                "your role",
                "who are you",
            )
        )
        if about_self:
            return ""
        generic = (
            "اسمي ",
            "دوري في الشركة",
            "أنا مسؤول عن",
            "اعمل مع فريق",
            "أعمل مع فريق",
            "my name is",
            "my role",
            "i am responsible",
        )
        if any(marker in lowered for marker in generic):
            return (
                "الرد تعريفي عام عن نفسك بدل الإجابة عن سؤال المرسل. "
                "أجب عن السؤال مباشرة بمعلومات حقيقية من السياق (الملفات، المهام، الحالة) "
                "دون تعريف بنفسك ولا بمنصبك."
            )
        meta = (
            "ردت على السؤال",
            "أجبت على السؤال",
            "تم الرد على",
            "answered the question",
            "responded directly",
            "رد مباشر",
        )
        if any(marker in text for marker in meta):
            return (
                "الرد يصف الرد نفسه ولا يحتوي إجابة. اكتب الإجابة الفعلية عن السؤال "
                "بمعلومات من السياق (مثل مكان الملفات أو حالة المهمة)."
            )
        dump_markers = (
            "[ok]",
            "[error]",
            "write_file على [",
            "read_file على [",
            "run_tests على [",
        )
        if any(marker in text for marker in dump_markers):
            return (
                "الرد منسوخ من سجل الأدوات الخام بدل إجابة مقروءة. "
                "لخّص الإجابة بجملك الخاصة دون نسخ سجلات الأدوات."
            )
        normalized = " ".join(text.split())
        if len(normalized) >= 144:
            window = 48
            counts: dict[str, int] = {}
            for start in range(0, len(normalized) - window + 1):
                chunk = normalized[start : start + window]
                counts[chunk] = counts.get(chunk, 0) + 1
                if counts[chunk] >= 3:
                    return (
                        "الرد يحتوي تكراراً آلياً لأجزاء منسوخة من السياق. "
                        "اكتب إجابة موجزة جديدة بكلماتك الخاصة."
                    )
        if len(text) > 1800:
            return "الرد طويل جداً وغير مركز. اختصره في إجابة مباشرة من فقرة أو فقرتين."
        question_tokens = AgentRunner._answer_tokens(question)
        answer_tokens = AgentRunner._answer_tokens(text)
        if question_tokens and not (question_tokens & answer_tokens):
            return (
                "الرد لا يتضمن أي معلومة مرتبطة بالسؤال. اذكر الجواب الفعلي "
                f"(كلمات السؤال المهمة: {'، '.join(sorted(question_tokens)[:6])})."
            )
        return ""

    def _validate_finish(
        self, task: Task, employee: Employee, allowed: set[str], tool_results: list[str]
    ) -> str:
        joined = "\n".join(tool_results)
        origin = self._origin_message(task, employee.id)
        if origin is not None:
            # Direct message / handoff: a clear answer is the deliverable.
            if self._message_requires_action(origin.content):
                non_work = ("send_message:", "finish_task", "delegate_task:")
                did_real_work = any(
                    ":" in row and not row.startswith(non_work) for row in tool_results
                )
                if not did_real_work and "delegate_task:" not in joined:
                    return (
                        "الرسالة تطلب تنفيذاً فعلياً؛ نفّذ أداة حقيقية أو أحِل مهمة "
                        "ثم أنهِ المهمة بملخص يوضح ما تم."
                    )
            return ""
        if employee.id in {"ceo-assistant", "cto"}:
            if "delegate_task" not in joined:
                return "هذا الدور القيادي يجب أن يُحيل مهمة واحدة على الأقل قبل الإغلاق."
            return ""
        if employee.id == "developer":
            if "write_file" not in joined:
                return "المطور يجب أن يكتب ملفاً فعلياً عبر write_file قبل الإغلاق."
            return ""
        if employee.id == "qa-engineer":
            if not any(key in joined for key in ("run_tests", "http_check", "read_file")):
                return "مهندس الجودة يجب أن ينفّذ فحصاً فعلياً قبل الإغلاق."
            return ""

        has_write = "write_file" in allowed
        has_test = "run_tests" in allowed
        executed_any = any(
            f"{tool}:" in joined for tool in (allowed - {"finish_task", "delegate_task"})
        )
        if has_write and "write_file" not in joined and "run_tests" not in joined:
            return "دورك يسمح بكتابة الملفات؛ نفّذ write_file أو run_tests قبل الإغلاق."
        if has_test and not has_write and not any(
            key in joined for key in ("run_tests", "http_check", "read_file")
        ):
            return "دورك يسمح بالفحص؛ نفّذ run_tests أو http_check أو read_file قبل الإغلاق."
        if "delegate_task" in allowed and not (has_write or has_test) and "delegate_task" not in joined:
            return "كقائد فريق يجب أن تُحيل مهمة واحدة على الأقل قبل الإغلاق."
        if not executed_any and "delegate_task" not in joined:
            return "لم تنفّذ أي أداة فعلية بعد. نفّذ خطوة حقيقية ثم أنهِ المهمة."
        return ""

    # -------------------------------------------------------------------- tools
    async def _execute_tool(
        self,
        *,
        task: Task,
        employee: Employee,
        tool: str,
        args: dict[str, Any],
        tool_results: list[str],
    ) -> ToolOutcome:
        requested = tool
        tool = normalize_tool_name(tool)
        with SessionLocal() as db:
            allowed = tools_for_employee(db, employee)
        decision = PermissionEngine(allowed).check(tool)
        if not decision.allowed:
            text = (
                f"{decision.reason}. المسموح: {', '.join(sorted(allowed))}. "
                "استخدم أداة مسموحة أو أنهِ المهمة."
            )
            await self._log_tool(
                employee_id=employee.id, task_id=task.id, tool=requested, args=args, result=text, status="blocked"
            )
            await self.company.publish(
                event(
                    "agent.tool_blocked",
                    employee_id=employee.id,
                    task_id=task.id,
                    message=text,
                    data={"tool": requested, "reason": "permission_policy"},
                )
            )
            return ToolOutcome(text=text)

        # Company policy can require a CEO decision before pytest executes code
        # written by an agent. One approval covers the parent task.
        if (
            tool == "run_tests"
            and bool(self.company.setting("run_tests_requires_approval", False))
            and not self._tests_approved(task)
        ):
            action = f"تشغيل الاختبارات: {args.get('path') or '.'}"
            text, approval_id = await self._request_approval(
                task,
                employee,
                {
                    "action": action,
                    "reason": "سياسة الشركة تتطلب موافقة قبل تشغيل pytest داخل مساحة العمل",
                    "tool": "run_tests",
                    "args": args,
                },
            )
            await self._log_tool(
                employee_id=employee.id,
                task_id=task.id,
                tool=tool,
                args=args,
                result=text,
                status="pending_approval",
                requires_approval=True,
            )
            raise ApprovalPending(approval_id, action)

        status, visual = tool_visual_state(tool)
        await self.company.set_state(employee.id, status=status, animation=visual)
        await self.company.publish(
            event(
                "agent.tool_executing",
                employee_id=employee.id,
                task_id=task.id,
                message=f"ينفّذ أداة: {tool}",
                data={"tool": tool, "args": self._safe_args_preview(args), "animation": visual},
            )
        )

        text, status, approval_id = await self._apply_tool(task, employee, tool, args)
        await self._log_tool(
            employee_id=employee.id,
            task_id=task.id,
            tool=tool,
            args=args,
            result=text,
            status=status,
            requires_approval=approval_id is not None,
        )
        await self.company.publish(
            event(
                "agent.tool_executed",
                employee_id=employee.id,
                task_id=task.id,
                message=f"نتيجة الأداة {tool}: {status}",
                data={"tool": tool, "status": status, "preview": text[:600]},
            )
        )
        await asyncio.sleep(0.5)
        if approval_id:
            raise ApprovalPending(approval_id, str(args.get("action") or ""))
        return ToolOutcome(text=text)

    async def _apply_tool(
        self, task: Task, employee: Employee, tool: str, args: dict[str, Any]
    ) -> tuple[str, str, str | None]:
        """Run one concrete tool. Returns (text, status, approval_task_id)."""
        text = ""
        status = "ok"
        approval_id: str | None = None
        root = self._workspace_root(employee)
        try:
            if tool == "write_file":
                result = workspace.write_file(
                    str(args.get("path") or ""), str(args.get("content") or ""), root
                )
                text = result.output
                status = "ok" if result.ok else "error"
            elif tool == "read_file":
                result = workspace.read_file(str(args.get("path") or ""), root)
                text = result.output
                status = "ok" if result.ok else "error"
            elif tool == "list_files":
                result = workspace.list_files(str(args.get("path") or "."), root)
                text = result.output
                status = "ok" if result.ok else "error"
            elif tool == "run_tests":
                result = await workspace.run_pytest(str(args.get("path") or "."), root)
                text = result.output[-6000:]
                status = "ok" if result.ok else "error"
            elif tool == "http_check":
                result = await workspace.local_http_check(str(args.get("url") or ""))
                text = result.output
                status = "ok" if result.ok else "error"
            elif tool == "delegate_task":
                text = await self._delegate(task, employee, args)
            elif tool == "send_message":
                text = await self._send_message(task, employee, args)
            elif tool == "request_approval":
                text, approval_id = await self._request_approval(task, employee, args)
            else:
                text = f"أداة غير معروفة: {tool}. الأدوات المسموحة فقط هي المذكورة في التعليمات."
                status = "error"
        except (workspace.ToolError, ValueError) as exc:
            text = f"فشل الأداة: {exc}"
            status = "error"
        return text, status, approval_id

    @staticmethod
    def _safe_args_preview(args: dict[str, Any]) -> dict[str, Any]:
        preview: dict[str, Any] = {}
        for key, value in args.items():
            text = str(value)
            preview[key] = text[:280] + ("…" if len(text) > 280 else "")
        return preview

    async def _delegate(self, task: Task, employee: Employee, args: dict[str, Any]) -> str:
        raw = str(args.get("assignee") or "").strip()
        if not raw:
            return "delegate_task يتطلب تحديد الزميل (assignee)."
        with SessionLocal() as db:
            assignee = resolve_assignee(db, raw)
            candidates = ", ".join(
                f"{item.name} [{item.id}]"
                for item in db.query(Employee)
                .filter(Employee.archived.is_(False))
                .order_by(Employee.created_at)
                .limit(12)
                .all()
            )
        if assignee is None:
            return f"زميل غير معروف: {raw}. المتاح: {candidates or 'لا أحد'}"
        if assignee.id == employee.id:
            return "لا يمكن إحالة المهمة إلى النفس."
        depth = 0
        cursor: Task | None = task
        while cursor and cursor.parent_task_id and depth < 8:
            depth += 1
            with SessionLocal() as db:
                cursor = db.get(Task, cursor.parent_task_id)
        if depth >= 5:
            return "سلسلة الإحالة عميقة جداً. نفّذ العمل مباشرة أو أنهِ المهمة."
        title = str(args.get("title") or "").strip()[:240]
        if not title:
            return "delegate_task يتطلب عنواناً."
        description = str(args.get("description") or "")
        acceptance = str(args.get("acceptance") or "")
        child = self.company.create_task(
            title=title,
            description=description,
            acceptance=acceptance,
            assigned_to=assignee.id,
            created_by=employee.id,
            parent_task_id=task.id,
            priority=2,
        )
        with SessionLocal() as db:
            db.add(
                Message(
                    sender_id=employee.id,
                    recipient_id=assignee.id,
                    task_id=child.id,
                    content=f"مهمة جديدة: {title}\n{description[:800]}",
                )
            )
            db.commit()
        await self.company.publish(
            event(
                "agent.task_assigned",
                employee_id=assignee.id,
                task_id=child.id,
                message=f"{employee.name} أحال مهمة إلى {assignee.name}: {title}",
                data={"title": title, "from": employee.id, "parent_task_id": task.id, "animation": "walking"},
            )
        )
        await self.company.publish(
            event(
                "agent.message_sent",
                employee_id=employee.id,
                task_id=task.id,
                message=f"تمت إحالة «{title}» إلى {assignee.name}",
                data={"to": assignee.id, "task_id": child.id},
            )
        )
        await asyncio.sleep(0.9)
        self.company.enqueue(child.id)
        return f"تم إنشاء المهمة {child.id} وإسنادها إلى {assignee.name} ({assignee.id}). سيبدأ تنفيذها في قائمة الانتظار."

    async def _send_message(self, task: Task, employee: Employee, args: dict[str, Any]) -> str:
        raw = str(args.get("to") or "").strip()
        content = str(args.get("content") or "").strip()
        if not content:
            return "send_message يتطلب content"
        origin = self._origin_message(task, employee.id)
        if origin is not None and raw.strip().lower() in {
            "ceo",
            "mustafa",
            "المدير التنفيذي",
            "الرئيس التنفيذي",
        }:
            return (
                "الرد على CEO يتم تلقائياً عبر finish_task، ولا يحتاج send_message. "
                "أعد finish_task واجعل summary هو الرد النهائي."
            )
        with SessionLocal() as db:
            recipient = resolve_assignee(db, raw)
        if recipient is None:
            return f"مستلم غير معروف: {raw}"
        if recipient.id == employee.id:
            return "لا يمكن إرسال رسالة إلى النفس."
        with SessionLocal() as db:
            duplicate = db.scalars(
                select(Message)
                .where(
                    Message.task_id == task.id,
                    Message.sender_id == employee.id,
                    Message.recipient_id == recipient.id,
                )
                .limit(1)
            ).first()
            if duplicate is not None:
                return (
                    f"سبق إرسال رسالة إلى {recipient.name} في هذه المهمة. "
                    "لا تكرر الرسائل؛ أنهِ المهمة الآن عبر finish_task."
                )
            db.add(
                Message(
                    sender_id=employee.id,
                    recipient_id=recipient.id,
                    task_id=task.id,
                    content=content[:4000],
                )
            )
            db.commit()
        await self.company.publish(
            event(
                "agent.message_sent",
                employee_id=employee.id,
                task_id=task.id,
                message=content[:500],
                data={"to": recipient.id, "animation": "talking"},
            )
        )
        return f"تم إرسال الرسالة إلى {recipient.name} ({recipient.id})."

    async def _request_approval(
        self, task: Task, employee: Employee, args: dict[str, Any]
    ) -> tuple[str, str]:
        action = str(args.get("action") or "").strip()
        reason = str(args.get("reason") or "").strip()
        if not action:
            action = "عملية حساسة غير محددة"
        pending_tool = normalize_tool_name(str(args.get("tool") or ""))
        pending_args = args.get("args") if isinstance(args.get("args"), dict) else {}
        if pending_tool in {"request_approval", "finish_task"}:
            pending_tool = ""
        approval = self.company.create_task(
            title=f"موافقة مطلوبة: {action[:180]}",
            description=reason or "طلب موافقة على عملية حساسة",
            assigned_to=employee.id,
            created_by=employee.id,
            parent_task_id=task.id,
            status="awaiting_approval",
            priority=1,
        )
        if pending_tool:
            with SessionLocal() as db:
                row = db.get(Task, approval.id)
                if row:
                    row.pending_action = dump_pending_action(pending_tool, pending_args)
                    db.commit()
        await self.company.publish(
            event(
                "agent.approval_requested",
                employee_id=employee.id,
                task_id=approval.id,
                message=f"طلب موافقة: {action[:200]}",
                data={
                    "action": action,
                    "reason": reason,
                    "approval_task_id": approval.id,
                    "tool": pending_tool or None,
                },
            )
        )
        suffix = (
            f" سيُنفَّذ الإجراء «{pending_tool}» تلقائياً بعد موافقة المدير التنفيذي."
            if pending_tool
            else " لن يُنفَّذ أي إجراء تلقائي بعد الموافقة لأن الأداة غير محددة."
        )
        return f"تم إنشاء طلب الموافقة {approval.id}. توقفت المهمة مؤقتاً حتى قرار المدير التنفيذي.{suffix}", approval.id

    async def _pause_for_approval(
        self, task: Task, employee: Employee, exc: ApprovalPending
    ) -> None:
        with SessionLocal() as db:
            db_task = db.get(Task, task.id)
            if db_task:
                db_task.status = "awaiting_approval"
                db_task.result = json.dumps(
                    {
                        "summary": f"بانتظار موافقة المدير التنفيذي على: {exc.action}",
                        "approval_task_id": exc.approval_task_id,
                    },
                    ensure_ascii=False,
                )
                db_task.completed_at = None
            db_emp = db.get(Employee, employee.id)
            if db_emp:
                db_emp.status = "idle"
                db_emp.animation_state = "idle"
                db_emp.current_task_id = None
            db.commit()
        await self.company.publish(
            event(
                "agent.approval_pending",
                employee_id=employee.id,
                task_id=task.id,
                message=f"توقفت المهمة بانتظار الموافقة: {exc.action[:180]}",
                data={"approval_task_id": exc.approval_task_id, "animation": "idle"},
            )
        )

    async def resolve_approval(self, approval_task_id: str, approve: bool, note: str = "") -> dict[str, Any]:
        """Apply the CEO decision. On approval, the stored action is executed now."""
        with SessionLocal() as db:
            approval = db.get(Task, approval_task_id)
            if not approval:
                raise ValueError("طلب الموافقة غير موجود")
            if approval.status != "awaiting_approval":
                raise ValueError("طلب الموافقة ليس بانتظار قرار")
            parent = db.get(Task, approval.parent_task_id) if approval.parent_task_id else None
            employee = db.get(Employee, approval.assigned_to) if approval.assigned_to else None
            pending = parse_pending_action(approval.pending_action)
            allowed = tools_for_employee(db, employee) if employee is not None else set()
        if not approve:
            with SessionLocal() as db:
                row = db.get(Task, approval_task_id)
                row.status = "failed"
                row.error = "رفض المدير التنفيذي: " + (note or "بدون ملاحظات")
                row.completed_at = utcnow()
                if parent:
                    db_parent = db.get(Task, parent.id)
                    if db_parent:
                        db_parent.status = "failed"
                        db_parent.error = "رُفض طلب الموافقة: " + (note or "بدون ملاحظات")
                        db_parent.completed_at = utcnow()
                db.commit()
            if employee:
                await self.company.set_state(employee.id, status="idle", animation="idle")
            await self.company.publish(
                event(
                    "agent.approval_rejected",
                    employee_id=approval.assigned_to,
                    task_id=approval_task_id,
                    message="رفض المدير التنفيذي العملية",
                    data={"note": note},
                )
            )
            await self.company.on_task_failed(approval_task_id)
            if parent:
                await self.company.on_task_failed(parent.id)
            return {"ok": True, "approved": False, "executed": False}

        tool = normalize_tool_name(str(pending.get("tool") or ""))
        pending_args = pending.get("args") if isinstance(pending.get("args"), dict) else {}
        if tool and employee is not None:
            decision = PermissionEngine(allowed).check(tool)
            if not decision.allowed:
                raise ValueError(f"تعذر تنفيذ الإجراء المعتمد: {decision.reason}")
        executed = False
        text = note or "تمت الموافقة دون إجراء تنفيذي محدد."
        status = "ok"
        if tool and employee is not None:
            text, status, _again = await self._apply_tool(approval, employee, tool, pending_args)
            executed = status == "ok"
            await self._log_tool(
                employee_id=employee.id,
                task_id=approval.id,
                tool=tool,
                args=pending_args,
                result=text,
                status=status,
                requires_approval=True,
                approved=True,
            )
            await self.company.publish(
                event(
                    "agent.tool_executed",
                    employee_id=employee.id,
                    task_id=approval.id,
                    message=f"نُفّذ الإجراء المعتمد: {tool}",
                    data={"tool": tool, "status": status, "approved": True, "preview": text[:600]},
                )
            )
        with SessionLocal() as db:
            row = db.get(Task, approval_task_id)
            row.status = "completed" if status == "ok" else "failed"
            row.result = json.dumps(
                {
                    "summary": f"تمت الموافقة على: {approval.title}",
                    "verification": text[:2000],
                    "tool": tool or None,
                    "executed": executed,
                },
                ensure_ascii=False,
            )
            row.error = "" if status == "ok" else text[:2000]
            row.completed_at = utcnow()
            if parent:
                db_parent = db.get(Task, parent.id)
                if db_parent:
                    db_parent.status = "queued"
                    db_parent.error = ""
                    db_parent.completed_at = None
                    db_parent.steps = 0
            db.commit()
        if employee:
            await self.company.set_state(employee.id, status="idle", animation="idle")
        await self.company.publish(
            event(
                "agent.approval_granted",
                employee_id=approval.assigned_to,
                task_id=approval_task_id,
                message="وافق المدير التنفيذي على العملية" + (" ونُفّذت" if executed else ""),
                data={"note": note, "executed": executed, "tool": tool or None},
            )
        )
        if parent:
            self.company.enqueue(parent.id)
        return {"ok": True, "approved": True, "executed": executed, "result": text[:1200]}

    async def cancel(self, task_id: str) -> bool:
        job = self._tasks.get(task_id)
        if job and not job.done():
            job.cancel()
        with SessionLocal() as db:
            task = db.get(Task, task_id)
            if not task:
                return False
            if task.status not in {"queued", "running", "awaiting_approval", "blocked", "scheduled"}:
                return False
            task.status = "cancelled"
            task.error = "أُلغيت المهمة بقرار المدير التنفيذي"
            task.completed_at = utcnow()
            employee = db.get(Employee, task.assigned_to) if task.assigned_to else None
            if employee and employee.current_task_id == task_id:
                employee.current_task_id = None
                employee.status = "idle"
                employee.animation_state = "idle"
            db.commit()
            employee_id = task.assigned_to
        await self.company.publish(
            event(
                "agent.task_cancelled",
                employee_id=employee_id,
                task_id=task_id,
                message="أُلغيت المهمة",
            )
        )
        await self.company.on_task_cancelled(task_id)
        return True

    # ------------------------------------------------------------------ terminal
    async def _post_reply(
        self, task: Task, employee: Employee, *, ok: bool, summary: str, detail: str = ""
    ) -> None:
        """Answer the message/handoff that created this task.

        This is the real A2A result-sharing path: when a colleague or the CEO
        sends a message, the assignee's final result is written back into the
        same conversation thread so it is visible and auditable.
        """
        origin = self._origin_message(task, employee.id)
        if origin is None:
            return
        with SessionLocal() as db:
            already = db.scalars(
                select(Message)
                .where(
                    Message.task_id == task.id,
                    Message.sender_id == employee.id,
                    Message.recipient_id == origin.sender_id,
                )
                .limit(1)
            ).first()
            if already is not None:
                return
            if not ok:
                header = "تعذر إكمال المهمة."
            elif self._message_requires_action(origin.content):
                header = "تم تنفيذ المطلوب."
            else:
                header = "رد على رسالتك."
            body = f"{header}\n{summary}".strip()
            if detail:
                body = f"{body}\n{detail}".strip()
            reply = Message(
                sender_id=employee.id,
                recipient_id=origin.sender_id,
                task_id=task.id,
                content=body[:4000],
                conversation_id=origin.conversation_id,
                message_type="reply" if ok else "failure",
                hop_count=min(int(origin.hop_count or 0) + 1, 8),
                parent_message_id=origin.id,
            )
            db.add(reply)
            db.commit()
            db.refresh(reply)
            reply_id = reply.id
            recipient = origin.sender_id
            conversation_id = reply.conversation_id
        await self.company.publish(
            event(
                "agent.message_sent",
                employee_id=employee.id,
                task_id=task.id,
                message=body[:500],
                data={
                    "to": recipient,
                    "reply": True,
                    "message_id": reply_id,
                    "conversation_id": conversation_id,
                    "animation": "talking",
                },
            )
        )

    async def _complete(self, task: Task, employee: Employee, final: dict[str, Any]) -> None:
        summary = str(final.get("summary") or "").strip()
        deliverables = final.get("deliverables") or []
        verification = str(final.get("verification") or "")
        result_text = json.dumps(
            {
                "summary": summary,
                "deliverables": deliverables,
                "verification": verification,
            },
            ensure_ascii=False,
        )
        with SessionLocal() as db:
            db_task = db.get(Task, task.id)
            db_task.status = "completed"
            db_task.result = result_text
            db_task.completed_at = utcnow()
            db_emp = db.get(Employee, employee.id)
            db_emp.current_task_id = None
            db_emp.status = "idle"
            db_emp.animation_state = "celebrate"
            db_emp.location = "desk"
            db.commit()

        await self.company.publish(
            event(
                "agent.task_completed",
                employee_id=employee.id,
                task_id=task.id,
                message=f"أكمل المهمة: {task.title}",
                data={
                    "title": task.title,
                    "summary": summary,
                    "deliverables": deliverables,
                    "verification": verification,
                    "animation": "celebrate",
                },
            )
        )
        detail_parts = []
        if deliverables:
            detail_parts.append("المخرجات: " + "، ".join(str(item) for item in deliverables[:6]))
        if verification:
            detail_parts.append("التحقق: " + verification)
        await self.company.remember_task(
            task=task,
            employee=employee,
            summary=summary,
            detail="\n".join(detail_parts),
            outcome="completed",
        )
        await self.company.on_task_completed(task.id)
        await self.company.maybe_ambient_for_task(task, outcome="completed")
        await self._post_reply(
            task, employee, ok=True, summary=summary, detail="\n".join(detail_parts)
        )
        await self._schedule_animation_reset(employee.id, "celebrate", 4.5)

    async def _fail(self, task: Task, error: str) -> None:
        with SessionLocal() as db:
            db_task = db.get(Task, task.id)
            if db_task:
                db_task.status = "failed"
                db_task.error = error[:4000]
                db_task.completed_at = utcnow()
            emp = db.get(Employee, task.assigned_to) if task.assigned_to else None
            if emp:
                emp.status = "idle"
                emp.animation_state = "idle"
                emp.current_task_id = None
            db.commit()
        if task.assigned_to:
            await self.company.publish(
                event(
                    "agent.task_failed",
                    employee_id=task.assigned_to,
                    task_id=task.id,
                    message=f"فشل المهمة: {task.title} — {error[:300]}",
                    data={"error": error, "animation": "idle"},
                )
            )
            if emp is not None:
                await self._post_reply(
                    task,
                    emp,
                    ok=False,
                    summary=f"لم تُكتمل المهمة: {task.title}",
                    detail=f"السبب: {error[:1500]}",
                )
        await self.company.remember_task(
            task=task,
            employee=emp,
            summary=f"لم تُكتمل المهمة: {error[:600]}",
            detail="",
            outcome="failed",
        )
        await self.company.on_task_failed(task.id)

    async def _schedule_animation_reset(self, employee_id: str, expected: str, delay: float) -> None:
        async def reset() -> None:
            await asyncio.sleep(delay)
            with SessionLocal() as db:
                employee = db.get(Employee, employee_id)
                if employee and employee.animation_state == expected and employee.current_task_id is None:
                    employee.animation_state = "idle"
                    db.commit()
            await self.company.publish(
                event(
                    "agent.status",
                    employee_id=employee_id,
                    data={"animation_state": "idle"},
                )
            )

        timer = asyncio.create_task(reset())
        self._reset_timers.add(timer)
        timer.add_done_callback(lambda t: self._reset_timers.discard(t))
