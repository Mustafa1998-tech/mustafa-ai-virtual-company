# ADR-0003: Local-first + SQLite Event Store

- **Status:** Accepted
- **Date:** 2026-12-06
- **Phase:** 0 (التنفيذ في 3–4)
- **Deciders:** CEO / Architecture

---

## Context

النظام يجب أن يعمل محلياً بالكامل على Windows:

- Ollama محلي.
- لا APIs مدفوعة.
- لا سحابة.
- بيانات الشركة حساسة.

في الوقت نفسه، نحتاج أحداثاً قابلة للتدقيق وإعادة البناء، وذاكرة، وسجلات تدقيق. الخيارات الشائعة (Kafka، PostgreSQL، Redis Streams، Temporal) تضيف خدمات وتشغيلاً واعتمادات لا تتناسب مع المرحلة.

---

## Decision

نعتمد:

1. **SQLite** كقاعدة بيانات واحدة (WAL mode موجود).
2. **Outbox pattern** داخل SQLite لضمان اتساق الحالة والأحداث.
3. **Event Store** جدول append-only في SQLite، مع `sequence` لكل Aggregate.
4. **In-process Event Bus** للنشر الحي.
5. **WebSocket** للإسقاط إلى الواجهة.
6. **Markdown** للمهارات والسياسات القابلة للتحرير.
7. **Local embeddings** عبر Ollama عند الحاجة، وFTS5 كبديل.
8. **No Kafka / RabbitMQ / Redis / external vector DB** في المراحل 0–5.

---

## Consequences

**إيجابيات:**

- تشغيل بدون خدمات إضافية.
- نسخ احتياطي بسيط (ملف واحد + Workspace).
- معاملات ACID محلية.
- لا تكلفة.
- سهل الاختبار.

**سلبيات:**

- كتابة متزامنة محدودة.
- Event Store ينمو؛ يحتاج أرشفة/فهارس.
- لا توزيع أفقي.
- Replay يجب أن يكون محكوماً.

**التخفيف:**

- معاملات قصيرة.
- فهارس على `aggregate_id, sequence`.
- أرشفة الأحداث القديمة.
- Replay للقراءة فقط (لا آثار جانبية).

---

## Alternatives Considered

| البديل | سبب الرفض |
|---|---|
| PostgreSQL | خدمة إضافية، لا حاجة الآن |
| Kafka | مبالغة، تعقيد تشغيلي |
| Redis Streams | خدمة إضافية، فقدان بيانات محتمل |
| Temporal | بنية ثقيلة، لا تناسب Windows-first |
| Cloud Event Store | يخالف Local-first |
| Vector DB خارجي | يخالف Local-first والتكلفة |

---

## References

- `docs/architecture/event-driven-architecture.md`
- `docs/architecture/data-architecture.md`
- `docs/architecture/memory-architecture.md`
- `backend/app/database/db.py`
