from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


class Base(DeclarativeBase):
    pass


class Employee(Base):
    __tablename__ = "employees"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    name_en: Mapped[str] = mapped_column(String(120))
    title: Mapped[str] = mapped_column(String(160))
    title_en: Mapped[str] = mapped_column(String(160))
    model: Mapped[str] = mapped_column(String(120), default="")
    system_prompt: Mapped[str] = mapped_column(Text, default="")
    responsibilities: Mapped[str] = mapped_column(Text, default="[]")  # JSON list
    status: Mapped[str] = mapped_column(String(32), default="offline")
    animation_state: Mapped[str] = mapped_column(String(32), default="idle")
    online: Mapped[bool] = mapped_column(Boolean, default=False)
    current_task_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    location: Mapped[str] = mapped_column(String(40), default="desk")
    avatar_key: Mapped[str] = mapped_column(String(40), default="businessman")
    desk_x: Mapped[float] = mapped_column(Float, default=0.0)
    desk_y: Mapped[float] = mapped_column(Float, default=0.0)
    desk_z: Mapped[float] = mapped_column(Float, default=0.0)
    facing: Mapped[float] = mapped_column(Float, default=0.0)
    department: Mapped[str] = mapped_column(String(120), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    workspace_path: Mapped[str] = mapped_column(String(300), default="")
    provisioning_status: Mapped[str] = mapped_column(String(32), default="seeded", index=True)
    # Dynamic Agent Factory: seed employees are a demo, generated agents carry
    # their origin/role/lifecycle so the roster is data, not hard-coded truth.
    origin: Mapped[str] = mapped_column(String(24), default="seed", index=True)  # seed|dynamic|manual
    role_key: Mapped[str] = mapped_column(String(80), default="", index=True)
    lifecycle_status: Mapped[str] = mapped_column(String(32), default="idle", index=True)
    # created|assigned|working|waiting_approval|completed|idle|archived
    goal_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    archived: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    is_manager: Mapped[bool] = mapped_column(Boolean, default=False)
    office_type: Mapped[str] = mapped_column(String(24), default="shared")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Task(Base):
    __tablename__ = "tasks"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("task"))
    title: Mapped[str] = mapped_column(String(240))
    description: Mapped[str] = mapped_column(Text, default="")
    acceptance: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(32), default="queued")
    priority: Mapped[int] = mapped_column(Integer, default=2)
    assigned_to: Mapped[str | None] = mapped_column(String(40), ForeignKey("employees.id"), nullable=True)
    created_by: Mapped[str] = mapped_column(String(40), default="ceo")
    parent_task_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    model: Mapped[str] = mapped_column(String(120), default="")
    result: Mapped[str] = mapped_column(Text, default="")
    error: Mapped[str] = mapped_column(Text, default="")
    pending_action: Mapped[str] = mapped_column(Text, default="")
    steps: Mapped[int] = mapped_column(Integer, default=0)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    goal_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    workflow_run_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    workflow_step_key: Mapped[str | None] = mapped_column(String(80), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TaskDependency(Base):
    """Directed edge: ``task_id`` cannot run until ``depends_on_task_id`` completes."""

    __tablename__ = "task_dependencies"
    __table_args__ = (
        UniqueConstraint("task_id", "depends_on_task_id", name="uq_task_dependency"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("tasks.id", ondelete="CASCADE"), index=True
    )
    depends_on_task_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("tasks.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Activity(Base):
    __tablename__ = "activities"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("evt"))
    type: Mapped[str] = mapped_column(String(60), index=True)
    employee_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    task_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    message: Mapped[str] = mapped_column(Text, default="")
    payload: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class AttendanceRecord(Base):
    __tablename__ = "attendance_records"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("att"))
    employee_id: Mapped[str] = mapped_column(String(40), index=True)
    clock_in: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    clock_out: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="present")


class ShiftSchedule(Base):
    __tablename__ = "shift_schedules"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("shift"))
    employee_id: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    start_time: Mapped[str] = mapped_column(String(5), default="09:00")
    end_time: Mapped[str] = mapped_column(String(5), default="17:00")
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Riyadh")
    work_days: Mapped[str] = mapped_column(String(32), default="0,1,2,3,4")
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("msg"))
    sender_id: Mapped[str] = mapped_column(String(40))
    recipient_id: Mapped[str] = mapped_column(String(40))
    task_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    content: Mapped[str] = mapped_column(Text)
    conversation_id: Mapped[str] = mapped_column(String(40), index=True, default=lambda: new_id("conv"))
    message_type: Mapped[str] = mapped_column(String(32), default="direct")
    hop_count: Mapped[int] = mapped_column(Integer, default=0)
    parent_message_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(120), unique=True, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ToolExecution(Base):
    __tablename__ = "tool_executions"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("tool"))
    agent_id: Mapped[str] = mapped_column(String(40))
    task_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    tool: Mapped[str] = mapped_column(String(60))
    args: Mapped[str] = mapped_column(Text, default="{}")
    result: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(32), default="ok")
    requires_approval: Mapped[bool] = mapped_column(Boolean, default=False)
    approved: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Meeting(Base):
    __tablename__ = "meetings"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("meet"))
    title: Mapped[str] = mapped_column(String(200))
    participants: Mapped[str] = mapped_column(Text, default="[]")
    agenda: Mapped[str] = mapped_column(Text, default="")
    minutes: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SystemState(Base):
    __tablename__ = "system_state"

    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Skill(Base):
    __tablename__ = "skills"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("skill"))
    name: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    description: Mapped[str] = mapped_column(String(300), default="")
    version: Mapped[str] = mapped_column(String(40), default="1.0.0")
    category: Mapped[str] = mapped_column(String(80), default="general")
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class EmployeeSkill(Base):
    __tablename__ = "employee_skills"
    __table_args__ = (UniqueConstraint("employee_id", "skill_id", name="uq_employee_skill"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    employee_id: Mapped[str] = mapped_column(String(40), ForeignKey("employees.id", ondelete="CASCADE"), index=True)
    skill_id: Mapped[str] = mapped_column(String(40), ForeignKey("skills.id", ondelete="CASCADE"), index=True)


class Workstation(Base):
    __tablename__ = "workstations"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    zone_id: Mapped[str] = mapped_column(String(80), index=True)
    position_x: Mapped[float] = mapped_column(Float)
    position_y: Mapped[float] = mapped_column(Float, default=0.0)
    position_z: Mapped[float] = mapped_column(Float)
    rotation: Mapped[float] = mapped_column(Float, default=0.0)
    status: Mapped[str] = mapped_column(String(24), default="available", index=True)
    employee_id: Mapped[str | None] = mapped_column(String(40), ForeignKey("employees.id"), nullable=True, unique=True)
    # Temporary agent pods reuse the workstation table: kind="pod" rows are
    # allocated for one goal and released when the agent's work ends.
    kind: Mapped[str] = mapped_column(String(24), default="desk", index=True)
    label: Mapped[str] = mapped_column(String(40), default="")
    color: Mapped[str] = mapped_column(String(16), default="")
    goal_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)


class EmployeePermission(Base):
    __tablename__ = "employee_permissions"
    __table_args__ = (UniqueConstraint("employee_id", "tool_name", name="uq_employee_tool"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    employee_id: Mapped[str] = mapped_column(String(40), ForeignKey("employees.id", ondelete="CASCADE"), index=True)
    tool_name: Mapped[str] = mapped_column(String(80), index=True)
    permission_level: Mapped[str] = mapped_column(String(24), default="allow")


class ProvisioningLog(Base):
    __tablename__ = "provisioning_logs"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("prov"))
    employee_id: Mapped[str] = mapped_column(String(40), ForeignKey("employees.id", ondelete="CASCADE"), index=True)
    operation: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(24))
    details: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("conv"))
    kind: Mapped[str] = mapped_column(String(40), default="ambient")  # ambient/work_discussion/meeting/direct/manager_announcement/emergency_alert
    status: Mapped[str] = mapped_column(String(24), default="active", index=True)  # active/ended/cancelled
    topic: Mapped[str] = mapped_column(String(240), default="")
    context: Mapped[str] = mapped_column(Text, default="")
    task_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    project_ref: Mapped[str] = mapped_column(String(120), default="")
    participants: Mapped[str] = mapped_column(Text, default="[]")  # JSON list[str]
    started_by: Mapped[str] = mapped_column(String(40), default="system")
    turn_count: Mapped[int] = mapped_column(Integer, default=0)
    max_turns: Mapped[int] = mapped_column(Integer, default=8)
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    end_reason: Mapped[str] = mapped_column(String(120), default="")


class ConversationMessage(Base):
    __tablename__ = "conversation_messages"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("cmsg"))
    conversation_id: Mapped[str] = mapped_column(String(40), ForeignKey("conversations.id", ondelete="CASCADE"), index=True)
    speaker_id: Mapped[str] = mapped_column(String(40), index=True)
    speaker_name: Mapped[str] = mapped_column(String(120), default="")
    content: Mapped[str] = mapped_column(Text, default="")
    kind: Mapped[str] = mapped_column(String(24), default="text")  # text/system
    meta: Mapped[str] = mapped_column(Text, default="{}")  # JSON
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class Presentation(Base):
    __tablename__ = "presentations"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("pres"))
    title: Mapped[str] = mapped_column(String(240))
    project_name: Mapped[str] = mapped_column(String(240), default="")
    presenter_employee_id: Mapped[str] = mapped_column(String(40), ForeignKey("employees.id"), index=True)
    requested_by: Mapped[str] = mapped_column(String(40), default="ceo")
    audience: Mapped[str] = mapped_column(Text, default="[]")  # JSON list[str]
    status: Mapped[str] = mapped_column(String(32), default="draft", index=True)
    # draft/scheduled/ready/in_progress/completed/failed/cancelled/awaiting_approval
    app_url: Mapped[str] = mapped_column(String(1000), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    objective: Mapped[str] = mapped_column(Text, default="")
    slides: Mapped[str] = mapped_column(Text, default="[]")  # JSON list[{title,content,url,notes}]
    current_slide: Mapped[int] = mapped_column(Integer, default=0)
    qa_status: Mapped[str] = mapped_column(String(32), default="pending")  # pending/passed/failed/not_required
    qa_notes: Mapped[str] = mapped_column(Text, default="")
    ceo_decision: Mapped[str] = mapped_column(String(32), default="pending")  # pending/approved/changes_requested/rejected
    ceo_notes: Mapped[str] = mapped_column(Text, default="")
    linked_task_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class VoiceProfile(Base):
    """Per-employee speaking identity used by the local TTS service."""

    __tablename__ = "voice_profiles"

    employee_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("employees.id", ondelete="CASCADE"), primary_key=True
    )
    voice_ar: Mapped[str] = mapped_column(String(80), default="")
    voice_en: Mapped[str] = mapped_column(String(80), default="")
    pitch: Mapped[float] = mapped_column(Float, default=0.0)  # semitones
    rate: Mapped[float] = mapped_column(Float, default=1.0)  # 1.0 = normal
    style: Mapped[str] = mapped_column(Text, default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Workflow(Base):
    """Reusable workflow definition: an ordered set of steps over real employees."""

    __tablename__ = "workflows"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("wf"))
    name: Mapped[str] = mapped_column(String(240))
    description: Mapped[str] = mapped_column(Text, default="")
    template_key: Mapped[str] = mapped_column(String(80), default="custom", index=True)
    definition: Mapped[str] = mapped_column(Text, default="[]")  # JSON list of steps
    status: Mapped[str] = mapped_column(String(24), default="active", index=True)
    created_by: Mapped[str] = mapped_column(String(40), default="ceo")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class WorkflowRun(Base):
    __tablename__ = "workflow_runs"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("wfr"))
    workflow_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("workflows.id", ondelete="CASCADE"), index=True
    )
    status: Mapped[str] = mapped_column(String(24), default="pending", index=True)
    triggered_by: Mapped[str] = mapped_column(String(40), default="ceo")
    context: Mapped[str] = mapped_column(Text, default="")
    error: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class WorkflowStepRun(Base):
    __tablename__ = "workflow_step_runs"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("wfs"))
    run_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("workflow_runs.id", ondelete="CASCADE"), index=True
    )
    step_key: Mapped[str] = mapped_column(String(80))
    title: Mapped[str] = mapped_column(String(240))
    employee_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    task_id: Mapped[str | None] = mapped_column(String(40), ForeignKey("tasks.id"), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(24), default="pending", index=True)
    depends_on: Mapped[str] = mapped_column(Text, default="[]")  # JSON step keys
    result: Mapped[str] = mapped_column(Text, default="")
    error: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class MemoryEntry(Base):
    """Long-term memory captured from real tasks, meetings and explicit notes.

    Embeddings are stored locally as JSON (Ollama ``nomic-embed-text`` or a
    native lexical fallback) so retrieval never depends on a cloud service.
    """

    __tablename__ = "memory_entries"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("mem"))
    kind: Mapped[str] = mapped_column(String(40), default="note", index=True)
    title: Mapped[str] = mapped_column(String(300), default="")
    content: Mapped[str] = mapped_column(Text, default="")
    employee_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    task_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    source_type: Mapped[str] = mapped_column(String(40), default="")
    source_id: Mapped[str] = mapped_column(String(40), default="")
    tags: Mapped[str] = mapped_column(Text, default="[]")  # JSON list[str]
    importance: Mapped[float] = mapped_column(Float, default=0.5)
    embedding: Mapped[str] = mapped_column(Text, default="")  # JSON list[float]
    embedding_model: Mapped[str] = mapped_column(String(120), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)



class Goal(Base):
    """A natural-language goal decomposed into generated agents and tasks."""

    __tablename__ = "goals"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("goal"))
    title: Mapped[str] = mapped_column(String(240))
    prompt: Mapped[str] = mapped_column(Text)
    summary: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(32), default="active", index=True)
    # active|awaiting_approval|completed|failed|cancelled
    regulated: Mapped[bool] = mapped_column(Boolean, default=False)
    planner: Mapped[str] = mapped_column(String(24), default="heuristic")
    plan: Mapped[str] = mapped_column(Text, default="{}")  # JSON GoalPlan
    created_by: Mapped[str] = mapped_column(String(40), default="ceo")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class BrowserSession(Base):
    """Isolated browser session per tenant/user on the local server."""

    __tablename__ = "browser_sessions"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("browser"))
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    user_id: Mapped[str] = mapped_column(String(64), index=True)
    agent_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    goal_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    task_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="queued", index=True)
    # queued|running|stopped|error
    runtime: Mapped[str] = mapped_column(String(32), default="simulated")
    profile_path: Mapped[str] = mapped_column(String(500), default="")
    current_url: Mapped[str] = mapped_column(String(1000), default="")
    tabs: Mapped[str] = mapped_column(Text, default="[]")  # JSON [{url,title}]
    idle_timeout_seconds: Mapped[int] = mapped_column(Integer, default=900)
    max_tabs: Mapped[int] = mapped_column(Integer, default=8)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    last_active_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
