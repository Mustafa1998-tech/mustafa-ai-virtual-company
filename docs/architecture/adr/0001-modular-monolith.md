# ADR-0001: Modular Monolith قبل أي توزيع

- **Status:** Accepted
- **Date:** 2026-12-06
- **Phase:** 0
- **Deciders:** CEO / Architecture

---

## Context

المشروع نظام محلي على Windows، يعمل على جهاز واحد، بعدد موظفين محدود (حالياً 5، وأقصى عملي maybe 10–20). التنفيذ يتم عبر Ollama محلي، وقاعدة SQLite. هناك رغبة في بناء «شركة مؤسسية» بمكونات مثل Harness وOrchestrator وWorkflow وMemory.

الخطر: الانجراف نحو بنية موزعة (Microservices، Kafka، Kubernetes، Celery، Temporal) لمجرد استخدام أسماء مؤسسية، مما يضاعف التعقيد والتشغيل على Windows دون قيمة فعلية.

---

## Decision

نعتمد **Modular Monolith**:

- عملية FastAPI واحدة.
- حدود واضحة بين الوحدات داخل الكود (`agents/harness`, `orchestration`, `workflow`, `memory`, `governance`).
- SQLite واحدة.
- Event Bus داخلي + Outbox.
- لا خدمات خارجية إلزامية.
- لا Microservices، لا Kafka، لا RabbitMQ، لا Kubernetes، لا Celery/Temporal في المراحل 0–5.

نفصل الخدمات فقط عند وجود حاجة مقاسة (حمل، توزيع، عزل أمني) مع ADR جديد.

---

## Consequences

**إيجابيات:**

- تشغيل بسيط على Windows.
- معاملات محلية سهلة.
- اختبارات أسرع.
- لا تكلفة تشغيل.
- إمكانية إعادة الهيكلة الداخلية دون تغيير النشر.

**سلبيات:**

- حدود الوحدات تحتاج انضباطاً يدوياً (لا Network Boundary).
- SQLite قد تصبح عنق زجاجة مع تزامن عالٍ.
- عملية واحدة تعني أن تعطّل جزء قد يؤثر على الكل.

**التخفيف:**

- قواعد اعتماد صارمة (لا Upward imports).
- اختبارات عزل.
- Outbox للأحداث.
- إمكانية استخراج خدمة لاحقاً دون إعادة كتابة.

---

## Alternatives Considered

| البديل | سبب الرفض |
|---|---|
| Microservices | تعقيد تشغيلي بلا حاجة |
| Kubernetes | مبالغة لنظام محلي |
| Kafka/RabbitMQ | بنية تحتية ثقيلة لحدث داخلي |
| Serverless | لا يناسب Local-first/Ollama |
| Desktop App فقط | يفقد قابلية الإدارة والتوسع |

---

## References

- `docs/architecture/overview.md`
- `docs/architecture/component-architecture.md`
- `docs/roadmap/master-roadmap.md`
