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


class TaskDecision(BaseModel):
    note: str = ""
