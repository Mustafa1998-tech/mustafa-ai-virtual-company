# Phase 1 — Core Recovery

> **الحالة:** 🟡 معظمها منجز في `c44fc26`؛ المتبقي تحقق وإغلاق فجوات.
> **الهدف:** التأكد أن الموظفين الحقيقيين يستطيعون العمل والتعاون، وأن النظام يستعيد حالته بأمان، قبل بناء Harness/Orchestrator.

---

## 1. لماذا Phase 1؟

الاقتراح الأصلي تضمّن «إصلاح المشكلات الثمانية في Sprint 1». بعد فحص `c44fc26`، نجد أن معظم النتائج موجودة فعلاً:

- توظيف ديناميكي.
- صلاحيات ومهارات.
- موافقات حقيقية.
- استعادة مهام.
- اختبارات دورة عمل.

لذلك Phase 1 هنا ليست إعادة بناء، بل:

1. **تحقق** من أن هذه القدرات تعمل فعلاً.
2. **إغلاق فجوات** لم تُغطَّ بعد.
3. **تثبيت** سلوك مرجعي (Golden Behavior) قبل Phase 2.

---

## 2. ما هو منجز (مع الدليل)

| القدرة | الدليل | الحالة |
|---|---|---|
| 4 موظفين Seed | `EMPLOYEE_SEED`, `Company.init` | ✅ |
| توظيف ديناميكي | `EmployeeFactory`, `POST /api/employees` | ✅ |
| Workspace لكل موظف | `WorkspaceManager.create_employee_workspace` | 🟡 يُنشأ لكن لا يُفرض |
| صلاحيات لكل موظف | `EmployeePermission`, `tools_for_employee` | ✅ |
| مهارات Markdown | `Skill`, `EmployeeSkill`, `skills_for_employee` | ✅ |
| تفويض حقيقي | `delegate_task`, `_delegate`, `parent_task_id` | ✅ MVP |
| رسائل | `send_message`, `Message` | ✅ |
| موافقات | `request_approval`, `pending_action`, `resolve_approval` | ✅ |
| اجتماعات | `start_meeting`, `end_meeting`, action items → tasks | ✅ |
| تقارير/تدقيق/CSV | `/api/reports`, `/api/audit` | ✅ |
| نسخ احتياطي | `/api/backups` | ✅ |
| استعادة عند البدء | `_recover_tasks` | 🟡 جزئي |
| تحكم Pause/Resume/Stop | `Company.pause/resume/stop_all` | ✅ |
| 3D مرتبط بالأحداث | WebSocket + `set_state` | ✅ |
| اختبارات | 35 pytest | ✅ |

---

## 3. الفجوات المتبقية

### P1.1 — التحقق من دورة عمل كاملة

**المشكلة:** الاختبارات تغطي API والإدارة، لكن لا يوجد اختبار آلي كامل «هدف → خطة → تفويض → تنفيذ → تقرير» بدون Ollama حقيقي.

**المطلوب:**

- Fake Ollama adapter (بدون شبكة) ينتج قرارات محددة.
- اختبار: mission → ceo-assistant → delegate_task → child task → finish_task → completed.
- اختبار: فشل → retry → نجاح.
- اختبار: approval → approve → execute → parent requeued → completed.

**القبول:** اختبار واحد على الأقل يغطي كل مسار.

### P1.2 — عزل Workspace

**المشكلة:** `employee.workspace_path` يُنشأ لكن `workspace.safe_path` يستخدم الجذر العام.

**المطلوب:** تمرير جذر الموظف/المشروع إلى الأدوات. (تفصيل في Phase 2 / S2.1، لكنه شرط لإغلاق Phase 1.)

### P1.3 — استعادة حقيقية

**المشكلة:** `_recover_tasks` يفشل `running` ويعيد `queued`، لكن `auto_recover` غير مستخدم، ولا checkpoints.

**المطلوب:**

- اختبار: مهمة `running` عند البدء → `failed` بسبب واضح.
- اختبار: مهمة `queued` → تُعاد للطابور.
- ربط `auto_recover`: إذا `false`، لا إعادة إدخال تلقائية.
- لا نجاح وهمي.

### P1.4 — إعدادات تؤثر فعلاً

**المشكلة:**

- `max_concurrency` لا يعيد تهيئة Semaphore.
- `auto_recover` غير مستخدم.
- `Task.priority` لا يؤثر على الجدولة.

**المطلوب:**

- إمّا ربطها فعلياً، أو إزالتها من الواجهة حتى تُنفَّذ.
- اختبار: تغيير `max_concurrency` يؤثر على عدد المهام المتزامنة.
- اختبار: `auto_recover=false` يمنع إعادة الإدخال.

### P1.5 — سلامة البيانات

**المشكلة:**

- `Task.parent_task_id` و`Employee.current_task_id` بلا FK.
- حذف مهمة يحذف Activity/ToolExecution.
- الاجتماعات participants JSON.

**المطلوب:**

- فحص/إصلاح العلاقات أو تحقق تطبيقي موثق.
- منع حذف Audit مع المهمة (أرشفة).
- اختبار حذف مهمة لا يحذف سجل التدقيق.

### P1.6 — اتساق التوثيق

**المشكلة:** كان README وسكربت التشغيل يستخدمان 5174 بينما Vite يستخدم 5173.

**الحل:** ✅ وُحّد التوجيه على 5173 في README و`scripts/start.ps1` و`playwright.config.ts`.

### P1.7 — اختبارات الواجهة

**الحالي:** 3 اختبارات Playwright أساسية (Office + Hiring).

**المطلوب:**

- اختبار فتح كل شاشة إدارة.
- اختبار الموافقة من الواجهة (مع بيانات اختبار).
- اختبار الاجتماع وإنشاء مهمة.
- لا أخطاء Console.

### P1.8 — توثيق السلوك المرجعي

**المطلوب:**

- تسجيل Golden Behavior: ماذا يحدث عند mission، delegate، approval، failure، restart.
- استخدامه كمرجع في Phase 2 (Behavior-Preserving).

---

## 4. ترتيب التنفيذ

```text
P1.0  Fake Ollama test adapter
  ↓
P1.1  End-to-end mission test
  ↓
P1.2  Workspace isolation (S2.1)
  ↓
P1.3  Recovery tests + auto_recover
  ↓
P1.4  Settings effects
  ↓
P1.5  Data integrity + Audit retention
  ↓
P1.6  Docs alignment
  ↓
P1.7  UI E2E
  ↓
P1.8  Golden behavior documented
```

> يمكن تنفيذ P1.0/P1.1 بالتوازي مع P1.2.

---

## 5. بوابة الخروج

- [ ] اختبار E2E كامل (بدون Ollama شبكي) ينجح.
- [ ] Workspace معزول فعلياً لكل موظف.
- [ ] استعادة تعمل وفق `auto_recover` وتُختبر.
- [ ] `max_concurrency` و`priority` تعمل أو أُزيلت من الواجهة.
- [ ] حذف مهمة لا يحذف Audit.
- [ ] README متسق مع التشغيل.
- [ ] اختبارات UI للشاشات الأساسية.
- [ ] Golden Behavior موثق.
- [ ] 35+ اختباراً تمر.
- [ ] لا تغيير كاسر في API/DB.

---

## 6. ما لا نفعله في Phase 1

- لا نبني Orchestrator كامل (Phase 3).
- لا نبني Memory/RAG (Phase 4).
- لا نضيف Auth كامل (Phase 6، مع ضوابط مبدئية في Phase 2).
- لا نعيد كتابة `runner.py` (Phase 2).
- لا نضيف مشاريع/أهداف (Phase 5).

---

## 7. المخرج

**موظفون حقيقيون يستطيعون العمل والتعاون، مع سلوك مرجعي موثق واختبارات تحمي هذا السلوك قبل بدء Harness.**
