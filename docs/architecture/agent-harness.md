# Agent Harness Engineering

> **Status:** Target design — Phase 2
> **القاعدة:** Harness يتحكم في **دورة حياة وتنفيذ وكيل واحد**. Orchestrator يدير **التعاون وتوزيع العمل بين الوكلاء**. Workflow Engine يفرض **خطوات العملية وشروطها**.
> هذه الوثيقة لا تعني أن Harness الحالي موجود؛ بل تصف التصميم المستهدف وكيف نصل إليه من `runner.py` الحالي.

---

## 1. لماذا Harness؟

اليوم كل موظف «يعمل» لأن `AgentRunner` يمرّره عبر حلقة موحدة، لكن هذه الحلقة مخلوطة مع التفويض والموافقات والاستعادة. النتيجة:

- أي موظف جديد يحصل على سلوك غير مضمون؛ بعض التحقق مكتوب بأسماء أدوار Seed.
- لا توجد حالة تشغيل (Run) قابلة للتتبع أو الاستئناف.
- لا يمكن اختبار دورة حياة وكيل بمعزل عن قاعدة البيانات والـ API.
- لا يمكن إضافة Memory أو Evaluation أو Model Routing دون تضخيم `runner.py`.

**Harness** هو العقد الموحد الذي يضمن أن أي موظف — قديم أو جديد — يحصل تلقائياً على:

| القدرة | الوصف |
|---|---|
| Runtime | تشغيل آمن داخل حدود الموارد |
| Lifecycle | إنشاء، تشغيل، إيقاف مؤقت، استئناف، إلغاء، استعادة |
| Prompt & Role | تعليمات الدور والمسؤوليات والسياق |
| Context | سياق المهمة والمشروع والمهام ذات الصلة |
| Memory | قراءة/كتابة ذاكرة الوكيل والمشروع (تدريجياً) |
| Tools | أدوات مسجلة ومصرح بها فقط |
| Permissions | تحقق فعلي قبل كل استدعاء |
| Approval Gate | توقف حقيقي بانتظار CEO |
| Retry / Recovery | إعادة محاولة محدودة واستعادة حالة |
| Tracing | سجل خطوات قابل للمراجعة |
| Evaluation | تحقق من النتيجة قبل اعتبارها نجاحاً |

---

## 2. الحدود (Boundaries)

```mermaid
flowchart LR
  ORCH[Orchestrator] -->|مهمة + سياق + معايير قبول| H[Agent Harness]
  H -->|نتيجة موثقة| ORCH
  H -->|أداة مسموحة| T[Tools]
  H -->|طلب نموذج| O[Ollama]
  H -->|ذاكرة| M[Memory]
  H -->|أحداث| E[Event Bus]
  H -->|تحقق| V[Evaluator]
  WF[Workflow Engine] -->|خطوة معرّفة| ORCH
  ORCH -->|تحديث خطوة| WF
```

| السؤال | يملكه |
|---|---|
| من يعمل؟ | Orchestrator |
| ماذا يعمل؟ | Orchestrator + Workflow |
| كيف ينفّذ بأمان؟ | **Harness** |
| هل النتيجة مقبولة؟ | Evaluator داخل Harness، وقرار نهائي من Orchestrator/QA |
| هل العملية اكتملت؟ | Workflow Engine |

**Harness لا يقرر:**

- أي موظف يصلح للمهمة.
- ترتيب المهام بين الفريق.
- متى تُنشأ مهمة جديدة لزميل.
- سياسة الشركة أو أولوياتها.

هذه قرارات Orchestrator / Company.

---

## 3. دورة حياة الوكيل (Lifecycle)

```mermaid
stateDiagram-v2
  [*] --> Created
  Created --> Queued: task assigned
  Queued --> Running: scheduler admits
  Running --> Thinking: step start
  Thinking --> ToolRunning: tool selected
  ToolRunning --> Thinking: tool result
  Thinking --> AwaitingApproval: request_approval
  AwaitingApproval --> Queued: approved + parent requeued
  AwaitingApproval --> Failed: rejected
  Thinking --> Evaluating: finish_task
  Evaluating --> Completed: accepted
  Evaluating --> Thinking: rejected (fix and continue)
  Thinking --> Failed: error / budget exhausted
  Running --> Paused: CEO pause
  Paused --> Running: CEO resume
  Running --> Cancelled: CEO cancel
  Running --> Recovered: server restart
  Recovered --> Failed: orphan running
  Queued --> Requeued: server restart
  Requeued --> Running: scheduler admits
  Completed --> [*]
  Failed --> [*]
  Cancelled --> [*]
```

**قواعد أساسية:**

- لا انتقال من `Queued` إلى `Running` إلا بعد تحقق: الموظف موجود، نشط، غير مؤرشف، له نموذج، والمهمة `queued`.
- `AwaitingApproval` ليست فشلاً؛ هي حالة انتظار قابلة للاستئناف.
- `Paused` لا تغيّر حالة المهمة إلى فشل؛ تحافظ على الاستئناف.
- `Recovered` يجب أن تكون قراراً صريحاً: إما `failed` بسبب انقطاع، أو `queued` لإعادة المحاولة، وليس نجاحاً وهمياً.
- كل انتقال يُسجَّل بحدث ووقت وسبب.

**ملاحظة على الحالة الحالية:** لا يوجد كيان `AgentRun`. الحالة موزعة بين `Task.status` و`Employee.status` و`Employee.current_task_id`. هذا يعمل، لكنه لا يسمح بتتبع محاولات متعددة أو استئناف دقيق.

---

## 4. الواجهات المستهدفة (Target Interfaces)

> الكود التالي **تصميمي**، وليس موجوداً بعد. الهدف توضيح العقد قبل التنفيذ.

```python
# app/agents/harness/contracts.py

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Protocol


class RunState(str, Enum):
    CREATED = "created"
    QUEUED = "queued"
    RUNNING = "running"
    THINKING = "thinking"
    TOOL_RUNNING = "tool_running"
    AWAITING_APPROVAL = "awaiting_approval"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(frozen=True)
class HarnessLimits:
    max_steps: int = 7
    max_tool_seconds: int = 90
    max_model_seconds: int = 240
    max_context_chars: int = 7_000
    max_retries: int = 2


@dataclass(frozen=True)
class TaskContext:
    task_id: str
    employee_id: str
    run_id: str
    trace_id: str
    project_id: str | None = None
    parent_task_id: str | None = None
    acceptance: str = ""
    relevant_tasks: list[dict[str, Any]] = field(default_factory=list)
    messages: list[dict[str, Any]] = field(default_factory=list)
    memories: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class StepDecision:
    thought: str
    tool: str
    args: dict[str, Any]
    say: str = ""


@dataclass(frozen=True)
class StepResult:
    text: str
    status: str  # ok | error | blocked | pending_approval
    approval_task_id: str | None = None
    finished: bool = False
    final: dict[str, Any] = field(default_factory=dict)


class ModelClient(Protocol):
    async def chat(self, *, model: str, messages: list[dict[str, str]], **options: Any) -> str: ...


class ToolExecutor(Protocol):
    async def execute(self, tool: str, args: dict[str, Any], ctx: TaskContext) -> StepResult: ...


class PermissionPolicy(Protocol):
    def allowed_tools(self, employee_id: str) -> set[str]: ...


class TraceRecorder(Protocol):
    async def record(self, ctx: TaskContext, event: str, data: dict[str, Any]) -> None: ...


class Evaluator(Protocol):
    def evaluate(self, ctx: TaskContext, final: dict[str, Any], evidence: list[str]) -> tuple[bool, str]: ...
```

```python
# app/agents/harness/runtime.py

class AgentHarness:
    """Runs exactly one agent task. Owns the execution loop, not the team."""

    def __init__(
        self,
        *,
        models: ModelClient,
        tools: ToolExecutor,
        permissions: PermissionPolicy,
        prompts: PromptBuilder,
        context: ContextBuilder,
        memory: MemoryAdapter,
        tracer: TraceRecorder,
        evaluator: Evaluator,
        approvals: ApprovalGate,
        recovery: RecoveryManager,
        events: EventPublisher,
        limits: HarnessLimits,
    ) -> None: ...

    async def run(self, task_id: str, employee_id: str) -> RunResult:
        """Create run → loop → evaluate → complete/fail/await approval."""
        ...
```

**قاعدة:** لا يعرف `AgentHarness` كيف تُختار المهمة أو من ينفّذها. يستقبل `task_id` و`employee_id` فقط.

---

## 5. حلقة التنفيذ (Execution Loop)

كل خطوة تمر بالمراحل التالية بالترتيب. لا يُسمح بتخطي أي منها:

1. **Load & Validate** — تحميل المهمة والموظف، والتحقق من `queued`، `online`، `model`، `archived`.
2. **Start Run** — إنشاء `run_id` و`trace_id`، تسجيل بدء التشغيل، تغيير الحالة إلى `running`.
3. **Build Context** — جمع المهمة، المهام ذات الصلة، الرسائل، نتائج الأدوات، الذاكرة المسموحة، وملفات Workspace.
4. **Build Prompt** — System prompt (الدور + الصلاحيات + المهارات) + User prompt (المهمة + السياق + نتائج الأدوات).
5. **Call Model** — استدعاء Ollama مع JSON mode، timeout، وإعادة محاولة إصلاح JSON محدودة.
6. **Parse Decision** — استخراج `action.tool` و`args` والتحقق من الشكل.
7. **Policy Check** — التحقق من أن الأداة مصرح بها **الآن**، ومن أن الوسائط لا تخرق العزل.
8. **Execute Tool** — تنفيذ أداة واحدة، تسجيل `ToolExecution`، وتحديث الحالة البصرية.
9. **Record & Publish** — تسجيل الخطوة والنتيجة والحدث، ثم تحديث `Task.steps`.
10. **Decide** — إذا `finish_task`: تقييم؛ إذا `request_approval`: توقف؛ إذا خطأ: retry أو فشل؛ وإلا: الخطوة التالية.

**حدود صارمة:**

- خطوة واحدة = أداة واحدة (أو `finish_task`) — لا تنفيذ متعدد في نفس الدور.
- `max_steps` من الإعدادات، مع حد أقصى 20.
- عند استنفاد الميزانية: `_salvage` الحالي يسمح بالإغلاق فقط إذا وُجد دليل فعلي (ملف مكتوب، اختبار ناجح، تفويض حقيقي). هذا السلوك يجب الحفاظ عليه.

---

## 6. Tool Registry ومحرك الصلاحيات

### 6.1 Tool Registry

المصدر الحالي: `app/agents/tooling.py::TOOL_CATALOG`.

الأدوات الحالية:

| الأداة | النوع | المخاطر | تتطلب موافقة؟ |
|---|---|---|---|
| `read_file` | قراءة | منخفضة | لا |
| `list_files` | قراءة | منخفضة | لا |
| `write_file` | كتابة | متوسطة | حسب السياسة / المسار |
| `run_tests` | تنفيذ pytest | متوسطة | لا (أمر ثابت) |
| `http_check` | شبكة محلية | متوسطة | لا (localhost فقط) |
| `delegate_task` | تنسيق | متوسطة | لا (للمدير) |
| `send_message` | تواصل | منخفضة | لا |
| `request_approval` | بوابة | — | — |
| `finish_task` | إغلاق | — | — |

**قاعدة Phase 2:** لا تُضاف أداة جديدة دون:

1. تعريف في `TOOL_CATALOG`.
2. سياسة مخاطر (`risk`: low/medium/high/critical).
3. اختبار عزل (path/network/args).
4. تسجيل في `ToolExecution`.
5. توثيق في هذه الوثيقة.

### 6.2 Permission Engine

الترتيب الحالي في `tools_for_employee`:

1. ابدأ من `ALLOWED_TOOLS` للدور Seed إن وُجد.
2. طبّق صفوف `EmployeePermission` (allow/deny).
3. إن لم توجد صفوف ولا أدوات، استنتج من الدور (`derive_capabilities`).
4. أضف `delegate_task` و`send_message` للمدير.
5. أضف `finish_task` دائماً.
6. اطرح `denied`.
7. أعد فقط أدوات معروفة في `TOOL_CATALOG`.

**ما يجب إصلاحه في Phase 2:**

- `PROTECTED_TOOLS` معرّفة لكن غير مستخدمة؛ يجب منع منح `request_approval` أو `finish_task` عبر صفوف عادية.
- `PermissionManager` موجود لكنه غير موصول؛ يجب أن يصبح هو المسار الوحيد للتحقق.
- الصلاحيات يجب أن تكون **سياقية**: `(employee, project, tool, action, risk)` وليس `(employee, tool)` فقط.
- `write_file` يجب أن يتحقق من مسار الموظف/المشروع، وليس فقط من جذر Workspace العام.

### 6.3 عزل Workspace

**الحالة الحالية (⚠️ Risk):**

- `EmployeeFactory` ينشئ `backend/workspace/employees/<id>/{input,output,working,reports,logs}` ويخزّن `employee.workspace_path`.
- لكن `app/tools/workspace.py::safe_path` يحل المسارات ضد `WORKSPACE_DIR` العام، وليس ضد `employee.workspace_path`.
- النتيجة: الموظف يستطيع القراءة/الكتابة في Workspace المشترك، وليس فقط مجلده.

**المطلوب في Phase 2:**

- تمرير `workspace_root` الخاص بالموظف/المشروع إلى `ToolExecutor`.
- منع الوصول إلى `employees/<other>`.
- إبقاء `backend/workspace` كجذر أعلى فقط، مع `safe_path(root, relative)`.
- اختبارات: `../`, absolute path, symlink, other employee dir, blocked suffix.

---

## 7. Context & Prompt Management

### 7.1 الوضع الحالي

`runner._context_block` يجمع:

- آخر 12 مهمة ذات صلة (parent/children/created/assigned).
- آخر 8 رسائل.
- آخر 10 ToolExecution.
- طلبات الموافقة المعلقة.
- العمليات المعتمدة.
- قائمة ملفات Workspace.

ثم يقتطع الناتج إلى 7000 حرف.

`build_system_prompt` يضيف:

- الدور من `ROLE_PROMPTS` أو `system_prompt`.
- الهوية، القسم، الصفة، المسؤوليات.
- النموذج.
- الأدوات المسموحة.
- المهارات (Markdown).
- Tool spec + قواعد صارمة.

### 7.2 المطلوب

- `ContextBuilder` مستقل، قابل للاختبار بدون Ollama.
- ميزانية سياق (chars/tokens) واضحة لكل قسم، وليس اقتطاعاً عشوائياً.
- ترتيب الأولوية: (1) المهمة الحالية، (2) معايير القبول، (3) نتائج الأدوات الحالية، (4) المهام الأم/الفرعية، (5) الذاكرة، (6) الملفات، (7) الرسائل.
- فصل **التعليمات** (System) عن **البيانات** (Context/User) لمنع Prompt Injection.
- عدم حقن محتوى ملفات غير موثوق كتعليمات؛ يجب تعليم النموذج أن محتوى الملفات بيانات، لا أوامر.
- تسجيل حجم السياق وسببه في `AgentStep` للمراجعة.

---

## 8. Approval Gate

### 8.1 الحالة الحالية

- أداة `request_approval` تنشئ مهمة `awaiting_approval` مع `pending_action` (tool + args).
- `AgentRunner.resolve_approval` ينفّذ الإجراء المخزن عند الموافقة، ثم يعيد المهمة الأصلية إلى `queued`.
- الرفض يفشل الطلب والمهمة الأصلية.
- الواجهة تعرض صندوق موافقات حقيقي.

### 8.2 المطلوب

- فصل `ApprovalGate` عن Runner.
- سياسة موافقة قابلة للتهيئة:

| العملية | التصرف |
|---|---|
| تخطيط وتقسيم المهام | تلقائي |
| تعيين الموظفين وفق الصلاحيات | تلقائي |
| تنفيذ مهام مسموحة | تلقائي |
| اختبارات وتحقق | تلقائي |
| إعادة محاولة محدودة | تلقائي |
| تعديل أهداف الشركة | **موافقة CEO** |
| حذف بيانات أو مشاريع | **موافقة CEO** |
| تغيير الصلاحيات | **موافقة CEO** |
| وصول خارج Workspace | **ممنوع** |
| نشر أو عملية حساسة | **موافقة مسبقة** |

- دعم `risk` و`requires_approval` في تعريف الأداة، وليس فقط طلباً من النموذج.
- منع «الموافقة على كل شيء» كخيار افتراضي.
- تسجيل من وافق ومتى وعلى أي إصدار من الإجراء.

---

## 9. Retry & Recovery

### 9.1 Retry

**الحالي:**

- إصلاح JSON مرة واحدة في `_call_model` (محاولة ثانية بدرجة حرارة 0.1).
- `retry_task` يدوي من الواجهة للمهام `failed`/`cancelled`.
- لا توجد إعادة محاولة تلقائية لأخطاء الأدوات أو الشبكة.

**المطلوب:**

- `RetryPolicy` بحد أقصى (افتراضي 2) مع backoff.
- تصنيف الأخطاء: `transient` (Ollama timeout/connection)، `validation` (JSON/arguments)، `policy` (blocked)، `permanent` (missing file/model).
- لا إعادة محاولة للأخطاء الدائمة.
- Idempotency: لا تكرر `write_file` أو `delegate_task` إذا نجحا بالفعل.
- تسجيل كل محاولة في `AgentStep` مع السبب.

### 9.2 Recovery

**الحالي:**

- عند بدء التشغيل: `running` → `failed`، `queued` → `queued` ويعاد إدخالها الطابور.
- `auto_recover` موجود في الإعدادات لكنه غير مستخدم.

**المطلوب:**

- `RecoveryManager` يقرأ `auto_recover`.
- إن كانت المهمة `running` ولها checkpoint حديث: استئناف من آخر خطوة آمنة.
- إن لم يوجد checkpoint: فشل واضح مع سبب، لا نجاح وهمي.
- عدم إعادة تنفيذ أدوات non-idempotent تلقائياً.
- حدث `system.recovered` يحمل تفاصيل كل مهمة.

---

## 10. Tracing & Evaluation

### 10.1 Tracing

**الحالي:**

- `Activity` لكل حدث.
- `ToolExecution` لكل أداة.
- لا `run_id`، لا `trace_id`، لا ربط خطوة-نتيجة.

**المطلوب:**

- `AgentRun` (محاولة تشغيل) و`AgentStep` (خطوة).
- حقول: `run_id`, `trace_id`, `step_no`, `model`, `prompt_chars`, `decision`, `tool`, `status`, `duration_ms`, `error`.
- ربط `ToolExecution` بـ `run_id`/`step_id`.
- واجهة «Agent Control Center» تعرض الخطوات.

### 10.2 Evaluation

**الحالي:**

- `_validate_finish` يفرض قواعد حسب دور Seed:
  - `ceo-assistant`/`cto`: يجب `delegate_task`.
  - `developer`: يجب `write_file`.
  - `qa-engineer`: يجب `run_tests`/`http_check`/`read_file`.
  - الأدوار الديناميكية: قواعد عامة.
- `_salvage` يغلق فقط عند وجود دليل.

**المطلوب:**

- `Evaluator` بسياسات من البيانات، وليس `if employee.id == ...`.
- التحقق من `acceptance` إن وُجد (يدوياً أو عبر LLM محلي).
- فصل «اكتمل التنفيذ» عن «قُبلت النتيجة».
- عدم اعتبار استجابة LLM دليلاً.
- تسجيل قرار التقييم وسببه.

---

## 11. العزل والموارد (Isolation & Quotas)

| المورد | الحالي | المستهدف |
|---|---|---|
| التزامن | Semaphore(2) عند الإنشاء | يتغير من الإعدادات دون إعادة تشغيل، وعدّال لكل موظف |
| الخطوات | `max_steps` من الإعدادات | حد لكل مهمة + حد لكل موظف |
| زمن النموذج | 240s | حد لكل خطوة + إلغاء |
| زمن الأداة | 90s لـ pytest | حد لكل أداة |
| حجم الملف | 200KB | حد لكل ملف + حد لكل مهمة |
| مساحة العمل | جذر عام | جذر لكل موظف/مشروع |
| الشبكة | localhost فقط | allowlist صريح |
| Shell | ممنوع | ممنوع |

**ملاحظة:** `max_concurrency` في الإعدادات لا يؤثر حالياً على `Semaphore` بعد بدء التشغيل. يجب إصلاح ذلك في Phase 2.

---

## 12. خريطة الحالي → المستهدف

| قدرة Harness | الموقع الحالي | الحالة | المرحلة |
|---|---|---|---|
| Runtime | `runner._run` | 🟡 Partial | 2 |
| Lifecycle | `Task.status` + `Employee.status` | 🟡 Partial | 2 |
| Prompt Manager | `prompts.py` | ✅ Implemented | — |
| Context Manager | `runner._context_block` | 🟡 Partial | 2 |
| Memory Adapter | لا يوجد | ❌ Missing | 4 |
| Tool Registry | `tooling.TOOL_CATALOG` | ✅ Implemented | — |
| Permission Engine | `tooling.tools_for_employee` | 🟡 Partial | 2 |
| Execution Loop | `runner._agent_loop` | ✅ Implemented | 2 (نقل) |
| Approval Gate | `runner._request_approval` | ✅ Implemented | 2 (نقل) |
| Retry Manager | JSON repair + يدوي | 🟡 Partial | 2 |
| Recovery Manager | `Company._recover_tasks` | 🟡 Partial | 2 |
| Tracing | `Activity` + `ToolExecution` | 🟡 Partial | 2 |
| Evaluation | `_validate_finish` | 🟡 Partial | 2 |
| Isolation | `workspace.safe_path` | ⚠️ Risk | 2 |

---

## 13. حزم العمل في Phase 2

| ID | الحزمة | المخرج | الاختبار |
|---|---|---|---|
| H2.1 | Harness facade | `AgentHarness` يغلّف السلوك الحالي | نفس نتائج 35 اختباراً |
| H2.2 | Context builder | `ContextBuilder` مستقل | اختبارات ميزانية وترتيب |
| H2.3 | Tool executor + policy | `ToolExecutor` + `PermissionEngine` | منع أدوات، عزل مسارات |
| H2.4 | Approval gate | `ApprovalGate` + سياسة | موافقة/رفض/إعادة طابور |
| H2.5 | Retry manager | `RetryPolicy` + backoff | transient vs permanent |
| H2.6 | Recovery manager | checkpoint + `auto_recover` | إعادة تشغيل |
| H2.7 | Tracing | `AgentRun`/`AgentStep` | trace كامل لمهمة |
| H2.8 | Evaluation | سياسات من البيانات | رفض إغلاق بلا دليل |

---

## 14. معايير قبول Harness

- [ ] أي موظف جديد (Dynamic) يحصل على نفس دورة الحياة والحماية دون تعديل كود.
- [ ] كل خطوة وكيل قابلة للتتبع عبر `run_id` و`trace_id`.
- [ ] كل أداة تُنفَّذ عبر محرك صلاحيات، وليس عبر شرط نصي.
- [ ] لا يمكن الوصول إلى Workspace موظف آخر.
- [ ] الموافقة توقف التنفيذ فعلياً وتستأنفه دون تكرار العمل المنجز.
- [ ] إعادة تشغيل الخادم لا تنتج نجاحاً وهمياً.
- [ ] `max_concurrency` و`max_steps` و`auto_recover` تعمل من الإعدادات.
- [ ] لا توجد شروط مكتوبة بأسماء أدوار Seed في مسار التنفيذ العام.
- [ ] 35 اختباراً الحالية + اختبارات Harness الجديدة تمر.
- [ ] الواجهة تعرض خطوات الوكيل الحقيقية.

---

## 15. خارج نطاق Harness

- اختيار الموظف المناسب.
- إنشاء خطة متعددة المهام.
- إدارة الاعتماديات بين المهام.
- تجميع نتائج الفريق.
- تعريف Workflow متعدد المراحل.
- سياسات الشركة العامة (Company Memory).

هذه مسؤوليات Orchestrator / Workflow / Memory.
