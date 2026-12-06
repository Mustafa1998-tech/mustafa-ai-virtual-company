# System Context — Mustafa AI Virtual Company

> **الغرض:** تحديد من يتفاعل مع النظام، وأين تبدأ الحدود وأين تنتهي، وما هي التدفقات الرئيسية. هذه الوثيقة لا تصف تفاصيل الكود، بل تصف النظام كصندوق واحد في بيئته.

---

## 1. الفاعلون (Actors)

| الفاعل | النوع | العلاقة بالنظام |
|---|---|---|
| **CEO / Mustafa** | إنسان | يحدد الأهداف، يوافق على القرارات الحساسة، يراقب النتائج |
| **AI Employee** | وكيل | ينفّذ مهمة داخل Harness، يستخدم أدوات مسموحة، ينتج نتيجة موثقة |
| **Manager Agent** | وكيل | يخطط ويوزّع المهام على فريقه ضمن صلاحياته |
| **Orchestrator** | مكوّن داخلي | يحوّل الأهداف إلى خطط ومهام ويدير الاعتماديات والتجميع |
| **Workflow Engine** | مكوّن داخلي | يفرض خطوات العملية وشروطها وبوابات الموافقة |
| **Ollama** | خدمة محلية | يوفّر النماذج اللغوية والـ Embeddings محلياً |
| **SQLite** | تخزين محلي | الحالة، المهام، الأحداث، الذاكرة، التدقيق |
| **Workspace** | نظام ملفات محلي | ملفات العمل المعزولة لكل موظف/مشروع |
| **Browser** | واجهة | 3D Office ولوحات الإدارة، تتصل عبر REST + WebSocket |

---

## 2. سياق النظام

```mermaid
flowchart TB
  CEO[CEO / Mustafa]

  subgraph Company["Mustafa AI Virtual Company (localhost)"]
    UI[3D Office + Executive Dashboard]
    API[FastAPI API + WebSocket]
    ORCH[Multi-Agent Orchestrator]
    WF[Workflow Engine]
    HARNESS[Agent Harness]
    MEM[Memory & Knowledge]
    GOV[Security & Governance]
    BUS[Event Bus + Outbox]
    DB[(SQLite)]
    FS[Workspace Filesystem]
  end

  OLLAMA[Ollama Local Runtime]
  OS[Windows 11 / Local Filesystem]

  CEO -->|أهداف، أولويات، موافقات| UI
  UI <-->|REST + WebSocket| API
  API --> ORCH
  API --> WF
  ORCH --> HARNESS
  WF --> ORCH
  HARNESS --> OLLAMA
  HARNESS --> FS
  HARNESS --> MEM
  HARNESS --> GOV
  ORCH --> DB
  WF --> DB
  MEM --> DB
  GOV --> DB
  HARNESS --> BUS
  BUS --> DB
  BUS -->|تحديث حي| UI
  FS --> OS
  OLLAMA --> OS
```

> في الحالة الحالية، `ORCH`, `WF`, `MEM`, `GOV` ليست مكونات منفصلة بعد؛ بعض مسؤولياتها موجودة داخل `AgentRunner` و`Company`. الشكل أعلاه هو **الهدف**، وليس وصفاً كاملاً للحالة الراهنة.

---

## 3. حدود الثقة (Trust Boundaries)

| الحد | الداخل | الخارج | القاعدة |
|---|---|---|---|
| **Browser ↔ API** | واجهة المستخدم | FastAPI | محلي فقط، لكن لا توجد مصادقة بعد (⚠️ Risk) |
| **API ↔ Domain** | Routes | Company / Orchestrator | التحقق من المدخلات في Pydantic، والقرار في الخدمات |
| **Harness ↔ Tools** | حلقة الوكيل | أدوات الملفات/الاختبارات | allowlist + مسار معزول + لا Shell حر |
| **Harness ↔ Ollama** | طلب نموذج | خدمة محلية | لا مفاتيح، لا شبكة خارجية |
| **Domain ↔ SQLite** | خدمات | قاعدة البيانات | SQLAlchemy، معاملات، لا وصول مباشر من الواجهة |
| **Agent ↔ Workspace** | وكيل | ملفات | `safe_path`، حدود حجم، منع المسارات المطلقة و`..` |
| **Agent ↔ Network** | وكيل | خدمات | `http_check` محلي فقط (ports 8000/5173) |

**نقطة حرجة:** حالياً لا توجد مصادقة على `/api` أو الواجهة. أي عملية محلية تستطيع استدعاء `POST /api/tasks` أو تغيير الصلاحيات. هذا مقبول في مرحلة تطوير معزولة، لكنه **ليس مقبولاً** قبل تشغيل الشركة يومياً. راجع [`security-governance.md`](security-governance.md).

---

## 4. التدفقات الرئيسية

### 4.1 تدفق الهدف (Goal → Result)

```mermaid
sequenceDiagram
  participant CEO
  participant UI as 3D Office / Dashboard
  participant API as FastAPI
  participant ORCH as Orchestrator
  participant H as Agent Harness
  participant O as Ollama
  participant T as Tools / Workspace
  participant DB as SQLite
  participant WF as Workflow Engine

  CEO->>UI: هدف + معايير قبول
  UI->>API: POST /api/tasks (أو /api/goals لاحقاً)
  API->>ORCH: create goal / mission
  ORCH->>O: توليد خطة منظمة
  O-->>ORCH: خطة (خطوات، اعتماديات، مسندون مقترحون)
  ORCH->>DB: حفظ Plan + PlanStep
  ORCH->>CEO: طلب موافقة على الخطة (إن لزم)
  CEO-->>ORCH: موافقة
  ORCH->>WF: بدء Workflow (إن كانت العملية متعددة المراحل)
  WF->>ORCH: الخطوة التالية جاهزة
  ORCH->>H: تنفيذ خطوة لموظف محدد
  H->>O: تفكير + اختيار أداة
  H->>T: تنفيذ أداة
  T-->>H: نتيجة حقيقية
  H->>DB: ToolExecution + Activity
  H-->>ORCH: نتيجة الخطوة
  ORCH->>WF: تحديث الحالة
  WF-->>ORCH: اكتملت العملية
  ORCH->>DB: تجميع النتيجة
  ORCH-->>UI: تقرير تنفيذي
  UI-->>CEO: عرض النتيجة والأدلة
```

### 4.2 تدفق الموافقة (Approval)

```mermaid
sequenceDiagram
  participant H as Agent Harness
  participant DB as SQLite
  participant UI as Approval Inbox
  participant CEO
  participant T as Tool

  H->>DB: Task(status=awaiting_approval, pending_action)
  H-->>UI: agent.approval_requested
  UI-->>CEO: طلب موافقة
  CEO->>UI: موافقة / رفض
  UI->>DB: POST /api/tasks/{id}/approve
  alt موافقة
    DB->>T: تنفيذ الإجراء المخزن
    T-->>DB: نتيجة
    DB->>DB: إعادة المهمة الأصلية إلى queued
  else رفض
    DB->>DB: فشل الطلب والمهمة الأصلية
  end
```

### 4.3 تدفق الحدث (Event → UI)

```mermaid
flowchart LR
  A[Domain Action] --> TX[(SQLite Transaction)]
  TX --> OUT[Event Outbox]
  OUT --> BUS[In-process Bus]
  BUS --> WS[WebSocket Hub]
  WS --> UI[3D Office / Dashboard]
  OUT --> STORE[(Event Store)]
  STORE --> REPLAY[Replay / Rebuild]
```

> الحالة الحالية تنفّذ `Activity` + `bus.publish` مباشرة، بدون Outbox ولا Event Store دائم. راجع [`event-driven-architecture.md`](event-driven-architecture.md).

---

## 5. التبعيات الخارجية

| التبعية | النوع | إلزامية؟ | ملاحظات |
|---|---|---|---|
| Ollama | خدمة محلية | نعم للتنفيذ الفعلي | الاكتشاف الحي للنماذج؛ لا افتراض بوجود نموذج |
| Python 3.13+ | Runtime | نعم | FastAPI + SQLAlchemy + httpx |
| Node.js 20+ | Build/Dev | نعم للواجهة | Vite + TypeScript + Three.js |
| Windows 11 | نظام التشغيل | نعم (Windows-first) | يعمل على Linux نظرياً لكن غير مستهدف |
| Git | تطوير | لا | إدارة الإصدارات |
| GitHub Actions | CI | لا (اختياري) | مجاني ضمن الحدود، والاختبارات تعمل محلياً |

**لا تبعيات سحابية إلزامية. لا مفاتيح API. لا قاعدة بيانات خارجية.**

---

## 6. القيود المعمارية

1. **عملية واحدة (Single Process)** — FastAPI + الوكلاء في نفس العملية. لا Workers منفصلة في هذه المرحلة.
2. **SQLite** — كتابة متزامنة محدودة؛ يجب أن تبقى المعاملات قصيرة.
3. **Ollama محلي** — زمن الاستجابة قد يكون ثوانٍ إلى دقائق؛ يجب أن يدعم النظام الإلغاء والإيقاف.
4. **موارد الجهاز** — لا تشغيل عدد غير محدود من الوكلاء؛ `AGENT_MAX_CONCURRENCY` افتراضياً 2.
5. **بيانات محلية حساسة** — لا إرسال أي محتوى إلى الخارج.
6. **Windows-first** — المسارات والأوامر والخدمات يجب أن تعمل على Windows.

---

## 7. خارج نطاق هذه الوثيقة

- تفاصيل تصميم الواجهة البصرية (انظر [`../design-specification.md`](../design-specification.md)).
- تفاصيل كل API (موثقة في `/docs` عند تشغيل FastAPI).
- خطة التنفيذ الزمنية (انظر [`../roadmap/master-roadmap.md`](../roadmap/master-roadmap.md)).
- تفاصيل قاعدة البيانات (انظر [`data-architecture.md`](data-architecture.md)).
