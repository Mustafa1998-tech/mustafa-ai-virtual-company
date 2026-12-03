# Mustafa AI Virtual Company

تطبيق محلي يعمل على Windows يعرض شركة افتراضية ثلاثية الأبعاد مع موظفين AI حقيقيين يعملون عبر Ollama محليًا. الواجهة عربية RTL، والمكتب ثلاثي الأبعاد هو الواجهة الرئيسية.

## ما الذي يقدمه المشروع

- مكتب ثلاثي أبعاد تفاعلي (Three.js) مع كاميرا Orbit وكاميرا دوران 360° داخل المكتب.
- 4 موظفين AI حقيقيين بأدوار مختلفة: مساعد تنفيذي، CTO، مطور، QA.
- شخصية بصرية خامسة تمثل المالك `Mustafa` على مكتب CEO (ليست موظف AI).
- Backend بـ FastAPI + SQLite + WebSocket للأحداث الحية.
- تشغيل وكلاء حقيقي عبر Ollama المحلي مع أدوات مقيدة ومساحة عمل محصورة.
- لوحة حالة، مهام، نشاط مباشر، نماذج Ollama، تحكم Pause/Resume/Stop، ودرج تفاصيل الموظف.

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
npm run dev -- --host 127.0.0.1 --port 5174
```

افتح: `http://127.0.0.1:5174/`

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
  docs/                  # design spec, screenshots
  frontend/              # Vite + TypeScript + Three.js UI
  scripts/               # start scripts
```

## الأمان والقيود

- لا يوجد تنفيذ Shell حر للوكيل؛ الأدوات مقيدة ومسموح بها حسب الدور.
- عمليات الملفات محصورة داخل `backend/workspace`.
- استدعاءات الأدوات تُسجل في قاعدة البيانات.
- الإجراءات الحساسة/المدمرة تتطلب موافقة حسب سياسة الأدوات.
- التطبيق محلي فقط: لا Cloud AI، لا Claude API.

## الكاميرا

- زر المنزل: إعادة الضبط.
- +/-: تقريب/إبعاد.
- الهدف: تركيز على الموظف/المالك.
- **360°**: يدخل وضع دوران تلقائي داخل المكتب حول مركز المشهد، ويمكنك السحب للدوران يدويًا من أي زاوية. الضغط مرة أخرى يعيد الكاميرا للوضع الافتراضي.

## ملاحظات

- قاعدة البيانات التجريبية المحلية وملفات `backend/workspace` مستبعدة من Git.
- لبدء عرض نظيف، احذف `backend/data/company.db` ومحتويات `backend/workspace` بعد إيقاف الخادم.
- راجع `docs/design-specification.md` و`docs/ASSETS_LICENSES.md`.
