# Dynamic AI Employee Hiring Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Allow the CEO to hire a new Ollama-backed AI employee from the Arabic RTL interface, upload validated Markdown skills, provision a restricted workspace and permissions, and assign a unique 3D workstation without source-code changes.

**Architecture:** Extend the existing FastAPI/SQLAlchemy/SQLite system with normalized hiring entities and an `EmployeeFactory` orchestration service. Keep the four seeded employees backward-compatible, while new employees use data-driven configuration and the existing agent runner consumes a dynamically assembled system prompt. The frontend adds an Employees management view and a hiring dialog; the Three.js scene receives workstation assignments from snapshots/events.

**Tech Stack:** Python 3.12+, FastAPI, Pydantic, SQLAlchemy, SQLite, pytest, WebSockets, TypeScript, Vite, Three.js, Playwright/Chromium.

**Spec:** User-provided feature specification in `C:\Users\mostafawr\.codex\attachments\102ed1b7-1963-4dd0-8917-dd5f22227d8f\Pasted text.txt` and Arabic counterpart.

## Global Constraints

- Windows-first, localhost-only, local Ollama only; no cloud AI, paid APIs, Claude API, or Blender.
- Uploaded skills are untrusted content and cannot grant permissions or override global security policy.
- No unrestricted shell execution; tools remain controlled and audited.
- A new employee is operational only after model validation, skill validation, workspace creation, workstation assignment, permissions, and health check all succeed.
- Existing seeded employees and the current 3D visual design must continue to work.
- No random 3D activity; animations reflect persisted employee state/events.

## Review Focus

- Invalid or oversized Markdown: reject before persistence and report the exact validation error (Task 2 tests).
- Missing/unavailable Ollama model: reject hiring without a partial employee (Task 3 tests).
- Duplicate names/IDs and repeated provisioning retries: remain idempotent and never create two assignments (Task 3 tests).
- Full workstation capacity: return a clear conflict and leave the employee non-operational (Task 4 tests).
- Unauthorized tool requested by an uploaded skill: block and audit it; skill text never expands permissions (Task 5 tests).

### Task 1: Data model and safe schema initialization

**Files:**
- Modify: `backend/app/database/models.py`
- Modify: `backend/app/database/db.py`
- Create: `backend/tests/test_hiring_models.py`

**Interfaces:**
- Produce `Skill`, `EmployeeSkill`, `Workstation`, `EmployeePermission`, and `ProvisioningLog` SQLAlchemy models.
- Preserve existing `Employee` rows and add nullable/defaulted fields for department, description, workspace path, provisioning status, and archive state.

- [ ] Write failing tests for creating a dynamic employee record, linking multiple skills, reserving one workstation, and preserving seeded rows.
- [ ] Run `python -m pytest backend/tests/test_hiring_models.py -q` and confirm failure because the entities/fields do not exist.
- [ ] Implement models, indexes, foreign keys, uniqueness constraints, and SQLite-safe initialization/migration logic.
- [ ] Run the focused tests, then the existing backend suite; both must pass.

### Task 2: Skill validation and controlled workspace services

**Files:**
- Create: `backend/app/services/skills.py`
- Create: `backend/app/services/workspaces.py`
- Create: `backend/tests/test_skills_and_workspaces.py`

**Interfaces:**
- `SkillManager.validate_markdown(filename: str, content: bytes) -> SkillDraft`
- `SkillManager.save_skill(draft: SkillDraft) -> Skill`
- `WorkspaceManager.create_employee_workspace(employee_id: str) -> Path`
- Workspace layout: `input/`, `output/`, `working/`, `reports/`, `logs/` under `backend/workspace/employees/{id}/`.

- [ ] Write failing tests for valid frontmatter, missing `name`, non-`.md`, oversized content, unsafe path text, and workspace directory creation.
- [ ] Run the focused tests and verify expected validation failures.
- [ ] Implement bounded parsing, metadata validation, content storage, and safe directory creation within the configured workspace root.
- [ ] Run focused and full backend tests.

### Task 3: Dynamic employee factory and API

**Files:**
- Create: `backend/app/services/employee_factory.py`
- Modify: `backend/app/models/schemas.py`
- Modify: `backend/app/api/routes.py`
- Modify: `backend/app/services/company.py`
- Modify: `backend/app/agents/prompts.py`
- Create: `backend/tests/test_dynamic_hiring_api.py`

**Interfaces:**
- `EmployeeFactory.provision(request: HireEmployeeRequest) -> ProvisioningResult`
- `POST /api/employees` accepts multipart form data with employee fields and one or more `.md` skill files.
- `GET /api/employees/{id}/provisioning-status` returns ordered provisioning log entries and current readiness.
- `POST /api/employees/{id}/archive` archives without deleting audit history.

- [ ] Write failing API tests for successful hiring, unavailable model, duplicate ID/name, invalid skill, and safe retry after failure.
- [ ] Run focused tests and verify they fail before implementation.
- [ ] Implement model discovery through the existing Ollama service, transactional employee registration, skill association, dynamic prompt assembly, and provisioning event publication.
- [ ] Extend agent prompt construction to use stored role/department/description/skills/permissions for dynamic employees; retain legacy role prompts for seeded employees.
- [ ] Run focused and full backend tests.

### Task 4: Office manager and dynamic Three.js workstation provisioning

**Files:**
- Create: `backend/app/services/office_manager.py`
- Modify: `backend/app/services/company.py`
- Modify: `backend/app/api/routes.py`
- Modify: `backend/app/models/schemas.py`
- Modify: `frontend/src/types/index.ts`
- Modify: `frontend/src/office3d/buildOffice.ts`
- Modify: `frontend/src/office3d/AvatarManager.ts`
- Modify: `frontend/src/office3d/OfficeScene.ts`
- Create: `backend/tests/test_office_manager.py`

**Interfaces:**
- `OfficeManager.reserve_workstation(employee_id: str, avatar_key: str) -> WorkstationAssignment`
- `GET /api/office/workstations` and `GET /api/office/availability` expose occupied/free positions.
- Snapshot employees include persisted workstation coordinates and provisioning readiness.

- [ ] Write failing tests for unique reservation, collision prevention, capacity exhaustion, and release on archive.
- [ ] Run focused tests and verify failure.
- [ ] Implement a registry of explicit office positions, database reservation, and event payloads.
- [ ] Add reusable desk/monitor/keyboard/mouse/chair group creation using local Three.js primitives/assets, instantiate it only for dynamic assignments, and place the avatar at the persisted coordinates.
- [ ] Run backend tests and frontend build.

### Task 5: Permissions, runtime enforcement, and audit events

**Files:**
- Create: `backend/app/services/permissions.py`
- Modify: `backend/app/agents/runner.py`
- Modify: `backend/app/tools/workspace.py`
- Modify: `backend/app/api/routes.py`
- Create: `backend/tests/test_dynamic_permissions.py`

**Interfaces:**
- `PermissionManager.set_permissions(employee_id: str, tools: list[str]) -> list[EmployeePermission]`
- `PermissionManager.assert_allowed(employee_id: str, tool: str) -> None`
- `GET /api/employees/{id}/permissions` returns assigned permissions.

- [ ] Write failing tests for allowed tools, blocked tools, cross-workspace access, destructive action approval, and skill text attempting to grant a tool.
- [ ] Run focused tests and verify failure.
- [ ] Implement allow-list enforcement independently of skill content and persist every execution/audit result.
- [ ] Update runner and prompt context to use stored permissions rather than hardcoded employee IDs for dynamic employees.
- [ ] Run focused and full backend tests.

### Task 6: Arabic RTL Employees management UI and hiring flow

**Files:**
- Modify: `frontend/src/ui/shell.ts`
- Modify: `frontend/src/services/api.ts`
- Modify: `frontend/src/main.ts`
- Modify: `frontend/src/styles.css`
- Modify: `frontend/src/types/index.ts`
- Create: `frontend/e2e/dynamic-hiring.spec.ts`

**Interfaces:**
- `api.hireEmployee(form: FormData)`
- `api.skills()` and `api.workstations()`
- UI actions: Employees page, Hire New Employee dialog, file validation list, review/confirm step, provisioning progress, and employee details/archive.

- [ ] Write a failing Playwright/Chromium test for opening Employees, filling Ahmed/Data Analyst, uploading a `.md`, selecting an installed model/avatar, confirming, and observing provisioning completion.
- [ ] Run the test and verify it fails because the UI/API flow is absent.
- [ ] Implement RTL management view using existing shell styles and accessible labels; show server-side errors and provisioning stages.
- [ ] Connect WebSocket employee-created/provisioning/workstation events to snapshot refresh and 3D placement.
- [ ] Run the focused Playwright test, frontend build, and existing E2E suite.

### Task 7: End-to-end real-agent verification and documentation

**Files:**
- Modify: `backend/tests/test_dynamic_hiring_api.py`
- Modify: `frontend/e2e/dynamic-hiring.spec.ts`
- Modify: `README.md`
- Create: `docs/dynamic-hiring.md`

- [ ] Add an integration test that hires a new employee using an installed model, assigns a real task, and verifies a persisted result/event; skip only when Ollama is unavailable and report the reason.
- [ ] Run all backend tests, frontend build, and Playwright Chromium tests against localhost.
- [ ] Document Windows startup, skill format, permission rules, capacity behavior, archive behavior, and actual test evidence.
- [ ] Review all acceptance criteria and report any limitation explicitly rather than marking it complete.

