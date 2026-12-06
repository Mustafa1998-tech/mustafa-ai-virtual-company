# Multi-Agent Orchestration

> **Status:** Target design — Phase 3
> **القاعدة:** Orchestrator يدير **التعاون وتوزيع العمل**. لا ينفّذ أدوات، ولا يدير حلقة الوكيل. كل تنفيذ يمر عبر Agent Harness.

---

## 1. التعريف

Orchestration هو العقل الإداري الذي يحوّل هدف CEO إلى خطة، ثم إلى مهام موزعة على الموظفين المناسبين، بترتيب واعتماديات وسياسة تنفيذ، ثم يجمع النتائج في تقرير executively قابل للتحقق.

**ليس Orchestration:**

- حلقة `while` تستدعي LLM وتنفّذ أدوات (هذه Harness).
- جدول مهام بسيط بلا تخطيط أو اعتماديات.
- كل وكيل يتحدث مع كل وكيل بلا هيكل.

---

## 2. الهيكل الهرمي

```mermaid
flowchart TB
  CEO[CEO]
  EA[Executive Assistant / Chief of Staff]
  CTO[CTO]
  PM[Project Manager]
  DEV[Developers]
  QA[QA]
  OPS[Operations]
  GOV[Governance]

  CEO --> EA
  EA --> CTO
  EA --> PM
  EA --> OPS
  EA --> GOV
  CTO --> DEV
  CTO --> QA
  PM --> DEV
  PM --> QA
```

**قواعد الهيكل:**

- لكل موظف `manager_id` (ما عدا CEO).
- لكل موظف `department_id`.
- التفويض يتبع الخط الإداري أو تخصصاً مصرحاً به.
- لا يستطيع موظف تفويض مديره أو تفويض نفسه.
- المدير مسؤول عن تجميع نتائج فريقه، لكنه لا ينفّذ أدوات فريقه.

> الحالة الحالية: لا يوجد `manager_id` ولا `department_id` كياناً؛ يوجد `Employee.department` نصي و`is_manager` منطقي. هذا غير كافٍ لـ Hierarchical Orchestration.

---

## 3. المكونات

| # | المكوّن | المسؤولية | لا يفعل |
|---|---|---|---|
| 1 | **Hierarchical Orchestrator** | يوجه العمل وفق الهيكل الإداري | لا ينفّذ أدوات |
| 2 | **Planning Engine** | يحوّل هدفاً إلى خطة خطوات قابلة للتنفيذ | لا يوزّع نهائياً بلا موافقة عند اللزوم |
| 3 | **Task Dispatcher** | يختار الموظف المناسب لكل خطوة | لا ينفّذ الخطوة |
| 4 | **Dependency Manager** | يدير `depends_on` و`blocks` والجاهزية | لا يجدول الموارد |
| 5 | **Scheduler** | يرتب الجاهز حسب الأولوية والتزامن والعدالة | لا يغيّر الاعتماديات |
| 6 | **Handoff Protocol** | تسليم المهمة مع سياق منظم ومعايير قبول | لا يقرر النتيجة النهائية |
| 7 | **Parallel Executor** | تشغيل الخطوات المستقلة معاً ضمن حدود الموارد | لا يشغّل خطوة غير جاهزة |
| 8 | **Sequential Executor** | تشغيل الخطوات المترابطة بالترتيب | لا يتجاوز بوابة موافقة |
| 9 | **Conflict Resolver** | يعالج تعارض النتائج/المهام المكررة | لا يخفي التعارض |
| 10 | **Failure Manager** | يصنّف الفشل ويقرر retry/reassign/escalate | لا يعيد المحاولة بلا حد |
| 11 | **Result Aggregator** | يجمع نتائج الخطوات في تقرير واحد | لا يخترع نتائج |
| 12 | **Workflow Engine** | يفرض خطوات وشروط عملية متعددة المراحل | لا يخطط من الصفر |

---

## 4. تدفق Orchestration

```mermaid
sequenceDiagram
  participant CEO
  participant ORCH as Orchestrator
  participant PLAN as Planning Engine
  participant WF as Workflow Engine
  participant DISP as Dispatcher
  participant DEP as Dependency Manager
  participant SCH as Scheduler
  participant H as Harness
  participant AGG as Aggregator

  CEO->>ORCH: هدف + معايير قبول
  ORCH->>PLAN: إنشاء خطة
  PLAN->>PLAN: تحليل الهدف، تقسيم الخطوات، اقتراح المسندين
  PLAN-->>ORCH: Plan + PlanStep[]
  alt الخطة تحتاج موافقة
    ORCH->>CEO: طلب موافقة على الخطة
    CEO-->>ORCH: موافقة / تعديل
  end
  ORCH->>WF: بدء Workflow (إن لزم)
  loop حتى اكتمال الخطة
    ORCH->>DEP: ما الخطوات الجاهزة؟
    DEP-->>ORCH: ready steps
    ORCH->>SCH: جدولة الجاهز
    SCH->>DISP: اختر المسند
    DISP->>H: تنفيذ خطوة
    H-->>DISP: نتيجة موثقة
    DISP->>DEP: حدّث الاعتماديات
    DEP-->>ORCH: خطوات جديدة جاهزة
  end
  ORCH->>AGG: اجمع النتائج
  AGG-->>ORCH: تقرير تنفيذي + أدلة
  ORCH-->>CEO: النتيجة النهائية
```

---

## 5. نموذج البيانات المستهدف

> إضافات جديدة، لا حذف. كل الجداول قابلة للإضافة عبر `ensure_schema()` ثم Alembic.

```text
Project
  id, name, description, status, owner_id, created_at, updated_at

Goal
  id, title, description, project_id, parent_goal_id, status,
  priority, target_date, acceptance, created_by, created_at

Plan
  id, goal_id, version, status, created_by, approved_by,
  approved_at, created_at

PlanStep
  id, plan_id, step_no, title, description, acceptance,
  assigned_to, role_hint, status, priority, depends_on (JSON), created_at

TaskDependency
  task_id, depends_on_task_id, type (finish_to_start | start_to_start | ...)

Task (إضافات)
  project_id, goal_id, plan_step_id, due_at,
  attempt, max_attempts, last_error_class

AgentRun
  id, task_id, employee_id, trace_id, state, started_at, ended_at,
  model, steps_used, error

AgentStep
  id, run_id, step_no, model, prompt_chars, decision_json,
  tool, status, duration_ms, error, created_at
```

**ملاحظات:**

- `depends_on` يمكن أن يكون جدولاً مستقلاً لسهولة الاستعلام؛ JSON كافٍ للنسخة الأولى.
- `PlanStep.assigned_to` قد يكون `NULL` حتى يقرر Dispatcher.
- `Task.parent_task_id` الحالي يبقى للتوافق، لكن الاعتماديات الحقيقية في `TaskDependency`.
- لا نغيّر `Task.id` أو `Task.status` الحاليين.

---

## 6. بروتوكول التسليم (Handoff Protocol)

التفويض الحالي يمرر `title`, `description`, `acceptance` ثم ينشئ Task + Message. هذا جيد كبداية، لكنه غير كافٍ للتعاون المؤسسي.

**الحزمة المستهدفة:**

```json
{
  "handoff_id": "ho_...",
  "from": "cto",
  "to": "developer",
  "project_id": "prj_...",
  "parent_task_id": "task_...",
  "goal": "بناء endpoint للمصادقة",
  "context": {
    "decisions": ["استخدام JWT محلي", "لا مكتبات خارجية"],
    "files": ["docs/architecture/security-governance.md"],
    "constraints": ["Python stdlib فقط", "لا shell"],
    "previous_attempts": []
  },
  "acceptance": [
    "اختبار pytest ينجح",
    "الملف موجود في workspace",
    "تقرير يذكر الأدلة"
  ],
  "deadline": null,
  "priority": 2
}
```

**قواعد:**

- لا تسليم بلا `acceptance` غير فارغة.
- لا تسليم بلا `goal` واضح.
- السياق لا يتجاوز ميزانية محددة؛ يُلخّص تلقائياً عند الحاجة.
- المستقبل يستطيع رفض التسليم إذا lacked صلاحية أو سياق؛ الرفض حدث حقيقي.
- التسليم لا يعني النجاح؛ النجاح يُقيَّم في Harness ثم يجمعه Orchestrator.

---

## 7. التنفيذ المتوازي والمتسلسل

### 7.1 متى نستخدم أيهما؟

| النمط | الشرط | مثال |
|---|---|---|
| **متوازٍ** | لا اعتمادية بين الخطوات، ولا تعارض على نفس الملف | تطوير واجهة + توثيق + اختبار مستقل |
| **متسلسل** | خطوة تعتمد على مخرجات أخرى | تحليل → تصميم → تنفيذ → اختبار |
| **Fan-out / Fan-in** | عدة مهام مستقلة ثم تجميع | 3 مطورين يبنون وحدات ثم CTO يجمع |
| **Pipeline** | كل مرحلة تغذي التالية | كود → مراجعة → اختبار → نشر |

### 7.2 قواعد الأمان

- لا تشغيل متوازٍ يتجاوز `max_concurrency`.
- لا تشغيل متوازٍ لخطوتين تكتبان نفس الملف.
- لا تشغيل خطوة تعتمد على خطوة فاشلة؛ تُعلَّم `blocked`.
- عند فشل خطوة حرجة، يوقف Orchestrator ما يعتمد عليها ويُبلغ CEO.
- كل قرار (parallel/sequential) يُسجَّل مع السبب.

### 7.3 الحالة الحالية

- `asyncio.Semaphore(2)` يسمح بتشغيل مهام مستقلة بالتوازي فعلياً.
- لا يوجد `depends_on`؛ فقط `parent_task_id`.
- `Task.priority` يُخزَّن لكن `Runner.schedule` لا يرتب به؛ التنفيذ يبدأ فوراً حسب وصول الطلب.
- لا يوجد Fan-in أو Aggregator.

---

## 8. سياسة الجدولة (Scheduling Policy)

**الهدف:** عدالة ومنع الجوع (starvation) واحترام الأولوية والموارد.

المدخلات:

- `priority` (1 أعلى – 5 أدنى).
- `created_at` (FIFO داخل نفس الأولوية).
- جاهزية الاعتماديات.
- حمل الموظف الحالي (`current_task_id`, عدد المهام النشطة).
- حدود التزامن العامة ولكل موظف.
- نوع المهمة (سريعة/طويلة).

**سياسة مقترحة (Phase 3):**

1. رشّح المهام `queued` والجاهزة فقط.
2. رتّب: `priority ASC`, `created_at ASC`.
3. استبعد الموظفين غير المتصلين أو الذين بلغوا حدهم.
4. امنح كبار السن أولوية عند التساوي (aging).
5. لا تبدأ مهمة إذا كانت ستتجاوز `max_concurrency`.
6. سجّل سبب التأجيل.

**ممنوع:** أن يتحول النظام إلى «كل المهام تبدأ فوراً»؛ هذا يسبب استهلاك موارد وفشل Ollama.

---

## 9. إدارة الفشل والتعارض

### 9.1 تصنيف الفشل

| النوع | مثال | التصرف |
|---|---|---|
| Transient | Ollama timeout، انقطاع مؤقت | Retry محدود + backoff |
| Validation | JSON غير صالح، args ناقصة | إصلاح مرة واحدة، ثم فشل |
| Policy | أداة غير مصرح بها | رفض فوري، لا retry |
| Permanent | ملف غير موجود، نموذج غير مثبت | فشل واضح، لا retry |
| Dependency | خطوة سابقة فشلت | `blocked`، لا تنفيذ |
| Conflict | نتيجتان متعارضتان | Conflict Resolver |

### 9.2 Conflict Resolver

سيناريوهات:

- موظفان أنتجا نتائج متعارضة لنفس المهمة.
- مهمة مكررة أُنشئت لنفس العمل.
- مدير وموظف يدّعيان مسؤولية نفس الملف.
- تعارض بين متطلبين في `acceptance`.

**القواعد:**

1. لا حذف صامت لأي نتيجة.
2. تحديد مصدر التعارض (نفس `goal_id`؟ نفس الملف؟ نفس `acceptance`؟).
3. إما دمج موثق، أو إعادة إسناد لمُقيّم (QA/CTO)، أو تصعيد للـ CEO.
4. تسجيل القرار وسببه.

### 9.3 Result Aggregator

**الحالي:** لا يوجد. المهمة الأم ترى المهام الفرعية عبر `_context_block` فقط.

**المستهدف:**

- يجمع نتائج كل `PlanStep` في تقرير واحد.
- يتحقق من أن كل خطوة لها دليل.
- يبرز الفشل والتعارض وليس فقط النجاح.
- ينتج:
  - ملخص تنفيذي.
  - قائمة المخرجات (files/artifacts).
  - الأدلة (اختبارات/فحوصات).
  - ما لم يكتمل ولماذا.
  - التوصية التالية.
- لا يخترع نتيجة إن كانت الخطوة فاشلة.

---

## 10. الواجهات والـ API المستهدفة

| Method | Path | الغرض | المرحلة |
|---|---|---|---|
| `POST` | `/api/goals` | إنشاء هدف | 3/5 |
| `GET` | `/api/goals` | قائمة الأهداف | 3/5 |
| `POST` | `/api/goals/{id}/plan` | توليد خطة | 3 |
| `GET` | `/api/plans/{id}` | عرض الخطة والخطوات | 3 |
| `POST` | `/api/plans/{id}/approve` | موافقة CEO | 3 |
| `GET` | `/api/orchestration/queue` | عرض الطابور والقرارات | 3 |
| `GET` | `/api/tasks/{id}/dependencies` | الاعتماديات | 3 |
| `POST` | `/api/tasks/{id}/dependencies` | إضافة اعتمادية | 3 |
| `GET` | `/api/projects` | المشاريع | 5 |
| `GET` | `/api/workflows` | تعريفات Workflow | 3/5 |

> لا نضيف كل هذه الـ APIs في Phase 3. نبدأ بـ Goals/Plans/Queue/Dependencies، ثم نتوسع.

---

## 11. واجهة المستخدم

شاشات مطلوبة (Phase 3–5):

- **Project Center:** مشاريع، أهداف، خطط.
- **Plan Viewer:** خطوات، اعتماديات، مسندون، حالة كل خطوة.
- **Orchestration Queue:** ما يعمل الآن، ما ينتظر، ما هو blocked، ولماذا.
- **Agent Control Center:** runs/steps لكل موظف.
- **Conflict Inbox:** تعارضات تحتاج قراراً.
- **Executive Report:** ملخص aggregated.

> المكتب ثلاثي الأبعاد يبقى واجهة مشاهدة، لكن الإدارة لا تعتمد عليه.

---

## 12. الحالة الحالية مقابل المستهدف

| القدرة | الحالي | الحالة | المرحلة |
|---|---|---|---|
| Hierarchical Orchestration | `delegate_task` + `parent_task_id` | 🟡 Partial | 3 |
| Agent Discovery | `active_assignees` + `resolve_assignee` | 🟡 Partial | 3 |
| Delegation | `_delegate` + Message | ✅ MVP | 3 (توحيد) |
| Planning Engine | لا يوجد (الخطة من LLM نصياً) | ❌ Missing | 3 |
| Task Dispatcher | النموذج يختار المسند | 🟡 Partial | 3 |
| Dependency Manager | `parent_task_id` فقط | ❌ Missing | 3 |
| Parallel Execution | Semaphore + مهام مستقلة | 🟡 Partial | 3 |
| Sequential Execution | لا يوجد | ❌ Missing | 3 |
| Scheduler | `schedule` فوري | 🟡 Partial | 3 |
| Handoff | title/description/acceptance | 🟡 Partial | 3 |
| Conflict Resolver | لا يوجد | ❌ Missing | 3 |
| Failure Manager | fail + retry يدوي | 🟡 Partial | 3 |
| Result Aggregator | لا يوجد | ❌ Missing | 3 |
| Workflow Engine | لا يوجد | ❌ Missing | 3/5 |

---

## 13. حزم عمل Phase 3

| ID | الحزمة | المخرج | يعتمد على |
|---|---|---|---|
| O3.1 | Organization model | `Department`, `manager_id`, Org API | Phase 0 |
| O3.2 | Plan model + generator | `Plan`, `PlanStep`, LLM plan JSON schema | H2.1 |
| O3.3 | Plan approval | موافقة CEO على الخطة | O3.2 |
| O3.4 | Dispatcher | اختيار مسند وفق مهارات/حمل/صلاحيات | O3.1 |
| O3.5 | Dependencies | `TaskDependency` + readiness | O3.2 |
| O3.6 | Scheduler | priority + concurrency + aging | O3.5 |
| O3.7 | Handoff protocol | حزمة سياق منظمة | O3.4 |
| O3.8 | Parallel/Sequential executors | fan-out/fan-in | O3.6 |
| O3.9 | Failure Manager | تصنيف + retry + escalate | H2.5 |
| O3.10 | Conflict Resolver | كشف وتصعيد | O3.8 |
| O3.11 | Result Aggregator | تقرير مجمع بأدلة | O3.8 |
| O3.12 | Orchestration UI | Queue + Plan Viewer | O3.2–O3.11 |

---

## 14. سيناريو قبول كامل

**الهدف:** «بناء تطبيق مهام صغير مع API واختبارات وتوثيق».

1. CEO ينشئ Goal بمعايير قبول.
2. Planning Engine يقترح خطة من 5 خطوات:
   - تحليل المتطلبات (CTO).
   - تصميم API (CTO).
   - تنفيذ API (Developer).
   - كتابة اختبارات (Developer/QA).
   - مراجعة وتوثيق (QA/CTO).
3. CEO يوافق على الخطة.
4. Dependency Manager يحدد أن التصميم يعتمد على التحليل، والتنفيذ على التصميم.
5. Scheduler يشغّل التحليل، ثم التصميم.
6. عند الجاهزية، يشغّل التنفيذ والاختبارات بالتوازي إن كانا مستقلين.
7. كل خطوة تمر عبر Harness، وتُسجَّل خطواتها وأدواتها.
8. QA يفشل اختباراً → Failure Manager يعيد إسناد الإصلاح للمطور بمحاولة محدودة.
9. Result Aggregator يجمع: الملفات، نتائج الاختبار، التوثيق، وما لم يكتمل.
10. CEO يرى تقريراً بأدلة، لا ادعاءات.
11. إعادة تشغيل الخادم في منتصف الخطة تستعيد الحالة دون نجاح وهمي.

---

## 15. معايير قبول Orchestration

- [ ] هدف واحد يتحول إلى خطة منظمة محفوظة، لا نص عائم.
- [ ] كل خطوة لها مسند ومعايير قبول واعتماديات.
- [ ] الخطة تُعرض على CEO قبل التنفيذ عندما تتجاوز حداً محدداً.
- [ ] المهام المستقلة تعمل بالتوازي ضمن حدود الموارد.
- [ ] المهام المترابطة لا تبدأ قبل جاهزيتها.
- [ ] التسليم يحمل سياقاً منظماً، لا مجرد عنوان.
- [ ] فشل خطوة لا يسبب نجاحاً وهمياً للخطة.
- [ ] النتائج تُجمع في تقرير واحد بأدلة.
- [ ] كل قرار توزيع/تأجيل/تصعيد مسجّل.
- [ ] لا يتجاوز Orchestrator حدوده: لا ينفّذ أدوات.

---

## 16. خارج النطاق

- تعلّم آلي لتحسين التوزيع (Phase 6+).
- تعدد الشركات.
- جدولة موزعة عبر عدة أجهزة.
- Kafka / Celery / Temporal.
- التفاوض بين الوكلاء بلا سياسة (Free-for-all).
