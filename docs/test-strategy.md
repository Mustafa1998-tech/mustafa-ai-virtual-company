# Test Strategy — Mustafa AI Virtual Company

> **الغرض:** ضمان أن كل ادعاء إنجاز يقابله اختبار أو دليل حقيقي، وأن التطوير التدريجي لا يكسر السلوك.
> **الحالة الحالية:** 35 اختبار pytest، 3 اختبارات Playwright، Fake-free (تعتمد على Ollama timeout قصير في الاختبارات).

---

## 1. المبادئ

1. **No Ollama dependency in unit/integration tests** — الاختبارات لا تتصل بشبكة Ollama.
2. **No fake success** — الاختبار يتحقق من البيانات الفعلية، لا من نص LLM.
3. **Isolated DB per run** — كل تشغيل يستخدم قاعدة اختبار ويحذفها.
4. **Deterministic** — Fake model ينتج قرارات ثابتة.
5. **Fast** — الاختبارات الأساسية < 10 ثوانٍ.
6. **Regression-first** — أي إصلاح يضيف اختباراً يفشل قبله.
7. **Security tests are mandatory** — خصوصاً المسارات والصلاحيات.

---

## 2. الحالة الحالية

| النوع | العدد | الملفات | ملاحظات |
|---|---|---|---|
| Backend API | ~15 | `test_api.py` | health/state/employees/control/ws |
| Hiring | ~4 | `test_dynamic_hiring_api.py`, `test_hiring_models.py` | توظيف ونماذج |
| Permissions | ~2 | `test_dynamic_permissions.py` | PermissionManager |
| Management | ~8 | `test_management_api.py` | settings/task controls/meetings/approvals/audit/backup |
| Skills/Workspaces | ~3 | `test_skills_and_workspaces.py` | Markdown + workspace |
| Tools | ~2 | `test_tools.py` | workspace tools |
| Office | ~1 | `test_office_manager.py` | positions |
| E2E | 3 | `frontend/e2e/*.spec.ts` | office + hiring + stats |

**الإجمالي:** 35 pytest + 3 Playwright.

**ما لا يغطيه:**

- دورة عمل E2E كاملة بدون Ollama.
- Harness lifecycle/recovery.
- Orchestration/planning.
- Memory/RAG.
- Security (path traversal other employee، approval bypass).
- Performance/concurrency.
- Auth (غير موجود).

---

## 3. هرم الاختبار

```text
        ┌─────────────────────┐
        │  E2E (Playwright)   │  3 الآن → 10+
        ├─────────────────────┤
        │ Integration (API)   │  35 الآن → 60+
        ├─────────────────────┤
        │ Contract / Policy   │  أدوات، صلاحيات، مسارات
        ├─────────────────────┤
        │ Unit (pure logic)   │  lifecycle، planner، scheduler
        └─────────────────────┘
```

**توزيع مستهدف:**

- 50% Unit.
- 30% Integration.
- 10% Contract/Security.
- 10% E2E.

---

## 4. Fake Ollama Adapter

**المشكلة:** الاختبارات الحالية لا تستدعي Ollama فعلياً (timeout 2s)، لكن لا تختبر حلقة التنفيذ.

**الحل:** `backend/tests/fakes/ollama.py`:

```python
class FakeOllama:
    def __init__(self, script: list[dict]) -> None:
        self.script = script
        self.calls = 0

    async def chat(self, *, model, messages, **options) -> str:
        step = self.script[min(self.calls, len(self.script) - 1)]
        self.calls += 1
        return json.dumps(step, ensure_ascii=False)
```

**سيناريوهات:**

| السيناريو | Script |
|---|---|
| Delegate then finish | `[{action: delegate_task...}, {action: finish_task...}]` |
| Write + test + finish | `[{write_file}, {run_tests}, {finish_task}]` |
| Approval | `[{request_approval...}]` |
| Invalid JSON | `["not json", {finish_task...}]` |
| Max steps | `[{read_file} x N]` |
| Tool blocked | `[{action: {tool: "run_shell"}}]` |

**الاستخدام:** monkeypatch `app.services.ollama.ollama` أو تمرير عبر DI في Harness.

---

## 5. مصفوفة الاختبار حسب الطبقة

### 5.1 Domain / Pure Logic

| الموضوع | الاختبار |
|---|---|
| Lifecycle transitions | كل انتقال مسموح/ممنوع |
| RetryPolicy | transient vs permanent vs policy |
| Planner validation | cycles، missing acceptance |
| Dispatcher scoring | role/skills/load |
| Dependency readiness | finish_to_start/start_to_start |
| Scheduler | priority/aging/concurrency |
| Evaluator | evidence required |
| Policy engine | allow/deny/require_approval |

### 5.2 Harness

| الموضوع | الاختبار |
|---|---|
| Run creation | task queued → running → completed |
| Step recording | AgentStep لكل خطوة |
| Context budget | لا يتجاوز الحد |
| Tool policy | blocked tool لا ينفّذ |
| Approval | pause/resume/requeue |
| Retry | transient ينجح بعد محاولتين |
| Recovery | restart mid-task |
| Isolation | ملف موظف آخر مرفوض |
| Evaluation | لا إغلاق بلا دليل |

### 5.3 Orchestration

| الموضوع | الاختبار |
|---|---|
| Goal → Plan | plan محفوظ ومتحقق |
| Plan approval | لا تنفيذ قبل الموافقة |
| Dispatch | اختيار صحيح |
| Dependencies | لا بدء مبكر |
| Parallel | خطوتان معاً |
| Sequential | ترتيب صحيح |
| Failure | blocked dependents |
| Conflict | تصعيد |
| Aggregation | تقرير بأدلة |

### 5.4 API / Integration

| الموضوع | الاختبار |
|---|---|
| Employees | hire/update/archive/restore/permissions/skills |
| Tasks | create/update/cancel/retry/reassign/delete |
| Approvals | list/approve/reject |
| Meetings | start/end/action items |
| Reports | filters/CSV/artifacts |
| Audit | filters/CSV |
| Settings | round-trip/validation |
| Backups | create/list/download/traversal |
| State/WS | snapshot/events |

### 5.5 Security

| الاختبار | المتوقع |
|---|---|
| `write_file("../x")` | رفض |
| absolute path | رفض |
| other employee dir | رفض |
| symlink escape | رفض |
| blocked suffix | رفض |
| tool not allowed | blocked + log |
| grant `request_approval` row | ignored/deny |
| approve without CEO | مرفوض |
| delete task preserves audit | يبقى |
| `http_check` `/api/audit` | مرفوض |
| no auth on `/api` | 401 (Phase 6) |
| rate limit task creation | 429 (Phase 6) |
| `run_tests` malicious conftest | sandbox/refuse |

### 5.6 E2E (Playwright)

| الاختبار | المتوقع |
|---|---|
| Office loads | canvas + labels + no console errors |
| Dashboard stats | فتح تفاصيل |
| Hiring flow | فتح نموذج + إنشاء |
| Employees management | قائمة + تعديل + صلاحيات |
| Approvals | فتح + قرار (ببيانات اختبار) |
| Meetings | بدء/إنهاء + مهمة |
| Reports | فلترة + معاينة |
| Audit | فلترة + CSV |
| Settings | حفظ + مهارة + نسخة |
| 3D movement | مرتبط بحدث حقيقي |

### 5.7 Performance / Recovery

| الاختبار | الهدف |
|---|---|
| 10 مهام متزامنة | لا تعطيل، احترام max_concurrency |
| Ollama timeout | retry/fail واضح |
| Restart mid-run | لا نجاح وهمي |
| Large file | رفض > 200KB |
| Many tasks | scheduler عادل |
| WS reconnect | snapshot متسق |

---

## 6. بيانات الاختبار

- `conftest.py` ينشئ `test_company.db` ويحذفه قبل كل تشغيل.
- `DATABASE_URL` منفصل.
- `OLLAMA_TIMEOUT_SECONDS=2`, `OLLAMA_MAX_RETRIES=0`.
- الموظفون Seed يُنشؤون في `Company.init`.
- لا نستخدم قاعدة التشغيل `backend/data/company.db`.
- لا نستخدم Ollama حقيقي في CI.

---

## 7. الأوامر

```powershell
# Backend
cd backend
.\.venv\Scripts\python.exe -m pytest -q

# Frontend build/typecheck
cd frontend
npm run build

# E2E (يتطلب تشغيل backend + frontend)
npx playwright test
```

---

## 8. CI مقترح (GitHub Actions)

```yaml
jobs:
  backend:
    runs-on: windows-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: "3.13" }
      - run: pip install -r backend/requirements.txt
      - run: python -m pytest -q
        working-directory: backend

  frontend:
    runs-on: windows-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with: { node-version: "20" }
      - run: npm ci
        working-directory: frontend
      - run: npm run build
        working-directory: frontend
```

**E2E في CI:** اختياري في البداية (يحتاج backend + frontend + Playwright browsers). يمكن تشغيله ليلاً أو يدوياً.

---

## 9. تغطية

| المرحلة | الهدف |
|---|---|
| Phase 1 | 35+ اختباراً، E2E أساسية |
| Phase 2 | +25 اختبار Harness/Security |
| Phase 3 | +30 اختبار Orchestration/Workflow |
| Phase 4 | +15 اختبار Memory/RAG |
| Phase 6 | +10 اختبار Auth/Governance |
| Phase 7 | E2E كامل |

**لا نطارد نسبة تغطية عمياء؛ نغطي السلوك الحرج والمخاطر.**

---

## 10. بوابات الجودة

| البوابة | الشرط |
|---|---|
| Unit/Integration | 100% pass |
| TypeScript | `tsc --noEmit` |
| Build | `npm run build` |
| E2E | الأساسية pass |
| Security | اختبارات المسارات/الصلاحيات pass |
| No Fake Activity | مراجعة الأحداث |
| Docs | محدّثة |
| Data | لا فقدان |

---

## 11. إدارة العيوب

- كل bug: اختبار يفشل أولاً.
- كل إصلاح: اختبار يمنع التكرار.
- كل سلوك جديد: اختبار قبول.
- لا إغلاق bug بلا دليل.

---

## 12. قيود معروفة

- لا Ollama في CI (Fake فقط).
- لا اختبار أداء GPU.
- لا اختبار Windows Sandbox (حتى Phase 6).
- E2E يحتاج خدمات محلية.
- SQLite اختبار قد لا يحاكي contention الإنتاج.

---

## 13. تعريف الإنجاز للاختبار

- [ ] اختبارات الوحدة للسلوك الجديد.
- [ ] اختبار تكامل عبر API.
- [ ] اختبار أمني إن لمس المسارات/الصلاحيات.
- [ ] اختبار E2E إن لمس الواجهة.
- [ ] لا تراجع في 35+ اختباراً.
- [ ] Fake Ollama للسيناريوهات.
- [ ] توثيق الاختبار في الوثيقة ذات الصلة.

---

## 14. المبدأ الأخير

**الاختبار الجيد لا يثبت أن الكود يعمل فقط؛ يثبت أن النظام لا يدّعي ما لم يحدث.**
