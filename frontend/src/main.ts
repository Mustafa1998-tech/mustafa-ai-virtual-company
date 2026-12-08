import "./styles.css";
import { icons } from "./components/icons";
import type { AvatarMode } from "./office3d/HumanAvatar";
import { OfficeScene } from "./office3d/OfficeScene";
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
  btn.title = "Ø§Ù„ØµÙˆØª";
  btn.textContent = "ØµÙˆØª";
  btn.setAttribute("aria-label", "Ø§Ù„ØªØ­ÙƒÙ… Ø¨Ø§Ù„ØµÙˆØª");
  document.body.appendChild(btn);

  const panel = document.createElement("div");
  panel.className = "audio-panel hidden";
  panel.innerHTML = `
    <div class="audio-panel-head"><span>ØµÙˆØª Ø§Ù„Ù…ÙƒØªØ¨</span><button type="button" class="audio-close" aria-label="Ø¥ØºÙ„Ø§Ù‚">Ã—</button></div>
    <label class="audio-row"><span>ØªÙØ¹ÙŠÙ„ Ø§Ù„ØµÙˆØª</span><input id="audio-enabled" type="checkbox"></label>
    <label class="audio-row"><span>Ø£ØµÙˆØ§Øª Ø§Ù„Ù…ÙˆØ¸ÙÙŠÙ†</span><input id="audio-voice-vol" type="range" min="0" max="1" step="0.05" value="0.85"></label>
    <label class="audio-row"><span>Ø£ØµÙˆØ§Øª Ø§Ù„Ù…ÙƒØªØ¨</span><input id="audio-ambient-vol" type="range" min="0" max="1" step="0.05" value="0.25"></label>
    <label class="audio-row"><span>Ø§Ù„Ø£ØµÙˆØ§Øª Ø§Ù„Ù…Ø­ÙŠØ·Ø©</span><input id="audio-ambient-on" type="checkbox" checked></label>
    <label class="audio-row"><span>ØµÙˆØª Ù…ÙƒØ§Ù†ÙŠ</span><input id="audio-spatial" type="checkbox" checked></label>
    <label class="audio-row"><span>Ø§Ù„Ø§Ø³ØªÙ…Ø§Ø¹ Ù„Ù…ÙˆØ¸Ù</span><select id="audio-focus"><option value="">Ø§Ù„ÙƒÙ„</option></select></label>
    <div class="audio-note">Ù„Ø§ ÙŠØ¹Ù…Ù„ Ø§Ù„ØµÙˆØª Ù‚Ø¨Ù„ ØªÙØ§Ø¹Ù„Ùƒ. Ø§Ù„Ø£ØµÙˆØ§Øª Ù…ÙˆÙ„Ø¯Ø© Ù…Ø­Ù„ÙŠØ§Ù‹.</div>`;
  document.body.appendChild(panel);
  audioPanel = panel;

  const syncBtn = () => { btn.textContent = officeAudio.settings.enabled ? "ØµÙˆØª" : "ØµÙˆØª"; btn.classList.toggle("active", officeAudio.settings.enabled); btn.classList.toggle("muted", !officeAudio.settings.enabled); };
  const enabled = panel.querySelector<HTMLInputElement>("#audio-enabled")!;
  const voiceVol = panel.querySelector<HTMLInputElement>("#audio-voice-vol")!;
  const ambVol = panel.querySelector<HTMLInputElement>("#audio-ambient-vol")!;
  const ambOn = panel.querySelector<HTMLInputElement>("#audio-ambient-on")!;
  const spatial = panel.querySelector<HTMLInputElement>("#audio-spatial")!;
  const focus = panel.querySelector<HTMLSelectElement>("#audio-focus")!;

  btn.addEventListener("click", () => { panel.classList.toggle("hidden"); });
  panel.querySelector(".audio-close")?.addEventListener("click", () => panel.classList.add("hidden"));
  enabled.addEventListener("change", async () => {
    if (enabled.checked) {
      await officeAudio.unlock();
      officeAudio.settings.enabled = true;
    } else {
      officeAudio.suspend();
    }
    officeAudio.applySettings();
    syncBtn();
  });
  voiceVol.addEventListener("input", () => { officeAudio.settings.voiceVolume = Number(voiceVol.value); officeAudio.applySettings(); });
  ambVol.addEventListener("input", () => { officeAudio.settings.ambientVolume = Number(ambVol.value); officeAudio.applySettings(); });
  ambOn.addEventListener("change", () => { officeAudio.settings.ambientEnabled = ambOn.checked; officeAudio.applySettings(); });
  spatial.addEventListener("change", () => { officeAudio.settings.spatialEnabled = spatial.checked; officeAudio.applySettings(); });
  focus.addEventListener("change", () => { officeAudio.settings.focusEmployee = focus.value; });

  // populate focus list when snapshot arrives
  const refreshFocus = () => {
    const current = focus.value;
    const employees = (snapshot?.employees ?? []).filter(e => !e.archived);
    const options = ['<option value="">Ø§Ù„ÙƒÙ„</option>'].concat(employees.map(e => `<option value="${e.id}">${e.name}</option>`));
    focus.innerHTML = options.join("");
    focus.value = current;
  };
  window.setInterval(refreshFocus, 4000);
  refreshFocus();
  syncBtn();

  // Unlock AudioContext on first user gesture (required by browsers).
  const unlockOnce = () => { void officeAudio.unlock().then(syncBtn); window.removeEventListener("pointerdown", unlockOnce); window.removeEventListener("keydown", unlockOnce); };
  window.addEventListener("pointerdown", unlockOnce);
  window.addEventListener("keydown", unlockOnce);
}

function startAudioLoop(): void {
  const tick = () => {
    if (initialised) {
      const cam = scene.getCameraState();
      officeAudio.setListener(cam.x, cam.y, cam.z, cam.yaw);
      const speaker = officeAudio.activeSpeaker;
      // decay speaking indicator for non-active avatars is handled by timeout; keep active one alive
      if (speaker) scene.setSpeaking(speaker.employeeId, 1);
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
  showSpeechCaption(name, content);
  scene.flash(speakerId, "talking", Math.min(10, Math.max(2.5, content.length * 0.06)));
  scene.setSpeaking(speakerId, 1);
  const res = await officeAudio.speak(speakerId, content);
  if (!res) scene.setSpeaking(speakerId, 0);
  const duration = res?.clip.duration ?? 2.5;
  window.setTimeout(() => scene.setSpeaking(speakerId, 0), duration * 1000 + 200);
}

function handleEvent(event: LiveEvent): void {
  shell.notifyEvent(event);
  const data = (event.data ?? {}) as Record<string, unknown>;
  if (event.type === "conversation.message") {
    void speakConversationMessage(data);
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
    else if (event.type === "agent.task_completed") scene.flash(id, "celebrate", 5.5);
    else if (event.type === "agent.task_failed") scene.flash(id, "error", 4.5);
  }
  scheduleRefresh();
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
  };
  mountAudioUi();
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
