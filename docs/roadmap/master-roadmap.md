# Master Roadmap — Mustafa AI Virtual Company

> **الرؤية:** شركة افتراضية واحدة، شبه مستقلة، محلية بالكامل، تحوّل أهداف CEO إلى خطط ومهام، تنفّذها عبر وكلاء داخل Harness موحد، تراجع نفسها، وترفع نتائج قابلة للتحقق.
> **القاعدة:** لا نبدأ التوسع الإداري قبل إثبات أن الموظف يستطيع العمل فعلياً. ولا نبدأ الاستقلالية قبل أن يصبح Harness والصلاحيات والاستعادة موثوقة.

---

## 1. الحالة الحالية (Baseline)

| البند | الحالة |
|---|---|
| Commit | `c44fc26` |
| Backend tests | **35 passed** |
| Frontend build | ✅ |
| 3D Office | ✅ |
| Dynamic hiring | ✅ |
| Permissions/Skills | ✅ |
| Approvals | ✅ |
| Meetings | ✅ |
| Reports/Audit/Backup/Settings | ✅ |
| Multi-agent orchestration | 🟡 Partial (delegation فقط) |
| Agent Harness | 🟡 Partial (داخل `runner.py`) |
| Workflow Engine | ❌ Missing |
| Memory/RAG | ❌ Missing |
| Model Router | ❌ Missing |
| Durable Event Store | ❌ Missing |
| Auth/Governance الكامل | ❌ Missing |

**الخلاصة:** المشروع أقوى بكثير من Demo، لكنه ليس بعد «Enterprise Multi-Agent Platform». هو في نهاية Phase 1 تقريباً، مع دين تقني مركزي في `runner.py`.

---

## 2. المراحل

| المرحلة | الهدف | المخرج الرئيسي | البوابة | الحالة |
|---|---|---|---|---|
| **0** | Architecture Baseline | وثائق معمارية + Gap Analysis + Backlog | كل وثيقة مراجعة ومعتمدة | ✅ هذه الوثائق |
| **1** | Core Recovery | موظفون حقيقيون يعملون ويتعاونون | 35+ اختباراً + دورة عمل E2E | 🟡 معظمها منجز |
| **2** | Agent Harness | Harness موحد لكل موظف | عزل، تتبع، استعادة، صلاحيات | ⏳ التالي |
| **3** | Multi-Agent Orchestration | تخطيط وتوزيع واعتماديات وتجميع | هدف → خطة → تنفيذ → تقرير | ⏳ |
| **4** | Memory & Knowledge | ذاكرة متعددة المستويات + RAG محلي | استرجاع مفيد ومحكوم | ⏳ |
| **5** | Autonomous Company Operations | أهداف، مشاريع، HR، KPI، تقارير دورية | شركة تعمل وفق أهداف | ⏳ |
| **6** | Governance & Intelligence | Model Router، Audit، Security، Observability | قابلة للقياس والمحاسبة | ⏳ |
| **7** | Enterprise Experience | CEO Dashboard، 3D، Backup/Restore، CI/CD، E2E | إصدار يومي متكامل | ⏳ |

---

## 3. تسلسل المراحل

```mermaid
flowchart LR
  P0[Phase 0<br/>Architecture] --> P1[Phase 1<br/>Core Recovery]
  P1 --> P2[Phase 2<br/>Agent Harness]
  P2 --> P3[Phase 3<br/>Orchestration]
  P3 --> P4[Phase 4<br/>Memory]
  P4 --> P5[Phase 5<br/>Company Ops]
  P5 --> P6[Phase 6<br/>Governance]
  P6 --> P7[Phase 7<br/>Experience]
  P2 -.-> S[Security hotfixes]
  S -.-> P2
```

**لماذا هذا الترتيب؟**

1. لا معنى لـ Orchestration فوق Harness غير موثوق.
2. لا معنى لـ Memory قبل وجود Runs/Steps يمكن ربط الذاكرة بها.
3. لا معنى لـ Autonomous Operations قبل وجود Orchestration وMemory.
4. Governance لا يُؤجَّل كلياً؛ الضوابط العاجلة تُنفَّذ في Phase 2 (Workspace، Permissions، Audit، Auth المبدئي).
5. Enterprise Experience يأتي أخيراً لأنه يعرض ما تم بناؤه، لا يخفي نقصه.

---

## 4. تعريف الإنجاز (Definition of Done) لكل مرحلة

أي مرحلة لا تُعتبر مكتملة إلا إذا:

- [ ] المخرج الرئيسي موجود وقابل للاستخدام.
- [ ] اختبارات جديدة تغطي السلوك.
- [ ] لا تراجع في الاختبارات الحالية.
- [ ] لا ادعاء نجاح بلا دليل.
- [ ] التوثيق محدّث (`docs/architecture`, `docs/roadmap`).
- [ ] لا كسر للـ API أو البيانات الحالية.
- [ ] مراجعة أمنية للصلاحيات والمسارات.
- [ ] قبول CEO للبوابة.

---

## 5. المخاطر

| المخاطرة | الاحتمال | الأثر | التخفيف |
|---|---|---|---|
| تضخم `runner.py` أكثر | مرتفع | صعوبة التطوير | Phase 2 فوراً |
| تنفيذ كود عبر `run_tests` | متوسط | أمني مرتفع | عزل/موافقة |
| SQLite contention | متوسط | بطء/فشل | معاملات قصيرة + Outbox |
| Ollama بطيء/غير متاح | مرتفع | فشل مهام | Timeout + Retry + Fallback |
| إعادة كتابة تخرج عن السيطرة | متوسط | خسارة وقت | ADR-0004 Strangler |
| إضافة ميزات بلا اختبارات | مرتفع | دين تقني | Definition of Done |
| اعتماد على نموذج واحد | متوسط | جودة متغيرة | Model Router لاحقاً |
| بيانات تشغيل تُفقد | منخفض | مرتفع | Backup + لا حذف |

---

## 6. ما لا نفعله

- لا Kubernetes / Kafka / RabbitMQ / Microservices.
- لا LangChain / LangGraph لمجرد الشهرة.
- لا Cloud AI / Paid API.
- لا إعادة كتابة Backend.
- لا وكلاء بلا حدود موارد.
- لا Orchestrator ينفّذ أدوات.
- لا خلط الذاكرة مع Audit.
- لا اعتبار استجابة LLM دليلاً على الإنجاز.
- لا شاشة واحدة تعرض كل شيء.

---

## 7. خريطة الوثائق

| المرحلة | الوثيقة |
|---|---|
| 0 | [phase-0.md](phase-0.md) |
| 1 | [phase-1.md](phase-1.md) |
| 2 | [phase-2.md](phase-2.md) |
| 3 | [phase-3.md](phase-3.md) |
| 4–7 | هذا الملف + الوثائق المعمارية |
| القبول | [acceptance-criteria.md](acceptance-criteria.md) |
| الفجوة | [`../gap-analysis.md`](../gap-analysis.md) |
| الاختبار | [`../test-strategy.md`](../test-strategy.md) |

---

## 8. المراحل 4–7 باختصار

### Phase 4 — Memory & Knowledge

- Agent / Company / Project / Episodic memory.
- SQLite FTS5 + local embeddings.
- Knowledge Center.
- Memory permissions.
- **البوابة:** موظف يستفيد من خبرة سابقة، ومشروع يتشارك معرفة مصرحاً بها.

### Phase 5 — Autonomous Company Operations

- Goals → Plans → Projects → KPIs.
- HR lifecycle، Org hierarchy.
- Meetings recurring + decisions.
- Periodic reports.
- **البوابة:** هدف استراتيجي يتحول إلى خطة ومشاريع ومهام وتقرير دوري.

### Phase 6 — Governance & Intelligence

- Model Router.
- Audit Center + hash chain.
- Security governance + Auth.
- Observability + resource monitoring.
- Evaluation Engine.
- **البوابة:** شركة قابلة للقياس والمحاسبة، مع أدلة.

### Phase 7 — Enterprise Experience

- CEO Dashboard متقدم.
- 3D Office محسّن.
- Project/Org/Knowledge/Tasks screens.
- Backup/Restore.
- CI/CD + E2E.
- **البوابة:** إصدار يومي متكامل، مستقر، وموثق.

---

## 9. مؤشرات النجاح النهائية

| الاختبار | النتيجة المطلوبة | المرحلة |
|---|---|---|
| توظيف موظف | ينشأ ويظهر ويعمل | 1 ✅ |
| تعيين مدير قسم | يدير فريقه | 3 |
| تحديد هدف | يتحول إلى خطة ومهام | 3/5 |
| تفويض مهمة | تنتقل بسياقها | 3 |
| تنفيذ متوازٍ | مهام مستقلة بالتوازي | 3 |
| استخدام الأدوات | تنفيذ حقيقي ضمن الصلاحيات | 1/2 ✅ |
| فشل مهمة | استرداد آمن | 2 |
| ذاكرة الموظف | يستفيد من خبراته | 4 |
| ذاكرة المشروع | معرفة مشتركة مصرح بها | 4 |
| الموافقات | تتوقف حتى الموافقة | 1 ✅ |
| التقييم | نتائج بأدلة | 2/6 |
| إعادة التشغيل | استعادة الحالة | 2 |
| المكتب 3D | حركة من أحداث حقيقية | 1 ✅ |
| التقرير التنفيذي | إنجاز/فشل/تكاليف | 5/7 |

التفصيل في [acceptance-criteria.md](acceptance-criteria.md).

---

## 10. قرار التنفيذ التالي

**الخطوة التالية المعتمدة:** Phase 2 — Agent Harness.

لكن قبل كتابة Harness، يجب إغلاق ثغرات Phase 2 العاجلة:

1. عزل Workspace لكل موظف.
2. توحيد PermissionEngine.
3. منع حذف Audit مع المهمة.
4. ربط `max_concurrency` و`auto_recover`.
5. تقييد `http_check` وقرار `run_tests`.

هذه ليست «تحسينات لاحقة»؛ هي شروط لبناء Harness آمن.
