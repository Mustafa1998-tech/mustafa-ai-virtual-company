# Phase 0 — Architecture Baseline

> **الحالة:** ✅ مكتمل (هذه الوثائق)
> **الغرض:** تثبيت المرجع المعماري قبل أي توسع، وتحويل الاقتراح إلى وثائق ملزمة وخطة تنفيذ.

---

## 1. الهدف

- توثيق المعمارية الحالية كما هي، لا كما نتمناها.
- رسم الحدود بين المكونات.
- تحليل الفجوة مقابل الرؤية المستهدفة.
- تعريف المراحل وبوابات القبول.
- منع أي تطوير لاحق من الاعتماد على افتراضات غير موثقة.

---

## 2. المخرجات

| المخرج | الملف | الحالة |
|---|---|---|
| نظرة معمارية | [`../architecture/overview.md`](../architecture/overview.md) | ✅ |
| سياق النظام | [`../architecture/system-context.md`](../architecture/system-context.md) | ✅ |
| المكونات | [`../architecture/component-architecture.md`](../architecture/component-architecture.md) | ✅ |
| Harness | [`../architecture/agent-harness.md`](../architecture/agent-harness.md) | ✅ |
| Orchestration | [`../architecture/multi-agent-orchestration.md`](../architecture/multi-agent-orchestration.md) | ✅ |
| Workflow | [`../architecture/workflow-engine.md`](../architecture/workflow-engine.md) | ✅ |
| Memory | [`../architecture/memory-architecture.md`](../architecture/memory-architecture.md) | ✅ |
| Events | [`../architecture/event-driven-architecture.md`](../architecture/event-driven-architecture.md) | ✅ |
| Data | [`../architecture/data-architecture.md`](../architecture/data-architecture.md) | ✅ |
| Security | [`../architecture/security-governance.md`](../architecture/security-governance.md) | ✅ |
| Model Routing | [`../architecture/model-routing.md`](../architecture/model-routing.md) | ✅ |
| ADRs | [`../architecture/adr/`](../architecture/adr/) | ✅ 4 قرارات |
| Gap Analysis | [`../gap-analysis.md`](../gap-analysis.md) | ✅ |
| Test Strategy | [`../test-strategy.md`](../test-strategy.md) | ✅ |
| Master Roadmap | [`master-roadmap.md`](master-roadmap.md) | ✅ |
| Phase 1/2/3 | [`phase-1.md`](phase-1.md), [`phase-2.md`](phase-2.md), [`phase-3.md`](phase-3.md) | ✅ |
| Acceptance | [`acceptance-criteria.md`](acceptance-criteria.md) | ✅ |

---

## 3. جرد الحالة الحالية

### 3.1 Backend

- FastAPI + SQLite + SQLAlchemy + WebSocket.
- 12 جدولاً: Employees, Tasks, Activities, Messages, ToolExecutions, Meetings, SystemState, Skills, EmployeeSkills, Workstations, EmployeePermissions, ProvisioningLogs.
- `AgentRunner` ينفّذ المهام، ويخلط Harness/Orchestration.
- `Company` يدير الحالة والمهام والاجتماعات والإعدادات والاستعادة.
- 35 اختبار pytest.

### 3.2 Frontend

- Vite + TypeScript + Three.js.
- 7 تبويبات: المكتب، لوحة التحكم، الموظفون، الاجتماعات، التقارير، التدقيق، الإعدادات.
- 3D Office + Avatar Manager + Camera 360 + Meeting/Coffee seats.
- 3 اختبارات Playwright أساسية.

### 3.3 التشغيل

- Backend: `127.0.0.1:8000`.
- Frontend: `127.0.0.1:5173` (Vite proxy إلى 8000).
- Ollama: `127.0.0.1:11434`.
- Workspace: `backend/workspace`.
- DB: `backend/data/company.db` (gitignored).

> ملاحظة: كان README وسكربت التشغيل يستخدمان 5174 بينما `package.json`/`vite.config.ts` يستخدمان 5173. ✅ وُحّد التوجيه على 5173.

---

## 4. أهم نتائج التحليل

### 4.1 ما هو أقوى من المتوقع

- التوظيف الديناميكي والصلاحيات الفعلية.
- الموافقات الحقيقية القابلة للتنفيذ.
- الاجتماعات التي تُنشئ مهام.
- الاستعادة عند بدء التشغيل.
- تقارير/تدقيق/نسخ احتياطي.
- لا نشاط وهمي في 3D.

### 4.2 ما هو أضعف من المتوقع

- لا Orchestrator مستقل؛ التفويض داخل Runner.
- لا Planning Engine.
- لا dependencies.
- لا Workflow.
- لا ذاكرة/RAG.
- لا Event Store دائم.
- لا Auth.
- Workspace غير معزول فعلياً لكل موظف.
- Audit قابل للحذف.
- بعض الإعدادات لا تؤثر.
- `run_tests` يسمح بتنفيذ كود.

### 4.3 الخطر المركزي

`backend/app/agents/runner.py` هو عنق الزجاجة المعماري. أي إضافة (Memory، Model Router، Workflow، Evaluation) ستزيده تعقيداً إن لم نفصل Harness أولاً.

---

## 5. القرارات المعمارية

| القرار | ADR |
|---|---|
| Modular Monolith | [ADR-0001](../architecture/adr/0001-modular-monolith.md) |
| فصل Harness/Orchestrator/Workflow | [ADR-0002](../architecture/adr/0002-harness-orchestrator-workflow.md) |
| Local-first + SQLite Event Store | [ADR-0003](../architecture/adr/0003-local-first-sqlite-events.md) |
| Strangler بدل إعادة الكتابة | [ADR-0004](../architecture/adr/0004-strangler-refactor.md) |

---

## 6. بوابة الخروج (Exit Gate)

- [x] كل مكوّن حالي موثق بمساره.
- [x] الحدود بين Harness/Orchestrator/Workflow محددة.
- [x] Gap Analysis شامل مع أدلة.
- [x] خارطة 0–7 مع بوابات.
- [x] اختبارات القبول النهائية موثقة.
- [x] قرارات معمارية موثقة كـ ADR.
- [x] لا تغيير كود في هذه المرحلة (توثيق فقط).
- [ ] مراجعة CEO واعتماد الخارطة.
- [ ] تحويل Phase 2 backlog إلى مهام قابلة للتنفيذ.

**لا ننتقل إلى Phase 2 قبل اعتماد هذه الوثائق.**

---

## 7. الخطوة التالية

1. اعتماد الخارطة.
2. إنشاء مهام Phase 2 في نظام إدارة المهام (أو GitHub Issues).
3. البدء بـ S2.1 (عزل Workspace) وS2.2 (PermissionEngine) قبل H2.1.
4. إضافة اختبارات Golden للسلوك الحالي قبل نقل `runner.py`.

---

## 8. ملاحظات على الاقتراح الأصلي

- الاقتراح ذكر «إصلاح المشكلات الثمانية في Sprint 1». معظم نتائج Phase 1 موجودة بالفعل في `c44fc26`؛ لذلك Phase 1 هنا ليست إعادة بناء، بل **تحقق وإغلاق فجوات**.
- الاقتراح ذكر 8 مراحل. اعتمدناها، مع إضافة ضوابط أمنية عاجلة داخل Phase 2 بدل تأجيلها إلى Phase 6.
- الاقتراح ذكر `docs/design-specification.md` و`test-strategy.md`. الأول موجود ومحدّث، والثاني أُنشئ في هذه المرحلة.
