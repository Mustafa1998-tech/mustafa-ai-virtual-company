# Model Routing

> **Status:** Target design — Phase 6
> **القاعدة:** النموذج ليس هوية الموظف. للموظف نموذج افتراضي، وModel Router يستطيع اختيار نموذج أنسب لمهمة محددة، محلياً ودون كسر السياق.

---

## 1. الوضع الحالي

- كل موظف له `Employee.model` ثابت.
- `PREFERRED_MODELS` في `config.py` تُستخدم فقط عند Seed/Repair.
- `ollama.list_models()` يكتشف النماذج المتاحة حياً.
- `company.set_model()` يسمح للـ CEO بتغيير النموذج يدوياً.
- `_call_model` يستخدم `employee.model` في كل خطوة.
- لا يوجد تصنيف مهام، ولا قياس أداء، ولا تبديل تلقائي.
- لا يوجد Embedding model path (نماذج الـ embedding مستبعدة من قائمة الموظفين).

**النتيجة:** لا استفادة من وجود نماذج مختلفة (Reasoning / Coding / Fast)، وقد يُستخدم نموذج بطيء لمهمة بسيطة أو نموذج صغير لمهمة معقدة.

---

## 2. فئات النماذج

| الفئة | الاستخدام | أمثلة محلية |
|---|---|---|
| **Reasoning** | تخطيط، تحليل، قرارات معمارية | `qwen2.5:7b`, `deepseek-r1:7b`, `qwen3:8b` |
| **Coding** | كتابة/إصلاح كود، مراجعة | `qwen2.5-coder:*`, `qwen2.5:7b` |
| **Fast** | مهام قصيرة، رسائل، تلخيص | `qwen2.5:3b`, `gemma3:*` |
| **Embedding** | ذاكرة/RAG | `nomic-embed-text` |
| **Vision** (اختياري) | صور/مخططات | `llava` (إن لزم) |

> الأسماء أمثلة، وليست افتراضات. الاكتشاف حي من Ollama.

---

## 3. مدخلات التوجيه

| المدخل | المصدر | الاستخدام |
|---|---|---|
| نوع المهمة | `Task.kind` / `PlanStep.kind` | coding / planning / QA / chat |
| الدور | `Employee.title` / `department` | مطور → Coding، CTO → Reasoning |
| تعقيد المهمة | طول الوصف + عدد الخطوات المتوقعة | Fast vs Reasoning |
| حجم السياق | `prompt_chars` | استبعاد نموذج سياقه صغير |
| القدرات | Ollama model capabilities | completion / tools / vision |
| التوفر | `/api/tags` | استبعاد غير المثبت |
| الحمل | عدد المهام النشطة | تفادي التزاحم |
| الموارد | RAM/VRAM (يدوي/مستكشف) | تفادي OOM |
| الأداء التاريخي | `AgentStep.duration_ms`, success rate | تحسين الاختيار |
| السياسة | إعدادات CEO | منع/تفضيل نماذج |

---

## 4. سياسة التوجيه

```python
@dataclass(frozen=True)
class RouteRequest:
    task_kind: str
    role: str
    context_chars: int
    requires_tools: bool
    priority: int
    employee_default: str

@dataclass(frozen=True)
class RouteDecision:
    model: str
    reason: str
    fallback: str | None
    class_: str  # reasoning | coding | fast | embedding
```

**قواعد مقترحة:**

1. إن كان للموظف نموذج افتراضي صالح، ابدأ به.
2. إن كانت المهمة Coding ووُجد Coding model أفضل → استخدمه.
3. إن كانت المهمة Planning/Architecture ووُجد Reasoning model → استخدمه.
4. إن كانت المهمة قصيرة (< N حرف) وFast model متاح → استخدمه.
5. إن كان السياق أكبر من نافذة النموذج → استبعده.
6. إن كان النموذج مشغولاً/غير متاح → fallback.
7. لا تبديل في منتصف المهمة إلا عند حدود الخطوة وبسبب مسجل.
8. سجّل القرار في `AgentStep.model` و`route_reason`.

**ممنوع:**

- اختيار نموذج غير مثبت.
- إرسال أي بيانات للخارج.
- تبديل النموذج في منتصف استدعاء واحد.
- استخدام Embedding model كموديل محادثة.

---

## 5. التهيئة

```json
{
  "routing_enabled": true,
  "default_class": "fast",
  "classes": {
    "reasoning": ["qwen2.5:7b", "deepseek-r1:7b"],
    "coding": ["qwen2.5-coder:7b", "qwen2.5:7b"],
    "fast": ["qwen2.5:3b"],
    "embedding": ["nomic-embed-text"]
  },
  "rules": [
    { "when": { "task_kind": "coding" }, "use": "coding" },
    { "when": { "task_kind": "planning" }, "use": "reasoning" },
    { "when": { "task_kind": "chat" }, "use": "fast" }
  ],
  "fallback": "employee_default",
  "max_context_chars": 12000
}
```

- يُخزَّن في `SystemState` أو جدول `model_policies`.
- يمكن تعطيله بالكامل (يعود للنموذج الثابت).
- المرحلة الأولى: يدوي/قواعد بسيطة. لاحقاً: قياس أداء.

---

## 6. اكتشاف الموارد

**الحالي:** لا يوجد.

**المستهدف (تدريجي):**

- قراءة RAM المتاحة (عبر `psutil` أو Windows API) — إضافة اختيارية.
- تقدير حجم النموذج من `/api/tags` (`size`, `parameter_size`).
- حد أقصى للنماذج المحمّلة في نفس الوقت.
- منع تشغيل نموذج كبير إذا كانت الذاكرة منخفضة.
- في البداية: إعداد يدوي `max_concurrent_models` و`max_model_size_gb`.

**لا نعتمد على قياس دقيق غير موجود.** نبدأ بسيطاً وآمناً.

---

## 7. التكامل مع Harness

- `ModelRouter.route(request)` يُستدعى في بداية كل خطوة أو بداية المهمة (سياسة).
- `Harness` لا يعرف سياسة التوجيه؛ يستقبل `model` المختار.
- `AgentStep` يسجل `model`, `route_reason`, `fallback_used`.
- إذا فشل النموذج بـ `OllamaError` قابلة لإعادة المحاولة، يمكن `RetryPolicy` اختيار fallback.
- لا يتغير `Employee.model` نفسه إلا بقرار CEO.

---

## 8. التكامل مع الذاكرة/RAG

- Embedding model منفصل عن Chat model.
- `ollama.list_models()` الحالي يستبعد embedding؛ يجب إضافة:
  - `list_chat_models()`
  - `list_embedding_models()`
  - `embed(texts, model)`
- إذا لم يوجد embedding model، تعمل الذاكرة بـ FTS فقط (بدون كسر).

---

## 9. القياس

| المقياس | الهدف |
|---|---|
| زمن الاستجابة | أقل للمهام البسيطة |
| نسبة الفشل | لا تزيد |
| جودة النتيجة | لا تقل (تقييم بشري/آلي) |
| استهلاك الذاكرة | لا يسبب OOM |
| تبديل النموذج | مسجّل ومبرر |
| Fallback rate | منخفض ومفهوم |

**لا نفعّل التوجيه تلقائياً في الإنتاج قبل قياس A/B محلي.**

---

## 10. خطة التنفيذ (Phase 6)

| ID | الحزمة | المخرج |
|---|---|---|
| R6.1 | Model catalog | تصنيف النماذج من Ollama |
| R6.2 | Router | قواعد بسيطة + fallback |
| R6.3 | Config | سياسة قابلة للتحرير |
| R6.4 | Resource guard | حد ذاكرة/نماذج |
| R6.5 | Embedding path | اكتشاف + embed |
| R6.6 | Metrics | زمن/فشل/جودة |
| R6.7 | UI | عرض النموذج المختار وسببه |

---

## 11. معايير القبول

- [ ] لا يُختار نموذج غير مثبت.
- [ ] لا يُستخدم Embedding model للمحادثة.
- [ ] كل قرار توجيه مسجّل مع السبب.
- [ ] يمكن تعطيل التوجيه والعودة للنموذج الثابت.
- [ ] لا تبديل في منتصف استدعاء.
- [ ] لا استهلاك موارد يسبب تعطيل Ollama.
- [ ] المهام البسيطة أسرع دون تراجع الجودة.
- [ ] لا Cloud/Paid APIs.

---

## 12. خارج النطاق

- تدريب/ضبط نماذج.
- قياس GPU دقيق في Phase 6 الأولى.
- توزيع نماذج على أجهزة.
- Model marketplace.
