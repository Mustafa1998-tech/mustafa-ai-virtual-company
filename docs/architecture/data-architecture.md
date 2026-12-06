# Data Architecture

> **Status:** Baseline + Target additions
> **القاعدة:** لا هجرات كاسرة. نضيف جداول/أعمدة تدريجياً، ونحافظ على بيانات التشغيل الحالية.

---

## 1. المخطط الحالي

| الجدول | الغرض | حقول رئيسية |
|---|---|---|
| `employees` | الموظفون | id, name, title, model, system_prompt, responsibilities, status, animation_state, online, current_task_id, location, desk_*, department, workspace_path, provisioning_status, archived, is_manager, office_type |
| `tasks` | المهام | id, title, description, acceptance, status, priority, assigned_to, created_by, parent_task_id, model, result, error, pending_action, steps, timestamps |
| `activities` | سجل الأحداث | id, type, employee_id, task_id, message, payload, created_at |
| `messages` | التواصل | id, sender_id, recipient_id, task_id, content, created_at |
| `tool_executions` | تدقيق الأدوات | id, agent_id, task_id, tool, args, result, status, requires_approval, approved, created_at |
| `meetings` | الاجتماعات | id, title, participants, agenda, minutes, started_at, ended_at |
| `system_state` | إعدادات/حالة | key, value, updated_at |
| `skills` | المهارات | id, name, description, version, category, content, created_at |
| `employee_skills` | ربط المهارات | employee_id, skill_id |
| `workstations` | المكاتب | id, zone_id, position_*, rotation, status, employee_id |
| `employee_permissions` | الصلاحيات | employee_id, tool_name, permission_level |
| `provisioning_logs` | سجل التوظيف | employee_id, operation, status, details, created_at |

---

## 2. العلاقات الحالية

```mermaid
erDiagram
  EMPLOYEES ||--o{ TASKS : assigned_to
  EMPLOYEES ||--o{ MESSAGES : sender
  EMPLOYEES ||--o{ MESSAGES : recipient
  EMPLOYEES ||--o{ TOOL_EXECUTIONS : agent
  EMPLOYEES ||--o{ EMPLOYEE_SKILLS : has
  SKILLS ||--o{ EMPLOYEE_SKILLS : linked
  EMPLOYEES ||--o{ EMPLOYEE_PERMISSIONS : granted
  EMPLOYEES ||--o| WORKSTATIONS : occupies
  EMPLOYEES ||--o{ PROVISIONING_LOGS : logs
  TASKS ||--o{ TASKS : parent
  TASKS ||--o{ TOOL_EXECUTIONS : executed
  TASKS ||--o{ MESSAGES : about
  MEETINGS }o--o{ EMPLOYEES : participants_json
```

---

## 3. مشكلات التكامل الحالية (⚠️)

| المشكلة | الأثر | الإصلاح |
|---|---|---|
| `Task.parent_task_id` ليس FK | مهام يتيمة عند الحذف | إضافة FK أو تحقق تطبيقي + فهرس |
| `Employee.current_task_id` ليس FK | مهمة محذوفة تبقى مرجعاً | FK + `ON DELETE SET NULL` |
| `Meeting.participants` JSON نصي | لا استعلام علائقي | جدول `meeting_participants` لاحقاً |
| `Employee.responsibilities` JSON نصي | لا فلترة | يبقى JSON مع تطبيع عند الحاجة |
| `Activity` يُحذف مع المهمة | يفقد التدقيق | منع الحذف أو أرشفة append-only |
| `ToolExecution` يُحذف مع المهمة | يفقد الدليل | أرشفة بدلاً من الحذف |
| لا `project_id` | لا عزل مشروع | إضافة `Project` + `project_id` |
| لا `manager_id` | لا هيكل إداري | إضافة `Department` + `manager_id` |
| لا `event_store` | لا Replay | إضافة Outbox + Store |
| `ensure_schema` يضيف أعمدة فقط | لا يحذف/يعدّل بأمان | Alembic عند توسّع المخطط |

---

## 4. الإضافات المستهدفة

### 4.1 التنظيم والمشاريع

```text
departments
  id, name, name_en, parent_id, manager_id, created_at

employees (إضافات)
  department_id, manager_id, employment_status, hired_at, archived_at

projects
  id, name, description, status, owner_id, workspace_path,
  created_at, updated_at

project_members
  project_id, employee_id, role

goals
  id, title, description, project_id, parent_goal_id, status,
  priority, target_date, acceptance, created_by, created_at, updated_at

plans
  id, goal_id, version, status, created_by, approved_by, approved_at, created_at

plan_steps
  id, plan_id, step_no, title, description, acceptance,
  assigned_to, role_hint, status, priority, depends_on_json, created_at
```

### 4.2 التنفيذ والتتبع

```text
task_dependencies
  task_id, depends_on_task_id, type, created_at

agent_runs
  id, task_id, employee_id, trace_id, state, started_at, ended_at,
  model, steps_used, error

agent_steps
  id, run_id, step_no, model, prompt_chars, decision_json,
  tool, status, duration_ms, error, created_at

event_outbox
  id, event_id, type, version, aggregate_type, aggregate_id,
  payload_json, correlation_id, causation_id, trace_id,
  created_at, published_at, attempts, last_error

event_store
  id, event_id, type, version, aggregate_type, aggregate_id,
  sequence, payload_json, metadata_json, occurred_at, recorded_at

event_dead_letter
  id, event_id, handler, error, created_at
```

### 4.3 الذاكرة

```text
memories
  id, scope, owner_id, project_id, kind, title, content,
  source_type, source_id, importance, confidence,
  created_by, created_at, updated_at, expires_at, archived

memory_embeddings
  memory_id, model, dims, vector_blob, created_at
```

### 4.4 الحوكمة والتقارير

```text
approval_policies
  id, scope, action_pattern, risk, requires_approval, approver, created_at

audit_events
  id, event_id, actor_type, actor_id, action, subject_type, subject_id,
  before_json, after_json, prev_hash, hash, created_at

kpi_definitions
  id, name, formula, target, period, owner_id, created_at

kpi_snapshots
  id, kpi_id, period, value, computed_at

notifications
  id, recipient_id, type, title, body, read_at, created_at

documents
  id, project_id, title, path, kind, version, created_by, created_at
```

> هذه إضافات تدريجية. لا ننشئ كل الجداول في Phase 2. كل جدول يُضاف عند الحاجة إليه في مرحلته.

---

## 5. استراتيجية الهجرات

### 5.1 الآن

- `Base.metadata.create_all` للجداول الجديدة.
- `ensure_schema()` لإضافة أعمدة متوافقة.
- لا حذف/تعديل أعمدة تلقائياً.

### 5.2 عند توسّع المخطط

ننتقل إلى **Alembic**:

1. تثبيت Alembic في `backend`.
2. إنشاء `alembic.ini` و`migrations/`.
3. Baseline من المخطط الحالي.
4. كل تغيير جديد = migration مراجعة.
5. اختبار Migration على نسخة من قاعدة بيانات التشغيل.

**قاعدة:** أي migration يجب أن تكون:

- Additive أولاً.
- قابلة للتراجع (Down) إن أمكن.
- لا تحذف بيانات.
- مختبرة على نسخة.

### 5.3 البيانات الحالية

- `backend/data/` غير متتبع في Git.
- يوجد تشغيل حقيقي: 5 موظفين، مهام مكتملة/فاشلة، اجتماع.
- **لا نحذف قاعدة التشغيل** أثناء التطوير. نستخدم نسخة أو `DATABASE_URL` منفصلاً.
- النسخ الاحتياطي متاح عبر `/api/backups`.

---

## 6. اتفاقيات البيانات

| النوع | الاتفاقية |
|---|---|
| IDs | نصية مع بادئة (`task_`, `emp_`, `evt_`, `run_`, `step_`) |
| Timestamps | UTC، `DateTime(timezone=True)` |
| JSON | `Text` مع `json.dumps(ensure_ascii=False)` حالياً؛ JSON1 في SQLite عند الحاجة |
| الحالة | قيم ثابتة (`queued`, `running`, `completed`, ...) وليست نصوصاً حرة |
| الحذف | Soft delete/Archive للكيانات المهمة؛ Hard delete فقط بموافقة |
| الأسماء | عربية في الواجهة، إنجليزية في الكود/المفاتيح |

---

## 7. الفهارس المطلوبة

| الجدول | الفهرس | السبب |
|---|---|---|
| `tasks` | `(status, priority, created_at)` | scheduler |
| `tasks` | `(assigned_to, status)` | حمل الموظف |
| `tasks` | `(parent_task_id)` | شجرة المهام |
| `tasks` | `(project_id, status)` | مشروع |
| `activities` | `(created_at)`, `(task_id)`, `(employee_id)` | عرض/تدقيق |
| `tool_executions` | `(agent_id, created_at)`, `(task_id)` | تدقيق |
| `agent_steps` | `(run_id, step_no)` | تتبع |
| `event_store` | `(aggregate_id, sequence)`, `(type, occurred_at)` | replay |
| `memories` | `(scope, owner_id)`, `(project_id)` | استرجاع |
| `memories_fts` | FTS5 | بحث |

---

## 8. النسخ الاحتياطي والاستعادة

**الحالي:**

- `POST /api/backups` ينسخ SQLite.
- `GET /api/backups` و`GET /api/backups/{name}`.
- لا استعادة من الواجهة.

**المستهدف:**

- استعادة (Restore) مع تأكيد CEO.
- نسخة تلقائية قبل أي Migration.
- التحقق من سلامة النسخة (`PRAGMA integrity_check`).
- الاحتفاظ بنسخ محدودة (retention).
- عدم نسخ Workspace تلقائياً إلا بطلب (قد يكون كبيراً).

---

## 9. دورة حياة البيانات

| البيانات | الاحتفاظ | الحذف |
|---|---|---|
| Tasks/Results | دائم | أرشفة، حذف بموافقة |
| ToolExecutions/Audit | دائم | لا حذف من الوكلاء |
| Activities | 180 يوماً (قابل للتهيئة) | أرشفة |
| AgentSteps | 90 يوماً | أرشفة/تلخيص |
| Memories | حتى الأرشفة | حذف بموافقة |
| Event Store | دائم | لا حذف |
| Workspace | حتى حذف المشروع | بموافقة |

---

## 10. معايير القبول

- [ ] كل جدول جديد له migration واختبار.
- [ ] لا حذف بيانات تشغيل أثناء التطوير.
- [ ] العلاقات الحرجة لها FK أو تحقق تطبيقي موثق.
- [ ] Audit غير قابل للحذف من الوكلاء.
- [ ] كل استعلام ثقيل له فهرس.
- [ ] Backup/Restore يعملان ويُختبران.
- [ ] المخطط الحالي يظل متوافقاً مع الواجهة الحالية.

---

## 11. خارج النطاق

- قاعدة بيانات موزعة.
- Multi-tenant.
- Data Warehouse.
- تشفير قاعدة البيانات بالكامل في هذه المرحلة (يمكن إضافته لحماية النسخ).
