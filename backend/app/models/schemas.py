from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class MissionCreate(BaseModel):
    title: str = Field(min_length=3, max_length=240)
    description: str = ""
    acceptance: str = ""


class ModelUpdate(BaseModel):
    model: str = Field(min_length=1, max_length=120)


class BreakUpdate(BaseModel):
    on_break: bool = True


class MeetingCreate(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    agenda: str = ""
    participants: list[str] = Field(default_factory=list)


class MeetingActionItem(BaseModel):
    title: str = Field(min_length=2, max_length=240)
    assignee: str = Field(min_length=1, max_length=40)
    description: str = ""
    acceptance: str = ""


class MeetingEnd(BaseModel):
    minutes: str = ""
    action_items: list[MeetingActionItem] = Field(default_factory=list)


class MessageCreate(BaseModel):
    sender_id: str = "ceo"
    recipient_id: str = Field(min_length=1, max_length=40)
    content: str = Field(min_length=1, max_length=4000)
    conversation_id: str | None = None
    message_type: str = "direct"
    hop_count: int = Field(default=0, ge=0, le=8)
    parent_message_id: str | None = None
    idempotency_key: str | None = Field(default=None, max_length=120)


class ShiftUpdate(BaseModel):
    start_time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    end_time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    timezone: str = "Asia/Riyadh"
    work_days: str = "0,1,2,3,4"
    active: bool = True


class OrchestrationCreate(BaseModel):
    title: str = Field(min_length=3, max_length=240)
    description: str = Field(min_length=1, max_length=8000)
    acceptance: str = ""


class TaskDecision(BaseModel):
    note: str = ""


class TaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=240)
    description: str | None = None
    acceptance: str | None = None
    priority: int | None = Field(default=None, ge=1, le=5)


class TaskReassign(BaseModel):
    assignee: str = Field(min_length=1, max_length=40)
    note: str = ""


class TaskDependencyCreate(BaseModel):
    depends_on_task_id: str = Field(min_length=1, max_length=40)


class TaskScheduleUpdate(BaseModel):
    scheduled_at: datetime | None = None


class WorkflowStepInput(BaseModel):
    key: str = Field(pattern=r"^[A-Za-z0-9_-]{1,60}$")
    title: str = Field(min_length=2, max_length=240)
    role: str = Field(min_length=1, max_length=120)
    description: str = ""
    acceptance: str = ""
    depends_on: list[str] = Field(default_factory=list)


class WorkflowCreate(BaseModel):
    name: str = Field(min_length=2, max_length=240)
    description: str = ""
    template_key: str = Field(default="custom", max_length=80)
    steps: list[WorkflowStepInput] = Field(default_factory=list)


class WorkflowRunCreate(BaseModel):
    context: str = Field(default="", max_length=4000)
    triggered_by: str = Field(default="ceo", max_length=40)


class WorkflowCancel(BaseModel):
    note: str = Field(default="", max_length=2000)


class MemoryCreate(BaseModel):
    kind: str = Field(default="note", pattern=r"^[a-z_]{2,40}$")
    title: str = Field(min_length=1, max_length=300)
    content: str = Field(min_length=1, max_length=20000)
    employee_id: str | None = Field(default=None, max_length=40)
    task_id: str | None = Field(default=None, max_length=40)
    tags: list[str] = Field(default_factory=list, max_length=20)
    importance: float = Field(default=0.5, ge=0.0, le=1.0)
    embed: bool = True


class EmployeeUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    name_en: str | None = Field(default=None, max_length=120)
    title: str | None = Field(default=None, min_length=2, max_length=160)
    title_en: str | None = Field(default=None, max_length=160)
    department: str | None = Field(default=None, max_length=120)
    description: str | None = None
    is_manager: bool | None = None
    office_type: str | None = None
    avatar_key: str | None = None


class PermissionsUpdate(BaseModel):
    tools: list[str] = Field(default_factory=list)


class SkillAttach(BaseModel):
    skill_id: str = Field(min_length=1, max_length=40)


class SkillCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str = ""
    version: str = "1.0.0"
    category: str = "general"
    content: str = Field(min_length=1, max_length=524288)


class SettingsUpdate(BaseModel):
    values: dict[str, object] = Field(default_factory=dict)


class ResetRequest(BaseModel):
    confirm: str = ""


class SkillInput(BaseModel):
    filename: str = Field(min_length=1, max_length=160)
    content: str = Field(min_length=1, max_length=524288)


class HireEmployeeRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    name_en: str = ""
    job_title: str = Field(min_length=2, max_length=160)
    department: str = Field(min_length=2, max_length=120)
    model: str = Field(min_length=1, max_length=120)
    avatar_key: str = "businessman"
    is_manager: bool = False
    office_type: str = "shared"
    description: str = ""
    permissions: list[str] = Field(default_factory=list)
    skills: list[SkillInput] = Field(default_factory=list)


class ConversationStart(BaseModel):
    kind: str = Field(default="ambient", pattern=r"^(ambient|work_discussion|meeting|direct|manager_announcement|emergency_alert)$")
    topic: str = Field(default="", max_length=240)
    context: str = Field(default="", max_length=4000)
    participants: list[str] = Field(default_factory=list)
    started_by: str = Field(default="system", max_length=40)
    task_id: str | None = Field(default=None, max_length=40)
    project_ref: str = Field(default="", max_length=120)
    max_turns: int = Field(default=8, ge=2, le=20)


class ConversationMessageCreate(BaseModel):
    speaker_id: str = Field(min_length=1, max_length=40)
    content: str = Field(min_length=1, max_length=2000)
    kind: str = Field(default="text", pattern=r"^(text|system)$")
    meta: dict[str, object] = Field(default_factory=dict)


class ConversationEnd(BaseModel):
    reason: str = Field(default="completed", max_length=120)


class ConversationGenerate(BaseModel):
    kind: str = Field(
        default="ambient",
        pattern=r"^(ambient|work_discussion|meeting|direct|manager_announcement|emergency_alert)$",
    )
    trigger: str = Field(default="manual", max_length=120)
    topic: str = Field(min_length=1, max_length=240)
    context: str = Field(default="", max_length=2000)
    participants: list[str] = Field(min_length=2, max_length=3)
    task_id: str | None = Field(default=None, max_length=40)
    language: str = Field(default="mixed", pattern=r"^(ar|en|mixed)$")
    style: str = Field(default="natural", pattern=r"^(natural|professional|mixed)$")
    max_turns: int = Field(default=6, ge=3, le=8)


class PresentationSlide(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    content: str = Field(default="", max_length=4000)
    url: str = Field(default="", max_length=1000)
    notes: str = Field(default="", max_length=2000)


class PresentationCreate(BaseModel):
    title: str = Field(min_length=3, max_length=240)
    project_name: str = Field(default="", max_length=240)
    presenter_employee_id: str = Field(min_length=1, max_length=40)
    requested_by: str = Field(default="ceo", max_length=40)
    audience: list[str] = Field(default_factory=list)
    app_url: str = Field(default="", max_length=1000)
    summary: str = Field(default="", max_length=4000)
    objective: str = Field(default="", max_length=2000)
    slides: list[PresentationSlide] = Field(default_factory=list)
    linked_task_id: str | None = Field(default=None, max_length=40)
    qa_status: str = Field(default="pending", pattern=r"^(pending|passed|failed|not_required)$")
    qa_notes: str = Field(default="", max_length=4000)


class PresentationUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=240)
    project_name: str | None = Field(default=None, max_length=240)
    presenter_employee_id: str | None = Field(default=None, max_length=40)
    audience: list[str] | None = None
    app_url: str | None = Field(default=None, max_length=1000)
    summary: str | None = Field(default=None, max_length=4000)
    objective: str | None = Field(default=None, max_length=2000)
    slides: list[PresentationSlide] | None = None
    qa_status: str | None = Field(default=None, pattern=r"^(pending|passed|failed|not_required)$")
    qa_notes: str | None = Field(default=None, max_length=4000)
    scheduled_at: str | None = None


class PresentationAction(BaseModel):
    note: str = Field(default="", max_length=4000)
    decision: str | None = Field(default=None, pattern=r"^(approved|changes_requested|rejected|pending)$")
    slide_index: int | None = Field(default=None, ge=0, le=200)


class GoalCreate(BaseModel):
    """Natural-language goal: agents are generated/reused and tasks delegated."""

    prompt: str = Field(min_length=3, max_length=4000)
    approve_over_limit: bool = False
    auto_execute: bool = True


class BrowserSessionCreate(BaseModel):
    agent_id: str | None = None
    goal_id: str | None = None
    task_id: str | None = None


class BrowserOpenUrl(BaseModel):
    url: str = Field(min_length=4, max_length=1000)
    new_tab: bool = False


class BrowserAction(BaseModel):
    action: str = Field(min_length=2, max_length=40)
    approved: bool = False
    # Secret *reference* only (e.g. vault://...), never a raw password.
    secret_ref: str = Field(default="", max_length=200)
