# Workflow Engine

> **Status:** Target design — Phase 3/5
> **القاعدة:** Workflow Engine يفرض **خطوات العملية وشروطها**. لا يخطط من الصفر، ولا ينفّذ الأدوات، ولا يدير حلقة الوكيل.

---

## 1. متى نحتاج Workflow؟

لا كل مهمة تحتاج Workflow. المهمة الواحدة يحسنها Harness. التعاون الحر يحسنه Orchestrator. لكن بعض العمليات لها **شكل إلزامي**:

- توظيف موظف: طلب → مراجعة → إنشاء → تجهيز Workspace → صلاحيات → تفعيل.
- نشر تغيير: تطوير → مراجعة → اختبار → موافقة → نشر.
- اجتماع: دعوة → انعقاد → محضر → بنود تنفيذية → متابعة.
- حذف بيانات: طلب → تحقق → موافقة CEO → أرشفة → تأكيد.
- مراجعة أمنية: فحص → تقرير → إصلاح → إعادة فحص → اعتماد.

**العلامات التي تقول «نحتاج Workflow»:**

1. الخطوات معروفة مسبقاً ومتكررة.
2. هناك شروط انتقال (لا تنتقل إلا إذا...).
3. هناك بوابات موافقة بشرية.
4. هناك حاجة لاستئناف بعد فشل أو إعادة تشغيل.
5. هناك حاجة لتدقيق «أين وصلت العملية؟».

**العلامات التي تقول «لا تحتاج Workflow»:**

1. العمل استكشافي ومفتوح.
2. الخطوات تُكتشف أثناء التنفيذ.
3. النتيجة تعتمد على إبداع الوكيل لا على تسلسل ثابت.

---

## 2. المفاهيم

| المفهوم | التعريف |
|---|---|
| **Definition** | قالب العملية (خطوات، transitions، شروط) |
| **Version** | إصدار القالب؛ لا نعدّل قالباً نشطاً دون إصدار جديد |
| **Instance** | تشغيل فعلي لقالب على كيان (مهمة/طلب/موظف) |
| **Step** | خطوة واحدة في القالب |
| **Transition** | انتقال من خطوة إلى أخرى |
| **Guard** | شرط يجب تحققه قبل الانتقال |
| **Action** | ما يُنفَّذ في الخطوة (إنشاء مهمة، إرسال إشعار، طلب موافقة) |
| **Human Task** | خطوة ينتظر فيها قرار إنسان |
| **Compensation** | إجراء تراجعي عند فشل العملية |
| **Checkpoint** | حالة محفوظة للاستئناف |

---

## 3. حالة Workflow

```mermaid
stateDiagram-v2
  [*] --> Draft
  Draft --> Active: start
  Active --> WaitingApproval: guard requires approval
  WaitingApproval --> Active: approved
  WaitingApproval --> Failed: rejected
  WaitingApproval --> Cancelled: CEO cancel
  Active --> StepRunning: step ready
  StepRunning --> Active: step completed
  StepRunning --> Retrying: transient failure
  Retrying --> StepRunning: retry budget left
  Retrying --> Failed: budget exhausted
  Active --> Completed: all steps done
  Active --> Cancelled: CEO stop
  Completed --> [*]
  Failed --> [*]
  Cancelled --> [*]
```

**قواعد:**

- `Draft` قابل للتعديل، `Active` لا يُعدَّل (يُنشأ إصدار جديد).
- `WaitingApproval` ليست فشلاً.
- الانتقال يحتاج `guard` + صلاحية + حدث.
- كل انتقال يُسجَّل: من، إلى، السبب، الوقت، الفاعل.
- لا انتقال صامت.

---

## 4. تعريف Workflow

نستخدم JSON محلي (أو YAML يُحوَّل إلى JSON) يُخزَّن في SQLite. لا نحتاج محرك BPMN.

```json
{
  "key": "change-release",
  "version": 1,
  "name": "نشر تغيير",
  "start": "develop",
  "steps": {
    "develop": {
      "type": "agent_task",
      "assignee_role": "developer",
      "title": "تنفيذ التغيير",
      "acceptance": "ملف موجود + اختبار محلي ينجح",
      "next": "review"
    },
    "review": {
      "type": "agent_task",
      "assignee_role": "cto",
      "title": "مراجعة فنية",
      "acceptance": "قرار مراجعة موثق",
      "next": "test"
    },
    "test": {
      "type": "agent_task",
      "assignee_role": "qa-engineer",
      "title": "تحقق مستقل",
      "acceptance": "نتيجة اختبار حقيقية",
      "next": "approve"
    },
    "approve": {
      "type": "human_approval",
      "approver": "ceo",
      "title": "موافقة النشر",
      "next": "release"
    },
    "release": {
      "type": "system_action",
      "action": "mark_released",
      "next": null
    }
  },
  "transitions": [
    { "from": "develop", "to": "review", "guard": "task_completed" },
    { "from": "review", "to": "test", "guard": "review_approved" },
    { "from": "test", "to": "approve", "guard": "tests_passed" },
    { "from": "approve", "to": "release", "guard": "ceo_approved" }
  ],
  "on_failure": {
    "retry": 1,
    "escalate_to": "ceo"
  }
}
```

**قواعد التعريف:**

- `key` + `version` فريدان.
- كل خطوة لها `type` معروف.
- `next` أو `transitions` يحددان المسار.
- `guard` يجب أن يكون قابلاً للتقييم من البيانات، ليس نصاً حراً.
- لا خطوة بلا `acceptance` إن كانت `agent_task`.
- لا `human_approval` بلا `approver` صريح.
- لا `system_action` بلا تنفيذ مسجل ومعاملات.

---

## 5. أنواع الخطوات

| النوع | المنفّذ | مثال |
|---|---|---|
| `agent_task` | Harness عبر Orchestrator | تنفيذ كود، تحليل، مراجعة |
| `human_approval` | CEO/مدير | نشر، حذف، صلاحيات |
| `system_action` | كود داخلي | تحديث حالة، إنشاء إشعار |
| `wait` | Scheduler | انتظار تاريخ/حدث |
| `parallel` | Orchestrator | تشغيل عدة خطوات معاً |
| `subworkflow` | Workflow Engine | استدعاء workflow آخر |

**لا نضيف `script` أو `shell`.** أي تنفيذ يمر عبر أداة مسجلة أو `system_action` مراجعة.

---

## 6. التنفيذ

```mermaid
sequenceDiagram
  participant CEO
  participant WF as Workflow Engine
  participant ORCH as Orchestrator
  participant H as Harness
  participant DB as SQLite

  CEO->>WF: start(definition, subject)
  WF->>DB: WorkflowInstance(active, step=start)
  loop حتى النهاية
    WF->>WF: evaluate guards
    alt human_approval
      WF->>CEO: طلب موافقة
      CEO-->>WF: قرار
    else agent_task
      WF->>ORCH: dispatch(step)
      ORCH->>H: run(task)
      H-->>ORCH: result + evidence
      ORCH-->>WF: step result
    else system_action
      WF->>DB: execute action in transaction
    end
    WF->>DB: transition + event
  end
  WF->>DB: instance completed/failed
```

**قواعد التنفيذ:**

1. **Idempotency** — إعادة تشغيل نفس الخطوة لا تكرر الأثر.
2. **Transactional transitions** — تغيير الحالة والحدث في نفس المعاملة أو Outbox.
3. **Timeout** — لكل خطوة حد زمني.
4. **Retry** — محدود ومصنّف.
5. **Compensation** — عند فشل خطوة حرجة، نفّذ إجراء التراجع إن وُجد.
6. **No silent skip** — لا تخطي خطوة؛ إما تنفيذ أو فشل/إلغاء موثق.
7. **Checkpoint** — تُحفظ الحالة بعد كل انتقال.

---

## 7. التخزين

```text
WorkflowDefinition
  id, key, version, name, definition_json, active, created_at

WorkflowInstance
  id, definition_id, subject_type, subject_id, state,
  current_step, context_json, started_at, ended_at,
  error, created_by

WorkflowStepRun
  id, instance_id, step_key, step_type, state,
  task_id, approval_task_id, attempt, started_at, ended_at,
  result_json, error

WorkflowTransition
  id, instance_id, from_step, to_step, guard, actor,
  reason, created_at
```

**الفهارس:**

- `WorkflowInstance(state, current_step)`.
- `WorkflowStepRun(instance_id, step_key)`.
- `WorkflowDefinition(key, version)` فريد.

---

## 8. التكامل مع Orchestrator وHarness

| المسؤولية | المكوّن |
|---|---|
| تعريف العملية | Workflow Engine |
| قرار الخطوة التالية | Workflow Engine |
| توزيع مهمة الخطوة | Orchestrator |
| تنفيذ مهمة الخطوة | Harness |
| الموافقة البشرية | Approval Gate / Workflow |
| تجميع النتائج | Orchestrator Aggregator |
| الأحداث | Event Bus + Outbox |

**قاعدة:** Workflow لا يستدعي Harness مباشرة. يطلب من Orchestrator تنفيذ خطوة، ثم يستقبل النتيجة. هذا يحافظ على حدود واضحة.

---

## 9. لماذا لا Temporal / Celery / Kafka؟

| البديل | لماذا لا الآن |
|---|---|
| Temporal | بنية تحتية ثقيلة، خدمة إضافية، تشغيل معقد على Windows |
| Celery | يحتاج Broker (Redis/RabbitMQ)، خارج نطاق Local-First البسيط |
| Kafka | مبالغة لنظام محلي بعملية واحدة |
| LangGraph | يخلط orchestration بالـ LLM ولا يفرض حوكمة مؤسسية |

**متى نعيد النظر؟**

- إذا احتجنا توزيعاً على عدة أجهزة.
- إذا زادت العمليات المتزامنة بشكل يتجاوز SQLite.
- إذا احتجنا Durability عبر إعادة تشغيل قوية جداً.
- عندها فقط نضيف مكتبة محلية مناسبة، مع ADR جديد.

---

## 10. خطة التنفيذ

| المرحلة | الحزمة | المخرج |
|---|---|---|
| Phase 3 | WF3.1 | Schema + Repository + state machine بسيط |
| Phase 3 | WF3.2 | تعريف `change-release` كنموذج أول |
| Phase 3 | WF3.3 | ربط `agent_task` بـ Orchestrator |
| Phase 3 | WF3.4 | `human_approval` + استئناف |
| Phase 5 | WF5.1 | تعريفات HR/Meetings/Goals |
| Phase 5 | WF5.2 | Compensation + checkpoints |
| Phase 6 | WF6.1 | مراقبة العمليات + تقارير SLA |

---

## 11. معايير القبول

- [ ] Workflow متعدد الخطوات يعمل من البداية للنهاية.
- [ ] لا تنتقل خطوة قبل تحقق `guard`.
- [ ] `human_approval` توقف العملية فعلياً.
- [ ] إعادة تشغيل الخادم تستأنف أو تفشل بوضوح، لا نجاح وهمي.
- [ ] كل انتقال مسجّل بالسبب والفاعل.
- [ ] إعادة تنفيذ خطوة لا تكرر الأثر.
- [ ] يمكن عرض «أين وصلت العملية؟» في الواجهة.
- [ ] لا تنفيذ Shell أو أوامر عشوائية من تعريف Workflow.

---

## 12. خارج النطاق

- BPMN كامل.
- محرك قواعد معقد (Rete).
- توزيع عبر عدة عقد.
- Workflows يعرّفها الوكيل ذاتياً بلا مراجعة.
- تنفيذ كود من تعريف Workflow.
