# Agent Workforce and A2A Design

## Intent

Turn the current virtual office into a local, resource-aware workforce. Agents remain employees with identity, schedule, state, tasks, messages, and auditable results; they do not run continuously without work.

## Scope

Phase 1 implements text A2A communication on the existing FastAPI, SQLite, WebSocket, and Ollama runtime. Messages are persisted, linked to tasks, visible in employee history, and can delegate or hand off work. Conversation loops have a bounded hop count and require a concrete task or response target.

Later phases add attendance and shifts, resource/model lifecycle, scheduled meetings, and optional local TTS/STT/spatial audio. Audio is explicitly out of Phase 1.

## Decisions

- Preserve the modular-monolith architecture and existing `Message`, `Task`, event bus, WebSocket, and agent runner primitives.
- A2A messages use sender, recipient, task, conversation, type, and hop metadata.
- Agent-to-agent communication is work-scoped by default; ambient conversation is opt-in and never starts an Ollama runtime by itself.
- Delegation creates a child task and records the parent message; handoff changes the task owner with an audit event.
- A bounded hop count and idempotency key prevent infinite delegation loops and duplicate sends.
- Every agent action remains local and auditable.

## Acceptance

- Two agents can exchange a persisted message linked to one task.
- Three-agent collaboration preserves message order and task ownership.
- Delegation and handoff are visible in activity and task history.
- Duplicate idempotency keys do not create duplicate messages or tasks.
- A loop is rejected after the configured hop limit.
- Existing API, backend, frontend build, and Chromium tests remain green.
