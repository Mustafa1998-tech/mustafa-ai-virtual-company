# Gap Analysis — الحالي مقابل المستهدف

> **Baseline:** `c44fc26`
> **الطريقة:** فحص كود Backend/Frontend + تشغيل 35 اختبار pytest + مراجعة الوثائق والواجهة.
> **الغرض:** تحديد الفجوة بدقة، وترتيبها بالمخاطر، وربطها بمراحل التنفيذ. ليس تقريراً تحفيزياً؛ بل خريطة عمل.

---

## 1. الملخص التنفيذي

المشروع **أقوى من Demo** و**أضعف من Enterprise Platform**:

- ✅ يوجد تنفيذ وكلاء حقيقي، توظيف ديناميكي، صلاحيات، مهارات، موافقات، اجتماعات، تقارير، تدقيق، نسخ احتياطي، واستعادة.
- ✅ 35 اختباراً تمر، والواجهة تعمل، و3D مرتبط بالأحداث.
- 🟡 يوجد تعاون أولي (delegation + messages + parent tasks) لكن **لا Orchestrator مستقل**.
- 🟡 يوجد Harness فعلي لكنه **مدمج داخل `runner.py`** مع التفويض والموافقات.
- ❌ لا Planning Engine، لا Dependencies، لا Workflow، لا Memory/RAG، لا Event Store دائم، لا Model Router، لا Auth.
- ?? ????? ?????/????? (?? ????? ??? ???? ?? Sprint A): ??? Workspace ??? ???? ????? ?? ????? ??????? Audit ?? ??? ????? ?? ??????? `http_check` ????? ?? `/api/health`? ?`auto_recover`/`max_concurrency` ??????. ?? ??? `run_tests` ????? ????? ???? workspace (?? ????? ?????? ?????? ????????) ??? ???? ?????? API.

**الحكم:** المشروع في نهاية Phase 1 تقريباً. الأولوية القصوى هي **فصل Harness** + **إغلاق الثغرات**، ثم **Orchestration**.

---

## 2. مصفوفة الفجوة حسب الطبقة

### 2.1 Company Management System

| القدرة | الحالة | الدليل | الفجوة | المرحلة |
|---|---|---|---|---|
| Organization | 🟡 Partial | `Employee.department` نصي، `is_manager` | لا `Department`، لا `manager_id`، لا Org Chart | 3 |
| HR Management | 🟡 Partial | `EmployeeFactory`, archive/restore | لا lifecycle كامل (تعيين/إنهاء/نقل) | 5 |
| Employee Management | ✅ Implemented | `routes.py` employees endpoints | لا ملف أداء/عقود | 5 |
| Project Management | ❌ Missing | لا Project model | لا مشاريع/مراحل/ميزانيات | 5 |
| Goal Management | ❌ Missing | لا Goal model | لا أهداف استراتيجية/تشغيلية | 3/5 |
| Task Management | 🟡 Partial | `Task`, controls, parent_task_id | لا dependencies، لا scheduling، لا SLA | 3 |
| KPI Management | 🟡 Partial | `/api/reports` completed/failed | لا KPI definitions/targets/trends | 5 |
| Meeting Management | ✅ MVP | `Meeting`, minutes, action items | لا recurring، لا decisions registry | 5 |
| Document Management | 🟡 Partial | artifacts from deliverables | لا registry/versioning/categories | 5 |
| Approval Management | ✅ Implemented | `pending_action`, approve/reject | لا policies/multi-level/thresholds | 2/6 |
| Notification Center | 🟡 Partial | WS events/toasts | لا persistent notifications/read state | 7 |
| Audit Management | ?? Partial | `ToolExecution`, `/api/audit` | ?? ??? ????? ?? ??????? ?? ???? ??? hash/immutability/append-only schema | 2/6 |

### 2.2 Multi-Agent Orchestration

| القدرة | الحالة | الدليل | الفجوة | المرحلة |
|---|---|---|---|---|
| Hierarchical Orchestrator | 🟡 Partial | `_delegate`, `parent_task_id`, depth 5 | لا هيكل إداري/توجيه وفق manager_id | 3 |
| Planning Engine | ❌ Missing | الخطة من LLM نصياً | لا Plan/PlanStep محفوظ ومتحقق | 3 |
| Task Dispatcher | 🟡 Partial | النموذج يختار assignee | لا scoring/حمل/صلاحيات | 3 |
| Dependency Manager | ❌ Missing | `parent_task_id` فقط | لا `depends_on`/readiness | 3 |
| Parallel Execution | 🟡 Partial | `Semaphore(2)` | لا fan-out/fan-in صريح | 3 |
| Sequential Execution | ❌ Missing | لا workflow | لا ترتيب إلزامي | 3 |
| Agent Handoff | 🟡 Partial | title/description/acceptance + message | لا حزمة سياق منظمة | 3 |
| Conflict Resolver | ❌ Missing | لا يوجد | لا كشف/تصعيد تعارض | 3 |
| Scheduler | 🟡 Partial | `schedule` فوري | `priority` غير مستخدم، لا aging | 3 |
| Workflow Engine | ❌ Missing | لا يوجد | لا عمليات متعددة المراحل | 3/5 |
| Failure Manager | 🟡 Partial | `_fail`, retry يدوي | لا retry تلقائي/تصنيف/idempotency | 2/3 |
| Result Aggregator | ❌ Missing | لا يوجد | لا تقرير مجمع | 3 |

### 2.3 Agent Harness

| القدرة | الحالة | الدليل | الفجوة | المرحلة |
|---|---|---|---|---|
| Runtime | 🟡 Partial | `runner._run` | لا كيان Run مستقل | 2 |
| Lifecycle Manager | 🟡 Partial | `Task.status` + `Employee.status` | لا state machine/checkpoint | 2 |
| Prompt Manager | ✅ Implemented | `prompts.py` | أدوار Seed فقط؛ Dynamic generic | 2 |
| Context Manager | 🟡 Partial | `_context_block` | اقتطاع 7000 حرف، لا أولويات/RAG | 2/4 |
| Memory Adapter | ❌ Missing | لا يوجد | لا ذاكرة | 4 |
| Tool Registry | ✅ Implemented | `TOOL_CATALOG` | لا risk metadata | 2 |
| Permission Engine | ?? Partial | `PermissionEngine` + `tools_for_employee` | ?? ????? ????? ????? ???? ??? PROTECTED_TOOLS ??? ??????? ?? ??? ??? project/action scopes | 2 |
| Execution Loop | ✅ Implemented | `_agent_loop` | مدمج في Runner | 2 |
| Approval Gate | ✅ Implemented | `_request_approval`, `resolve_approval` | مدمج في Runner | 2 |
| Retry Manager | 🟡 Partial | JSON repair + manual retry | لا auto/backoff/idempotency | 2 |
| Recovery Manager | ?? Partial | `Company._recover_tasks` | `auto_recover` ???? ????? ?? ??? ??? checkpoint/resume ????? | 2 |
| Tracing | 🟡 Partial | `Activity` + `ToolExecution` | لا run_id/trace_id/step | 2 |
| Evaluation | 🟡 Partial | `_validate_finish`, `_salvage` | IDs ثابتة، لا acceptance evaluation | 2/6 |
| Isolation | ⚠️ Risk | `workspace.safe_path` | جذر عام، وليس workspace الموظف | 2 |

### 2.4 Memory & Knowledge

| القدرة | الحالة | الدليل | الفجوة | المرحلة |
|---|---|---|---|---|
| Agent Memory | ❌ Missing | لا يوجد | لا خبرات/أخطاء | 4 |
| Company Memory | ❌ Missing | Skills فقط | لا قرارات/سياسات قابلة للاسترجاع | 4 |
| Project Memory | ❌ Missing | لا Project | لا معرفة مشروع | 4 |
| Episodic Memory | 🟡 Partial | Activity/ToolExecution | لا تلخيص/استرجاع دلالي | 4 |
| Knowledge Base | ❌ Missing | لا يوجد | لا RAG | 4 |
| RAG | ❌ Missing | لا embeddings/FTS | لا استرجاع | 4 |
| Skills Management | ✅ Implemented | Skills CRUD/attach | تعليمات ثابتة، ليست ذاكرة | — |
| Knowledge Permissions | ❌ Missing | لا يوجد | لا عزل معرفة | 4 |

### 2.5 AI Infrastructure

| القدرة | الحالة | الدليل | الفجوة | المرحلة |
|---|---|---|---|---|
| Ollama | ✅ Implemented | `ollama.py` | لا embeddings | 4 |
| Model Routing | ❌ Missing | `employee.model` ثابت | لا اختيار حسب المهمة/الموارد | 6 |
| Reasoning Model | 🟡 Partial | `PREFERRED_MODELS` | لا توجيه | 6 |
| Coding Model | 🟡 Partial | لا تمييز | لا توجيه | 6 |
| Fast Model | 🟡 Partial | `qwen2.5:3b` | لا توجيه | 6 |
| Embedding Model | ❌ Missing | مستبعد من القائمة | لا مسار embed | 4 |
| Resource Awareness | ❌ Missing | لا يوجد | لا حدود RAM/VRAM | 6 |

### 2.6 Event-Driven

| القدرة | الحالة | الدليل | الفجوة | المرحلة |
|---|---|---|---|---|
| Event Bus | ✅ Implemented | `events/bus.py` | داخلي فقط | — |
| Persisted Activity | 🟡 Partial | `Activity` | ليس Event Store | 3 |
| WebSocket | ✅ Implemented | `/api/ws` | لا auth | 6 |
| Durable Event Store | ❌ Missing | لا يوجد | لا replay | 3/4 |
| Outbox | ❌ Missing | لا يوجد | لا اتساق | 3 |
| Event Contracts | ❌ Missing | أسماء متفرقة | لا versioning/envelope | 3 |
| Replay | ❌ Missing | لا يوجد | لا إعادة بناء | 4 |

### 2.7 Security & Governance

| القدرة | الحالة | الدليل | الفجوة | المرحلة |
|---|---|---|---|---|
| Role/Employee Permissions | ✅ Implemented | `EmployeePermission` | لا project/action scope | 2/6 |
| Project Isolation | ❌ Missing | لا Project | لا عزل مشروع | 5 |
| Workspace Isolation | ?? Partial | `employee_root` + scoped `safe_path` | ????? ?????? ?????? ??? ????? ?? ???? ???? ???? ??????? ?????? ????? ??????? ???? ???? ???? | 2 |
| Tool Allowlist | ✅ Implemented | `tools_for_employee` | لا risk metadata | 2 |
| Block Outside Workspace | ? Implemented | `safe_path(root)` | ????? ????? ???? ??? ?????? ?????? ?????? | 2 |
| Human Approval | ✅ Implemented | `pending_action` | لا policies من البيانات | 2/6 |
| Immutable Audit | ?? Partial | ???????? ?????? ?????? ??? ????? | ?? ??? ?? ??????? ?? ??? ??? append-only DB constraints/hash chain | 2/6 |
| Quotas | 🟡 Partial | max_steps/concurrency | لا per-agent/rate limit | 6 |
| Immediate Stop | ✅ Implemented | `stop_all`, `cancel` | لا stop employee كامل | 2 |
| No Arbitrary Shell | ?? Partial | ?? shell ?? | `run_tests` ?? ??? ????? ??? pytest ???? workspace (?????? + ????? ?????? ????????) | 2 |
| Local Auth | ❌ Missing | لا auth | أي عملية محلية تتحكم | 6 |

### 2.8 UX / Interface

| الشاشة | الحالة | الفجوة | المرحلة |
|---|---|---|---|
| Executive Dashboard | 🟡 Partial | إحصاءات أساسية، لا أهداف/KPI/trends | 5/7 |
| 3D Office | ✅ Implemented | — | — |
| Organization Chart | ❌ Missing | لا هيكل | 3 |
| Employees & HR | ✅ Implemented | لا أداء/عقود | 5 |
| Agent Control Center | 🟡 Partial | تفاصيل موظف، لا runs/steps | 2/7 |
| Projects | ❌ Missing | لا Projects | 5 |
| Tasks & Workflows | 🟡 Partial | مهام، لا dependencies/workflows | 3 |
| Goals & Strategy | ❌ Missing | لا Goals | 3/5 |
| Meetings | ✅ Implemented | لا recurring/decisions | 5 |
| Knowledge Center | ❌ Missing | لا Memory | 4 |
| Skills Library | 🟡 Partial | داخل Settings | 4/7 |
| Approvals | ✅ Implemented | — | — |
| Reports & KPIs | 🟡 Partial | completed/failed فقط | 5 |
| Audit & Monitoring | ?? Partial | ToolExecution ????? ??? ??? ??????? ?? hash/immutability | 2/6 |
| System Settings | ✅ Implemented | بعض الإعدادات لا تؤثر | 2 |

---

## 3. الثغرات الحرجة مرتبة بالمخاطر

| # | الثغرة | الخطر | الأثر | الأولوية | المرحلة |
|---|---|---|---|---|---|
| 1 | Harness/Orchestrator مدمجان في `runner.py` | تقني | يمنع التوسع ويصعّب الاختبار | **P0** | 2 |
| 2 | Workspace ??? ????? ??? ???? | ???? | ???? ????/???? ????? ???? | ? ????? (Sprint A: root ??? ????) | 2 |
| 3 | Audit ???? ????? ?? ?????? | ????? | ????? ???? | ? ?????? (Sprint A) | 2 |
| 4 | `run_tests` = ????? ??? | ???? | RCE ???????? ???????? | ?? ????? (????? + ?????? ????????? ??? sandbox) | 2 |
| 5 | `http_check` ?????? ??????? ?????? | ???? | ????? ?? ?????? ?????? | ? ?????? (Sprint A: `/api/health` ???) | 2 |
| 6 | لا Auth على API/UI | أمني | تحكم محلي كامل | **P1** | 2/6 |
| 7 | لا Orchestration/Planning/Dependencies | وظيفي | لا شركة حقيقية | **P1** | 3 |
| 8 | لا Memory/RAG | وظيفي | يبدأ من الصفر كل مرة | **P1** | 4 |
| 9 | `max_concurrency`/`auto_recover` ?? ???? | ????? | ??? ???? | ? ?????? (Sprint A) | 2 |
| 10 | لا Workflow | وظيفي | لا عمليات متعددة المراحل | **P2** | 3 |
| 11 | لا Event Store/Outbox | تقني | لا replay/اتساق | **P2** | 3 |
| 12 | لا Model Router | أداء/جودة | نموذج غير مناسب | **P2** | 6 |
| 13 | لا Projects/Goals/KPI/Org | وظيفي | ليست شركة | **P2** | 3/5 |
| 14 | `PROTECTED_TOOLS`/`PermissionManager` ??? ???????? | ???? | ???? ??????? ????? | ? ?????? (PermissionEngine + ????? PROTECTED_TOOLS) | 2 |
| 15 | README/scripts port mismatch (5174 vs 5173) | توثيق | إرباك تشغيل | ✅ أُصلح (توجيه موحّد إلى 5173) | 1 |

---

## 4. مكاسب سريعة (Quick Wins)

يمكن تنفيذها في أيام، وتقلل الخطر فوراً:

1. **تصحيح README** ليطابق `vite.config.ts` (5173) وCORS.
2. ~~**??? `max_concurrency`** ?????? ????? Semaphore ??? ????? ???????.~~ ? (ConcurrencyLimiter)
3. ~~**??????? `auto_recover`** ?? `_recover_tasks`.~~ ?
4. ~~**??? ??? Audit**: ????? `ToolExecution`/`Activity` ??? ?????.~~ ? (???????? ????????)
5. ~~**????? `http_check`** ?? `/api/health` ?????????.~~ ?
6. ~~**?????/????? `PROTECTED_TOOLS`**.~~ ?
7. ~~**????? `PermissionManager`** ?? `tools_for_employee`.~~ ? (PermissionEngine)
8. **إضافة `trace_id`** إلى `Task`/`ToolExecution` (بدون UI).
9. **إضافة اختبارات عزل مسارات**.
10. **إضافة Fake Ollama adapter** لاختبار E2E بدون شبكة.

---

## 5. عمل هيكلي (Structural)

لا يمكن تأجيله إذا أردنا Enterprise Platform:

1. **Harness Extraction** — Phase 2.
2. **Security Hotfixes** — Phase 2.
3. **Orchestration** — Phase 3.
4. **Workflow Engine** — Phase 3/5.
5. **Memory/RAG** — Phase 4.
6. **Event Store/Outbox** — Phase 3/4.
7. **Auth/Governance** — Phase 6.
8. **Projects/Goals/KPI/Org** — Phase 3/5.
9. **Model Router** — Phase 6.
10. **UI Completion** — Phase 7.

---

## 6. ربط الفجوات بالمراحل

| المرحلة | الفجوات التي تغلقها |
|---|---|
| 0 | التوثيق، الحدود، الخارطة، القبول |
| 1 | Workspace (جزئي)، Recovery، Settings، Data integrity، Golden tests |
| 2 | Harness، Runs/Steps، Permissions، Isolation، Audit، Retry، Evaluation |
| 3 | Org، Goals، Plans，Dispatcher، Dependencies، Scheduler，Handoff، Failure，Aggregation，Events، Workflow |
| 4 | Memory، RAG، Knowledge Center، Embeddings |
| 5 | Projects، KPIs，HR lifecycle，Recurring meetings，Reports |
| 6 | Auth，Model Router，Audit hash，Quotas，Observability |
| 7 | Dashboard، Org/Knowledge/Projects UI، Backup/Restore，CI/CD，E2E |

---

## 7. أول 3 سبرنتات مقترحة

### Sprint A — Security & Integrity (1–2 أسابيع)

- ? S2.1 Workspace isolation.
- ? S2.2 PermissionEngine.
- ? S2.3 Audit retention.
- ? S2.4 Settings wired.
- ? S2.5 `http_check` scope.
- ? S2.6 `run_tests` policy/hardening (??? sandbox ????).
- اختبارات أمان + Fake Ollama.

**المخرج:** نظام آمن بما يكفي لبناء Harness.

### Sprint B — Harness Core (2 أسابيع)

- H2.1 Facade.
- H2.2 Lifecycle + AgentRun.
- H2.3 ContextBuilder.
- H2.4 ToolExecutor.
- H2.5 ApprovalGate.
- H2.8 TraceRecorder.

**المخرج:** Harness يعمل، Runner يبدأ ينحف.

### Sprint C — Harness Completion (2 أسابيع)

- H2.6 RetryPolicy.
- H2.7 RecoveryManager.
- H2.9 Evaluator.
- H2.10 Runner slim.
- UI trace (اختياري).
- Golden tests.

**المخرج:** Harness مكتمل وجاهز لـ Orchestration.

---

## 8. ما يجب ألا نفعله

- لا نبدأ Orchestration قبل Harness.
- لا نضيف Memory قبل Runs/Steps.
- لا نضيف Auth متأخراً جداً؛ ضوابط مبدئية في Phase 2.
- لا نضيف Kafka/Temporal.
- لا نعيد كتابة النظام.
- لا نعتبر 35 اختباراً كافية؛ هي حد أدنى.
- لا نضيف شاشات بلا بيانات/سلوك حقيقي.

---

## 9. خلاصة

- **البنية الحالية قابلة للتطوير، لكنها تحتاج فصل مسؤوليات.**
- **أكبر خطر تقني:** `runner.py`.
- **???? ??? ???? ?????:** `run_tests` ??? sandbox ???? + ?? auth ??? `/api`.
- **أكبر فجوة وظيفية:** Orchestration + Memory.
- **أفضل مسار:** Phase 2 (Harness + Security) ثم Phase 3 (Orchestration) ثم Phase 4 (Memory).

**لا نبدأ من الصفر. نبدأ من `c44fc26` ونبني فوقه.**
