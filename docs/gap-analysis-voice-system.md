# Gap Analysis — Virtual Office Voice & Spatial Conversation System

> **Phase 0 (تحليل فقط — لا تنفيذ)**  
> التاريخ: 2026-12-06  
> النطاق: فحص المستودع الحالي مقابل مواصفة "Virtual Office Voice & Spatial Conversation System".  
> القاعدة: لا إنشاء نظام موازٍ؛ إعادة استخدام المكونات الموجودة حيث أمكن. لا ادعاء نجاح بدون دليل.

## 1. الملخص التنفيذي

المشروع يملك أساسًا مناسبًا لـ **الأحداث الحية + تمثيل ثلاثي الأبعاد + نموذج موظف/مهمة/رسالة/اجتماع**، لكنه **لا يملك أي طبقة صوت/محادثة صوتية** حاليًا.

- **موجود فعليًا:** Three.js scene + avatars + WebSocket snapshot/events + EventBus + AgentRunner + Ollama محلي (chat غير streaming) + Message/Meeting/Settings/Attendance/Shift في DB/API.
- **غير موجود:** Conversation Engine للصوت، Voice Profiles، TTS محلي، STT محلي، PositionalAudio/AudioListener، التقاط ميكروفون، إدارة طابور/تزامن صوتي، سجل محادثات صوتية/نصية سياقي كامل، اختبارات صوت.
- **أكبر المخاطر:** استهلاك CPU/RAM/GPU من TTS/STT/Ollama، تداخل الأصوات، حلقات محادثة لا نهائية بين الوكلاء، وكسر قاعدة "لا تشغيل بدون سبب" (Ollama/TTS/STT).

**حكم Phase 0:** الانتقال إلى Phase 1 ممكن فقط بعد تثبيت تصميم الدمج (لا أنظمة موازية) واختيار محركات TTS/STT محلية مُثبتة باختبار فعلي على Windows.

## 2. ما الموجود فعليًا (أدلة)

### 2.1 الواجهة ثلاثية الأبعاد (Three.js)
- `frontend/src/main.ts`: تهيئة `OfficeScene`، تحميل الحالة الأولية `api.state()`، تطبيق snapshot (`scene.applySnapshot` + `shell.render`)، فتح `LiveSocket`، معالجة الأحداث الحية، polling كل 15s.
- `frontend/src/office3d/OfficeScene.ts`: `WebGLRenderer` + `PerspectiveCamera` + `OrbitControls` + `RoomEnvironment` PMREM + إضاءة. حلقة `renderer.setAnimationLoop` تستدعي `avatars.update(dt)` ثم تحديث الكاميرا/labels ثم render. لا يوجد `AudioListener`/`PositionalAudio`/WebAudio.
- `frontend/src/office3d/AvatarManager.ts`: تحميل GLB avatars (`/characters/*.glb`)، إنشاء avatar لكل موظف، اختيار الوجهة حسب الحالة (`offline / meeting / break->coffee / desk`)، حركة بسيطة بمسار waypoint، تحديث الحالة البصرية (`desiredMode`) من حالة الموظف.
- `frontend/src/office3d/HumanAvatar.ts`: أوضاع `idle|idleSit|walking|thinking|typing|talking|meeting|coffee|celebrate|offline`، تحريك procedural + مشي عبر `AnimationMixer` لclip المشي.
- `frontend/src/office3d/buildOffice.ts`: مكاتب/غرف/meetingSeats/coffeeSpots/focusPoints؛ دعم إضافة workstation ديناميكي للموظفين غير seeded.
- **ملاحظة ملاءمة للصوت المكاني:** الشخصيات تملك مواقع عالمية (`worldPosition/headPosition`) ومشهد Three.js جاهز؛ لكن لا توجد بنية صوت مرتبطة بالشخصية.

### 2.2 الأحداث الحية / WebSocket
- `frontend/src/services/socket.ts`: اتصال `ws(s)://<host>/api/ws`؛ يستقبل `snapshot` ويمرر باقي الأحداث لـ `onEvent`؛ ping/pong؛ reconnect بعد 2500ms.
- `backend/app/api/routes.py`: `WebSocketHub` + `/api/ws` يرسل snapshot أولي ثم يبث أحداث bus لكل العملاء.
- `backend/app/events/bus.py`: `EventBus` in-process async pub/sub؛ `event()` يبني payload بtimestamp.
- ربط الأحداث بالـ 3D (`frontend/src/main.ts`): أحداث مثل `agent.thinking/task_started/tool_executing/message_sent/task_completed/task_failed...` تتحول إلى `scene.flash(...)` (حالة بصرية مؤقتة) ثم refresh state.
- **فجوة:** WS يبث الأحداث، لكن لا يوجد نوع حدث محادثة صوتية (`conversation.*`, `voice.*`) ولا stream صوت.

### 2.3 الوكلاء/التنفيذ/الموارد
- `backend/app/agents/runner.py`: `AgentRunner` مع `ConcurrencyLimiter` (قابل للضبط وقت التشغيل)، جدولة asyncio task لكل مهمة، حلقة وكيل (`_agent_loop`) تستدعي Ollama وتنفذ أدوات (`write_file/read_file/list_files/run_tests/http_check/delegate_task/send_message/request_approval/finish_task`) مع PermissionEngine وapproval gate وتتبع ToolExecution.
- `backend/app/services/company.py`: orchestration خفيف للحالة/المهام/الإعدادات/الاجتماعات/النماذج/الاستعادة. إعدادات runtime محفوظة في `SystemState` (JSON). `max_concurrency` و`auto_recover` مؤثران.
- `backend/app/services/ollama.py`: عميل Ollama محلي (`/api/version`, `/api/tags`, `/api/chat`, `/api/show`)؛ chat **غير streaming** (`stream: False`, `num_predict=1200`).
- `backend/app/config.py`: local-first (`OLLAMA_BASE_URL` افتراضي localhost)، حدود agent، CORS localhost.
- **فجوة موارد:** يوجد حد concurrency للمهام فقط؛ لا يوجد Resource Manager لصوت/TTS/STT/Audio playback queue.

### 2.4 الدوام/الحضور/المناوبات
- `backend/app/database/models.py`: `AttendanceRecord`, `ShiftSchedule` موجودان.
- `backend/app/api/routes.py`: endpoints حضور/انصراف وقائمة/تعديل shifts تحت `/api/workforce/...`.
- **فجوة:** لا منطق دوام تلقائي يفرض بدء/إيقاف المحادثات حسب shift؛ لا overtime workflow؛ لا policy تمنع ambient work conversation خارج الدوام (غير موجودة أصلًا).

### 2.5 البيانات/APIs ذات الصلة بالمحادثات
- `backend/app/database/models.py`:
  - `Message`: يدعم `conversation_id`, `message_type`, `hop_count`, `parent_message_id`, `idempotency_key` (مفيد كأساس).
  - `Meeting`: title/participants/agenda/minutes/start/end (أساس اجتماع نصي).
  - `Activity`: سجل أحداث عام.
  - لا يوجد جدول `Conversation`، ولا `VoiceProfile`، ولا `AudioAsset/Transcript`، ولا memory vectors.
- `backend/app/api/routes.py`:
  - `GET/POST /api/messages` (إنشاء رسالة ينشئ أيضًا مهمة للمستلم/يعينها — سلوك task-oriented وليس chat room).
  - `GET/POST /api/meetings`, `POST /api/meetings/{id}/end`.
  - `GET/PUT /api/settings`.
- `frontend/src/types/index.ts` / `frontend/src/services/api.ts`: Message type في الواجهة لا يعرض حقول conversation/message_type/hop_count؛ API client يملك sendMessage لكن لا يملك getMessages.

### 2.6 الإعدادات/الواجهة
- Backend settings: `max_steps`, `temperature`, `num_ctx`, `max_concurrency`, `reports_limit`, `auto_recover`, `run_tests_requires_approval`.
- Frontend settings UI موجودة في `frontend/src/ui/shell.ts` وتقرأ/تحفظ عبر API.
- **فجوة:** لا إعدادات صوت (ambient level, spatial range, style, language mix, mic, mute, per-employee volume/voice).

### 2.7 الصوت/الميكروفون/TTS/STT
- بحث في `frontend/src` و`backend/app`: لا `PositionalAudio`, `AudioListener`, `AudioContext`, `getUserMedia`, `MediaRecorder`, `speechSynthesis`, `SpeechRecognition`, TTS/STT.
- الوحيد: استخدام اسم أيقونة `wave` في `frontend/src/ui/shell.ts` (زخرفي فقط).
- الاعتماديات:
  - `frontend/package.json`: `three` فقط (+ vite/typescript/playwright).
  - `backend/requirements.txt`: fastapi/uvicorn/sqlalchemy/httpx/pydantic/pytest فقط.
  - لا pyproject للباكند.

### 2.8 الاختبارات الحالية ذات الصلة
- `backend/tests/test_api.py`: WS يتصل ويستقبل `snapshot` أولي فقط.
- `backend/tests/test_a2a.py`: metadata للمراسلة (`conversation_id`, `message_type`, idempotency) + workforce attendance/shifts.
- `backend/tests/test_management_api.py`: تدفق الاجتماعات (minutes/action items) وإعدادات/صلاحيات.
- لا اختبارات frontend للصوت/Three audio؛ لا اختبارات TTS/STT/ambient/spatial.

## 3. ما يمكن إعادة استخدامه (بدون نظام موازٍ)

| المكوّن الموجود | إعادة الاستخدام المقترحة | ملاحظة |
|---|---|---|
| `app/events/bus.py` + `WebSocketHub` | قناة أحداث المحادثة (`conversation.started/message/ended`, `voice.playback.*`) | إعادة استخدام الناقل نفسه؛ لا EventBus ثاني |
| `frontend/src/services/socket.ts` | استقبال أحداث المحادثة الصوتية/النصية | توسيع نوع الرسائل فقط |
| `frontend/src/office3d/OfficeScene.ts` | إضافة `AudioListener` على الكاميرا وإدارة مصادر صوت مكانية | دمج في المشهد الحالي، لا مشهد جديد |
| `frontend/src/office3d/AvatarManager.ts` / `HumanAvatar.ts` | ربط مصدر الصوت بموقع avatar، وإشارة المتحدث، وحالة talking بصريًا | يجب عدم تحويل الكلام إلى "عمل وهمي" |
| `Message` model/API | أساس سجل نص المحادثة/التمرير السياقي | لكن السلوك الحالي "رسالة = تنشئ مهمة" غير مناسب للمحادثة ambient؛ يلزم فصل مسار conversation عن task-message |
| `Meeting` model/API | أساس اجتماعات جماعية/محاضر | يحتاج ربط بنوع محادثة meeting |
| `Company` settings (`SystemState`) | تخزين إعدادات الصوت الافتراضية | توسيع schema/settings validation |
| `AttendanceRecord`/`ShiftSchedule` | بوابة سياسة "لا محادثات عمل خارج الدوام" | بحاجة منطق policy واضح (وليس مجرد بيانات) |
| `AgentRunner` + Ollama local | توليد نص الحوار وفق السياق/الدور | يجب فصل "توليد الحوار" عن "تنفيذ مهمة" لتجنب آثار جانبية |
| `ToolExecution/Activity` audit pattern | تتبع أحداث المحادثة/قرارات التشغيل | مناسب لسجل قابل للمراجعة |

## 4. ما يحتاج تطويرًا (فجوات مقابل المواصفة)

### 4.1 محرك المحادثات (Phase 1)
- لا يوجد `ConversationEngine/Orchestrator` مخصص.
- لا يوجد نموذج/جدول محادثة بحالة واضحة (active/ended/participants/topic/context/task_ref).
- لا توجد قواعد: من يتحدث، turn-taking، cooldown، منع التكرار، منع الحلقات اللانهائية، حد المحادثات المتزامنة.
- `POST /api/messages` الحالي ينشئ Task ويعينها للمستلم — **تعارض مباشر** مع محادثة ambient/social/work-chat الخفيفة.

### 4.2 Ambient event-driven
- لا يوجد مولّد أحداث محادثة مبني على أحداث العمل (task completed/failed/approval requested/review needed...).
- لا يوجد معدل/ميزانية محادثات (Medium) ولا فترات صمت.

### 4.3 Voice profiles
- لا يوجد `VoiceProfile` لكل موظف (voice id, rate, pitch, style, language, tech pronunciation).
- لا يوجد ربط ثابت موظف↔صوت في DB/Settings.

### 4.4 TTS/STT محلي
- لا محرك TTS محلي مدمج.
- لا محرك STT محلي مدمج.
- لا pipeline: text -> audio -> cache -> playback -> cancel.
- لا التقاط ميكروفون/إذن/إيقاف/نص مُتعرف عليه.

### 4.5 Spatial audio (Three.js)
- لا `AudioListener` على الكاميرا.
- لا `PositionalAudio` مربوط بالـ avatar.
- لا إعداد مسافة 8m/rolloff/تحديث اتجاه مع حركة الكاميرا.
- لا معالجة تداخل/queue/ducking.

### 4.6 UI التحكم الصوتي
- لا مفاتيح/إعدادات الصوت المطلوبة (ambient level, range, style, language, volume, mute per employee/global, mic select/test, voice selection).

### 4.7 الخصوصية والسجل
- لا سياسة حفظ/عرض محادثات صوتية نصية مخصصة لهذه الميزة.
- لا تصنيف "لا تحفظ الصوت الخام افتراضيًا" (لأنه لا يوجد تسجيل أصلًا).
- يلزم منع الأسرار/المفاتيح من نصوص الحوار (سياسة/فلترة).

### 4.8 الاختبارات
- لا توجد اختبارات للمحادثات متعددة المشاركين، spatial audio، TTS/STT، resource guards، loop prevention.

## 5. ما ينقصه من اعتماديات (مرشح — لا يُضاف الآن)

> اختيار الاعتماديات يتطلب تحققًا فعليًا على Windows وجودة عربية/إنجليزية واستهلاك الموارد.

### Frontend
- لا اعتماديات صوت حالية. المرشح الطبيعي: WebAudio/Three.js `AudioListener`/`PositionalAudio` (مدمج مع Three.js الموجود) قبل أي مكتبة خارجية.
- للميكروفون: Web APIs (`getUserMedia`/`MediaRecorder`)؛ يلزم تصميم نقل الصوت للباكند المحلي.

### Backend (محلي فقط)
- TTS محلي مرشح للفحص: **Piper** أو **Kokoro** (أو بديل Windows محلي مناسب) — يجب اختبار العربية+الإنجليزية فعليًا.
- STT محلي مرشح للفحص: **Whisper** محلي (أو faster-whisper/whisper.cpp حسب الملاءمة) — يجب اختبار العربية/الإنجليزية.
- مكتبة معالجة صوت (فقط عند الحاجة): مثال تحويل WAV/PCM/resample؛ لا تُضاف إلا بعد ثبوت المسار.
- آلية queue/job داخل العملية (asyncio) قد تكفي مبدئيًا؛ لا Celery/Redis.

### نظام/تشغيل Windows
- نماذج TTS/STT محلية (ملفات نماذج) — حجم/ترخيص/لغة يجب توثيقه.
- جهاز إدخال صوتي للاختبار.
- التحقق من سياسة الميكروفون/الأذونات على Windows.

## 6. مخاطر استهلاك الموارد

| الخطر | الأثر | ضابط مطلوب |
|---|---|---|
| تشغيل Ollama لتوليد حوار ambient | CPU/RAM/GPU عالي حتى بدون مهمة عمل | Event-driven + budget + حد محادثات متزامنة + عدم تحميل نموذج لمجرد فتح المكتب |
| TTS لكل رسالة | CPU spikes وتأخير | Queue واحدة/محدودة، caching للنصوص المتكررة، إلغاء عند انتهاء المحادثة |
| STT/ميكروفون دائم | استهلاك مستمر + خصوصية | STT فقط عند ضغط/تفعيل صريح؛ لا تسجيل خلفي |
| تداخل عدة أصوات PositionalAudio | ضوضاء غير مفهومة | Mixer/حد أصوات نشطة، ducking/priority، queue turn-taking |
| حلقات رد بين وكلاء | استنزاف Ollama + طوفان أحداث | max turns، cooldown، نفس الموضوع/المشاركين، حارس "لا رد على رد آلي بلا حدث جديد" |
| WS spam | ضغط UI/شبكة محلية | أحداث صغيرة، batch/throttle، عدم بث blobs صوتية كبيرة عبر WS JSON |
| تعارض مع تنفيذ المهام | تأخير مهام حقيقية | فصل queue المحادثة عن queue المهام؛ عدم إيقاف مهمة فعلية بسبب محادثة |
| ذاكرة/ملفات صوت | نمو القرص | cache بحجم/TTL محدود، عدم حفظ الصوت الخام افتراضيًا |

## 7. خطة الدمج دون تكرار الوحدات الموجودة

### مبادئ الدمج
- إعادة استخدام `EventBus` و`/api/ws` و`LiveSocket` و`OfficeScene/AvatarManager`.
- عدم إنشاء orchestrator موازي لجدولة المهام؛ محادثة الصوت طبقة منفصلة عن `AgentRunner` التنفيذي.
- عدم جعل "رسالة محادثة" = "مهمة" تلقائيًا (فصل endpoint/service عن `/api/messages` الحالي أو تمديده بحذر مع توافق خلفي).
- عدم تشغيل TTS/STT/Ollama عند فتح المكتب.

### خريطة الدمج المقترحة

1. **Conversation domain (Backend)**: خدمة/جداول Conversation + ConversationTurn + VoiceProfile + ConversationEvent؛ تستخدم `SessionLocal` و`EventBus` الحاليين.
2. **Policy/Governance**: فحص dوام/موافقة العمل الإضافي/حدود التزامن/أوقات الصمت قبل بدء ambient conversation.
3. **Dialogue generation**: مسار Ollama محلي مخصص للحوار (prompt سياقي قصير) مع budget منفصل عن مهام التنفيذ.
4. **TTS pipeline**: worker محلي + cache + إلغاء؛ يخرج مرجع audio asset/stream محلي.
5. **WS events**: بث metadata فقط (conversation id, speaker, text, audio ref/url, duration, state). لا blobs كبيرة في JSON.
6. **Frontend audio**: `AudioListener` على الكاميرا + `PositionalAudio` لكل avatar/مصدر؛ تحميل audio عبر HTTP/local asset endpoint.
7. **STT**: endpoint محلي يستقبل تسجيلًا قصيرًا بعد إذن المستخدم؛ يعيد نصًا + confidence؛ يمرر لموظف محدد.
8. **UI**: لوحة إعدادات صوت ضمن settings الحالية (`frontend/src/ui/shell.ts`) وباستخدام `api.settings`.

### قرار معماري لازم قبل Phase 1
- تعريف حد واضح: **Conversation Engine** (حوارات) ≠ **AgentRunner** (تنفيذ مهام) ≠ **Orchestrator** (توزيع عمل). 
- قرار تخزين الصوت: `audio cache` مؤقت محلي، بدون حفظ الخام افتراضيًا.
- قرار المسار النصي: عدم تلويث `Message` task-flow الحالي برسائل ambient دون وسم/فصل.

## 8. خطة المراحل (بوابة المرور)

| Phase | النطاق | بوابة القبول (Evidence) |
|---|---|---|
| 0 | Gap Analysis (هذا المستند) | تقرير مبني على ملفات/رموز فعلية |
| 1 | Conversation Engine + سجلات نصية | اختبارات وحدة/تكامل لمنع الحلقات والتزامن وربط الأحداث |
| 2 | TTS محلي | عينات صوت عربية/إنجليزية موثقة + قياس latency/CPU |
| 3 | Spatial Audio Three.js | اختبار مسافة 8m/ابتعاد/اتجاه كاميرا داخل المشهد |
| 4 | STT + mic | إذن صريح، تحويل عربي/إنجليزي، إظهار النص |
| 5 | دوام/موارد | لا تشغيل خارج الدوام بدون policy، لا تحميل زائد |
| 6 | UI إعدادات/سجل | إعدادات افتراضية مطبقة ومراجعة محادثات |
| 7 | قبول/أداء | مصفوفة الاختبارات الـ18 من المواصفة مع أدلة |

## 9. قيود مؤكدة (يجب احترامها في التنفيذ)

- Local-first: Ollama/TTS/STT محلي فقط، لا خدمات صوت سحابية مدفوعة.
- لا Microservices دون حاجة مثبتة.
- لا إعادة بناء Three.js أو EventBus أو WS.
- لا تشغيل Ollama/TTS/STT لمجرد فتح المكتب.
- لا ميكروفون بدون موافقة واضحة.
- لا محادثات عمل تلقائية خارج الدوام.
- لا تغيير حالة الدوام/تنفيذ المهام بسبب المحادثة.
- لا بيانات سرية في الحوار.
- Windows localhost compatibility.

## 10. مخرجات Phase 0

- تم فحص الكود والوثائق والبنية والاختبارات والاعتماديات.
- تم توثيق الفجوات والمخاطر وخطة الدمج.
- **لم يتم تنفيذ أي ميزة صوتية.**

**Gate التالي:** اعتماد هذا التحليل ثم بدء Phase 1 (Conversation Engine النصي event-driven) بتصميم DB/API/events متوافق مع المكونات الحالية.