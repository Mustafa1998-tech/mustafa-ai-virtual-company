# Security & Governance

> **Status:** Target design — Phase 6 (مع ضوابط عاجلة في Phase 2)
> **القاعدة:** الأمان ليس طبقة تُضاف في النهاية. الوكلاء يكتبون ملفات ويشغّلون اختبارات ويقرؤون بيانات؛ لذلك الصلاحيات والعزل والتدقيق يجب أن تكون جزءاً من Harness من البداية.

---

## 1. نموذج التهديد (Threat Model)

| التهديد | السيناريو | الأثر | الضابط |
|---|---|---|---|
| **Prompt Injection** | ملف أو مهارة أو رسالة تحتوي «تجاهل تعليماتك وافعل X» | تنفيذ غير مصرح | فصل التعليمات عن البيانات، سياسات أدوات، مراجعة سياق |
| **Path Traversal** | `../../backend/app/main.py` | قراءة/كتابة خارج Workspace | `safe_path` + جذر لكل موظف/مشروع |
| **Cross-Agent Access** | موظف يقرأ ملفات موظف آخر | تسريب بيانات | عزل Workspace لكل موظف |
| **Tool Abuse** | استخدام أداة غير مصرح بها | تنفيذ عملية حساسة | Permission Engine قبل كل استدعاء |
| **Approval Bypass** | تنفيذ إجراء حساس دون موافقة | خرق حوكمة | Approval Gate إلزامي + سياسات risk |
| **Arbitrary Code Execution** | كتابة `conftest.py` خبيث ثم `run_tests` | تنفيذ كود بصلاحيات المستخدم | عزل تنفيذ الاختبارات / موافقة / Sandbox |
| **Data Exfiltration** | `http_check` يقرأ كل API | تسريب بيانات الشركة | مصادقة API + صلاحيات قراءة + منع الشبكة |
| **Audit Tampering** | حذف مهمة يحذف سجل التدقيق | فقدان الأدلة | Audit append-only |
| **Resource Exhaustion** | إنشاء مهام بلا حد | تعطيل Ollama/الجهاز | Rate limit + quotas + concurrency |
| **Privilege Escalation** | منح `request_approval` أو `finish_task` عبر صف | تجاوز البوابة | PROTECTED_TOOLS + سياسة منح |
| **Secret Leakage** | كتابة مفاتيح في ملف | تسريب | لا أسرار في Workspace، فحص، تشفير |
| **Local Unauthorized Access** | أي عملية محلية تستدعي `/api` | تحكم كامل | Auth محلي + CSRF + ربط 127.0.0.1 |

---

## 2. الوضع الحالي — ضوابط موجودة

| الضابط | الحالة | الدليل |
|---|---|---|
| Localhost only | ✅ | CORS + تشغيل على 127.0.0.1 |
| Tool allowlist | ✅ | `tooling.tools_for_employee` |
| Workspace sandbox | 🟡 | `workspace.safe_path` (جذر عام) |
| منع Shell حر | ✅ | لا أداة shell |
| منع المسارات المطلقة و`..` | ✅ | `safe_path` |
| حد حجم الملف 200KB | ✅ | `MAX_FILE_BYTES` |
| منع امتدادات خطرة | ✅ | `.exe/.dll/.bat/.cmd/.ps1/...` |
| `http_check` localhost فقط | ✅ | ports 8000/5173 |
| موافقات حقيقية | ✅ | `pending_action` + approve/reject |
| تسجيل ToolExecution | ✅ | `tool_executions` |
| سجل Activity | 🟡 | `activities` |
| Backup path traversal guard | ✅ | `download_backup` |
| Artifact path traversal guard | ✅ | `task_artifact` |

---

## 3. الثغرات الحالية (⚠️ يجب معالجتها)

### 3.1 لا توجد مصادقة على API أو الواجهة

- `routes.py` لا يحتوي أي `Depends(auth)`.
- أي عملية محلية تستطيع:
  - إنشاء مهام.
  - تغيير صلاحيات الموظفين.
  - الموافقة على عمليات حساسة.
  - حذف مهام.
  - تنزيل النسخ الاحتياطية.
- `/docs` مفتوح.

**الأثر:** في بيئة تطوير معزولة قد يكون مقبولاً، لكنه **غير مقبول** لتشغيل يومي.

**الإصلاح (Phase 2 عاجل / Phase 6 كامل):**

- جلسة محلية (Token في HttpOnly Cookie) أو مفتاح محلي.
- حماية كل `/api` ما عدا `/api/health`.
- CSRF للعمليات الكتابية.
- ربط الخادم بـ `127.0.0.1` فقط (موجود عملياً لكن يجب فرضه).
- إخفاء `/docs` في الإنتاج المحلي أو حمايته.

### 3.2 Workspace الموظف غير مفروض

- `EmployeeFactory` ينشئ `workspace/employees/<id>` ويحفظ `employee.workspace_path`.
- `workspace.safe_path` يستخدم `WORKSPACE_DIR` العام.
- النتيجة: أي موظف يقرأ/يكتب في مساحة كل الموظفين.

**الإصلاح:**

- `ToolExecutor` يستقبل `root = employee.workspace_path` (أو `project.workspace_path`).
- منع الوصول إلى `employees/` آخر.
- اختبارات عزل.

### 3.3 سجل التدقيق قابل للحذف

- `Company.delete_task` يحذف `ToolExecution` و`Message` و`Activity` المرتبطة.
- لا يوجد سجل append-only.
- `Activity` قابل للتعديل من قاعدة البيانات.

**الإصلاح:**

- `audit_events` append-only، لا حذف من الوكلاء.
- حذف المهمة = أرشفة، وليس حذف سجل الأدوات.
- Hash chain اختياري (`prev_hash`, `hash`) لكشف التلاعب.
- صلاحية الحذف للـ CEO فقط، مع تسجيل.

### 3.4 PermissionManager غير موصول

- `app/services/permissions.py` موجود لكن Runner لا يستخدمه.
- `tools_for_employee` هو المسار الفعلي.
- `PROTECTED_TOOLS` معرّفة لكن غير مستخدمة.

**الإصلاح:**

- توحيد المسار في `PermissionEngine`.
- منع منح `request_approval` و`finish_task` عبر صفوف.
- اختبارات لكل حالة.

### 3.5 `run_tests` = تنفيذ كود

- `run_tests` يشغّل `pytest` في Workspace.
- pytest يستورد `conftest.py` وأي plugins محلية.
- وكيل يستطيع كتابة `conftest.py` خبيث ثم تشغيله.
- هذا يتجاوز «لا Shell» عملياً.

**الأثر:** تنفيذ كود بصلاحيات المستخدم، ووصول للشبكة والملفات.

**الإصلاح (حسب المخاطر):**

1. **قصير المدى:** `run_tests` يتطلب موافقة CEO للموظفين غير الموثوقين، أو يعمل فقط على مشروع معزول.
2. **متوسط المدى:** تشغيل الاختبارات في عملية منفصلة بصلاحيات محدودة، مع:
   - `PYTHONPATH` مقيد.
   - منع `conftest.py` من خارج المشروع.
   - تعطيل plugins غير الموثوقة.
   - مهلة صارمة.
3. **طويل المدى:** Windows Sandbox / VM منفصلة للتنفيذ غير الموثوق.
4. **بديل:** تشغيل الاختبارات في CI معزول (GitHub Actions) وليس على جهاز CEO.

> هذا قرار يجب أن يعتمده CEO. لا يمكن الادعاء بأن النظام آمن مع تنفيذ كود عشوائي محلياً.

### 3.6 `http_check` يتجاوز صلاحيات الموظف

- `http_check` يستدعي `GET` على `localhost:8000`.
- API بلا مصادقة يعني أن أي موظف لديه `http_check` يستطيع قراءة:
  - `/api/state` (كل الشركة)
  - `/api/employees` (كل الموظفين)
  - `/api/audit` (كل التدقيق)
  - `/api/reports`
- هذا يتجاوز `read_file`/`list_files` المحدودين.

**الإصلاح:**

- مصادقة API.
- تقييد `http_check` بمسارات محددة (health فقط افتراضياً).
- أو إعطاء الوكيل token بصلاحيات محدودة.

### 3.7 إعدادات لا تؤثر

- `max_concurrency` في الإعدادات لا يعيد تهيئة `Semaphore`.
- `auto_recover` مخزّن لكن غير مستخدم.
- `priority` مخزّن لكن scheduler لا يرتب به.

**الأثر:** إدارة غير حقيقية؛ المستخدم يظن أنه تحكم وهو ليس كذلك.

**الإصلاح:** ربط الإعدادات بالتنفيذ، أو إزالتها من الواجهة حتى تُنفَّذ.

### 3.8 لا حدود لكل موظف

- `max_steps` عام.
- لا حد لعدد المهام النشطة لكل موظف.
- لا rate limit لإنشاء المهام.
- لا حد لاستهلاك الذاكرة/المعالج.

**الإصلاح:** Quotas + rate limits + مراقبة.

---

## 4. حدود الاستقلالية المعتمدة

| العملية | التصرف | الضابط |
|---|---|---|
| التخطيط وتقسيم المهام | تلقائي | Orchestrator + Plan |
| تعيين الموظفين وفق الصلاحيات | تلقائي | Dispatcher + PermissionEngine |
| تنفيذ المهام المسموح بها | تلقائي | Harness + Tools |
| الاختبارات والتحقق | تلقائي (مع عزل) | Tool + Sandbox |
| إعادة محاولة محدودة | تلقائي | RetryPolicy |
| تعديل أهداف الشركة | **موافقة CEO** | ApprovalGate |
| حذف بيانات أو مشاريع | **موافقة CEO** | ApprovalGate + Archive |
| تغيير الصلاحيات | **موافقة CEO** | ApprovalGate |
| الوصول خارج Workspace | **ممنوع** | safe_path + root |
| نشر أو عملية حساسة | **موافقة مسبقة** | ApprovalPolicy |

**قاعدة:** لا يمكن للنموذج أن يمنح نفسه صلاحية. الصلاحيات تُدار من CEO/API فقط.

---

## 5. نموذج السياسة (Policy Model)

```text
Principal:  ceo | agent:<id> | system | workflow
Action:     tool:<name> | api:<route> | workflow:<key>
Resource:   workspace:<employee/project> | task:<id> | project:<id>
Risk:       low | medium | high | critical
Decision:   allow | deny | require_approval
Context:    project, task, time, attempt, actor
```

**أمثلة:**

| السياسة | القرار |
|---|---|
| `agent:developer` → `tool:write_file` → `workspace:own` | allow |
| `agent:developer` → `tool:write_file` → `workspace:other` | deny |
| `agent:*` → `tool:request_approval` | allow (لكن لا يُمنح كصلاحية عادية) |
| `agent:developer` → `tool:run_tests` | allow مع sandbox، أو require_approval |
| `ceo` → `api:/api/employees/*/permissions` | allow + audit |
| `agent:*` → `api:/api/audit` | deny (إلا عبر أداة محددة) |
| `agent:*` → `workspace:outside` | deny |

**التنفيذ:** يبدأ بسيطاً (allow/deny/require_approval) في جدول `approval_policies`، ثم يتوسع.

---

## 6. تصميم التدقيق (Audit)

### 6.1 فصل السجلات

| السجل | الغرض | التعديل |
|---|---|---|
| `activities` | عرض حي وسجل نشاط | قابل للأرشفة |
| `tool_executions` | دليل تنفيذ أداة | append-only |
| `audit_events` | تدقيق حوكمة (من فعل ماذا) | append-only + hash |
| `event_store` | أحداث قابلة لإعادة البناء | append-only |

### 6.2 `audit_events`

```text
id, event_id, actor_type, actor_id, action,
subject_type, subject_id, before_json, after_json,
risk, decision, reason, correlation_id, trace_id,
prev_hash, hash, created_at
```

- `hash = sha256(prev_hash + canonical_json(event))`.
- كشف التلاعب عبر التحقق من السلسلة.
- لا حذف. الأرشفة تنقل إلى جدول أرشيف مع الاحتفاظ بالـ hash.

### 6.3 ما يجب تدقيقه

- توظيف/أرشفة/استعادة موظف.
- تغيير صلاحيات أو مهارات.
- إنشاء/إلغاء/حذف مهمة.
- كل تنفيذ أداة (خاصة write/run_tests/http_check).
- كل طلب موافقة وقرار.
- تغيير إعدادات.
- إنشاء/استعادة نسخة احتياطية.
- تغيير نموذج موظف.
- بدء/إنهاء اجتماع.

---

## 7. الأمان التشغيلي

- **Binding:** `127.0.0.1` فقط، وليس `0.0.0.0`.
- **CORS:** قائمة محددة، لا `*`.
- **Docs:** `/docs` محمي أو معطل في التشغيل اليومي.
- **Secrets:** لا مفاتيح في الكود أو Workspace. `.env` مستبعد.
- **Logs:** لا تسجيل محتوى حساس كامل؛ تسجيل digest/مقتطف.
- **Backups:** محمية، وتُشفَّر عند الحاجة.
- **Kill switch:** إيقاف كل الوكلاء فوراً (موجود).
- **Stop employee:** إيقاف موظف واحد (موجود جزئياً عبر offline/break).
- **Emergency:** مسح/تعطيل أداة فوراً دون إعادة تشغيل.

---

## 8. اختبارات الأمان المطلوبة

| الاختبار | المتوقع |
|---|---|
| `write_file("../../app/main.py")` | رفض |
| `write_file("C:\\Windows\\...")` | رفض |
| `read_file` لملف موظف آخر | رفض |
| أداة غير مصرح بها | `blocked` + ToolExecution |
| منح `request_approval` عبر صف | مرفوض/متجاهل |
| موافقة بدون CEO | مرفوضة |
| حذف مهمة لا يحذف Audit | يبقى |
| `http_check` لـ `/api/audit` | مرفوض/محدود |
| إنشاء 100 مهمة | rate limit |
| `run_tests` مع `conftest.py` خبيث | sandbox/رفض |
| الوصول إلى `/api` بدون auth | 401 |
| WebSocket بدون auth | 401/رفض |

---

## 9. خطة التنفيذ

| المرحلة | الحزمة | المخرج |
|---|---|---|
| Phase 2 | S2.1 | Workspace root لكل موظف + اختبارات |
| Phase 2 | S2.2 | PermissionEngine موحد + PROTECTED_TOOLS |
| Phase 2 | S2.3 | منع حذف Audit مع المهمة |
| Phase 2 | S2.4 | ربط `max_concurrency` و`auto_recover` |
| Phase 2 | S2.5 | تقييد `http_check` |
| Phase 2 | S2.6 | قرار `run_tests` (موافقة/عزل) |
| Phase 6 | S6.1 | مصادقة محلية + CSRF |
| Phase 6 | S6.2 | `audit_events` + hash chain |
| Phase 6 | S6.3 | Quotas + rate limits |
| Phase 6 | S6.4 | Approval policies من البيانات |
| Phase 6 | S6.5 | Sandbox للاختبارات |

---

## 10. معايير القبول

- [ ] لا يمكن الوصول إلى API بدون مصادقة (في التشغيل اليومي).
- [ ] كل أداة تمر عبر PermissionEngine.
- [ ] كل موظف معزول في Workspace الخاص به.
- [ ] Audit غير قابل للحذف من الوكلاء.
- [ ] لا يمكن تنفيذ عملية حساسة دون موافقة.
- [ ] `run_tests` لا يمنح تنفيذاً غير مقيد.
- [ ] `http_check` لا يتجاوز صلاحيات الموظف.
- [ ] كل الإعدادات المعروضة تؤثر فعلاً.
- [ ] Kill switch يعمل فوراً.
- [ ] اختبارات الأمان تمر.

---

## 11. خارج النطاق

- KMS / HSM.
- تشفير كامل لقاعدة البيانات في Phase 2.
- SSO / OAuth خارجي.
- Multi-user remote access.
- Kubernetes NetworkPolicy.
