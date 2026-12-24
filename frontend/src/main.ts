import "./styles.css";
import { icons } from "./components/icons";
import type { AvatarMode } from "./office3d/HumanAvatar";
import { OfficeScene, type CameraPreset } from "./office3d/OfficeScene";
import { api } from "./services/api";
import { LiveSocket } from "./services/socket";
import type { LiveEvent, Snapshot } from "./types";
import { UiShell } from "./ui/shell";
import { OfficeAudio } from "./audio/OfficeAudio";

/**
 * Which pose an employee shows while a real tool is running. The tool name
 * comes from the backend event, so the pose always reflects actual work.
 */
const TOOL_MODE: Record<string, AvatarMode> = {
  write_file: "coding",
  read_file: "reviewing",
  list_files: "reviewing",
  run_tests: "testing",
  http_check: "testing",
  send_message: "talking",
  request_approval: "talking",
};

declare global {
  interface Window {
    __office?: {
      ready: () => boolean;
      avatars: () => Array<{
        id: string;
        mode: string;
        x: number;
        z: number;
        seated: boolean;
        path: number;
      }>;
      focus: (id: string) => void;
      handoff: (from: string, to: string) => void;
      resetCamera: () => void;
      preset: (name: CameraPreset) => void;
      lighting: () => string;
    };
  }
}

const canvas = document.getElementById("office-canvas") as HTMLCanvasElement;
const labelsLayer = document.getElementById("labels-layer") as HTMLElement;
const uiRoot = document.getElementById("ui-root") as HTMLElement;
const overlayRoot = document.getElementById("overlay-root") as HTMLElement;
const loading = document.getElementById("loading-screen") as HTMLElement;
const loadingLogo = document.getElementById("loading-logo") as HTMLElement;
const loadingBar = document.getElementById("loading-progress") as HTMLElement;
const loadingNote = document.getElementById("loading-note") as HTMLElement;

loadingLogo.innerHTML = icons.logo;

let scene: OfficeScene;
let shell: UiShell;
let selectedId: string | null = null;
let snapshot: Snapshot | null = null;
let refreshTimer: number | null = null;
let initialised = false;
const officeAudio = new OfficeAudio();
let audioPanel: HTMLElement | null = null;
let speakingNote: HTMLElement | null = null;
let audioSpeakingId: string | null = null;
let audioSpeakingLabel = "";

function setProgress(value: number, note: string): void {
  loadingBar.style.width = `${Math.round(value * 100)}%`;
  loadingNote.textContent = `${Math.round(value * 100)}% Â· ${note}`;
}

function handleSelect(id: string | null): void {
  if (id === "__showcase__") {
    scene.select(null);
    void shell.openShowcase();
    return;
  }
  selectedId = id;
  scene.select(id);
  if (!id) {
    shell.closeDrawer();
    return;
  }
  shell.closeModal();
  if (id === "owner") {
    shell.openMission();
    return;
  }
  void shell.openEmployee(id);
}

function applySnapshot(next: Snapshot): void {
  snapshot = next;
  scene.applySnapshot(next);
  shell.render(next);
  officeAudio.syncEmployees(next.employees.filter((e) => !e.archived));
  syncAudioSettings(next);
  // The company TV always mirrors the active real presentation, if any.
  const presentations = next.presentations ?? [];
  const activePresentation =
    presentations.find((item) => item.status === "in_progress") ??
    presentations.find((item) => item.status === "ready") ??
    presentations[0] ??
    null;
  scene.setShowcasePresentation(activePresentation);
}

async function refresh(): Promise<void> {
  try {
    const next = await api.state();
    applySnapshot(next);
  } catch (error) {
    shell.toast(error instanceof Error ? error.message : "ØªØ¹Ø°Ø± ØªØ­Ø¯ÙŠØ« Ø­Ø§Ù„Ø© Ø§Ù„Ø´Ø±ÙƒØ©", "error");
  }
}

function mountAudioUi(): void {
  const caption = document.createElement("div");
  caption.id = "speech-caption";
  caption.className = "speech-caption";
  document.body.appendChild(caption);

  const btn = document.createElement("button");
  btn.className = "audio-fab";
  btn.type = "button";
  btn.title = "الصوت";
  btn.textContent = "صوت";
  btn.setAttribute("aria-label", "التحكم بالصوت");
  document.body.appendChild(btn);

  const panel = document.createElement("div");
  panel.className = "audio-panel hidden";
  panel.innerHTML = `
    <div class="audio-panel-head"><span>صوت المكتب</span><button type="button" class="audio-close" aria-label="إغلاق">×</button></div>
    <label class="audio-row"><span>تفعيل الصوت</span><input id="audio-enabled" type="checkbox"></label>
    <label class="audio-row"><span>أصوات الموظفين</span><input id="audio-voice-vol" type="range" min="0" max="1" step="0.05" value="0.85"></label>
    <label class="audio-row"><span>أصوات المكتب</span><input id="audio-ambient-vol" type="range" min="0" max="1" step="0.05" value="0.25"></label>
    <label class="audio-row"><span>الأصوات المحيطة</span><input id="audio-ambient-on" type="checkbox" checked></label>
    <label class="audio-row"><span>صوت مكاني</span><input id="audio-spatial" type="checkbox" checked></label>
    <label class="audio-row"><span>الاستماع لموظف</span><select id="audio-focus"><option value="">الكل</option></select></label>
    <label class="audio-row"><span>كتم موظف</span><select id="audio-mute"><option value="">بدون</option></select></label>
    <div class="audio-presets">
      <button type="button" class="audio-preset" data-preset="normal">عادي</button>
      <button type="button" class="audio-preset" data-preset="focus">تركيز</button>
      <button type="button" class="audio-preset" data-preset="quiet">هادئ</button>
      <button type="button" class="audio-preset" data-preset="meeting">اجتماع</button>
    </div>
    <div class="audio-exec">
      <div class="audio-exec-title">تفاعل تنفيذي</div>
      <select id="audio-exec-target"><option value="">اختر موظفاً</option></select>
      <textarea id="audio-exec-text" rows="2" placeholder="اكتب رسالة/سؤال للموظف..."></textarea>
      <div class="audio-exec-actions">
        <button type="button" id="audio-exec-say" class="audio-preset">نطق الرسالة</button>
        <button type="button" id="audio-exec-send" class="audio-preset">إرسال للموظف</button>
      </div>
      <div class="audio-note">STT: استخدم زر الميكروفون إن كان المتصفح يدعمه.</div>
      <button type="button" id="audio-exec-mic" class="audio-preset">ميكروفون</button>
    </div>
    <div class="audio-note" id="audio-speaking">لا متحدث الآن</div>
    <div class="audio-note" id="audio-status-note">لا يعمل الصوت قبل تفاعلك. الأصوات مولدة محلياً.</div>`;
  document.body.appendChild(panel);
  audioPanel = panel;

  const syncBtn = () => { btn.textContent = officeAudio.settings.enabled ? "صوت" : "صوت"; btn.classList.toggle("active", officeAudio.settings.enabled); btn.classList.toggle("muted", !officeAudio.settings.enabled); };
  const enabled = panel.querySelector<HTMLInputElement>("#audio-enabled")!;
  const voiceVol = panel.querySelector<HTMLInputElement>("#audio-voice-vol")!;
  const ambVol = panel.querySelector<HTMLInputElement>("#audio-ambient-vol")!;
  const ambOn = panel.querySelector<HTMLInputElement>("#audio-ambient-on")!;
  const spatial = panel.querySelector<HTMLInputElement>("#audio-spatial")!;
  const focus = panel.querySelector<HTMLSelectElement>("#audio-focus")!;
  const mute = panel.querySelector<HTMLSelectElement>("#audio-mute")!;
  const execTarget = panel.querySelector<HTMLSelectElement>("#audio-exec-target")!;
  const execText = panel.querySelector<HTMLTextAreaElement>("#audio-exec-text")!;
  const execSay = panel.querySelector<HTMLButtonElement>("#audio-exec-say")!;
  const execSend = panel.querySelector<HTMLButtonElement>("#audio-exec-send")!;
  const execMic = panel.querySelector<HTMLButtonElement>("#audio-exec-mic")!;
  const statusNote = panel.querySelector<HTMLElement>("#audio-status-note")!;
  speakingNote = panel.querySelector<HTMLElement>("#audio-speaking");
  officeAudio.onSpeakStart = (employeeId, text) => {
    const employee = (snapshot?.employees ?? []).find((e) => e.id === employeeId);
    showSpeechCaption(employee?.name ?? employeeId, text);
  };

  btn.addEventListener("click", () => { panel.classList.toggle("hidden"); });
  panel.querySelector(".audio-close")?.addEventListener("click", () => panel.classList.add("hidden"));
  enabled.addEventListener("change", async () => {
    if (enabled.checked) { await officeAudio.unlock(); officeAudio.settings.enabled = true; }
    else { officeAudio.suspend(); }
    officeAudio.applySettings();
    syncBtn();
  });
  voiceVol.addEventListener("input", () => { officeAudio.settings.voiceVolume = Number(voiceVol.value); officeAudio.applySettings(); void persistAudioSettings(); });
  ambVol.addEventListener("input", () => { officeAudio.settings.ambientVolume = Number(ambVol.value); officeAudio.applySettings(); void persistAudioSettings(); });
  ambOn.addEventListener("change", () => { officeAudio.settings.ambientEnabled = ambOn.checked; officeAudio.applySettings(); void persistAudioSettings(); });
  spatial.addEventListener("change", () => { officeAudio.settings.spatialEnabled = spatial.checked; officeAudio.applySettings(); void persistAudioSettings(); });
  focus.addEventListener("change", () => { officeAudio.settings.focusEmployee = focus.value; void persistAudioSettings(); });
  mute.addEventListener("change", () => {
    const id = mute.value;
    if (!id) return;
    if (officeAudio.settings.muted.has(id)) officeAudio.settings.muted.delete(id); else officeAudio.settings.muted.add(id);
    mute.value = "";
    void persistAudioSettings();
    renderMuteNote();
  });

  function renderMuteNote() {
    const names = (snapshot?.employees ?? []).filter(e => officeAudio.settings.muted.has(e.id)).map(e => e.name);
    statusNote.textContent = names.length ? `مكتوم: ${names.join("، ")}` : "لا يعمل الصوت قبل تفاعلك. الأصوات مولدة محلياً.";
  }

  async function persistAudioSettings() {
    try {
      await api.updateSettings({
        voice_volume: officeAudio.settings.voiceVolume,
        ambient_volume: officeAudio.settings.ambientVolume,
        ambient_enabled: officeAudio.settings.ambientEnabled,
        spatial_audio_enabled: officeAudio.settings.spatialEnabled,
        voice_focus_employee: officeAudio.settings.focusEmployee,
        voice_muted_employees: [...officeAudio.settings.muted],
      } as any);
    } catch { /* local UI still works */ }
  }

  panel.querySelectorAll<HTMLButtonElement>(".audio-preset[data-preset]").forEach((el) => {
    el.addEventListener("click", () => {
      const preset = el.dataset.preset;
      if (preset === "quiet") { officeAudio.settings.voiceVolume = 0.35; officeAudio.settings.ambientVolume = 0.05; officeAudio.settings.ambientEnabled = false; }
      if (preset === "focus") { officeAudio.settings.voiceVolume = 0.2; officeAudio.settings.ambientVolume = 0.0; officeAudio.settings.ambientEnabled = false; officeAudio.settings.focusEmployee = ""; }
      if (preset === "meeting") { officeAudio.settings.voiceVolume = 0.9; officeAudio.settings.ambientVolume = 0.08; officeAudio.settings.ambientEnabled = true; officeAudio.settings.spatialEnabled = true; }
      if (preset === "normal") { officeAudio.settings.voiceVolume = 0.85; officeAudio.settings.ambientVolume = 0.25; officeAudio.settings.ambientEnabled = true; officeAudio.settings.spatialEnabled = true; officeAudio.settings.focusEmployee = ""; officeAudio.settings.muted.clear(); }
      voiceVol.value = String(officeAudio.settings.voiceVolume);
      ambVol.value = String(officeAudio.settings.ambientVolume);
      ambOn.checked = officeAudio.settings.ambientEnabled;
      spatial.checked = officeAudio.settings.spatialEnabled;
      focus.value = officeAudio.settings.focusEmployee;
      officeAudio.applySettings();
      renderMuteNote();
      void persistAudioSettings();
    });
  });

  execSay.addEventListener("click", async () => {
    const id = execTarget.value;
    const text = execText.value.trim();
    if (!id || !text) return;
    await officeAudio.unlock();
    officeAudio.settings.enabled = true;
    enabled.checked = true;
    syncBtn();
    showSpeechCaption("المدير التنفيذي", text);
    scene.flash(id, "talking", 3);
    await officeAudio.speak(id, text);
  });

  execSend.addEventListener("click", async () => {
    const id = execTarget.value;
    const text = execText.value.trim();
    if (!id || !text) return;
    execSend.disabled = true;
    try {
      await api.sendMessage({ sender_id: "ceo", recipient_id: id, content: text });
      showSpeechCaption("أنت → " + (snapshot?.employees.find(e=>e.id===id)?.name ?? id), text);
      execText.value = "";
      scheduleRefresh(0);
    } catch (err) {
      statusNote.textContent = err instanceof Error ? err.message : "تعذر إرسال الرسالة";
    } finally {
      execSend.disabled = false;
    }
  });

  execMic.addEventListener("click", () => {
    const SR = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
    if (!SR) { statusNote.textContent = "المتصفح لا يدعم STT (Web Speech API)."; return; }
    const rec = new SR();
    rec.lang = "ar-SA";
    rec.interimResults = false;
    rec.maxAlternatives = 1;
    rec.onresult = (ev: any) => {
      const t = ev?.results?.[0]?.[0]?.transcript;
      if (typeof t === "string" && t.trim()) execText.value = (execText.value ? execText.value + " " : "") + t.trim();
    };
    rec.onerror = () => { statusNote.textContent = "تعذر التقاط الصوت من الميكروفون."; };
    rec.start();
    statusNote.textContent = "جارٍ الاستماع...";
  });

  const refreshLists = () => {
    const employees = (snapshot?.employees ?? []).filter(e => !e.archived);
    const opts = ['<option value="">الكل</option>'].concat(employees.map(e => `<option value="${e.id}">${e.name}</option>`));
    const curFocus = focus.value; focus.innerHTML = opts.join(""); focus.value = curFocus;
    const muteOpts = ['<option value="">بدون</option>'].concat(employees.map(e => `<option value="${e.id}">${officeAudio.settings.muted.has(e.id) ? "إلغاء كتم " : "كتم "}${e.name}</option>`));
    mute.innerHTML = muteOpts.join("");
    const tgt = execTarget.value;
    execTarget.innerHTML = ['<option value="">اختر موظفاً</option>'].concat(employees.map(e => `<option value="${e.id}">${e.name}</option>`)).join("");
    execTarget.value = tgt;
    renderMuteNote();
  };
  window.setInterval(refreshLists, 4000);
  refreshLists();
  syncBtn();

  const unlockOnce = () => { void officeAudio.unlock().then(syncBtn); window.removeEventListener("pointerdown", unlockOnce); window.removeEventListener("keydown", unlockOnce); };
  window.addEventListener("pointerdown", unlockOnce);
  window.addEventListener("keydown", unlockOnce);
}

function startAudioLoop(): void {
  const tick = () => {
    if (initialised) {
      const cam = scene.getCameraState();
      officeAudio.setListener(cam.x, cam.y, cam.z, cam.yaw);
      // Panners follow real avatar head positions (desk, handoff, meeting room).
      for (const employee of snapshot?.employees ?? []) {
        const pos = scene.getAvatarAudioPosition(employee.id);
        if (pos) officeAudio.setEmployeePosition(employee.id, pos.x, pos.y, pos.z);
      }
      const speaker = officeAudio.activeSpeaker;
      const activeId = speaker?.employeeId ?? null;
      if (audioSpeakingId && audioSpeakingId !== activeId) scene.setSpeaking(audioSpeakingId, 0);
      if (activeId) {
        if (audioSpeakingId !== activeId) scene.flash(activeId, "talking", 3);
        scene.setSpeaking(activeId, 1);
      }
      audioSpeakingId = activeId;
      if (speakingNote) {
        const employee = activeId
          ? (snapshot?.employees ?? []).find((e) => e.id === activeId)
          : null;
        const label = activeId
          ? `يتحدث الآن: ${employee?.name ?? activeId}`
          : "لا متحدث الآن";
        if (label !== audioSpeakingLabel) {
          audioSpeakingLabel = label;
          speakingNote.textContent = label;
        }
      }
    }
    window.requestAnimationFrame(tick);
  };
  window.requestAnimationFrame(tick);
}

function scheduleRefresh(delay = 350): void {
  if (refreshTimer !== null) window.clearTimeout(refreshTimer);
  refreshTimer = window.setTimeout(() => {
    refreshTimer = null;
    if (initialised) void refresh();
  }, delay);
}

function syncAudioSettings(next: Snapshot): void {
  const s = next.settings as unknown as Record<string, unknown>;
  if (typeof s.voice_volume === "number") officeAudio.settings.voiceVolume = s.voice_volume as number;
  if (typeof s.ambient_volume === "number") officeAudio.settings.ambientVolume = s.ambient_volume as number;
  if (typeof s.ambient_enabled === "boolean") officeAudio.settings.ambientEnabled = s.ambient_enabled as boolean;
  if (typeof s.spatial_audio_enabled === "boolean") officeAudio.settings.spatialEnabled = s.spatial_audio_enabled as boolean;
  if (typeof s.meeting_volume === "number") officeAudio.settings.meetingVolume = s.meeting_volume as number;
  if (Array.isArray(s.voice_muted_employees)) officeAudio.settings.muted = new Set((s.voice_muted_employees as unknown[]).map(String));
  if (typeof s.voice_focus_employee === "string") officeAudio.settings.focusEmployee = s.voice_focus_employee as string;
  officeAudio.applySettings();
}

function showSpeechCaption(name: string, text: string): void {
  const root = document.getElementById("speech-caption");
  if (!root) return;
  root.textContent = `${name}: ${text}`.slice(0, 180);
  root.classList.add("visible");
  window.setTimeout(() => {
    if (root.textContent?.startsWith(`${name}:`)) root.classList.remove("visible");
  }, Math.min(12000, Math.max(2600, text.length * 55)));
}

async function speakConversationMessage(data: Record<string, unknown>): Promise<void> {
  const message = (data.message ?? {}) as Record<string, unknown>;
  const speakerId = String(message.speaker_id ?? "");
  const content = String(message.content ?? "").trim();
  const kind = String(message.kind ?? "text");
  if (!speakerId || speakerId === "system" || !content || kind === "system") return;
  const name = String(message.speaker_name ?? speakerId);
  // When audio actually plays, the caption is shown at clip start (onSpeakStart)
  // so it stays in sync with the voice. Otherwise fall back to text-only.
  const res = await officeAudio.speak(speakerId, content);
  if (!res) showSpeechCaption(name, content);
}

function handleEvent(event: LiveEvent): void {
  shell.notifyEvent(event);
  if (event.type.startsWith("presentation.")) {
    // Slide changes, new presentations and CEO decisions all update the TV.
    void refresh();
  }
  const data = (event.data ?? {}) as Record<string, unknown>;
  if (event.type === "conversation.message") {
    void speakConversationMessage(data);
  } else if (event.type === "conversation.started") {
    const conversation = (data.conversation ?? {}) as Record<string, unknown>;
    const participants = Array.isArray(conversation.participants)
      ? conversation.participants.map((item) => String(item))
      : [];
    const kind = String(conversation.kind ?? "");
    // Two-person work chats: the initiator really walks to the colleague's desk.
    if (participants.length >= 2 && ["ambient", "work_discussion", "direct"].includes(kind)) {
      scene.handoff(participants[0], participants[1], 7);
    }
  }
  if (event.employee_id) {
    const id = event.employee_id;
    if (event.type === "agent.task_started") scene.flash(id, "thinking", 3.2);
    else if (event.type === "agent.thinking") scene.flash(id, "thinking", 2.8);
    else if (event.type === "agent.tool_executing") {
      const tool = String(data.tool ?? "");
      scene.flash(id, TOOL_MODE[tool] ?? "thinking", 3.6);
    } else if (event.type === "agent.message_sent") scene.flash(id, "talking", 3.2);
    else if (event.type === "agent.task_assigned") {
      // A real delegation: the sender walks over to the new owner's desk.
      const from = String(data.from ?? "");
      if (from) scene.handoff(from, id, 8);
      scene.flash(id, "waiting", 2.5);
    } else if (event.type === "agent.approval_requested") scene.flash(id, "thinking", 3.4);
    else if (event.type === "agent.task_completed") {
      scene.flash(id, "celebrate", 5.5);
      const title = String((data as any).title ?? "");
      if (title) { showSpeechCaption(String((snapshot?.employees??[]).find(e=>e.id===id)?.name ?? id), `أنجزت: ${title}`); void officeAudio.speak(id, `أنجزت مهمة ${title}`); }
    }
    else if (event.type === "agent.task_failed") {
      scene.flash(id, "error", 4.5);
      const err = String((data as any).error ?? (event.message ?? ""));
      if (err) { showSpeechCaption(String((snapshot?.employees??[]).find(e=>e.id===id)?.name ?? id), `مشكلة: ${err}`); void officeAudio.speak(id, `لدي مشكلة في المهمة. ${err.slice(0,120)}`); }
    }
  }
  scheduleRefresh();
}


/** Enterprise bar: camera presets, day/night lighting, live KPIs, API key. */
function mountEnterpriseUi(): void {
  const bar = document.createElement("div");
  bar.className = "enterprise-bar";
  bar.innerHTML = `
    <div class="enterprise-presets" role="group" aria-label="زوايا الكاميرا">
      <button type="button" data-preset="overview">نظرة عامة</button>
      <button type="button" data-preset="ceo">المدير التنفيذي</button>
      <button type="button" data-preset="development">التطوير</button>
      <button type="button" data-preset="meeting">الاجتماعات</button>
      <button type="button" data-preset="pods">وكلاء جدد</button>
    </div>
    <button type="button" class="enterprise-hide" aria-label="إخفاء الواجهة لعرض المكتب كاملاً">إخفاء الواجهة</button>
    <button type="button" class="enterprise-lighting" aria-label="تبديل إضاءة النهار والليل"></button>
    <div class="enterprise-kpis" aria-live="polite">جارٍ تحميل المؤشرات…</div>
    <button type="button" class="enterprise-key">مفتاح API</button>`;
  document.body.appendChild(bar);

  bar.querySelector<HTMLButtonElement>(".enterprise-hide")!.addEventListener("click", () => {
    document.body.classList.toggle("ui-hidden");
  });
  const dock = document.querySelector(".control-dock");
  const kpiSlot = document.querySelector("[data-kpi-slot]");
  const sideBody = document.querySelector(".side-body");
  if (kpiSlot && sideBody) sideBody.prepend(kpiSlot);
  if (dock && kpiSlot) kpiSlot.appendChild(dock);
  bar.querySelectorAll<HTMLButtonElement>("[data-preset]").forEach((btn) => {
    btn.addEventListener("click", () => scene.goToPreset(btn.dataset.preset as CameraPreset));
  });
  const lightingBtn = bar.querySelector<HTMLButtonElement>(".enterprise-lighting")!;
  const syncLighting = () => {
    lightingBtn.textContent = scene.getLighting() === "day" ? "إضاءة ليلية" : "إضاءة نهارية";
  };
  lightingBtn.addEventListener("click", () => {
    scene.toggleLighting();
    syncLighting();
  });
  syncLighting();

  bar.querySelector<HTMLButtonElement>(".enterprise-key")!.addEventListener("click", () => {
    const current = window.localStorage.getItem("enterprise_api_key") ?? "";
    const value = window.prompt(
      "مفتاح API المؤسسي (اتركه فارغاً للوضع المحلي المفتوح)",
      current,
    );
    if (value === null) return;
    if (value.trim()) window.localStorage.setItem("enterprise_api_key", value.trim());
    else window.localStorage.removeItem("enterprise_api_key");
    window.location.reload();
  });

  const kpis = bar.querySelector<HTMLElement>(".enterprise-kpis")!;
  if (kpiSlot) kpiSlot.prepend(kpis);
  const refreshKpis = async () => {
    try {
      const m = await api.metrics();
      const success =
        m.tasks.success_rate === null ? "—" : `${Math.round(m.tasks.success_rate * 100)}٪`;
      const avg =
        m.tasks.avg_completion_seconds === null
          ? "—"
          : `${Math.round(m.tasks.avg_completion_seconds)} ث`;
      kpis.textContent =
        `المهام ${m.tasks.total} · نجاح ${success} · موافقات معلقة ${m.tasks.pending_approvals}` +
        ` · يعمل الآن ${m.employees.working}/${m.employees.total} · متوسط الإنجاز ${avg}`;
    } catch {
      kpis.textContent = "المؤشرات غير متاحة (تحقق من مفتاح API)";
    }
  };

  // Goal bar: natural-language goal -> generated agents -> delegated tasks.
  const goalBar = document.createElement("div");
  goalBar.className = "goal-bar";
  goalBar.innerHTML = `
    <div class="goal-plan" hidden></div>
    <form class="goal-form">
      <input type="text" class="goal-input" dir="auto"
        placeholder="اطلب هدفاً… مثال: عيّن وكيل دكتور أشعة، أو فريق مبيعات لمنتج جديد"
        aria-label="اطلب هدفاً أو مهمة" />
      <button type="submit" class="goal-submit">تنفيذ الهدف</button>
    </form>
    <div class="goal-examples">
      <button type="button" data-goal-example="عيّن وكيل مبيعات لمنتج جديد واجلب عملاء">وكيل مبيعات</button>
      <button type="button" data-goal-example="عيّن وكيل دكتور أشعة ينظم الدراسات ويحضر مسودة تقرير">دكتور أشعة</button>
      <button type="button" data-goal-example="عيّن وكيل معلم يشرح الرياضيات لطلاب الثانوي">معلم</button>
    </div>`;
  document.body.appendChild(goalBar);
  const goalForm = goalBar.querySelector<HTMLFormElement>(".goal-form")!;
  const goalInput = goalBar.querySelector<HTMLInputElement>(".goal-input")!;
  const goalPlan = goalBar.querySelector<HTMLElement>(".goal-plan")!;
  goalBar.querySelectorAll<HTMLButtonElement>("[data-goal-example]").forEach((btn) =>
    btn.addEventListener("click", () => {
      goalInput.value = btn.dataset.goalExample ?? "";
      goalInput.focus();
    }));
  goalForm.addEventListener("submit", (event) => {
    event.preventDefault();
    const prompt = goalInput.value.trim();
    if (!prompt) return;
    const submit = goalBar.querySelector<HTMLButtonElement>(".goal-submit")!;
    submit.disabled = true;
    submit.textContent = "جارٍ توليد الفريق…";
    void (async () => {
      try {
        let goal;
        try {
          goal = await api.createGoal(prompt);
        } catch (error) {
          const message = error instanceof Error ? error.message : "";
          if (!message.includes("needs_approval") && !message.includes("الحد")) throw error;
          if (!window.confirm(`${message}\n\nالموافقة على تجاوز الحد وإنشاء الفريق؟`)) return;
          goal = await api.createGoal(prompt, true);
        }
        const agents = goal.agents
          .map((a) => `${a.name} (${a.title}${a.created ? " — جديد" : " — إعادة استخدام"}${a.regulated ? " — بموافقة بشرية" : ""}${a.pod_label ? ` — ${a.pod_label}` : a.pod_status === "queued" ? " — قائمة انتظار المكاتب" : ""})`)
          .join(" · ");
        const tasks = goal.tasks
          .map((t) => `${t.title} ← ${t.assigned_name} [${t.status}]`)
          .join("\n");
        goalPlan.hidden = false;
        goalPlan.textContent =
          `${goal.title}${goal.regulated ? " — مهنة منظمة: التنفيذ بانتظار موافقة مختص مرخص" : ""}\n` +
          `الوكلاء: ${agents}\nالمهام:\n${tasks}`;
        goalInput.value = "";
        await refresh();
        if (goal.agents[0]) scene.focus(goal.agents[0].employee_id);
      } catch (error) {
        shell.toast(error instanceof Error ? error.message : "تعذر إنشاء الهدف", "error", 8000);
      } finally {
        submit.disabled = false;
        submit.textContent = "تنفيذ الهدف";
      }
    })();
  });

  // Isolated browser on the local server (per user/tenant profile).
  const browserCard = document.createElement("div");
  browserCard.className = "browser-card";
  browserCard.innerHTML = `
    <div class="browser-head">
      <strong>متصفح السيرفر المحلي</strong>
      <span class="browser-state">جارٍ الفحص…</span>
    </div>
    <div class="browser-sessions"></div>
    <button type="button" class="browser-new">جلسة متصفح معزولة جديدة</button>`;
  const browserSlot = document.querySelector("[data-browser-slot]");
  if (browserSlot) browserSlot.appendChild(browserCard);
  else document.body.appendChild(browserCard);
  const browserState = browserCard.querySelector<HTMLElement>(".browser-state")!;
  const browserSessions = browserCard.querySelector<HTMLElement>(".browser-sessions")!;
  const refreshBrowser = async (): Promise<void> => {
    try {
      const [health, sessions] = await Promise.all([api.browserHealth(), api.browserSessions()]);
      browserState.textContent =
        health.runtime === "simulated"
          ? "محاكاة — فعّل Playwright للتصفح الحي"
          : `حي: ${health.runtime}`;
      browserSessions.innerHTML = sessions.length
        ? sessions
            .map(
              (session) => `<div class="browser-row">
                <span>${session.status} · ${session.current_url || "بدون صفحة"}</span>
                <button type="button" data-browser-stop="${session.id}">إيقاف</button>
                <button type="button" data-browser-resume="${session.id}">استئناف</button>
              </div>`,
            )
            .join("")
        : "<div class=\"browser-empty\">لا جلسات بعد — بروفايلك معزول على هذا السيرفر</div>";
      browserSessions.querySelectorAll<HTMLButtonElement>("[data-browser-stop]").forEach((btn) =>
        btn.addEventListener("click", () => void api.stopBrowserSession(btn.dataset.browserStop!).then(refreshBrowser)),
      );
      browserSessions.querySelectorAll<HTMLButtonElement>("[data-browser-resume]").forEach((btn) =>
        btn.addEventListener("click", () => void api.resumeBrowserSession(btn.dataset.browserResume!).then(refreshBrowser)),
      );
    } catch {
      browserState.textContent = "غير متاح";
    }
  };
  browserCard.querySelector<HTMLButtonElement>(".browser-new")!.addEventListener("click", () => {
    void api.createBrowserSession().then(refreshBrowser).catch((error: unknown) =>
      shell.toast(error instanceof Error ? error.message : "تعذر إنشاء الجلسة", "error", 6000),
    );
  });
  void refreshBrowser();
  window.setInterval(() => void refreshBrowser(), 30_000);
  void refreshKpis();
  window.setInterval(() => void refreshKpis(), 30000);
}

async function boot(): Promise<void> {
  shell = new UiShell(uiRoot, overlayRoot, {
    onControl: async (action) => {
      try {
        if (action === "pause") await api.pause();
        else if (action === "resume") await api.resume();
        else await api.stop();
        await refresh();
      } catch (error) {
        shell.toast(error instanceof Error ? error.message : "ØªØ¹Ø°Ø± ØªÙ†ÙÙŠØ° Ø§Ù„Ø£Ù…Ø±", "error");
      }
    },
    onCamera: (action) => {
      if (action === "orbit") {
        const active = scene.toggle360();
        shell.toast(
          active
            ? "ØªÙ… ØªÙØ¹ÙŠÙ„ Ø§Ù„Ø¹Ø±Ø¶ Ø§Ù„Ø¯Ø§Ø¦Ø±ÙŠ 360Â° â€” Ø§Ø³Ø­Ø¨ Ù„Ù„Ø¯ÙˆØ±Ø§Ù† Ø£Ùˆ Ø§ØªØ±ÙƒÙ‡ ÙŠØ¯ÙˆØ± ØªÙ„Ù‚Ø§Ø¦ÙŠØ§Ù‹"
            : "ØªÙ… Ø¥ÙŠÙ‚Ø§Ù Ø§Ù„Ø¹Ø±Ø¶ Ø§Ù„Ø¯Ø§Ø¦Ø±ÙŠ ÙˆØ§Ù„Ø¹ÙˆØ¯Ø© Ù„Ù„ÙƒØ§Ù…ÙŠØ±Ø§ Ø§Ù„Ø§ÙØªØ±Ø§Ø¶ÙŠØ©",
          "info",
          4600,
        );
      } else if (action === "home") scene.resetCamera();
      else if (action === "in") scene.zoom("in");
      else if (action === "out") scene.zoom("out");
      else scene.focus(selectedId ?? "owner");
    },
    onChanged: refresh,
    onSelectionCleared: () => {
      selectedId = null;
      scene.select(null);
    },
  });

  setProgress(0.05, "ØªÙ‡ÙŠØ¦Ø© Ù…Ø­Ø±Ùƒ Ø§Ù„Ø±Ø³Ù…");
  try {
    scene = new OfficeScene(canvas, labelsLayer, {
      onSelect: handleSelect,
      onCameraMode: (orbit) => shell.setOrbitActive(orbit),
    });
  } catch (error) {
    loadingNote.textContent = error instanceof Error ? error.message : "ØªØ¹Ø°Ø± ØªØ´ØºÙŠÙ„ WebGL";
    shell.toast("ØªØ¹Ø°Ø± ØªØ´ØºÙŠÙ„ Ø§Ù„Ù…ÙƒØªØ¨ Ø«Ù„Ø§Ø«ÙŠ Ø§Ù„Ø£Ø¨Ø¹Ø§Ø¯. ØªØ£ÙƒØ¯ Ù…Ù† Ø¯Ø¹Ù… WebGL ÙÙŠ Ø§Ù„Ù…ØªØµÙØ­.", "error", 12000);
    return;
  }

  await scene.init((value, note) => {
    setProgress(Math.min(0.96, value), note);
  });

  setProgress(0.97, "ØªØ­Ù…ÙŠÙ„ Ø­Ø§Ù„Ø© Ø§Ù„Ø´Ø±ÙƒØ©");
  try {
    applySnapshot(await api.state());
  } catch (error) {
    shell.toast(error instanceof Error ? error.message : "ØªØ¹Ø°Ø± ØªØ­Ù…ÙŠÙ„ Ø­Ø§Ù„Ø© Ø§Ù„Ø´Ø±ÙƒØ© Ù…Ù† Ø§Ù„Ø®Ø§Ø¯Ù…", "error", 10000);
  }

  initialised = true;
  // Read-only inspection hook for the acceptance tests. It exposes live
  // character state derived from the real snapshot/events, nothing synthetic.
  window.__office = {
    ready: () => initialised,
    avatars: () => scene.avatarDebug(),
    focus: (id: string) => scene.focus(id),
    handoff: (from: string, to: string) => scene.handoff(from, to, 6),
    resetCamera: () => scene.resetCamera(),
    preset: (name: CameraPreset) => scene.goToPreset(name),
    lighting: () => scene.getLighting(),
  };
  mountAudioUi();
  mountEnterpriseUi();
  const socket = new LiveSocket({
    onSnapshot: (next) => applySnapshot(next),
    onEvent: handleEvent,
    onStatus: (connected) => shell.setConnected(connected),
  });
  socket.connect();
  startAudioLoop();

  window.setInterval(() => {
    if (initialised && document.visibilityState === "visible") scheduleRefresh(0);
  }, 15000);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") scheduleRefresh(0);
  });

  try {
    await Promise.race([
      document.fonts.ready,
      new Promise<void>((resolve) => window.setTimeout(resolve, 2500)),
    ]);
  } catch {
    /* fonts are optional */
  }
  setProgress(1, "Ø¬Ø§Ù‡Ø²");
  window.setTimeout(() => {
    loading.classList.add("hidden");
    window.setTimeout(() => loading.remove(), 700);
  }, 350);
  window.setTimeout(() => {
    if (snapshot && snapshot.activities.length === 0) {
      shell.toast("Ø§Ù„Ù…ÙƒØªØ¨ Ø¬Ø§Ù‡Ø². Ø£Ø±Ø³Ù„ ØªÙˆØ¬ÙŠÙ‡Ø§Ù‹ Ø¬Ø¯ÙŠØ¯Ø§Ù‹ Ù„ÙŠØ¨Ø¯Ø£ Ø§Ù„ÙØ±ÙŠÙ‚ Ø¨Ø¹Ù…Ù„ Ø­Ù‚ÙŠÙ‚ÙŠ.", "info", 5200);
    }
  }, 1600);
}

void boot();
