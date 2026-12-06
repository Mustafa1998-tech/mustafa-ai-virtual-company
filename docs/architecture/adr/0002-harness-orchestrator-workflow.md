# ADR-0002: فصل Harness / Orchestrator / Workflow

- **Status:** Accepted
- **Date:** 2026-12-06
- **Phase:** 0 (التنفيذ في 2–3)
- **Deciders:** CEO / Architecture

---

## Context

`backend/app/agents/runner.py` الحالي يجمع:

- حلقة تنفيذ الوكيل.
- استدعاء النموذج.
- تنفيذ الأدوات.
- التحقق من الصلاحيات.
- الموافقات.
- التفويض (`delegate_task`).
- إعادة المحاولة.
- إنهاء المهمة والفشل.

هذا يجعل من الصعب:

- إضافة موظف ديناميكي بسلوك مضمون.
- اختبار مكون بمعزل.
- إضافة ذاكرة أو توجيه نماذج دون تضخيم الملف.
- فهم «من المسؤول عن ماذا».

---

## Decision

نفصل ثلاث مسؤوليات، حتى لو بقيت في نفس العملية:

### 1. Agent Harness

يدير **وكيلاً واحداً**:

- lifecycle
- prompt/context
- tools/permissions
- execution loop
- approval gate
- retry/recovery
- tracing/evaluation

### 2. Multi-Agent Orchestrator

يدير **التعاون**:

- planning
- dispatch
- dependencies
- scheduling
- handoff
- conflict resolution
- result aggregation

### 3. Workflow Engine

يدير **العملية متعددة المراحل**:

- definitions
- states/transitions
- guards
- human approvals
- retries/compensation

**قواعد:**

- Orchestrator لا ينفّذ أدوات.
- Harness لا يختار من يعمل.
- Workflow لا يستدعي Harness مباشرة؛ يمر عبر Orchestrator.
- الحدود تُفرض بالكود والاختبارات، لا بالتعليقات.

---

## Consequences

**إيجابيات:**

- كل مكوّن قابل للاختبار.
- إضافة موظف جديد لا تتطلب تعديل منطق التنفيذ.
- إمكانية إضافة Memory/Model Router داخل Harness دون لمس Orchestrator.
- وضوح المسؤولية عند الفشل.

**سلبيات:**

- طبقات أكثر، وقد تبدو زائدة في البداية.
- تحتاج انضباطاً في الاستيراد.
- نقل تدريجي من `runner.py` قد يسبب ازدواجية مؤقتة.

**التخفيف:**

- Strangler تدريجي (ADR-0004).
- Facade يحافظ على السلوك.
- اختبارات Golden قبل/بعد.

---

## Alternatives Considered

| البديل | سبب الرفض |
|---|---|
| إبقاء كل شيء في `runner.py` | لا يتوسع، ويخلط المسؤوليات |
| LangGraph/LangChain | لا يفرض الحوكمة المؤسسية، ويضيف تبعية |
| Microservices لكل مكوّن | تعقيد بلا حاجة |
| Orchestrator ينفّذ الأدوات | يخلط التنسيق بالتنفيذ ويفقد العزل |

---

## References

- `docs/architecture/agent-harness.md`
- `docs/architecture/multi-agent-orchestration.md`
- `docs/architecture/workflow-engine.md`
- `docs/architecture/component-architecture.md`
