# المتصفح المعزول على السيرفر المحلي (On-Premise)

> التسمية دقيقة: ليس Cloud ولا Browser-as-a-Service. المتصفح يعمل على
> سيرفر الشركة المحلي نفسه داخل الشبكة الداخلية، مثل مفهوم متصفح Muse
> لكن ببنية محلية بالكامل.

## المعمارية

```text
User / Tenant (LAN)
      │  X-Tenant-Id + X-User-Id + API Key (admin/operator/viewer)
      ▼
FastAPI  /api/browser/*
      ▼
Browser Runtime Manager (backend/app/services/browser_runtime.py)
      │  حدود: جلسات/مستخدم، متزامنة، تبويبات، Idle shutdown، سياسات URL
      ▼
Isolated Chromium Profile لكل مستخدم (Volume محلي)
  workspace/browser-profiles/<tenant>/<user>/
    ├── profile/      cookies + localStorage (Persistent Context)
    ├── downloads/
    └── screenshots/
      ▲
Agent Tools / Goals / Tasks (agent_id + goal_id + task_id على الجلسة)
```

## كيف عُملت (الملفات)

- `backend/app/services/browser_runtime.py` — المدير: عزل البروفايلات،
  سياسات URL وSSRF، حدود الموارد والطابور، الخمول، التدقيق، ومحوّلان:
  `PlaywrightAdapter` (Chromium حي) و`SimulatedAdapter` (محاكاة صادقة).
- `backend/app/database/models.py` — جدول `browser_sessions`.
- `backend/app/api/routes.py` — نقاط `/api/browser/*`.
- `backend/tests/test_browser_runtime.py` — اختبارات العزل والسياسات.
- الواجهة: بطاقة «متصفح السيرفر المحلي» في `frontend/src/main.ts`.

## APIs

| النقطة | الوظيفة |
|---|---|
| `GET /api/browser/health` | حالة المحرك وعدد الجلسات والحدود |
| `POST /api/browser/sessions` | إنشاء جلسة (ربط اختياري agent/goal/task) |
| `GET /api/browser/sessions` | جلسات المستخدم الحالي فقط |
| `POST /api/browser/sessions/{id}/open` | فتح URL ضمن السياسات |
| `POST /api/browser/sessions/{id}/actions` | إجراء؛ الحساس يتطلب موافقة |
| `POST /api/browser/sessions/{id}/screenshot` | لقطة (تتطلب Playwright) |
| `POST /api/browser/sessions/{id}/stop` · `/resume` | إيقاف/استئناف |

الهوية عبر ترويسات `X-Tenant-Id` و`X-User-Id` مع مفاتيح API بالأدوار.
الوصول لجلسة مستخدم آخر يرجع 404 (لا يكشف وجودها)، والأدمن فقط يرى الكل.

## الأمان

- لا كلمات مرور في الكود أو DB أو Logs؛ الأسرار بمرجع فقط
  (`secret_ref: vault://...`) وتُحقن وقت الاستخدام من خزنة المؤسسة.
- تسجيل الدخول الحساس/الإرسال/الشراء/الحذف: موافقة بشرية صريحة أولاً.
- حماية SSRF: حظر localhost والشبكات الخاصة و`.local/.internal` افتراضياً
  (`BROWSER_ALLOW_PRIVATE=true` للسماح الواعي)، مع
  `BROWSER_DOMAIN_ALLOWLIST/BLOCKLIST`.
- تدقيق كل إجراء في جدول `activities` (من/متى/أي جلسة/أي رابط).
- عزل ملفات: كل بروفايل داخل جذر محلي مضمون، ولا عبور بين المستخدمين.

## حدود سيرفر محلي CPU (قابلة للضبط)

```env
BROWSER_MAX_CONCURRENT=4          # Chromium متزامنة؛ الباقي في طابور
BROWSER_MAX_SESSIONS_PER_USER=2
BROWSER_MAX_TABS=8
BROWSER_IDLE_TIMEOUT_SECONDS=900  # إغلاق آمن عند الخمول
BROWSER_PROFILES_DIR=/data/browser-profiles
BROWSER_RUNTIME=auto              # auto | simulated
```

كل جلسة Chromium حية تستهلك تقريباً 300–600MB RAM؛ اضبط التزامن حسب
RAM السيرفر وراقب CPU/RAM/Disk من `/api/metrics` ونظام التشغيل.

## تفعيل التصفح الحي

الافتراضي دون Playwright هو محاكاة مُعلنة (`runtime: simulated`) — الجلسات
والسياسات والتدقيق تعمل، لكن لا صفحة تُرسم فعلياً. للتفعيل على السيرفر:

```bash
pip install -r backend/requirements-browser.txt
playwright install chromium   # أو صورة Docker فيها Chromium
# ثم أعد تشغيل التطبيق؛ /api/browser/health سيعرض playwright-chromium
```

## MVP الحالي مقابل إنتاج واسع

الحالي: عزل بروفايلات وسياسات وحدود وتدقيق وAPI وواجهة، ومحرك حي عند
تثبيت Playwright. للإنتاج الواسع لاحقاً: حاوية Chromium مستقلة لكل
tenant (Docker/Kubernetes على بنية العميل)، عزل شبكة لكل حاوية، بث
الشاشة للمستخدم (WebRTC/noVNC)، خزنة أسرار مؤسسية (Vault)، وSSO/OIDC
بدل ترويسات الهوية. أي نشر Cloud يبقى خياراً إضافياً لاحقاً، لا أساساً.
