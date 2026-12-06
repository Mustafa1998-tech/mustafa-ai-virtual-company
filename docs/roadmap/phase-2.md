# Phase 2 — Agent Harness

> **الحالة:** ⏳ التالي
> **الهدف:** بناء Harness موحد لكل موظف، يفصل دورة حياة وتنفيذ الوكيل عن `runner.py` وعن Orchestrator، مع عزل وصلاحيات وتتبع واستعادة.
> **القاعدة:** Behavior-Preserving أولاً. لا نغيّر السلوك في خطوة الاستخراج الأولى.

---

## 1. لماذا Phase 2 قبل Phase 3؟

لأن Orchestrator يحتاج واجهة تنفيذ موثوقة. لا يمكن بناء تخطيط وتوزيع فوق حلقة تنفيذ مخلوطة وغير قابلة للتتبع.

**المخرج:** `AgentHarness` يعمل لكل موظف (Seed أو Dynamic) بنفس الضمانات.

---

## 2. نطاق Phase 2

### 2.1 داخل النطاق

- استخراج Harness من `runner.py` دون كسر.
- Lifecycle states + `AgentRun` / `AgentStep`.
- ContextBuilder.
- ToolExecutor + PermissionEngine موحد.
- ApprovalGate.
- RetryPolicy.
- RecoveryManager.
- TraceRecorder.
- Evaluator بسيط.
- عزل Workspace لكل موظف.
- ربط الإعدادات (`max_concurrency`, `auto_recover`).
- منع حذف Audit مع المهمة.
- تقييد `http_check` وقرار `run_tests`.

### 2.2 خارج النطاق

- Planning Engine.
- Task Dispatcher.
- Dependencies.
- Workflow Engine.
- Memory/RAG.
- Model Router.
- Auth كامل.
- تغيير الواجهة بشكل كاسر.

---

## 3. حزم العمل

### 3.1 ??????? ??????? (S2)

| ID | ?????? | ?????? | ???????? | ?????? |
|---|---|---|---|---|
| **S2.1** | Workspace isolation | `safe_path(root, relative)` + `root=employee.workspace_path` | ??? `../`? absolute? other employee | ? ????? (`workspace.employee_root` + ????? root ??? ????? Workspace) |
| **S2.2** | PermissionEngine | ???? ???? ?????? + `PROTECTED_TOOLS` | ??? ??? approval/finish ??? ?? | ? ????? (`PermissionEngine` + ??? ?? ??????? ?`resolve_approval`) |
| **S2.3** | Audit retention | ????? ??? ??? ToolExecution/Activity | ??? ???? ?? ???? Audit | ? ????? (??? ?????? ?? ???? `ToolExecution/Activity/Message`) |
| **S2.4** | Settings wired | `max_concurrency` ????? Semaphore? `auto_recover` ???? | ????? ??????? ???? | ? ????? (`ConcurrencyLimiter` ???? ??????? ??? ??????? + ?????? `auto_recover`) |
| **S2.5** | `http_check` scope | ?????? ????? ?? token ????? | ??? `/api/audit` | ? ????? (????????? `/api/health` ??? ?????? 8000 ???? ???? ????? ?? `HTTP_CHECK_ALLOWED_PATHS`) |
| **S2.6** | `run_tests` policy | ??????/???/???? | `conftest.py` ???? ?? ????? ??? ???? | ? ????? ?????? (????? `run_tests_requires_approval` + `--noconftest` + ????? autoload plugins + ???? ????? + timeout 90s + ????? ???? root ??????? **?? ???? sandbox ???? ???**) |

> ???? S2.6 ????????: ????? ?????? ????? ????? (`run_tests_requires_approval`, ??????? false) + ????? pytest. ??? ???? ????? ???? **???** ?????? ?? sandbox/??? ?????.

### 3.2 استخراج Harness (H2)

| ID | الحزمة | المخرج | يعتمد على |
|---|---|---|---|
| **H2.1** | Harness facade | `AgentHarness.run(task_id, employee_id)` يغلّف السلوك الحالي | P1 Golden |
| **H2.2** | Lifecycle | `RunState` + انتقالات + `AgentRun` | H2.1 |
| **H2.3** | ContextBuilder | بناء سياق بميزانية وترتيب | H2.1 |
| **H2.4** | ToolExecutor | تنفيذ أداة + policy + trace | S2.1, S2.2 |
| **H2.5** | ApprovalGate | طلب/قرار/استئناف | H2.1 |
| **H2.6** | RetryPolicy | تصنيف + backoff + idempotency | H2.4 |
| **H2.7** | RecoveryManager | checkpoint + `auto_recover` | H2.2 |
| **H2.8** | TraceRecorder | `AgentRun`/`AgentStep` | H2.1 |
| **H2.9** | Evaluator | سياسات من البيانات بدل IDs | H2.8 |
| **H2.10** | Runner slim-down | Runner = scheduler فقط | H2.1–H2.9 |

---

## 4. الهيكل المقترح

```text
backend/app/agents/
  runner.py                 # scheduler + process supervisor
  harness/
    __init__.py
    contracts.py            # RunState, TaskContext, StepResult, Protocols
    runtime.py              # AgentHarness
    lifecycle.py            # state transitions
    context.py              # ContextBuilder
    tools.py                # ToolExecutor + ToolPolicy
    approval.py             # ApprovalGate
    retry.py                # RetryPolicy
    recovery.py             # RecoveryManager
    tracing.py              # TraceRecorder
    evaluation.py           # Evaluator
  prompts.py                # يبقى
  tooling.py                # يبقى كمصدر الصلاحيات
```

**قاعدة:** لا ننقل كل شيء مرة واحدة. كل ملف يُنشأ عندما يُنقل سلوكه، مع اختبار.

---

## 5. خطة النقل (Strangler)

### الخطوة 1 — Facade

- `AgentHarness.run` يستدعي `_agent_loop` الحالي داخلياً.
- `AgentRunner._run` يستدعي Harness.
- كل الاختبارات تبقى خضراء.
- لا تغيير DB/API.

### الخطوة 2 — Context

- نقل `_context_block` إلى `ContextBuilder`.
- إضافة ميزانية وترتيب.
- اختبارات وحدة بدون DB/Ollama.

### الخطوة 3 — Tools

- نقل `_execute_tool`/`_apply_tool` إلى `ToolExecutor`.
- تمرير `workspace_root`.
- توحيد `PermissionEngine`.

### الخطوة 4 — Approval

- نقل `_request_approval`, `resolve_approval`.
- إبقاء `pending_action` متوافقاً.
- اختبار approve/reject/requeue.

### الخطوة 5 — Retry/Recovery

- `RetryPolicy` للـ transient.
- `RecoveryManager` يقرأ `auto_recover`.
- اختبارات إعادة تشغيل.

### الخطوة 6 — Tracing/Evaluation

- `AgentRun`/`AgentStep`.
- `Evaluator` بسياسات.
- الواجهة تعرض الخطوات (اختياري في Phase 2، مطلوب في Phase 7).

### الخطوة 7 — Runner slim

- `AgentRunner` يحتفظ فقط بـ: `schedule`, `cancel`, `cancel_all`, semaphore.
- حذف الكود المنقول من `runner.py`.
- لا دوال ميتة.

---

## 6. نموذج البيانات المضاف

```text
agent_runs
  id, task_id, employee_id, trace_id, state,
  started_at, ended_at, model, steps_used, error

agent_steps
  id, run_id, step_no, model, prompt_chars,
  decision_json, tool, status, duration_ms, error, created_at
```

- إضافية، لا تغيّر `tasks`.
- `trace_id` يُمرر لكل `ToolExecution` (عمود جديد اختياري).
- `AgentStep` يسجل كل خطوة، وليس فقط الأدوات.

---

## 7. سياسات Phase 2

### 7.1 Retry

- `max_retries = 2` افتراضي.
- `transient` فقط: Ollama timeout/connection.
- `validation`: إصلاح JSON مرة واحدة.
- `policy`/`permanent`: لا retry.
- لا إعادة `write_file`/`delegate_task` الناجحين.

### 7.2 Recovery

- `running` عند البدء → `failed` بسبب واضح، إلا إذا وُجد checkpoint.
- `queued` → إعادة إدخال إذا `auto_recover=true`.
- لا نجاح وهمي.
- حدث `system.recovered` بتفاصيل.

### 7.3 Evaluation

- لا إغلاق بلا دليل (ملف/اختبار/تفويض).
- `acceptance` إن وُجد يُقيَّم.
- الأدوار الديناميكية لا تعتمد على IDs.
- قرار التقييم مسجّل.

### 7.4 Resource limits

- `max_concurrency` قابل للتغيير دون إعادة تشغيل.
- `max_steps` لكل مهمة.
- timeout للنموذج والأداة.
- لا تشغيل غير محدود.

---

## 8. الاختبارات المطلوبة

| النوع | أمثلة |
|---|---|
| Unit | Lifecycle transitions، RetryPolicy، ContextBuilder |
| Integration | Harness + SQLite + Fake Ollama |
| Contract | ToolExecutor policy، path isolation |
| Recovery | restart mid-task، queued requeue |
| Approval | approve/reject/requeue، pending_action |
| Security | path traversal، other employee، protected tools |
| Regression | 35 اختباراً الحالية |
| UI (اختياري) | عرض runs/steps |

**أداة مساعدة:** Fake Ollama adapter يرجع JSON محدداً حسب سيناريو، بدون شبكة.

---

## 9. بوابة الخروج

- [ ] `AgentHarness` موجود ويُستخدم من Runner.
- [ ] Runner لا يحتوي منطق أدوات/موافقات/context.
- [ ] كل موظف (Seed/Dynamic) يمر بنفس Harness.
- [ ] `AgentRun`/`AgentStep` يسجلان كل مهمة.
- [ ] Workspace معزول لكل موظف.
- [ ] PermissionEngine موحد و`PROTECTED_TOOLS` مطبقة.
- [ ] ApprovalGate يعمل ويستأنف.
- [ ] RetryPolicy مصنفة ومحدودة.
- [ ] RecoveryManager يحترم `auto_recover`.
- [ ] Evaluator لا يغلق بلا دليل.
- [ ] `max_concurrency` يعمل من الإعدادات.
- [ ] Audit لا يُحذف مع المهمة.
- [ ] `http_check` محدود.
- [ ] قرار `run_tests` موثق ومنفذ.
- [ ] 35+ اختباراً تمر.
- [ ] لا تغيير كاسر في API/DB.
- [ ] التوثيق محدّث.

---

## 10. المخاطر

| المخاطرة | التخفيف |
|---|---|
| كسر السلوك أثناء النقل | Golden tests + Facade |
| ازدواجية مؤقتة | حذف القديم بعد كل خطوة |
| تعقيد زائد | لا نضيف ميزات خارج النطاق |
| `run_tests` خطر أمني | قرار CEO + عزل/موافقة |
| بيانات التشغيل | نسخة احتياطية قبل migration |

---

## 11. المخرج

**بيئة تشغيل موحدة وقابلة للتوسع لكل وكيل، مع عزل وصلاحيات وتتبع واستعادة، وجاهزية لبناء Orchestrator فوقها.**
