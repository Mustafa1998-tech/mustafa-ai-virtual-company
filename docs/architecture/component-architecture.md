# Component Architecture — Mustafa AI Virtual Company

> **الغرض:** وصف المكونات الحالية بأسمائها ومساراتها الفعلية، ثم المكونات المستهدفة، وقواعد الاعتماد بينها، وخطة الاستخراج التدريجي دون إعادة كتابة.

---

## 1. المكونات الحالية (Baseline `c44fc26`)

### 1.1 الواجهة (Frontend)

| المكوّن | المسار | المسؤولية | ملاحظات |
|---|---|---|---|
| App Shell | `frontend/src/ui/shell.ts` | Header، 7 تبويبات، لوحات، نوافذ الإدارة، أحداث Toast | يحتوي كل شاشات الإدارة داخل ملف واحد كبير |
| 3D Scene | `frontend/src/office3d/OfficeScene.ts` | مشهد Three.js، كاميرا، تفاعل | الواجهة الرئيسية |
| Avatar Manager | `frontend/src/office3d/AvatarManager.ts` | تحميل الشخصيات وتحديث مواقعها وحالاتها | مرتبط بأحداث حقيقية |
| Office Builder | `frontend/src/office3d/buildOffice.ts` | بناء الغرف والمكاتب والاجتماعات | توزيع المكاتب من `office_manager.py` |
| API Client | `frontend/src/services/api.ts` | كل استدعاءات REST | BASE = "" مع Proxy في Vite |
| Live Socket | `frontend/src/services/socket.ts` | WebSocket + Reconnect | يعرض Snapshot وأحداث مباشرة |
| Types | `frontend/src/types/index.ts` | أنواع مشتركة | تتضمن `effective_tools` |
| E2E | `frontend/e2e/*.spec.ts` | 3 اختبارات Playwright | تغطية أساسية فقط |

### 1.2 الـ API والخدمات (Backend)

| المكوّن | المسار | المسؤولية | ملاحظات |
|---|---|---|---|
| FastAPI App | `backend/app/main.py` | Lifespan، CORS، Static frontend | Local-only |
| Routes | `backend/app/api/routes.py` | كل REST + WebSocket + CSV + Backup | ~1057 سطراً؛ نقطة تقسيم لاحقة |
| Schemas | `backend/app/models/schemas.py` | Pydantic request models | التحقق الأولي |
| Company Service | `backend/app/services/company.py` | حالة الشركة، المهام، الإعدادات، الاجتماعات، Snapshot، Recovery | **God Service جزئياً**؛ مرشح للتفكيك |
| Employee Factory | `backend/app/services/employee_factory.py` | توظيف، Workspace، Skills، Permissions، Workstation | معاملات واضحة |
| Office Manager | `backend/app/services/office_manager.py` | مواضع المكاتب الثابتة | يستخدمها التوظيف والواجهة |
| Skills | `backend/app/services/skills.py` | تحقق Markdown وحفظ المهارات | Skills = تعليمات، وليست ذاكرة |
| Workspaces | `backend/app/services/workspaces.py` | إنشاء مجلدات الموظف | لا يُفرض حالياً في الأدوات |
| Permissions | `backend/app/services/permissions.py` | `PermissionManager` | غير موصول بـ Runner (⚠️) |
| Ollama Client | `backend/app/services/ollama.py` | Health، Models، Chat | لا Embeddings بعد |

### 1.3 تنفيذ الوكلاء (Agents)

| المكوّن | المسار | المسؤولية | ملاحظات |
|---|---|---|---|
| Agent Runner | `backend/app/agents/runner.py` | Scheduling، حلقة التنفيذ، الأدوات، الموافقات، التفويض، Retry، Recovery | **أكبر دين تقني**: يخلط Harness + Orchestration |
| Prompt Builder | `backend/app/agents/prompts.py` | System prompt، Tool spec، User prompt، Role prompts | 4 أدوار Seed فقط |
| Tooling | `backend/app/agents/tooling.py` | Tool catalog، Aliases، Capability inference، Effective tools، Assignee resolution، Skills | منطق صلاحيات فعلي |
| Workspace Tools | `backend/app/tools/workspace.py` | file read/write/list، pytest، http_check | عزل مسارات، لا Shell |
| Orchestration | `backend/app/orchestration/__init__.py` | **فارغ** | نقطة الهبوط المستقبلية |

### 1.4 البنية التحتية

| المكوّن | المسار | المسؤولية | ملاحظات |
|---|---|---|---|
| SQLAlchemy Models | `backend/app/database/models.py` | 12 جدولاً | لا Project/Goal/EventStore/Memory |
| DB + Migrations | `backend/app/database/db.py` | Engine، Session، `ensure_schema` | إضافات أعمدة يدوية |
| Event Bus | `backend/app/events/bus.py` | Pub/Sub داخلي | لا Outbox ولا Replay |
| Config | `backend/app/config.py` | مسارات، Ollama، حدود | Local-first |
| Tests | `backend/tests/` | 35 اختبار pytest | لا تحتاج Ollama |

---

## 2. الخريطة الحالية

```mermaid
flowchart TB
  subgraph Frontend
    UI[shell.ts / OfficeScene / Screens]
    APIClient[api.ts / socket.ts]
  end

  subgraph Backend
    Routes[routes.py]
    Schemas[schemas.py]
    Company[company.py]
    Factory[employee_factory.py]
    Office[office_manager.py]
    Skills[skills.py]
    Workspaces[workspaces.py]
    Runner[runner.py]
    Prompts[prompts.py]
    Tooling[tooling.py]
    Tools[workspace.py]
    Bus[events/bus.py]
    Models[models.py]
    DB[db.py]
    Ollama[ollama.py]
  end

  UI --> APIClient
  APIClient -->|REST/WS| Routes
  Routes --> Company
  Routes --> Factory
  Routes --> Models
  Company --> Runner
  Company --> Bus
  Company --> Models
  Runner --> Prompts
  Runner --> Tooling
  Runner --> Tools
  Runner --> Ollama
  Runner --> Models
  Factory --> Office
  Factory --> Skills
  Factory --> Workspaces
  Tools --> Workspaces
  Models --> DB
  Bus --> Routes
```

---

## 3. دورة حياة المهمة الحالية

```mermaid
sequenceDiagram
  participant CEO
  participant API
  participant Company
  participant Runner
  participant Ollama
  participant Tools
  participant DB
  participant UI

  CEO->>API: POST /api/tasks
  API->>Company: create_mission
  Company->>DB: Task(status=queued, assigned=ceo-assistant)
  Company->>Runner: enqueue(task)
  Runner->>DB: Task(status=running)
  Runner->>UI: agent.task_started
  loop حتى finish_task أو max_steps
    Runner->>Ollama: chat(system + context)
    Ollama-->>Runner: JSON {thought, action, say}
    alt action.tool = delegate_task
      Runner->>Company: create_task(child) + Message
      Company->>Runner: enqueue(child)
    else action.tool = request_approval
      Runner->>DB: Task(awaiting_approval, pending_action)
      Runner-->>UI: agent.approval_requested
    else action.tool = read/write/run_tests/http_check
      Runner->>Tools: execute
      Tools-->>Runner: result
      Runner->>DB: ToolExecution
    else action.tool = finish_task
      Runner->>Runner: _validate_finish
      Runner->>DB: Task(completed, result)
    end
  end
  Runner->>Company: publish events
  Company->>DB: Activity
  Company->>UI: WebSocket
```

**ملاحظة:** لا توجد طبقة Orchestrator مستقلة؛ `Runner._delegate` يُنشئ مهمة فرعية ويضعها في الطابور مباشرة، و`Company.create_mission` تُسند دائماً إلى `ceo-assistant`.

---

## 4. قواعد الاعتماد (Dependency Rules)

### 4.1 القواعد الحالية

```text
routes.py        → services/*, agents/*, database/*, events/*
services/company → agents/runner (عبر local import), agents/prompts, agents/tooling
agents/runner    → agents/prompts, agents/tooling, tools/workspace, services/ollama, services/company (TYPE_CHECKING)
services/factory → database, services/office_manager, services/skills, services/workspaces, events
tools/workspace  → config
database/*       → config
events/*         → (مستقل)
```

### 4.2 القواعد المستهدفة

```text
api/           → application services only
application/   → orchestration, harness, workflow, memory, governance
orchestration/ → harness interfaces, workflow interfaces, repositories
harness/       → tools, prompts, memory adapter, event publisher, repositories
workflow/      → repositories, event publisher, approval service
memory/        → repositories, embeddings client
infrastructure/→ database, ollama, filesystem, event store
domain/        → pure models + policies (no framework imports)
```

**ممنوع:**

- أن يستورد `harness` الـ API أو `routes.py`.
- أن ينفّذ `orchestrator` أداة مباشرة.
- أن يقرأ `workflow` ملفات من Workspace.
- أن يعرف `tools/workspace` أي شيء عن المهام أو الموظفين.
- أن تستورد الطبقات الدنيا طبقات أعلى (No upward imports).

**مسموح ومؤقت:** يبقى `company.py` كواجهة تطبيق (Application Facade) حتى تنتهي عمليات الاستخراج في Phase 2/3.

---

## 5. المكونات المستهدفة

| المكوّن المستهدف | المسار المقترح | يُستخرج من | المرحلة |
|---|---|---|---|
| Agent Harness Facade | `app/agents/harness/runtime.py` | `runner._run`, `_agent_loop` | Phase 2 |
| Harness Lifecycle | `app/agents/harness/lifecycle.py` | حالات Task/Employee في Runner | Phase 2 |
| Context Builder | `app/agents/harness/context.py` | `runner._context_block` | Phase 2 |
| Tool Registry + Policy Adapter | `app/agents/harness/tools.py` | `tooling.py`, `_execute_tool` | Phase 2 |
| Approval Gate | `app/agents/harness/approval.py` | `_request_approval`, `resolve_approval` | Phase 2 |
| Retry Manager | `app/agents/harness/retry.py` | `_call_model` repair + يدوي | Phase 2 |
| Recovery Manager | `app/agents/harness/recovery.py` | `Company._recover_tasks` | Phase 2 |
| Trace Recorder | `app/agents/harness/tracing.py` | `Activity`, `ToolExecution` | Phase 2 |
| Evaluator | `app/agents/harness/evaluation.py` | `_validate_finish`, `_salvage` | Phase 2 |
| Planning Engine | `app/orchestration/planning.py` | لا يوجد | Phase 3 |
| Task Dispatcher | `app/orchestration/dispatcher.py` | `_delegate` + `resolve_assignee` | Phase 3 |
| Dependency Manager | `app/orchestration/dependencies.py` | `parent_task_id` فقط | Phase 3 |
| Scheduler | `app/orchestration/scheduler.py` | `Runner.schedule` + Semaphore | Phase 3 |
| Handoff Protocol | `app/orchestration/handoff.py` | `_delegate` + `_context_block` | Phase 3 |
| Failure Manager | `app/orchestration/failure.py` | `_fail` + manual retry | Phase 3 |
| Result Aggregator | `app/orchestration/aggregation.py` | لا يوجد | Phase 3 |
| Workflow Engine | `app/workflow/engine.py` | لا يوجد | Phase 3/5 |
| Memory Service | `app/memory/service.py` | Skills + Activity فقط | Phase 4 |
| Model Router | `app/services/model_router.py` | `employee.model` ثابت | Phase 6 |
| Event Store / Outbox | `app/events/store.py` | `Activity` + `bus` | Phase 3/4 |
| Governance | `app/governance/*` | `tooling`, `permissions`, `audit` | Phase 6 |
| Auth | `app/api/auth.py` | لا يوجد | Phase 6 |

> هذه مسارات مقترحة، وليست التزاماً حرفياً. المهم هو **الحدود**، لا أسماء الملفات.

---

## 6. خطة الاستخراج التدريجي (Strangler)

### الخطوة 1 — Behavior-Preserving Facade

- إنشاء `AgentHarness` يغلّف الدوال الحالية في `runner.py` دون تغيير السلوك.
- `AgentRunner` يصبح Scheduler/Process Supervisor: `schedule`, `cancel`, `cancel_all`, semaphore.
- كل منطق خطوة واحدة ينتقل تدريجياً إلى Harness.
- **لا تغيير في قاعدة البيانات ولا في الـ API** في هذه الخطوة.

### الخطوة 2 — Extract Context & Tools

- نقل `_context_block` إلى `ContextBuilder`.
- نقل `_execute_tool` / `_apply_tool` إلى `ToolExecutor` + `ToolPolicy`.
- إبقاء `tooling.py` كمصدر الحقيقة للصلاحيات.

### الخطوة 3 — Extract Approval & Recovery

- نقل `_request_approval`, `resolve_approval` إلى `ApprovalGate` / `ApprovalService`.
- نقل `Company._recover_tasks` إلى `RecoveryManager` مع سياسات قابلة للاختبار.

### الخطوة 4 — Extract Tracing & Evaluation

- إدخال `trace_id` و`run_id` لكل مهمة.
- تسجيل خطوات الوكيل في جدول `AgentStep` (جديد) مع ربط `ToolExecution`.
- نقل `_validate_finish` إلى `Evaluator` بسياسات قابلة للتهيئة بدل IDs ثابتة.

### الخطوة 5 — Orchestrator Skeleton

- إضافة `app/orchestration/` مع `PlanningEngine`, `Dispatcher`, `DependencyManager`, `Scheduler`.
- في البداية، `Dispatcher` يستدعي `Company.create_task` الحالي.
- إبقاء `delegate_task` كأداة متوافقة، لكنها تستخدم `Dispatcher` داخلياً.

**بوابة الانتقال:** كل خطوة يجب أن تحافظ على 35 اختباراً الحالية + اختبارات جديدة، وألا تغيّر شكل الـ API أو البيانات بشكل كاسر.

---

## 7. ما لا نغيّره في Phase 2

- لا نستبدل FastAPI.
- لا نستبدل SQLite.
- لا نستبدل Ollama.
- لا نغيّر شكل 3D Office.
- لا نعيد كتابة `routes.py` بالكامل؛ ننقل المسؤوليات تدريجياً.
- لا نضيف Redis / Celery / Kafka.
- لا نجعل كل موظف عملية منفصلة.

---

## 8. معايير قبول هذه الوثيقة

- [x] كل مكوّن حالي له مسار ومسؤولية واضحة.
- [x] الحدود بين Harness وOrchestrator وWorkflow محددة.
- [x] قواعد الاعتماد مكتوبة.
- [x] خطة استخراج تدريجية بدون إعادة كتابة.
- [x] ربط كل مكوّن مستهدف بمرحلة في خارطة الطريق.
