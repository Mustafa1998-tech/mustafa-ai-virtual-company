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
    participants: list[str] = Field(default_factory=list)


class MessageCreate(BaseModel):
    sender_id: str = "ceo"
    recipient_id: str = Field(min_length=1, max_length=40)
    content: str = Field(min_length=1, max_length=4000)


class TaskDecision(BaseModel):
    note: str = ""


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
