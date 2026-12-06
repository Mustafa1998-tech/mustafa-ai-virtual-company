from __future__ import annotations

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
