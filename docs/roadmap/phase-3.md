# Phase 3 — Multi-Agent Orchestration

> **الحالة:** ⏳ بعد Phase 2
> **الهدف:** تحويل الهدف إلى خطة، وتوزيعها على الموظفين وفق الهيكل والصلاحيات والاعتماديات، وتشغيلها بالتوازي/التسلسل، ثم تجميع النتائج في تقرير قابل للتحقق.
> **القاعدة:** Orchestrator لا ينفّذ أدوات. كل تنفيذ يمر عبر Harness.

---

## 1. نطاق Phase 3

### داخل النطاق

- Organization model (Department + manager_id).
- Goal + Plan + PlanStep.
- Planning Engine (LLM + schema).
- Plan approval.
- Task Dispatcher.
- TaskDependency + readiness.
- Scheduler (priority/concurrency/aging).
- Handoff protocol.
- Parallel/Sequential execution.
- Failure Manager.
- Conflict Resolver.
- Result Aggregator.
- Orchestration UI (Queue + Plan Viewer).
- Event Store/Outbox (E3).
- Workflow Engine skeleton (WF3).

### خارج النطاق

- Memory/RAG (Phase 4).
- Model Router (Phase 6).
- Auth كامل (Phase 6).
- Multi-tenant.
- Kubernetes/Kafka.

---

## 2. نموذج التنظيم

```text
Department
  id, name, name_en, parent_id, manager_id, created_at

Employee (إضافات)
  department_id, manager_id, employment_status
```

**قواعد:**

- لكل موظف `manager_id` (ما عدا CEO).
- المدير لا يفوض نفسه، ولا يفوض مديره.
- التفويض يتبع الخط الإداري أو تخصصاً مصرحاً.
- `is_manager` يبقى للتوافق، لكن المصدر الحقيقي هو `manager_id` + `department_id`.
- شاشة Organization Chart تعرض الهيكل.

**الترحيل:**

- إضافة أعمدة nullable.
- تعبئة `department_id` من `department` النصي للـ Seed.
- تعيين `manager_id`: ceo-assistant → CEO (null)، cto/developer/qa → ceo-assistant أو cto حسب الدور.
- عدم كسر الواجهة الحالية.

---

## 3. Goal + Plan

### 3.1 الكيانات

```text
Goal
  id, title, description, project_id, parent_goal_id, status,
  priority, target_date, acceptance, created_by, created_at, updated_at

Plan
  id, goal_id, version, status, created_by, approved_by, approved_at, created_at

PlanStep
  id, plan_id, step_no, title, description, acceptance,
  assigned_to, role_hint, status, priority, depends_on_json, created_at
```

### 3.2 Planning Engine

**المدخل:** Goal + acceptance + org + available skills.

**المخرج (JSON schema):**

```json
{
  "summary": "خطة بناء تطبيق مهام",
  "steps": [
    {
      "step_no": 1,
      "title": "تحليل المتطلبات",
      "description": "...",
      "acceptance": ["وثيقة متطلبات", "قرارات تقنية"],
      "role_hint": "cto",
      "depends_on": []
    },
    {
      "step_no": 2,
      "title": "تصميم API",
      "description": "...",
      "acceptance": ["مخطط endpoints"],
      "role_hint": "cto",
      "depends_on": [1]
    }
  ],
  "risks": ["..."],
  "assumptions": ["..."]
}
```

**قواعد:**

- لا خطة بلا `acceptance` لكل خطوة.
- لا خطوة بلا `role_hint` أو `assigned_to`.
- الاعتماديات يجب أن تشير لخطوات سابقة فقط (no cycles).
- LLM قد يقترح؛ النظام يتحقق.
- الخطة تُحفظ في DB، لا تبقى نصاً.
- إذا فشل JSON: إصلاح مرة واحدة، ثم فشل واضح.

### 3.3 موافقة الخطة

- خطة صغيرة (≤ 3 خطوات، risk low) → قد تُنفَّذ تلقائياً حسب سياسة CEO.
- خطة متوسطة/كبيرة → موافقة CEO.
- تعديل الخطة → إصدار جديد، لا تعديل مباشر.
- الرفض → لا تنفيذ.

---

## 4. Task Dispatcher

**المدخل:** PlanStep.

**الخطوات:**

1. إن كان `assigned_to` محدداً وصالحاً → استخدمه.
2. وإلا رشّح الموظفين النشطين غير المؤرشفين.
3. استبعد من لا يملك الأدوات المطلوبة.
4. رتّب حسب:
   - تطابق `role_hint` / department.
   - المهارات.
   - الحمل الحالي.
   - الأداء التاريخي (لاحقاً).
5. أنشئ Task عبر `Company.create_task` (أو `TaskService`).
6. سجّل سبب الاختيار.
7. إن لم يوجد مرشح → `blocked` + تصعيد.

**ممنوع:**

- اختيار موظف غير متصل.
- اختيار موظف لا يملك الصلاحية.
- تجاوز حد التزامن.
- إسناد مهمة لنفس الموظف مرتين في نفس الوقت بلا سبب.

---

## 5. Dependencies & Scheduler

### 5.1 Dependencies

```text
TaskDependency
  task_id, depends_on_task_id, type, created_at
```

**الجاهزية:**

- `finish_to_start` (افتراضي): لا تبدأ إلا بعد اكتمال المعتمد عليه.
- `start_to_start`: تبدأ بعد بدء المعتمد عليه.
- `finish_to_finish`: تنتهي بعد انتهاء المعتمد عليه.

**الحالات:**

- `pending`: لم يحن.
- `ready`: كل الاعتماديات مكتملة.
- `blocked`: اعتمادية فشلت/ملغاة.
- `cancelled`: أُلغي الأصل.

**قاعدة:** لا نبدأ خطوة `blocked`. ننتظر قراراً أو تصعيداً.

### 5.2 Scheduler

**المدخلات:**

- `priority` (1–5).
- `created_at`.
- جاهزية الاعتماديات.
- حمل الموظف.
- `max_concurrency` العام ولكل موظف.
- نوع المهمة.

**السياسة:**

1. رشّح `queued` + `ready`.
2. رتّب `priority ASC`, `created_at ASC`.
3. Aging لمنع الجوع.
4. استبعد الموظفين المشغولين/غير المتصلين.
5. احترم حدود التزامن.
6. سجّل سبب التأجيل.

**الحالة الحالية:** `Runner.schedule` يبدأ فوراً؛ `priority` غير مستخدم. يجب إصلاحه هنا.

---

## 6. Handoff Protocol

- حزمة سياق منظمة (انظر `multi-agent-orchestration.md` §6).
- `acceptance` إلزامية.
- لا تسليم بلا `goal`.
- المستقبل يستطيع الرفض بسبب الصلاحية/السياق.
- كل تسليم = Task + Message + حدث.
- السياق لا يتجاوز الميزانية.

**التوافق:** تبقى أداة `delegate_task`، لكنها تستخدم `Dispatcher` داخلياً بدل إنشاء Task مباشرة.

---

## 7. Parallel / Sequential

### 7.1 Parallel

- الخطوات المستقلة تُشغّل معاً ضمن `max_concurrency`.
- لا خطوتان تكتبان نفس الملف.
- Fan-out ثم Fan-in.
- كل خطوة Harness مستقل.
- لا مشاركة حالة غير آمنة.

### 7.2 Sequential

- الاعتماديات تفرض الترتيب.
- لا بدء قبل `ready`.
- لا تجاوز بوابة موافقة.

### 7.3 القرار

- يُسجَّل: لماذا متوازٍ؟ لماذا متسلسل؟
- لا توازٍ عشوائي.

---

## 8. Failure / Conflict / Aggregation

### 8.1 Failure Manager

| النوع | التصرف |
|---|---|
| Transient | retry محدود + backoff |
| Validation | إصلاح مرة، ثم فشل |
| Policy | رفض، لا retry |
| Permanent | فشل واضح |
| Dependency | `blocked` |
| Approval rejected | فشل موثق |

- Reassign عند الفشل المتكرر إن وُجد بديل.
- Escalate to CEO عند فشل حرج.
- لا retry بلا حد.

### 8.2 Conflict Resolver

- كشف تعارض النتائج/الملفات/المهام المكررة.
- لا حذف صامت.
- دمج موثق أو إعادة تقييم أو تصعيد.
- تسجيل القرار.

### 8.3 Result Aggregator

- تقرير واحد:
  - summary
  - steps completed/failed/blocked
  - artifacts
  - evidence (tests/checks)
  - unresolved
  - next recommendation
- لا يخترع نجاحاً.
- يعرض الفشل بوضوح.

---

## 9. Event Store + Workflow

### 9.1 Event Store (E3)

- Envelope + `event_store` + `event_outbox`.
- Dispatcher بعد commit.
- Idempotent handlers.
- Replay لاحقاً (Phase 4).
- لا كسر لـ `Activity`/WebSocket الحالي.

### 9.2 Workflow Engine (WF3)

- Schema + state machine.
- تعريف `change-release` كنموذج.
- `agent_task` → Orchestrator → Harness.
- `human_approval` → CEO.
- استئناف بعد إعادة التشغيل.
- لا Temporal/Celery.

---

## 10. API & UI

### API

| Method | Path | الغرض |
|---|---|---|
| `POST` | `/api/goals` | إنشاء هدف |
| `GET` | `/api/goals` | قائمة |
| `POST` | `/api/goals/{id}/plan` | توليد خطة |
| `GET` | `/api/plans/{id}` | عرض |
| `POST` | `/api/plans/{id}/approve` | موافقة |
| `GET` | `/api/orchestration/queue` | الطابور |
| `GET/POST` | `/api/tasks/{id}/dependencies` | اعتماديات |
| `GET` | `/api/workflows` | تعريفات |

### UI

- Plan Viewer.
- Orchestration Queue.
- Organization Chart.
- Conflict Inbox.
- Executive Report.

**المكتب 3D يبقى، لكن الإدارة من الشاشات.**

---

## 11. الاختبارات

| النوع | مثال |
|---|---|
| Unit | Planner validation، Dispatcher scoring، Dependency readiness |
| Integration | Goal → Plan → Tasks → Harness (Fake Ollama) |
| Parallel | خطوتان مستقلتان تعملان معاً |
| Sequential | خطوة لا تبدأ قبل الأخرى |
| Failure | فشل خطوة يمنع المعتمد عليها |
| Conflict | نتيجتان متعارضتان → تصعيد |
| Approval | خطة تحتاج موافقة |
| Recovery | إعادة تشغيل في منتصف الخطة |
| Aggregation | تقرير يجمع كل الخطوات |
| UI | Plan Viewer + Queue |

---

## 12. بوابة الخروج

- [ ] Department + manager_id يعملان.
- [ ] Goal → Plan محفوظ ومتحقق.
- [ ] موافقة الخطة تعمل.
- [ ] Dispatcher يختار وفق صلاحيات/حمل.
- [ ] Dependencies تمنع البدء المبكر.
- [ ] Scheduler يحترم priority/concurrency.
- [ ] Handoff يحمل سياقاً منظماً.
- [ ] Parallel/Sequential يعملان.
- [ ] Failure Manager يمنع retry غير محدود.
- [ ] Conflict Resolver لا يحذف صامتاً.
- [ ] Aggregator ينتج تقريراً بأدلة.
- [ ] Event Store/Outbox يعملان.
- [ ] Workflow skeleton يعمل.
- [ ] UI يعرض الخطة والطابور.
- [ ] إعادة التشغيل لا تنتج نجاحاً وهمياً.
- [ ] 35+ اختباراً الحالية + الجديدة تمر.
- [ ] لا كسر API/DB.

---

## 13. سيناريو القبول

**«بناء تطبيق مهام صغير»:**

1. CEO ينشئ Goal.
2. Planner يقترح 5 خطوات.
3. CEO يوافق.
4. Dependencies تحدد الترتيب.
5. Scheduler يشغّل التحليل → التصميم.
6. التنفيذ والاختبارات بالتوازي إن أمكن.
7. QA يفشل → إصلاح محدود.
8. Aggregator يجمع الأدلة.
9. CEO يرى تقريراً.
10. إعادة التشغيل تستعيد الحالة.

---

## 14. المخاطر

| المخاطرة | التخفيف |
|---|---|
| LLM ينتج خطة غير صالحة | Schema + validation + رفض |
| توازٍ يسبب تعارض ملفات | قفل/كشف تعارض |
| Dispatcher يختار خطأ | قواعد + سجل سبب + مراجعة |
| Scheduler يتجاهل الأولوية | اختبارات صريحة |
| تضخم النطاق | الالتزام بالحزم |
| بيانات التشغيل | Backup قبل migration |

---

## 15. المخرج

**فريق وكلاء يدير العمل الجماعي: هدف → خطة → مهام → تنفيذ متوازٍ/متسلسل → تجميع → تقرير، مع حوكمة واستعادة.**
