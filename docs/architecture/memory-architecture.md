# Memory & Knowledge Architecture

> **Status:** Target design — Phase 4
> **القاعدة:** الذاكرة ليست سجل تدقيق. سجل التدقيق يجيب «ماذا حدث؟» بشكل غير قابل للتلاعب. الذاكرة تجيب «ماذا يجب أن أتذكره لأعمل أفضل؟» بشكل قابل للتحديث والتلخيص.

---

## 1. المشكلة الحالية

اليوم الموظف يبدأ كل مهمة من الصفر تقريباً:

- `runner._context_block` يجمع آخر 12 مهمة و8 رسائل و10 أدوات من قاعدة البيانات.
- المهارات (`Skill`) هي Markdown ثابت يُحقن في الـ Prompt.
- لا توجد ذاكرة طويلة المدى، ولا تلخيص، ولا استرجاع دلالي.
- لا توجد ذاكرة مشتركة بين الفريق أو المشروع.
- لا يستفيد الموظف من أخطائه السابقة إلا إذا صادف أنها ضمن آخر 12 مهمة.

**النتيجة:** سلوك متكرر، أخطاء متكررة، وفقدان معرفة المشروع.

---

## 2. أنواع الذاكرة الأربعة

| النوع | النطاق | المالك | العمر | أمثلة |
|---|---|---|---|---|
| **Agent Memory** | موظف واحد | Employee | طويل | خبرات، قرارات، أخطاء متكررة، أسلوب عمل |
| **Company Memory** | الشركة | CEO / Governance | دائم | سياسات، قرارات إدارية، هيكل، معرفة مؤسسية |
| **Project Memory** | مشروع | Project Manager | عمر المشروع | متطلبات، قرارات، ملفات، مشكلات، Glossary |
| **Episodic Memory** | حدث/مهمة | النظام | طويل | ماذا حدث؟ لماذا فشل؟ كيف حُلّت المشكلة؟ |

**أمثلة عملية:**

- Agent: «المطور يتعلم أن `requests` غير مثبتة؛ يستخدم `urllib` أو `httpx`.»
- Company: «كل عمليات الحذف تحتاج موافقة CEO.»
- Project: «هذا المشروع يستخدم SQLite ولا يستخدم ORM في طبقة الـ API.»
- Episodic: «مهمة `task_x` فشلت لأن Ollama انقطع؛ الحل كان retry بعد 5 ثوانٍ.»

---

## 3. ما لا نخلطه

| ليس ذاكرة | لماذا |
|---|---|
| `Activity` | سجل أحداث للعرض والتدقيق، وليس معرفة قابلة للاسترجاع |
| `ToolExecution` | دليل تنفيذ، وليس خلاصة خبرة |
| `Skill` | تعليمات ثابتة يكتبها الإنسان، وليست ذاكرة مستنتجة |
| `Task.result` | نتيجة مهمة واحدة، وليست معرفة معممة |
| Audit Trail | يجب أن يبقى غير قابل للتعديل، والذاكرة قابلة للتحديث |

---

## 4. التخزين

```mermaid
flowchart TB
  subgraph SQLite
    MEM[(memories)]
    MEMFTS[(memories_fts FTS5)]
    MEMVEC[(memory_embeddings)]
    SKILLS[(skills / employee_skills)]
    POLICY[(company_policies)]
  end

  subgraph Markdown["Markdown (curated)"]
    SKILLMD[skills/*.md]
    POLICYMD[policies/*.md]
    DOCS[docs/architecture/*.md]
  end

  MEM --> MEMFTS
  MEM --> MEMVEC
  SKILLS --> SKILLMD
  POLICY --> POLICYMD
  DOCS --> MEM
```

### 4.1 الجدول الأساسي

```text
Memory
  id            TEXT PK
  scope         TEXT  -- agent | company | project | episodic
  owner_id      TEXT  -- employee_id | company | project_id | task_id
  project_id    TEXT NULL
  kind          TEXT  -- fact | decision | lesson | preference | summary | glossary
  title         TEXT
  content       TEXT
  source_type   TEXT  -- task | meeting | manual | event
  source_id     TEXT NULL
  importance    INTEGER  -- 1..5
  confidence    REAL     -- 0..1
  created_by    TEXT
  created_at    DATETIME
  updated_at    DATETIME
  expires_at    DATETIME NULL
  archived      BOOLEAN DEFAULT 0
```

### 4.2 البحث النصي

```sql
CREATE VIRTUAL TABLE memories_fts USING fts5(
  title, content, kind, content='memories', content_rowid='rowid'
);
```

- يُستخدم للبحث السريع بدون نماذج.
- يدعم العربية جزئياً حسب tokenizer؛ يجب اختبار tokenizer مناسب (unicode61).
- يُحدَّث عبر triggers أو إعادة بناء دورية.

### 4.3 التضمينات المحلية

- النموذج: `nomic-embed-text` أو أي embedding model محلي متاح.
- **مهم:** `ollama.list_models()` الحالي يستبعد نماذج الـ embedding من قائمة موظفي الشركة. هذا صحيح، لكن يجب إضافة مسار اكتشاف منفصل للـ embeddings.
- التخزين: BLOB (float32 array) أو JSON، مع `model`, `dims`, `created_at`.
- البحث: cosine similarity في Python داخل نطاق مفلتر (وليس مسحاً لكل الذاكرة).
- لا نضيف FAISS/Chroma في البداية؛ SQLite + Python كافٍ لآلاف السجلات. ننتقل لمكتبة محلية فقط عند إثبات الحاجة.

---

## 5. كتابة الذاكرة (Write Pipeline)

```mermaid
flowchart LR
  T[Task / Meeting / Event] --> C[Collect]
  C --> S[Summarize]
  S --> X[Extract candidate memories]
  X --> P{Policy check}
  P -->|agent/project| W[Write with scope]
  P -->|company| A[CEO approval or governance rule]
  A --> W
  W --> I[Index FTS + Embedding]
```

**قواعد الكتابة:**

1. لا تُكتب ذاكرة من نص LLM وحده؛ يجب أن ترتبط بـ `source_type` و`source_id`.
2. الذاكرة المؤسسية (`company`) تحتاج موافقة CEO أو سياسة موثقة.
3. لا تُكتب أسرار أو مفاتيح أو محتوى حساس.
4. كل ذاكرة لها `confidence` و`importance`.
5. الذاكرة القديمة تُلخَّص ولا تُحذف صامتاً؛ تُؤرشف.
6. لا تُكتب ذاكرة أثناء مهمة فاشلة كأنها درس مؤكد؛ تُكتب كـ `hypothesis` حتى التحقق.
7. منع التكرار عبر تشابه النص/التضمين.

**متى نكتب؟**

- بعد إغلاق مهمة بنجاح أو فشل موثق.
- بعد اجتماع له قرارات.
- بعد موافقة/رفض CEO لقرار متكرر.
- عند اكتشاف خطأ متكرر (نفس `error_class` 3 مرات).
- عند إدخال معرفة يدوية من Knowledge Center.

---

## 6. قراءة الذاكرة (Retrieval Pipeline)

```mermaid
flowchart LR
  Task[Task + Employee + Project] --> Q[Query Builder]
  Q --> F[Scope & Permission Filter]
  F --> FTS[FTS5 Search]
  F --> VEC[Vector Search]
  FTS --> R[Rank & Dedupe]
  VEC --> R
  R --> B[Token Budget]
  B --> P[Context Block]
```

**المدخلات:**

- نص المهمة + `acceptance`.
- `employee_id`، `project_id`، `goal_id`.
- آخر أخطاء/أدوات.
- نوع المهمة (تطوير، QA، تخطيط).

**الترتيب:**

1. فلترة بالصلاحيات والنطاق: Agent للوكيل، Project للمشروع، Company للجميع، Episodic للجميع حسب الصلاحية.
2. FTS للكلمات المفتاحية.
3. Vector للتشابه الدلالي (إن وُجد embedding).
4. دمج النتائج (Reciprocal Rank Fusion أو وزن بسيط).
5. إزالة التكرار.
6. ترتيب: `importance` + `recency` + `relevance` + `confidence`.
7. ميزانية: افتراضي 1500–2500 حرف للذاكرة، قابلة للتهيئة.
8. تسجيل ما تم إدخاله ولماذا (في `AgentStep`).

**قاعدة صارمة:** الذاكرة تُحقن كـ **بيانات** في قسم منفصل، وليس كتعليمات. يجب أن يوضح الـ Prompt أن الذاكرة قد تكون قديمة أو خاطئة، وأن المهمة الحالية ومعايير القبول لها الأولوية.

---

## 7. الصلاحيات والخصوصية

| النطاق | من يقرأ | من يكتب |
|---|---|---|
| Agent Memory | الموظف صاحبها + مديره | الموظف (تلقائي) / المدير (مراجعة) |
| Project Memory | أعضاء المشروع | PM / Orchestrator (تلقائي) |
| Company Memory | الجميع | CEO / Governance فقط |
| Episodic | الجميع حسب الصلاحية | النظام تلقائياً |

- لا تُقرأ ذاكرة موظف آخر في سياق مهمة عادية.
- لا تُقرأ ذاكرة مشروع لا ينتمي إليه الموظف.
- لا تُصدَّر الذاكرة إلى أي خدمة خارجية.
- الحذف النهائي يحتاج موافقة CEO (سياسة البيانات).

---

## 8. التكامل مع Harness

```python
class MemoryAdapter(Protocol):
    async def read(self, query: MemoryQuery) -> list[MemoryItem]: ...
    async def write(self, item: MemoryItem) -> str: ...
    async def summarize(self, scope: str, owner_id: str) -> str | None: ...
```

`ContextBuilder` يستدعي `MemoryAdapter.read` ويضع الناتج في قسم `الذاكرة ذات الصلة`، مع حد أقصى.

`Evaluator` أو `Orchestrator` يستدعي `write` عند إغلاق المهمة، وفق سياسة.

**لا يعرف Harness كيف تُخزَّن الذاكرة؛ يعرف فقط العقد.**

---

## 9. التكامل مع Knowledge Center

شاشة Knowledge Center (Phase 4/7) تتيح:

- عرض/بحث الذاكرة حسب النطاق.
- إضافة معرفة يدوية (Company/Project).
- مراجعة الذاكرة المستنتجة واعتمادها أو أرشفتها.
- عرض المصدر (`source_type`, `source_id`) لكل معلومة.
- حذف/أرشفة بصلاحية.
- إدارة Skills وPolicies المنفصلة.

**لا نخلط Knowledge Center مع Audit Center.** الأول معرفة قابلة للتعديل، والثاني سجل غير قابل للتعديل.

---

## 10. التقييم

كيف نعرف أن الذاكرة تنفع؟

| المقياس | الهدف |
|---|---|
| تكرار نفس الخطأ | ينخفض بعد 3 مهام مشابهة |
| زمن إنجاز مهمة متكررة | ينخفض |
| استخدام الذاكرة في السياق | مسجّل لكل مهمة |
| ذاكرة خاطئة/قديمة | قابلة للتصحيح والأرشفة |
| تسريب ذاكرة بين مشاريع | صفر |
| تضخم السياق | لا يتجاوز الميزانية |

**لا نعتبر الذاكرة ناجحة لأنها «موجودة»؛ نعتبرها ناجحة إذا غيّرت نتيجة قابلة للقياس.**

---

## 11. خطة التنفيذ (Phase 4)

| ID | الحزمة | المخرج |
|---|---|---|
| M4.1 | Memory schema + FTS5 | جداول + فهرس + Repository |
| M4.2 | MemoryAdapter | قراءة/كتابة مبدئية |
| M4.3 | Episodic extraction | تلخيص مهمة مكتملة/فاشلة |
| M4.4 | Agent memory | ذاكرة لكل موظف + Context |
| M4.5 | Project memory | مرتبطة بمشروع |
| M4.6 | Company memory + approval | معرفة مؤسسية محكومة |
| M4.7 | Local embeddings | اكتشاف نموذج + فهرسة + بحث |
| M4.8 | Knowledge Center UI | عرض/بحث/اعتماد |
| M4.9 | Memory evaluation | مقاييس وتحسين |

---

## 12. معايير القبول

- [ ] الموظف يسترجع ذاكرة ذات صلة قبل المهمة، وليس فقط آخر 12 مهمة.
- [ ] الذاكرة مصنفة بنطاق ومالك ومصدر.
- [ ] لا تتسرب ذاكرة مشروع لموظف غير مصرح.
- [ ] الذاكرة المؤسسية تحتاج اعتماداً.
- [ ] البحث يعمل بدون إنترنت وبدون خدمة خارجية.
- [ ] ميزانية السياق محترمة.
- [ ] يمكن أرشفة ذاكرة خاطئة وتصحيحها.
- [ ] Audit منفصل تماماً عن Memory.

---

## 13. خارج النطاق

- GraphRAG أو Knowledge Graph في هذه المرحلة.
- Fine-tuning للنماذج.
- تخزين ذاكرة في سحابة.
- ذاكرة مشتركة بين شركات.
- استرجاع صوتي/بصري.
