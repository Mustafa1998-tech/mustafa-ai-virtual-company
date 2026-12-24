# Mustafa AI Virtual Company

تطبيق محلي يعمل على Windows يعرض شركة افتراضية ثلاثية الأبعاد مع موظفين AI حقيقيين يعملون عبر Ollama محليًا. الواجهة عربية RTL، والمكتب ثلاثي الأبعاد هو الواجهة الرئيسية.

## ما الذي يقدمه المشروع

- مكتب ثلاثي أبعاد تفاعلي (Three.js) مع كاميرا Orbit وكاميرا دوران 360° داخل المكتب.
- 4 موظفين AI حقيقيين بأدوار مختلفة: مساعد تنفيذي، CTO، مطور، QA.
- شخصية بصرية خامسة تمثل المالك `Mustafa` على مكتب CEO (ليست موظف AI).
- Backend بـ FastAPI + SQLite + WebSocket للأحداث الحية.
- تشغيل وكلاء حقيقي عبر Ollama المحلي مع أدوات مقيدة ومساحة عمل محصورة.
- لوحة حالة، مهام، نشاط مباشر، نماذج Ollama، تحكم Pause/Resume/Stop، ودرج تفاصيل الموظف.
- طبقة مؤسسية: مصادقة API بمفاتيح وأدوار (viewer/operator/admin)، Rate Limiting،
  ترويسات أمان وRequest ID، و`/api/ready` و`/api/metrics` بمؤشرات حقيقية.
- مكتب حي بواجهة V2 نظيفة: شريط علوي رفيع، لوحة جانبية واحدة بتبويبات
  (الشركة/المهام/النشاط/المتصفح/النماذج)، شريط هدف مركزي، إخفاء واجهة
  للعرض الكامل، وبطاقات أسماء صغيرة.
- مكاتب مؤقتة Agent Pods مرقمة POD-01..POD-08: كل وكيل مولّد يحصل فوراً
  على مكتب زجاجي بلافتة ولون، يُحرَّر عند انتهاء مهامه/أرشفته، وقائمة
  انتظار مرئية عند الامتلاء مع ترقية تلقائية.
- ذاكرة Markdown دائمة: `backend/workspace/employees/<id>/MEMORY.md` لكل
  وكيل و`backend/workspace/company/MEMORY.md` للشركة؛ تُقرأ ملخصاً في
  سياق المهام القادمة وتبقى بعد تحرير المكتب.
- مصنع وكلاء ديناميكي: `POST /api/goals` يحوّل هدفاً بلغة طبيعية إلى وكلاء
  مولّدين من البرومبت (مبيعات، دكتور أشعة، محامٍ، معلم، أي مهنة) مع إعادة
  استخدام الموجود، ومهام مفوّضة تلقائياً باعتماديات، وحدود وبوابة موافقة
  للمهن المنظمة. البذرة Demo اختياري (`SEED_DEMO_EMPLOYEES=false`).
- نشر Docker Compose (التطبيق + Ollama) وCI للاختبارات والبناء.
  التفاصيل وحدود النسخة الحالية في [`docs/ENTERPRISE.md`](docs/ENTERPRISE.md).

## حالة المشروع

| البند | الحالة |
|---|---|
| 3D Office + لوحات إدارة | ✅ يعمل |
| تنفيذ وكلاء حقيقي عبر Ollama | ✅ يعمل |
| توظيف ديناميكي + صلاحيات + مهارات | ✅ يعمل |
| تفويض مهام بين الموظفين | 🟡 موجود (MVP) بلا Orchestrator منفصل |
| Agent Harness موحد | 🟡 مدمج داخل `backend/app/agents/runner.py` |
| تخطيط واعتماديات وجدولة | ❌ غير موجود |
| ذاكرة طويلة المدى / RAG | ❌ غير موجود |
| Workflow Engine | ❌ غير موجود |
| اختبارات Backend | ✅ 35 اختباراً تمر |

الخطة التفصيلية في [`docs/roadmap/master-roadmap.md`](docs/roadmap/master-roadmap.md).

## المتطلبات

- Windows
- Python 3.13+ (المشروع تم تطويره على Python 3.13)
- Node.js 20+
- Ollama مثبت ويعمل محليًا على `http://127.0.0.1:11434`

## نماذج Ollama المستخدمة افتراضيًا

| الدور | النموذج الافتراضي |
|---|---|
| مساعد المدير التنفيذي | `qwen2.5:7b` |
| المدير التقني | `qwen2.5:7b` |
| مهندس البرمجيات | `qwen2.5:3b` |
| مهندس ضمان الجودة | `qwen2.5:3b` |

> يمكن تغيير النموذج من واجهة الموظف. تأكد أن النماذج مثبتة في Ollama قبل التشغيل.

## التشغيل السريع

### 1) Backend

```powershell
cd "mustafa-ai-virtual-company\backend"
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### 2) Frontend

```powershell
cd "mustafa-ai-virtual-company\frontend"
npm install
npm run dev
```

افتح: `http://127.0.0.1:5173/`

### تشغيل عبر السكربت

```powershell
cd "mustafa-ai-virtual-company"
.\scripts\start.ps1
```

## الاختبارات

```powershell
cd "mustafa-ai-virtual-company\backend"
.\.venv\Scripts\python.exe -m pytest -q
```

## البنية

```text
mustafa-ai-virtual-company/
  assets/                # GLB characters, fonts, favicon
  backend/               # FastAPI, agents, tools, DB, tests
  docs/                  # architecture, roadmap, design spec, screenshots
  frontend/              # Vite + TypeScript + Three.js UI
  scripts/               # start scripts
```

## التوثيق المعماري

المرجع الملزم لأي تطوير لاحق:

| الوثيقة | المحتوى |
|---|---|
| [`docs/architecture/overview.md`](docs/architecture/overview.md) | نظرة معمارية، المبادئ، فصل Harness/Orchestrator/Workflow، خريطة الوثائق |
| [`docs/architecture/component-architecture.md`](docs/architecture/component-architecture.md) | المكونات الحالية والمستهدفة وقواعد الاعتماد وخطة الاستخراج التدريجي |
| [`docs/architecture/agent-harness.md`](docs/architecture/agent-harness.md) | تصميم Harness الموحد ودورة حياة الوكيل وحزم عمل Phase 2 |
| [`docs/architecture/multi-agent-orchestration.md`](docs/architecture/multi-agent-orchestration.md) | التخطيط والتوزيع والاعتماديات والتجميع |
| [`docs/architecture/security-governance.md`](docs/architecture/security-governance.md) | الثغرات الحالية والضوابط المطلوبة وحدود الاستقلالية |
| [`docs/architecture/adr/`](docs/architecture/adr/) | القرارات المعمارية (Modular Monolith، فصل المكونات، Local-first، Strangler) |
| [`docs/roadmap/master-roadmap.md`](docs/roadmap/master-roadmap.md) | خارطة المراحل 0–7 وبوابات القبول |
| [`docs/roadmap/phase-2.md`](docs/roadmap/phase-2.md) | خطة Agent Harness والضوابط الأمنية العاجلة |
| [`docs/gap-analysis.md`](docs/gap-analysis.md) | مصفوفة الفجوة بين الحالي والمستهدف، مرتبة بالمخاطر |
| [`docs/test-strategy.md`](docs/test-strategy.md) | هرم الاختبار، Fake Ollama، اختبارات الأمان |
| [`docs/design-specification.md`](docs/design-specification.md) | مواصفات الواجهة البصرية |
| [`docs/ASSETS_LICENSES.md`](docs/ASSETS_LICENSES.md) | تراخيص الأصول |

## الأمان والقيود

- لا يوجد تنفيذ Shell حر للوكيل؛ الأدوات مقيدة ومسموح بها حسب الدور.
- عمليات الملفات محصورة داخل `backend/workspace`.
- استدعاءات الأدوات تُسجل في قاعدة البيانات.
- الإجراءات الحساسة/المدمرة تتطلب موافقة حسب سياسة الأدوات.
- التطبيق محلي فقط: لا Cloud AI، لا Claude API.

### قيود أمنية معروفة (قبل التشغيل اليومي)

هذه القيود موثقة في [`docs/architecture/security-governance.md`](docs/architecture/security-governance.md) ومعالِجتها ضمن Phase 2:

- عزل مساحة العمل لكل موظف غير مفروض بعد؛ الوكيل يرى جذر `backend/workspace` بالكامل.
- لا توجد مصادقة على `/api`؛ أي عملية محلية تستطيع التحكم بالشركة.
- `run_tests` يشغّل pytest داخل مساحة العمل، وهو تنفيذ كود فعلي.
- سجل التدقيق يُحذف مع المهمة، ولا يوجد سجل append-only بعد.
- `http_check` يستطيع قراءة أي واجهة محلية بدون صلاحيات الموظف.

## الكاميرا

- زر المنزل: إعادة الضبط.
- +/-: تقريب/إبعاد.
- الهدف: تركيز على الموظف/المالك.
- شريط المؤسسات أعلى الشاشة: زوايا كاميرا جاهزة، تبديل إضاءة النهار/الليل،
  مؤشرات KPI حية، وإدخال مفتاح API عند تفعيل المصادقة.
- **360°**: يدخل وضع دوران تلقائي داخل المكتب حول مركز المشهد، ويمكنك السحب للدوران يدويًا من أي زاوية. الضغط مرة أخرى يعيد الكاميرا للوضع الافتراضي.

## ملاحظات

- قاعدة البيانات التجريبية المحلية وملفات `backend/workspace` مستبعدة من Git.
- لبدء عرض نظيف، احذف `backend/data/company.db` ومحتويات `backend/workspace` بعد إيقاف الخادم.
- راجع `docs/design-specification.md` و`docs/ASSETS_LICENSES.md`.
