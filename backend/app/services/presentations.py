from __future__ import annotations

import json
from typing import Any, Awaitable, Callable

from sqlalchemy import select

from app.database.db import SessionLocal
from app.database.models import Employee, Presentation, Task, utcnow

PublishFn = Callable[[dict[str, Any]], Awaitable[None]]

STATUSES = {"draft", "scheduled", "ready", "in_progress", "completed", "failed", "cancelled", "awaiting_approval"}
QA_STATUSES = {"pending", "passed", "failed", "not_required"}
DECISIONS = {"pending", "approved", "changes_requested", "rejected"}


def _json_list(raw: str) -> list[Any]:
    try:
        value = json.loads(raw or "[]")
    except Exception:
        return []
    return value if isinstance(value, list) else []


def _json_str_list(raw: str) -> list[str]:
    return [str(x) for x in _json_list(raw) if str(x).strip()]


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


class PresentationService:
    def __init__(self, publish: PublishFn | None = None) -> None:
        self.publish = publish

    async def _emit(self, payload: dict[str, Any]) -> None:
        if self.publish:
            await self.publish(payload)

    def _dto(self, row: Presentation, presenter_name: str = "") -> dict[str, Any]:
        return {
            "id": row.id,
            "title": row.title,
            "project_name": row.project_name,
            "presenter_employee_id": row.presenter_employee_id,
            "presenter_name": presenter_name,
            "requested_by": row.requested_by,
            "audience": _json_str_list(row.audience),
            "status": row.status,
            "app_url": row.app_url,
            "summary": row.summary,
            "objective": row.objective,
            "slides": _json_list(row.slides),
            "current_slide": row.current_slide,
            "qa_status": row.qa_status,
            "qa_notes": row.qa_notes,
            "ceo_decision": row.ceo_decision,
            "ceo_notes": row.ceo_notes,
            "linked_task_id": row.linked_task_id,
            "scheduled_at": row.scheduled_at.isoformat() if row.scheduled_at else None,
            "started_at": row.started_at.isoformat() if row.started_at else None,
            "completed_at": row.completed_at.isoformat() if row.completed_at else None,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }

    def _name(self, db, employee_id: str) -> str:
        row = db.get(Employee, employee_id)
        return row.name if row else employee_id

    def list(self, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        with SessionLocal() as db:
            stmt = select(Presentation).order_by(Presentation.created_at.desc())
            if status:
                stmt = stmt.where(Presentation.status == status)
            rows = db.scalars(stmt.limit(max(1, min(limit, 200)))).all()
            ids = list({r.presenter_employee_id for r in rows})
            names = {e.id: e.name for e in db.scalars(select(Employee).where(Employee.id.in_(ids))).all()} if ids else {}
            return [self._dto(r, names.get(r.presenter_employee_id, r.presenter_employee_id)) for r in rows]

    def get(self, presentation_id: str) -> dict[str, Any] | None:
        with SessionLocal() as db:
            row = db.get(Presentation, presentation_id)
            if not row:
                return None
            return self._dto(row, self._name(db, row.presenter_employee_id))

    async def create(self, data: dict[str, Any]) -> dict[str, Any]:
        presenter_id = str(data.get("presenter_employee_id") or "").strip()
        title = str(data.get("title") or "").strip()
        if not title:
            raise ValueError("عنوان العرض مطلوب.")
        with SessionLocal() as db:
            presenter = db.get(Employee, presenter_id)
            if not presenter or presenter.archived:
                raise ValueError("الموظف المقدم غير موجود أو مؤرشف.")
            for aid in data.get("audience") or []:
                emp = db.get(Employee, str(aid))
                if not emp:
                    raise ValueError(f"عضو جمهور غير موجود: {aid}")
            linked_task_id = data.get("linked_task_id")
            if linked_task_id and not db.get(Task, linked_task_id):
                raise ValueError("المهمة المرتبطة غير موجودة.")
            qa_status = str(data.get("qa_status") or "pending")
            if qa_status not in QA_STATUSES:
                raise ValueError("حالة QA غير صالحة.")
            row = Presentation(
                title=title,
                project_name=str(data.get("project_name") or "").strip(),
                presenter_employee_id=presenter_id,
                requested_by=str(data.get("requested_by") or "ceo").strip() or "ceo",
                audience=_dump([str(x) for x in (data.get("audience") or [])]),
                status="draft",
                app_url=str(data.get("app_url") or "").strip(),
                summary=str(data.get("summary") or "").strip(),
                objective=str(data.get("objective") or "").strip(),
                slides=_dump([s.model_dump() if hasattr(s, "model_dump") else dict(s) for s in (data.get("slides") or [])]),
                qa_status=qa_status,
                qa_notes=str(data.get("qa_notes") or "").strip(),
                linked_task_id=linked_task_id,
            )
            db.add(row)
            db.commit()
            db.refresh(row)
            dto = self._dto(row, presenter.name)
        await self._emit({"type": "presentation.created", "employee_id": presenter_id, "message": f"تم إنشاء عرض: {dto['title']}", "data": {"presentation_id": dto["id"], "status": dto["status"]}})
        return dto

    async def update(self, presentation_id: str, data: dict[str, Any]) -> dict[str, Any]:
        with SessionLocal() as db:
            row = db.get(Presentation, presentation_id)
            if not row:
                raise ValueError("العرض غير موجود.")
            if row.status in {"completed", "cancelled"}:
                raise ValueError("لا يمكن تعديل عرض مكتمل أو ملغى.")
            if "title" in data and data["title"] is not None:
                row.title = str(data["title"]).strip()
            if "project_name" in data and data["project_name"] is not None:
                row.project_name = str(data["project_name"]).strip()
            if "presenter_employee_id" in data and data["presenter_employee_id"] is not None:
                pid = str(data["presenter_employee_id"]).strip()
                presenter = db.get(Employee, pid)
                if not presenter or presenter.archived:
                    raise ValueError("الموظف المقدم غير موجود أو مؤرشف.")
                row.presenter_employee_id = pid
            if "audience" in data and data["audience"] is not None:
                for aid in data["audience"]:
                    if not db.get(Employee, str(aid)):
                        raise ValueError(f"عضو جمهور غير موجود: {aid}")
                row.audience = _dump([str(x) for x in data["audience"]])
            for field in ("app_url", "summary", "objective", "qa_notes"):
                if field in data and data[field] is not None:
                    setattr(row, field, str(data[field]).strip())
            if "slides" in data and data["slides"] is not None:
                row.slides = _dump([s.model_dump() if hasattr(s, "model_dump") else dict(s) for s in data["slides"]])
                row.current_slide = min(row.current_slide, max(0, len(data["slides"]) - 1)) if data["slides"] else 0
            if "qa_status" in data and data["qa_status"] is not None:
                qs = str(data["qa_status"])
                if qs not in QA_STATUSES:
                    raise ValueError("حالة QA غير صالحة.")
                row.qa_status = qs
            row.updated_at = utcnow()
            db.commit()
            db.refresh(row)
            dto = self._dto(row, self._name(db, row.presenter_employee_id))
        await self._emit({"type": "presentation.updated", "employee_id": dto["presenter_employee_id"], "message": f"تم تحديث عرض: {dto['title']}", "data": {"presentation_id": dto["id"], "status": dto["status"]}})
        return dto

    async def _set_status(self, presentation_id: str, status: str, *, note: str = "", require_qa: bool = False) -> dict[str, Any]:
        if status not in STATUSES:
            raise ValueError("حالة عرض غير صالحة.")
        with SessionLocal() as db:
            row = db.get(Presentation, presentation_id)
            if not row:
                raise ValueError("العرض غير موجود.")
            if require_qa and row.qa_status == "failed":
                raise ValueError("لا يمكن بدء العرض: فشل تحقق QA.")
            if require_qa and row.qa_status not in {"passed", "not_required"}:
                raise ValueError("لا يمكن بدء العرض قبل نجاح تحقق QA أو تحديده غير مطلوب.")
            row.status = status
            now = utcnow()
            if status == "scheduled":
                pass
            if status == "in_progress":
                row.started_at = row.started_at or now
            if status in {"completed", "failed", "cancelled"}:
                row.completed_at = now
            if note:
                row.ceo_notes = (row.ceo_notes + "\n" if row.ceo_notes else "") + note.strip()
            row.updated_at = now
            db.commit()
            db.refresh(row)
            dto = self._dto(row, self._name(db, row.presenter_employee_id))
        await self._emit({"type": f"presentation.{status}", "employee_id": dto["presenter_employee_id"], "message": f"عرض {dto['title']}: {status}", "data": {"presentation_id": dto["id"], "status": status}})
        return dto

    async def schedule(self, presentation_id: str) -> dict[str, Any]:
        return await self._set_status(presentation_id, "scheduled")

    async def mark_ready(self, presentation_id: str) -> dict[str, Any]:
        return await self._set_status(presentation_id, "ready")

    async def start(self, presentation_id: str) -> dict[str, Any]:
        return await self._set_status(presentation_id, "in_progress", require_qa=True)

    async def complete(self, presentation_id: str, note: str = "", decision: str | None = None) -> dict[str, Any]:
        if decision and decision not in DECISIONS:
            raise ValueError("قرار CEO غير صالح.")
        dto = await self._set_status(presentation_id, "completed", note=note)
        if decision or note:
            with SessionLocal() as db:
                row = db.get(Presentation, presentation_id)
                if row:
                    if decision:
                        row.ceo_decision = decision
                    if note:
                        # note already appended in _set_status
                        pass
                    row.updated_at = utcnow()
                    db.commit()
                    db.refresh(row)
                    dto = self._dto(row, self._name(db, row.presenter_employee_id))
            await self._emit({"type": "presentation.decision", "employee_id": dto["presenter_employee_id"], "message": f"قرار CEO للعرض {dto['title']}: {dto['ceo_decision']}", "data": {"presentation_id": dto["id"], "decision": dto["ceo_decision"]}})
        return dto

    async def cancel(self, presentation_id: str, note: str = "") -> dict[str, Any]:
        return await self._set_status(presentation_id, "cancelled", note=note)

    async def set_slide(self, presentation_id: str, index: int) -> dict[str, Any]:
        with SessionLocal() as db:
            row = db.get(Presentation, presentation_id)
            if not row:
                raise ValueError("العرض غير موجود.")
            slides = _json_list(row.slides)
            if slides and (index < 0 or index >= len(slides)):
                raise ValueError("رقم الشريحة غير صالح.")
            row.current_slide = index
            row.updated_at = utcnow()
            db.commit()
            db.refresh(row)
            dto = self._dto(row, self._name(db, row.presenter_employee_id))
        await self._emit({"type": "presentation.slide_changed", "employee_id": dto["presenter_employee_id"], "message": f"عرض {dto['title']}: شريحة {index + 1}", "data": {"presentation_id": dto["id"], "slide_index": index}})
        return dto
