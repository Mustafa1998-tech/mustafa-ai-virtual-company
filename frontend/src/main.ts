import "./styles.css";
import { icons } from "./components/icons";
import { OfficeScene } from "./office3d/OfficeScene";
import { api } from "./services/api";
import { LiveSocket } from "./services/socket";
import type { LiveEvent, Snapshot } from "./types";
import { UiShell } from "./ui/shell";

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

function setProgress(value: number, note: string): void {
  loadingBar.style.width = `${Math.round(value * 100)}%`;
  loadingNote.textContent = `${Math.round(value * 100)}% · ${note}`;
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
}

async function refresh(): Promise<void> {
  try {
    const next = await api.state();
    applySnapshot(next);
  } catch (error) {
    shell.toast(error instanceof Error ? error.message : "تعذر تحديث حالة الشركة", "error");
  }
}

function scheduleRefresh(delay = 350): void {
  if (refreshTimer !== null) window.clearTimeout(refreshTimer);
  refreshTimer = window.setTimeout(() => {
    refreshTimer = null;
    if (initialised) void refresh();
  }, delay);
}

function handleEvent(event: LiveEvent): void {
  shell.notifyEvent(event);
  if (event.employee_id) {
    const id = event.employee_id;
    if (event.type === "agent.task_started") scene.flash(id, "thinking", 3.2);
    else if (event.type === "agent.thinking") scene.flash(id, "thinking", 2.8);
    else if (event.type === "agent.tool_executing") scene.flash(id, "typing", 3.6);
    else if (event.type === "agent.message_sent") scene.flash(id, "talking", 3.2);
    else if (event.type === "agent.task_assigned") scene.flash(id, "talking", 2.4);
    else if (event.type === "agent.approval_requested") scene.flash(id, "thinking", 3.4);
    else if (event.type === "agent.task_completed") scene.flash(id, "celebrate", 5.5);
    else if (event.type === "agent.task_failed") scene.flash(id, "idleSit", 1);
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
        shell.toast(error instanceof Error ? error.message : "تعذر تنفيذ الأمر", "error");
      }
    },
    onCamera: (action) => {
      if (action === "orbit") {
        const active = scene.toggle360();
        shell.toast(
          active
            ? "تم تفعيل العرض الدائري 360° — اسحب للدوران أو اتركه يدور تلقائياً"
            : "تم إيقاف العرض الدائري والعودة للكاميرا الافتراضية",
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

  setProgress(0.05, "تهيئة محرك الرسم");
  try {
    scene = new OfficeScene(canvas, labelsLayer, {
      onSelect: handleSelect,
      onCameraMode: (orbit) => shell.setOrbitActive(orbit),
    });
  } catch (error) {
    loadingNote.textContent = error instanceof Error ? error.message : "تعذر تشغيل WebGL";
    shell.toast("تعذر تشغيل المكتب ثلاثي الأبعاد. تأكد من دعم WebGL في المتصفح.", "error", 12000);
    return;
  }

  await scene.init((value, note) => {
    setProgress(Math.min(0.96, value), note);
  });

  setProgress(0.97, "تحميل حالة الشركة");
  try {
    applySnapshot(await api.state());
  } catch (error) {
    shell.toast(error instanceof Error ? error.message : "تعذر تحميل حالة الشركة من الخادم", "error", 10000);
  }

  initialised = true;
  const socket = new LiveSocket({
    onSnapshot: (next) => applySnapshot(next),
    onEvent: handleEvent,
    onStatus: (connected) => shell.setConnected(connected),
  });
  socket.connect();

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
  setProgress(1, "جاهز");
  window.setTimeout(() => {
    loading.classList.add("hidden");
    window.setTimeout(() => loading.remove(), 700);
  }, 350);
  window.setTimeout(() => {
    if (snapshot && snapshot.activities.length === 0) {
      shell.toast("المكتب جاهز. أرسل توجيهاً جديداً ليبدأ الفريق بعمل حقيقي.", "info", 5200);
    }
  }, 1600);
}

void boot();
