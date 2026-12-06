# Mustafa AI Virtual Company — Architecture Overview

> **Status:** Phase 0 — Architecture Baseline
> **Baseline commit:** `c44fc26`
> **Runtime tested:** 35 backend tests passing (`pytest -q`), frontend build passing, local Ollama.
> **Scope:** وثيقة مرجعية ملزمة لأي تطوير لاحق. تصف الحالة الحالية والهدف المعماري، وتفصل بين ما هو موجود فعلاً وما هو مطلوب.

---

## 1. الغرض والنطاق

هذا المشروع ليس Chatbot، وليس عرضاً تجريبياً لعدة وكلاء (Multi-Agent Demo). الهدف هو **منصة تشغيل وإدارة شركة افتراضية واحدة** تعمل محلياً على Windows، وتدير أهدافاً ومشاريع ومهام عبر وكلاء ذكاء اصطناعي، مع بقاء القرارات الحساسة بيد المدير التنفيذي (CEO).

النظام المستهدف:

| البعد | القرار |
|---|---|
| نوع النظام | Single Virtual Company |
| مستوى الاستقلالية | Semi-Autonomous |
| المعمارية | Modular Monolith (وليس Microservices) |
| AI Runtime | Ollama محلي فقط |
| تنفيذ الوكيل | Harness موحد لكل موظف |
| تعاون الوكلاء | Hierarchical Orchestration |
| الذاكرة | Multi-Level Memory |
| العمليات | Event-Driven + Persistent Workflows |
| الحوكمة | Human-in-the-Loop |
| الواجهة | 3D Office + Executive Dashboard |
| النشر | Windows Localhost |
| الترخيص | Free / Open Source |

---

## 2. المبادئ الملزمة

1. **Local First** — كل النماذج والبيانات والتنفيذ محلي. لا Cloud AI ولا API مدفوع.
2. **No Fake Activity** — لا حركة في المكتب ولا «إنجاز» ولا نسبة نجاح إلا من حدث أو سجل حقيقي في قاعدة البيانات.
3. **Dynamic Organization** — لا قوائم موظفين أو أدوار ثابتة في الكود. التوظيف والصلاحيات والمهارات تُدار من البيانات.
4. **Permission by Design** — كل أداة وكل عملية تمر عبر محرك صلاحيات، وليست مجرد تعليمات في الـ Prompt.
5. **Evidence-Based Completion** — لا تُغلق مهمة بنجاح دون دليل تنفيذ أو تحقق قابل للمراجعة.
6. **Modular Architecture** — نفصل المسؤوليات داخل Monolith، ولا نضيف بنية تحتية موزعة قبل إثبات الحاجة.
7. **Strangler, not Rewrite** — نطوّر المشروع القائم تدريجياً، ولا نعيد كتابته من الصفر.

---

## 3. نظرة على النظام الحالي

النظام الحالي مكوّن من أربع طبقات فعلية:

```mermaid
flowchart LR
  CEO[CEO / Mustafa] --> UI[3D Office + Management Screens]
  UI -->|REST /api| API[FastAPI]
  UI <-->|WebSocket /api/ws| WS[WebSocket Hub]
  API --> Company[Company Service]
  Company --> Runner[AgentRunner]
  Runner --> Ollama[Ollama Local]
  Runner --> Tools[Workspace Tools]
  Runner --> DB[(SQLite)]
  Tools --> FS[backend/workspace]
  Company --> Bus[In-process Event Bus]
  Bus --> WS
  Runner --> Bus
  Company --> DB
```

**ما هو موجود فعلاً:**

- مكتب ثلاثي الأبعاد حقيقي (Three.js) مرتبط بأحداث التنفيذ.
- 4 موظفين Seed + توظيف ديناميكي عبر الواجهة.
- تنفيذ وكلاء فعلي عبر Ollama مع أدوات مقيدة ومساحة عمل معزولة.
- مهام هرمية عبر `parent_task_id`، وتفويض حقيقي عبر `delegate_task`.
- صلاحيات لكل موظف (`EmployeePermission`) ومهارات Markdown (`Skill` / `EmployeeSkill`).
- موافقات حقيقية (`awaiting_approval` + `pending_action`) تُنفَّذ بعد قرار CEO.
- اجتماعات بمحاضر وبنود تنفيذية تُنشئ مهام حقيقية.
- تقارير وتدقيق وتصدير CSV ونسخ احتياطي وإعدادات.
- استعادة عند بدء التشغيل للمهام المعلّقة.

**ما هو غير موجود بعد:**

- Harness موحّد مفصول عن `runner.py`.
- Orchestrator منفصل (Planning / Dispatcher / Dependencies / Scheduler / Aggregator).
- Workflow Engine متعدد المراحل.
- ذاكرة متعددة المستويات أو RAG.
- Model Router حقيقي.
- Event Store دائم مع Replay.
- مصادقة وصول لإدارة النظام.
- كيانات Project / Goal / KPI / Organization / Document.

التفصيل الكامل في [`docs/gap-analysis.md`](../gap-analysis.md).

---

## 4. الفصل المعماري المركزي

هذا هو القرار الأهم في هذه الوثيقة، ويجب ألا يُخلط بين الوظائف الثلاث:

| المكوّن | السؤال الذي يجيب عنه | المسؤولية | ما ليس مسؤوليته |
|---|---|---|---|
| **Agent Harness** | «كيف ينفّذ الموظف مهمته بأمان؟» | lifecycle، prompt، context، tools، permissions، approval gate، retry، recovery، tracing، evaluation | اختيار من يعمل، أو توزيع العمل بين الفريق |
| **Multi-Agent Orchestrator** | «من يعمل ماذا، ومتى، وبأي ترتيب؟» | planning، dispatch، dependencies، parallel/sequential، handoff، scheduling، conflict، aggregation | تنفيذ الأدوات أو إدارة حلقة الوكيل |
| **Workflow Engine** | «هل استوفت العملية شروطها وخطواتها؟» | تعريفات العمليات، الحالات، الانتقالات، الشروط، بوابات الموافقة، retries، compensations | التفكير الحر أو توليد الخطط |

**قاعدة الاعتماد:**

```text
API → Company / Services → Orchestrator → Harness → Tools / Ollama / DB
Workflow Engine يُستدعى من Orchestrator أو Company كمنسّق حالة، ولا يستدعي Harness مباشرة إلا عبر خطوة معرّفة.
```

`app/agents/runner.py` الحالي يخلط الأجزاء الثلاثة جزئياً: حلقة التنفيذ، الأدوات، الموافقات، الأدوات الديناميكية، والتفويض. هذا هو أكبر دين تقني يجب معالجته في Phase 2.

---

## 5. خريطة الوثائق

| الوثيقة | الغرض |
|---|---|
| [`system-context.md`](system-context.md) | الفاعلون، الحدود، تدفق القيمة |
| [`component-architecture.md`](component-architecture.md) | المكونات الحالية والمستهدفة وقواعد الاعتماد |
| [`agent-harness.md`](agent-harness.md) | تصميم Harness الموحد ودورة حياة الوكيل |
| [`multi-agent-orchestration.md`](multi-agent-orchestration.md) | التخطيط والتوزيع والاعتماديات والتجميع |
| [`workflow-engine.md`](workflow-engine.md) | العمليات متعددة المراحل والشروط |
| [`memory-architecture.md`](memory-architecture.md) | الذاكرة متعددة المستويات وRAG المحلي |
| [`event-driven-architecture.md`](event-driven-architecture.md) | الأحداث، الـ Outbox، Event Store، Replay |
| [`data-architecture.md`](data-architecture.md) | المخطط الحالي والمستهدف والهجرات |
| [`security-governance.md`](security-governance.md) | الصلاحيات، العزل، الموافقات، التدقيق |
| [`model-routing.md`](model-routing.md) | توجيه النماذج المحلية حسب المهمة والموارد |
| [`adr/`](adr/) | قرارات معمارية موثقة (ADR) |
| [`../roadmap/master-roadmap.md`](../roadmap/master-roadmap.md) | خارطة المراحل 0–7 |
| [`../gap-analysis.md`](../gap-analysis.md) | الفجوة بين الحالي والمستهدف |
| [`../test-strategy.md`](../test-strategy.md) | استراتيجية الاختبار وبوابات القبول |

---

## 6. رموز الحالة المستخدمة

| الرمز | المعنى |
|---|---|
| ✅ **Implemented** | موجود ويعمل ومُختبر |
| 🟡 **Partial** | موجود جزئياً أو يعمل بقيود معروفة |
| ❌ **Missing** | غير موجود |
| ⚠️ **Risk** | موجود لكنه يشكّل خطراً أو ديناً تقنياً |
| 🎯 **Target** | مطلوب في مرحلة محددة |

هذه الرموز تُستخدم في `gap-analysis.md` وملفات المراحل.

---

## 7. القرارات المعمارية الأساسية

1. **Modular Monolith** — لا Kubernetes، لا Kafka، لا RabbitMQ، لا Microservices في هذه المرحلة.
2. **Ollama فقط** — لا APIs سحابية، ولا مفاتيح دفع.
3. **SQLite + SQLAlchemy** — مع `ensure_schema()` الحالي، والانتقال إلى Alembic عند توسّع المخطط.
4. **Harness / Orchestrator / Workflow منفصلة** — ولو بقيت في نفس العملية، تبقى حدودها واضحة في الكود والبيانات.
5. **Event-Driven خفيف** — Event Bus داخلي + Outbox + Event Store في SQLite، وليس نظام رسائل موزع.
6. **Human-in-the-Loop** — الموافقات جزء من دورة التنفيذ وليست إضافة لاحقة.
7. **3D Office + Dashboard** — المكتب واجهة مشاهدة، ولوحات الإدارة واجهة تحكم. لا يُجبر المدير على مراقبة المكتب لمعرفة الحالة.

التفاصيل في [`adr/`](adr/).

---

## 8. ما ليس ضمن النطاق

- تحويل النظام إلى SaaS متعدد الشركات (Multi-Tenant) في هذه المرحلة.
- تشغيل أكثر من شركة افتراضية في نفس القاعدة.
- نموذج لغوي مدفوع أو Cloud Embeddings.
- تنفيذ Shell حر أو وصول للشبكة الخارجية.
- Kubernetes / Kafka / LangChain / LangGraph «لأنها مشهورة».
- إعادة كتابة الواجهة أو الـ Backend من الصفر.

---

## 9. كيف تُستخدم هذه الوثائق

- **أي وكيل تطوير** (Claude Code أو غيره) يقرأ `overview.md` ثم الوثيقة المتعلقة بالمهمة قبل كتابة الكود.
- **أي تغيير معماري** يحتاج ADR جديداً في `docs/architecture/adr/`.
- **أي مرحلة** لا تُعتبر مكتملة إلا بتحقيق بوابة القبول في `docs/roadmap/acceptance-criteria.md`.
- **أي ادعاء إنجاز** يجب أن يقابله اختبار أو دليل تشغيل حقيقي، لا مجرد استجابة LLM.
