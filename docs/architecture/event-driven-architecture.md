# Event-Driven Architecture

> **Status:** Target design — Phase 3/4
> **القاعدة:** كل نشاط حقيقي ينتج حدثاً. الحدث ليس زينة للواجهة؛ هو سجل قابل لإعادة البناء والتدقيق والتشغيل.

---

## 1. الوضع الحالي

```mermaid
flowchart LR
  A[Domain Action] --> P[Company.publish]
  P --> DB[(Activity)]
  P --> BUS[In-process EventBus]
  BUS --> WS[WebSocket Hub]
  WS --> UI[3D Office / Dashboard]
```

**ما هو موجود:**

- `EventBus` داخلي بسيط (`app/events/bus.py`).
- `Company.publish` يحفظ `Activity` ثم ينشر على الـ Bus.
- WebSocket يبث الحدث للواجهة.
- `Activity` يحتوي: `id`, `type`, `employee_id`, `task_id`, `message`, `payload`, `created_at`.

**ما هو ناقص:**

- لا Outbox: الحفظ والنشر ليسا ذريّين مع تغيير الحالة.
- لا Event Store دائم بترقيم/إصدارات.
- لا Replay أو إعادة بناء حالة.
- لا `correlation_id` / `causation_id`.
- لا عقد أحداث (Event Contracts) موثقة.
- `Activity` يُحذف عند حذف المهمة (`delete_task`) → سجل غير ثابت.

---

## 2. كتالوج الأحداث الحالي

| المجال | الأحداث |
|---|---|
| النظام | `agent.online`, `system.recovered`, `system.settings_updated`, `system.paused`, `system.resumed`, `system.stopped`, `system.backup_created` |
| الموظف | `employee.updated`, `employee.archived`, `employee.restored`, `employee.permissions_updated`, `employee.skill_attached`, `employee.skill_detached`, `employee.provisioning_completed` |
| المهمة | `task.updated`, `task.retried`, `task.reassigned`, `task.deleted`, `agent.task_assigned`, `agent.task_started`, `agent.task_cancelled`, `agent.task_completed`, `agent.task_failed` |
| الوكيل | `agent.status`, `agent.thinking`, `agent.message_sent`, `agent.tool_blocked`, `agent.tool_executing`, `agent.tool_executed`, `agent.model_changed` |
| الموافقة | `agent.approval_requested`, `agent.approval_pending`, `agent.approval_granted`, `agent.approval_rejected` |
| الاجتماع | `agent.meeting_started`, `agent.meeting_ended` |
| المهارة | `skill.created`, `skill.deleted` |

---

## 3. كتالوج الأحداث المستهدف

نحوّل الأسماء إلى **Domain Events** واضحة، مع إبقاء الأسماء القديمة للتوافق أثناء الانتقال:

| الحدث | متى | الحمولة الأساسية |
|---|---|---|
| `employee.hired` | توظيف مكتمل | employee_id, role, department, permissions |
| `employee.archived` | أرشفة | employee_id, reason |
| `task.created` | إنشاء مهمة | task_id, parent, goal, project |
| `task.assigned` | إسناد | task_id, assignee, dispatcher_reason |
| `task.started` | بدء التنفيذ | task_id, run_id, model |
| `agent.step.completed` | خطوة وكيل | run_id, step_no, tool, status, duration_ms |
| `agent.tool.executed` | أداة | tool, args_digest, status, approval |
| `approval.requested` | طلب موافقة | approval_id, action, risk, requester |
| `approval.granted` | موافقة | approval_id, actor, executed |
| `approval.rejected` | رفض | approval_id, actor, reason |
| `task.completed` | نجاح موثق | task_id, evidence, artifacts |
| `task.failed` | فشل | task_id, error_class, retryable |
| `task.blocked` | اعتمادية غير جاهزة | task_id, depends_on |
| `plan.created` | خطة | plan_id, goal_id, steps |
| `plan.approved` | موافقة خطة | plan_id, actor |
| `workflow.started` | بدء عملية | instance_id, definition |
| `workflow.step.completed` | خطوة عملية | instance_id, step, result |
| `workflow.completed` | اكتمال | instance_id, outcome |
| `memory.written` | كتابة ذاكرة | memory_id, scope, source |
| `meeting.started` / `meeting.ended` | اجتماع | meeting_id, participants, actions |
| `system.paused` / `resumed` / `stopped` | تحكم | actor, scope |

---

## 4. غلاف الحدث (Event Envelope)

كل حدث يجب أن يتبع شكلاً واحداً:

```json
{
  "event_id": "evt_01J...",
  "type": "task.completed",
  "version": 1,
  "occurred_at": "2026-12-06T12:00:00Z",
  "aggregate_type": "task",
  "aggregate_id": "task_abc",
  "sequence": 42,
  "actor": { "type": "agent", "id": "developer" },
  "correlation_id": "goal_xyz",
  "causation_id": "evt_prev",
  "trace_id": "trc_...",
  "payload": { "...": "..." },
  "schema": "task.completed.v1"
}
```

**قواعد:**

- `event_id` فريد.
- `version` للإصدار، وليس إصدار الكود.
- `aggregate_id` يحدد الكيان.
- `correlation_id` يجمع كل أحداث هدف/مهمة واحدة.
- `causation_id` يحدد الحدث الذي سبّب هذا الحدث.
- `actor` إما `ceo`, `agent`, `system`, `workflow`.
- `payload` لا يحتوي أسراراً.

---

## 5. Outbox + Event Store

```mermaid
flowchart LR
  A[Domain Transaction] -->|same tx| T[(tasks / approvals / workflows)]
  A -->|same tx| O[(event_outbox)]
  O --> D[Dispatcher]
  D --> S[(event_store)]
  D --> B[In-process Bus]
  B --> H[Handlers / Projections]
  B --> W[WebSocket]
  S --> R[Replay / Rebuild]
```

### 5.1 لماذا Outbox؟

لأن `Company.publish` الحالي يحفظ `Activity` ثم ينشر. إذا فشل النشر بعد الحفظ، الواجهة لا تعرف. وإذا نجح النشر وفشل الحفظ، لا يوجد سجل. Outbox يجعل الحفظ والنشر متسقين:

1. في نفس معاملة تغيير الحالة، أضف صفاً إلى `event_outbox`.
2. بعد commit، يقرأ Dispatcher الصفوف غير المرسلة.
3. ينشرها على Bus ويكتبها في `event_store`.
4. يعلّمها `published`.

### 5.2 الجداول

```text
EventOutbox
  id, event_id, type, version, aggregate_type, aggregate_id,
  payload_json, correlation_id, causation_id, trace_id,
  created_at, published_at, attempts, last_error

EventStore
  id, event_id UNIQUE, type, version, aggregate_type, aggregate_id,
  sequence, payload_json, metadata_json, occurred_at, recorded_at

AgentRun / AgentStep
  (انظر agent-harness.md)
```

### 5.3 الترتيب

- `sequence` يزيد لكل `aggregate_id`.
- لا نضمن ترتيباً عالمياً؛ نضمن ترتيباً لكل كيان.
- Replay يعيد بناء الحالة بترتيب `sequence` لكل كيان.

---

## 6. دلالات التسليم

| الخاصية | القرار |
|---|---|
| Delivery | At-least-once |
| Idempotency | كل handler يجب أن يكون idempotent باستخدام `event_id` |
| Ordering | Per aggregate |
| Retry | حتى حد أقصى، ثم Dead Letter |
| Dead Letter | `event_dead_letter` للمراجعة |
| Replay | يدوي/مجدول من `event_store` |

**لا نستخدم Exactly-once.** مكلف ومعقد وغير ضروري محلياً.

---

## 7. الإسقاطات (Projections)

الواجهة لا تقرأ `event_store` مباشرة. تقرأ Snapshot محسوباً:

- `Company.snapshot()` الحالي يبني من الجداول.
- في المستقبل، يمكن بناء Snapshot من الإسقاطات:
  - `projection_employee_status`
  - `projection_task_timeline`
  - `projection_agent_activity`
- الـ WebSocket يبث الأحداث الجديدة، والواجهة تحدّث حالتها.

**قاعدة:** إذا تعارض Snapshot مع Event Store، Event Store هو المصدر، والـ Snapshot يُعاد بناؤه.

---

## 8. إعادة البناء (Replay)

```mermaid
sequenceDiagram
  participant Admin
  participant Replay as Replay Service
  participant Store as EventStore
  participant Proj as Projections
  participant UI

  Admin->>Replay: rebuild(aggregate=task, since=...)
  Replay->>Store: read ordered events
  loop لكل حدث
    Replay->>Proj: apply(event)
  end
  Proj-->>UI: حالة متسقة
```

**متى نستخدم Replay؟**

- بعد خطأ في إسقاط.
- للتحقيق في «كيف وصلنا لهذه الحالة؟».
- لاختبار أن الأحداث كافية لإعادة بناء الحالة.
- بعد ترقية schema.

**ممنوع:** Replay ينفّذ أدوات أو يعيد إرسال مهام. هو لإعادة بناء **القراءة** فقط، وليس لإعادة الأثر الجانبي.

---

## 9. التكامل مع الواجهة

- WebSocket يبث `event` مباشرة للعرض الحي.
- الواجهة لا تعتمد على ترتيب الأحداث لإسقاط الحالة الحرجة؛ تعيد جلب Snapshot عند إعادة الاتصال.
- Toast/حركة 3D مرتبطة بحدث حقيقي فقط.
- لا حدث «اصطناعي» لتحريك الشخصية.

---

## 10. خطة التنفيذ

| المرحلة | الحزمة | المخرج |
|---|---|---|
| Phase 3 | E3.1 | Envelope + EventStore + Outbox schema |
| Phase 3 | E3.2 | Dispatcher بعد commit |
| Phase 3 | E3.3 | نشر مزدوج: Bus + Store |
| Phase 3 | E3.4 | Idempotent handlers |
| Phase 4 | E4.1 | Replay لإسقاطات المهام |
| Phase 4 | E4.2 | Dead Letter + مراقبة |
| Phase 5 | E5.1 | Domain Events للخطط/Workflows |
| Phase 6 | E6.1 | Rebuild + Audit correlation |

**أثناء الانتقال:** يبقى `Activity` و`bus.publish`، ويُضاف Outbox تدريجياً. لا نكسر الواجهة الحالية.

---

## 11. معايير القبول

- [ ] كل تغيير حالة حرج ينتج حدثاً محفوظاً.
- [ ] الحفظ والنشر متسقان عبر Outbox.
- [ ] كل حدث له `event_id`, `type`, `version`, `aggregate_id`, `occurred_at`.
- [ ] Handlers idempotent.
- [ ] يمكن إعادة بناء حالة مهمة من الأحداث.
- [ ] الأحداث لا تُحذف عند حذف المهمة (أو تُؤرشف بشكل غير قابل للتلاعب).
- [ ] WebSocket يعرض الحدث الحقيقي، لا محاكاة.
- [ ] لا Kafka / RabbitMQ.

---

## 12. خارج النطاق

- Event Sourcing كامل لكل الكيانات في Phase 3.
- توزيع الأحداث بين أجهزة.
- Schema Registry خارجي.
- Exactly-once.
