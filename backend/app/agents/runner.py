from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from app.agents.prompts import build_system_prompt, build_user_prompt
from app.agents.policy import allowed_tools_for_employee, is_active_employee
from app.config import (
    AGENT_MAX_CONCURRENCY,
    AGENT_MAX_STEPS,
    AGENT_NUM_CTX,
    AGENT_TEMPERATURE,
)
from app.database.db import SessionLocal
from app.database.models import Employee, Message, Task, ToolExecution, utcnow
from app.events.bus import event
from app.services.ollama import OllamaError, ollama
from app.tools import workspace

if TYPE_CHECKING:  # pragma: no cover
    from app.services.company import Company

logger = logging.getLogger(__name__)


class AgentFailure(RuntimeError):
    pass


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
        self.semaphore = asyncio.Semaphore(AGENT_MAX_CONCURRENCY)
        self._tasks: dict[str, asyncio.Task[Any]] = {}
        self._reset_timers: set[asyncio.Task[Any]] = set()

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
            lines.append("")
            lines.append("ملفات مساحة العمل:")
            listing = workspace.list_files(".")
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
        system = build_system_prompt(employee, allowed_tools_for_employee(employee.id))
        user = build_user_prompt(
            task, employee_id=employee.id, context_block=context_block, tool_results=tool_results
        )
        conversation = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        content = await ollama.chat(
            model=employee.model,
            messages=conversation,
            json_mode=True,
            temperature=AGENT_TEMPERATURE,
            num_ctx=AGENT_NUM_CTX,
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
        async with self.semaphore:
            if self.company.stopped:
                return
            task, employee = self._load(task_id)
            if not task or not employee:
                return
            if task.status != "queued":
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

            try:
                outcome = await self._agent_loop(task, employee)
                await self._complete(task, employee, outcome.final)
            except asyncio.CancelledError:
                raise
            except (AgentFailure, OllamaError, ValueError) as exc:
                logger.warning("Task %s failed: %s", task_id, exc)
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

        for step in range(AGENT_MAX_STEPS):
            await self._wait_if_paused(task)
            if self.company.stopped:
                raise AgentFailure("تم إيقاف الوكلاء")

            # refresh model selection in case the CEO changed it between steps
            with SessionLocal() as db:
                fresh = db.get(Employee, employee.id)
                if fresh:
                    employee.model = fresh.model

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
            tool_name = str(action.get("tool") or "").strip()
            args = action.get("args") or {}
            if not isinstance(args, dict):
                args = {}
            say = str(data.get("say") or "").strip()

            if say:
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
                if "finish_task" not in allowed_tools_for_employee(employee.id):
                    tool_results.append("finish_task مرفوض: لا تملك صلاحية إغلاق المهام.")
                    continue
                violation = self._validate_finish(employee.id, tool_results)
                if violation:
                    tool_results.append(f"finish_task مرفوض: {violation}")
                    continue
                return ToolOutcome(text="finished", finished=True, final=self._finish_payload(args, tool_results))

            if not tool_name:
                tool_results.append(
                    "لم تحدد أداة صالحة في action.tool. أعد JSON يتضمن action.tool وargs، ولا تُنهِ المهمة دون تنفيذ."
                )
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
            employee_id=employee.id,
            tool_results=tool_results,
            wrote_file=wrote_file,
            tests_ok=tests_ok,
            delegated=delegated,
        )

    def _salvage(
        self,
        *,
        employee_id: str,
        tool_results: list[str],
        wrote_file: bool,
        tests_ok: bool,
        delegated: bool,
    ) -> ToolOutcome:
        joined = "\n".join(tool_results)
        if employee_id in {"ceo-assistant", "cto"} and delegated:
            return ToolOutcome(
                finished=True,
                text="salvaged",
                final={
                    "summary": "تم تحليل المهمة وإحالة الأعمال إلى الفريق عبر مهام حقيقية مسجلة. التفاصيل في سجل الإحالات.",
                    "deliverables": ["مهام مُسندة إلى الموظفين المختصين"],
                    "verification": "تم إنشاء المهام في قاعدة البيانات وبدأ تنفيذها في قائمة الانتظار.",
                    "tool_results": tool_results[-3:],
                },
            )
        if employee_id == "developer" and wrote_file and tests_ok:
            files = re.findall(r"write_file: تمت كتابة ([^\s(]+)", joined)
            return ToolOutcome(
                finished=True,
                text="salvaged",
                final={
                    "summary": "أنجز المطور الملفات المطلوبة وشغّل الاختبارات بنجاح.",
                    "deliverables": sorted(set(files))[:10],
                    "verification": "تم تشغيل pytest داخل مساحة العمل وكانت النتيجة ناجحة.",
                    "tool_results": tool_results[-3:],
                },
            )
        if employee_id == "qa-engineer" and any(k in joined for k in ("run_tests", "http_check", "read_file")):
            return ToolOutcome(
                finished=True,
                text="salvaged",
                final={
                    "summary": "نفّذ مهندس الجودة فحوصات فعلية داخل مساحة العمل. التفاصيل الكاملة في سجل الأدوات.",
                    "deliverables": ["تقرير فحص QA"],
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

    @staticmethod
    def _validate_finish(employee_id: str, tool_results: list[str]) -> str:
        joined = "\n".join(tool_results)
        if employee_id == "ceo-assistant" and "delegate_task" not in joined:
            return "مساعد المدير التنفيذي يجب أن يُحيل مهمة واحدة على الأقل قبل الإغلاق."
        if employee_id == "cto" and "delegate_task" not in joined:
            return "المدير التقني يجب أن يُسند مهمة تنفيذ أو تحقق قبل الإغلاق."
        if employee_id == "developer" and "write_file" not in joined:
            return "المطور يجب أن يكتب ملفاً فعلياً عبر write_file قبل الإغلاق."
        if employee_id == "qa-engineer" and not any(
            key in joined for key in ("run_tests", "http_check", "read_file")
        ):
            return "مهندس الجودة يجب أن ينفّذ فحصاً فعلياً قبل الإغلاق."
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
        allowed = allowed_tools_for_employee(employee.id)
        if tool not in allowed:
            text = (
                f"الأداة {tool} غير مسموحة لدور {employee.id}. "
                f"المسموح: {', '.join(sorted(allowed))}. استخدم أداة مسموحة أو أنهِ المهمة."
            )
            await self._log_tool(
                employee_id=employee.id, task_id=task.id, tool=tool, args=args, result=text, status="blocked"
            )
            await self.company.publish(
                event(
                    "agent.tool_blocked",
                    employee_id=employee.id,
                    task_id=task.id,
                    message=text,
                    data={"tool": tool, "reason": "role_policy"},
                )
            )
            return ToolOutcome(text=text)

        animation = {
            "write_file": "typing",
            "read_file": "thinking",
            "list_files": "thinking",
            "run_tests": "typing",
            "http_check": "thinking",
            "delegate_task": "walking",
            "send_message": "talking",
            "request_approval": "talking",
        }.get(tool, "thinking")
        await self.company.set_state(employee.id, status=animation, animation=animation)
        await self.company.publish(
            event(
                "agent.tool_executing",
                employee_id=employee.id,
                task_id=task.id,
                message=f"ينفّذ أداة: {tool}",
                data={"tool": tool, "args": self._safe_args_preview(args), "animation": animation},
            )
        )

        text = ""
        status = "ok"
        requires_approval = False

        try:
            if tool == "write_file":
                result = workspace.write_file(str(args.get("path") or ""), str(args.get("content") or ""))
                text = result.output
                status = "ok" if result.ok else "error"
            elif tool == "read_file":
                result = workspace.read_file(str(args.get("path") or ""))
                text = result.output
                status = "ok" if result.ok else "error"
            elif tool == "list_files":
                result = workspace.list_files(str(args.get("path") or "."))
                text = result.output
                status = "ok" if result.ok else "error"
            elif tool == "run_tests":
                result = await workspace.run_pytest(str(args.get("path") or "."))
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
                text = await self._request_approval(task, employee, args)
                requires_approval = True
            else:
                text = f"أداة غير معروفة: {tool}. الأدوات المسموحة فقط هي المذكورة في التعليمات."
                status = "error"

            await self._log_tool(
                employee_id=employee.id,
                task_id=task.id,
                tool=tool,
                args=args,
                result=text,
                status=status,
                requires_approval=requires_approval,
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
            return ToolOutcome(text=text)
        except (workspace.ToolError, ValueError) as exc:
            text = f"فشل الأداة: {exc}"
            await self._log_tool(
                employee_id=employee.id, task_id=task.id, tool=tool, args=args, result=text, status="error"
            )
            await self.company.publish(
                event(
                    "agent.tool_executed",
                    employee_id=employee.id,
                    task_id=task.id,
                    message=text,
                    data={"tool": tool, "status": "error"},
                )
            )
            return ToolOutcome(text=text)

    @staticmethod
    def _safe_args_preview(args: dict[str, Any]) -> dict[str, Any]:
        preview: dict[str, Any] = {}
        for key, value in args.items():
            text = str(value)
            preview[key] = text[:280] + ("…" if len(text) > 280 else "")
        return preview

    async def _delegate(self, task: Task, employee: Employee, args: dict[str, Any]) -> str:
        assignee = str(args.get("assignee") or "").strip()
        if not is_active_employee(assignee):
            return f"زميل غير معروف أو مؤرشف: {assignee}. استخدم معرّف موظف نشط من الشركة."
        if assignee == employee.id:
            return "لا يمكن إحالة المهمة إلى النفس."
        title = str(args.get("title") or "").strip()[:240]
        if not title:
            return "delegate_task يتطلب عنواناً."
        description = str(args.get("description") or "")
        acceptance = str(args.get("acceptance") or "")
        child = self.company.create_task(
            title=title,
            description=description,
            acceptance=acceptance,
            assigned_to=assignee,
            created_by=employee.id,
            parent_task_id=task.id,
            priority=2,
        )
        with SessionLocal() as db:
            db.add(
                Message(
                    sender_id=employee.id,
                    recipient_id=assignee,
                    task_id=child.id,
                    content=f"مهمة جديدة: {title}\n{description[:800]}",
                )
            )
            db.commit()
        await self.company.publish(
            event(
                "agent.task_assigned",
                employee_id=assignee,
                task_id=child.id,
                message=f"{employee.name} أحال مهمة إلى {assignee}: {title}",
                data={"title": title, "from": employee.id, "parent_task_id": task.id, "animation": "walking"},
            )
        )
        await self.company.publish(
            event(
                "agent.message_sent",
                employee_id=employee.id,
                task_id=task.id,
                message=f"تمت إحالة «{title}» إلى {assignee}",
                data={"to": assignee, "task_id": child.id},
            )
        )
        await asyncio.sleep(0.9)
        self.company.enqueue(child.id)
        return f"تم إنشاء المهمة {child.id} وإسنادها إلى {assignee}. سيبدأ تنفيذها في قائمة الانتظار."

    async def _send_message(self, task: Task, employee: Employee, args: dict[str, Any]) -> str:
        recipient = str(args.get("to") or "").strip()
        content = str(args.get("content") or "").strip()
        if not is_active_employee(recipient):
            return f"مستلم غير معروف أو مؤرشف: {recipient}"
        if not content:
            return "send_message يتطلب content"
        with SessionLocal() as db:
            db.add(
                Message(
                    sender_id=employee.id,
                    recipient_id=recipient,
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
                data={"to": recipient, "animation": "talking"},
            )
        )
        return f"تم إرسال الرسالة إلى {recipient}."

    async def _request_approval(self, task: Task, employee: Employee, args: dict[str, Any]) -> str:
        action = str(args.get("action") or "").strip()
        reason = str(args.get("reason") or "").strip()
        if not action:
            return "request_approval يتطلب وصف العملية"
        approval = self.company.create_task(
            title=f"موافقة مطلوبة: {action[:180]}",
            description=reason or "طلب موافقة على عملية حساسة",
            assigned_to=employee.id,
            created_by=employee.id,
            parent_task_id=task.id,
            status="awaiting_approval",
            priority=1,
        )
        await self.company.publish(
            event(
                "agent.approval_requested",
                employee_id=employee.id,
                task_id=approval.id,
                message=f"طلب موافقة: {action[:200]}",
                data={"action": action, "reason": reason, "approval_task_id": approval.id},
            )
        )
        return f"تم إنشاء طلب الموافقة {approval.id}. لا يمكن المتابعة قبل موافقة المدير التنفيذي."

    # ------------------------------------------------------------------ terminal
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
