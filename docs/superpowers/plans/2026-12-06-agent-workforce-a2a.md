# Agent Workforce A2A Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add bounded, auditable agent-to-agent messaging, delegation, and handoff on the existing local runtime.

**Architecture:** Extend the current `Message` record with conversation metadata, centralize validation and persistence in an A2A service, and let the existing `Company`/`AgentRunner` enqueue work. Expose REST endpoints first, then add employee-detail conversation controls and real-time events.

**Tech Stack:** Python, FastAPI, SQLAlchemy, SQLite, WebSocket, TypeScript, Vite, Playwright, Ollama.

**Spec:** `docs/superpowers/specs/2026-12-06-agent-workforce-design.md`

## Global Constraints

- Keep Windows-local operation and SQLite.
- Reuse the existing event bus, WebSocket, agent runner, and Ollama integration.
- Do not run agents or load models for ambient conversation without an explicit work request.
- Every message and delegation must be auditable and bounded.

## Review Focus

- Duplicate retries: same idempotency key returns the original message and task.
- Unknown or archived recipient: reject without creating a task.
- Self-message and delegation cycles: reject or stop at the configured hop limit.
- Concurrent sends: preserve database integrity and event ordering.
- Existing employee detail and task APIs: remain backward compatible.

### Task 1: A2A domain and persistence

**Files:**
- Modify: `backend/app/database/models.py`, `backend/app/database/db.py`
- Create: `backend/app/services/a2a.py`
- Test: `backend/tests/test_a2a.py`

- [ ] Write failing tests for message metadata, idempotency, recipient validation, and hop limits.
- [ ] Run the focused tests and confirm they fail for the missing service/fields.
- [ ] Add conversation id, message type, hop count, parent message, and idempotency fields with backward-compatible SQLite columns.
- [ ] Implement `A2AService.send`, `delegate`, and `handoff` with bounded validation and task linkage.
- [ ] Run focused tests and the full backend suite.

### Task 2: API and events

**Files:**
- Modify: `backend/app/models/schemas.py`, `backend/app/api/routes.py`, `backend/app/services/company.py`
- Test: `backend/tests/test_a2a.py`

- [ ] Add failing API tests for send, delegate, handoff, duplicate retry, and loop rejection.
- [ ] Implement REST endpoints and publish `agent.message_sent`, `agent.task_delegated`, and `agent.task_handoff` events.
- [ ] Verify response payloads include message, conversation, and task identifiers.

### Task 3: Employee conversation UI

**Files:**
- Modify: `frontend/src/types/index.ts`, `frontend/src/services/api.ts`, `frontend/src/ui/shell.ts`, `frontend/src/styles.css`
- Test: `frontend/e2e/a2a.spec.ts`

- [ ] Add a failing Chromium test for sending a message from an employee drawer and seeing the recorded conversation state.
- [ ] Add conversation history, message type, delegation/handoff controls, pending/error states, and bounded status feedback.
- [ ] Run Chromium tests and the production build.

### Task 4: Full verification and handoff

- [ ] Run backend tests, frontend build, and all Playwright Chromium tests.
- [ ] Inspect the changed UI with the design detector.
- [ ] Commit the phase with a focused message and push `main`.
- [ ] Record the next phase: attendance/shifts and resource lifecycle.
