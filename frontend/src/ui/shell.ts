import { api } from "../services/api";
import type {
  Activity,
  Artifact,
  AuditEntry,
  BackupInfo,
  CompanySettings,
  Employee,
  EmployeeDetail,
  LiveEvent,
  Meeting,
  OllamaModel,
  ReportData,
  SettingsResponse,
  Skill,
  Snapshot,
  Task,
  MemoryEntry,
  MemorySearchResult,
  MemoryStats,
  PlanningGraph,
  Workflow,
  WorkflowRun,
  WorkflowTemplate,
} from "../types";
import { icons } from "../components/icons";

type PageTab =
  | "office"
  | "employees"
  | "dashboard"
  | "planning"
  | "workflows"
  | "memory"
  | "reports"
  | "meetings"
  | "showcase"
  | "audit"
  | "settings";

interface TaskDetail extends Task {
  pending_action?: { tool?: string; args?: Record<string, unknown> };
  children: Task[];
  tool_executions: Array<{
    id: string;
    tool: string;
    status: string;
    requires_approval?: boolean;
    approved?: boolean;
    result: string;
  }>;
  artifacts?: Array<{ name: string; path: string; url: string }>;
}

interface ShellCallbacks {
  onControl: (action: "pause" | "resume" | "stop") => void;
  onCamera: (action: "home" | "in" | "out" | "focus" | "orbit") => void;
  onChanged: () => Promise<void> | void;
  onSelectionCleared?: () => void;
}

const PREVIEWABLE_FILE =
  /\.(pdf|png|jpe?g|webp|gif|txt|md|csv|json|html?|py|tsx?|jsx?|css|ya?ml|sql|log|xml|ini|toml|sh|bat|ps1)$/i;

const SILENT_EVENT_TYPES = new Set([
  "employee.updated",
  "employee.archived",
  "employee.restored",
  "employee.permissions_updated",
  "employee.skill_attached",
  "employee.skill_detached",
  "task.updated",
  "task.retried",
  "task.reassigned",
  "task.deleted",
  "skill.created",
  "skill.deleted",
  "system.backup_created",
  "system.settings_updated",
]);

const NAV_ITEMS: Array<{ tab: PageTab; label: string; icon: string }> = [
  { tab: "office", label: "المكتب الافتراضي", icon: icons.navHome },
  { tab: "dashboard", label: "لوحة التحكم", icon: icons.navGrid },
  { tab: "planning", label: "التخطيط والجدولة", icon: icons.clock },
  { tab: "workflows", label: "سير العمل", icon: icons.task },
  { tab: "memory", label: "الذاكرة طويلة المدى", icon: icons.cube },
  { tab: "employees", label: "الموظفون", icon: icons.users },
  { tab: "meetings", label: "الاجتماعات", icon: icons.message },
  { tab: "showcase", label: "شاشة العرض", icon: icons.play },
  { tab: "reports", label: "التقارير", icon: icons.navChart },
  { tab: "audit", label: "التدقيق", icon: icons.shield },
  { tab: "settings", label: "إعدادات", icon: icons.navGear },
];

const STATUS_LABEL: Record<string, string> = {
  offline: "متوقف",
  idle: "جاهز",
  waiting: "في الانتظار",
  walking: "يتحرك",
  thinking: "يفكر",
  typing: "يعمل",
  talking: "يتحدث",
  meeting: "اجتماع",
  break: "استراحة",
  working: "يعمل",
  error: "خطأ",
  coding: "يبرمج",
  testing: "يختبر",
  reviewing: "يراجع",
  planning: "يخطط",
  handoff: "يسلّم عملاً",
  coffee: "استراحة",
  celebrate: "أنهى العمل",
};

const TASK_STATUS: Record<string, { label: string; tone: string }> = {
  queued: { label: "في الانتظار", tone: "amber" },
  running: { label: "قيد التنفيذ", tone: "blue" },
  completed: { label: "مكتملة", tone: "green" },
  failed: { label: "فاشلة", tone: "red" },
  awaiting_approval: { label: "بانتظار الموافقة", tone: "amber" },
  cancelled: { label: "ملغاة", tone: "red" },
};

function esc(value: unknown): string {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function formatTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit" }).format(date);
}

function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat("en-GB", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}

function modelLabel(name: string): string {
  if (!name) return "—";
  const [base, tag] = name.split(":");
  const pretty = base.charAt(0).toUpperCase() + base.slice(1);
  return tag ? `${pretty}:${tag.toUpperCase()}` : pretty;
}

function statusLabel(status: string): string {
  return STATUS_LABEL[status] ?? status;
}

function taskPill(status: string): string {
  const meta = TASK_STATUS[status] ?? { label: status, tone: "" };
  return `<span class="pill ${meta.tone}">${esc(meta.label)}</span>`;
}

const AUDIT_STATUS: Record<string, { label: string; tone: string }> = {
  ok: { label: "ناجحة", tone: "green" },
  error: { label: "خطأ", tone: "red" },
  blocked: { label: "محجوبة", tone: "red" },
  pending: { label: "معلّقة", tone: "amber" },
};

function auditPill(status: string): string {
  const meta = AUDIT_STATUS[status] ?? { label: status, tone: "" };
  return `<span class="pill ${meta.tone}">${esc(meta.label)}</span>`;
}

function taskIcon(status: string): string {
  if (status === "completed") return icons.checkCircle;
  if (status === "failed") return icons.xCircle;
  if (status === "running") return icons.playSolid;
  if (status === "awaiting_approval") return icons.clipboard;
  return icons.hourglass;
}

function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "AI";
  if (parts.length === 1) return parts[0].slice(0, 2);
  return `${parts[0].charAt(0)}${parts[1].charAt(0)}`;
}

function parseResult(result: string): string {
  if (!result) return "لا توجد نتيجة مسجلة بعد.";
  try {
    const parsed = JSON.parse(result) as Record<string, unknown>;
    if (parsed && typeof parsed === "object") {
      const pieces: string[] = [];
      if (parsed.summary) pieces.push(String(parsed.summary));
      if (Array.isArray(parsed.deliverables) && parsed.deliverables.length > 0) {
        pieces.push(`المخرجات: ${parsed.deliverables.map(String).join("، ")}`);
      }
      if (parsed.verification) pieces.push(`التحقق: ${String(parsed.verification)}`);
      if (pieces.length > 0) return pieces.join("\n");
    }
  } catch {
    /* not JSON */
  }
  return result;
}

export class UiShell {
  private state: Snapshot | null = null;
  private activePage: PageTab = "office";
  private connected = false;
  private drawerId: string | null = null;
  private modal: HTMLElement | null = null;
  private confirmResolver: ((value: boolean) => void) | null = null;
  private toastStack: HTMLElement;
  private root: HTMLElement;
  private overlay: HTMLElement;
  private meetingsCache: Meeting[] = [];
  private lastToastMessage = "";
  private lastToastAt = 0;
  private drawerDraft = "";
  private drawerRefreshTimer: number | null = null;
  private activities: Activity[] = [];
  private activityPage = 1;
  private readonly activityPageSize = 4;
  private activityDetailId: string | null = null;
  private liveActivitySeq = 0;

  constructor(root: HTMLElement, overlay: HTMLElement, private readonly callbacks: ShellCallbacks) {
    this.root = root;
    this.overlay = overlay;
    this.buildShell();
    this.toastStack = document.createElement("div");
    this.toastStack.className = "toast-stack";
    document.body.appendChild(this.toastStack);
    this.bindEvents();
  }

  private buildShell(): void {
    const nav = NAV_ITEMS.map(
      (item) =>
        `<button class="nav-item ${item.tab === "office" ? "active" : ""}" data-action="nav" data-tab="${item.tab}">${item.icon}<span>${esc(item.label)}</span></button>`,
    ).join("");

    this.root.innerHTML = `
      <header class="app-header">
        <div class="brand">
          <div class="brand-logo">${icons.logo}</div>
          <div class="brand-copy">
            <div class="brand-title">Mustafa AI Virtual Company</div>
            <div class="brand-sub">Smart Team. Real Work.</div>
          </div>
        </div>
        <nav class="main-nav">${nav}</nav>
        <button class="approvals-chip" data-action="approvals-open" title="طلبات الموافقة">
          ${icons.shield}
          <span data-approval-count>0</span>
        </button>
        <div class="conn-chip" data-conn><span class="conn-dot"></span><span data-conn-label>جارٍ الاتصال</span></div>
        <div class="profile">
          <div class="profile-copy">
            <div class="profile-name">المدير التنفيذي</div>
            <div class="profile-sub">Mustafa</div>
          </div>
          <div class="profile-avatar">M</div>
        </div>
      </header>

      <aside class="glass-panel status-panel">
        <div class="panel-head">
          <div class="panel-head-title"><h2>حالة الشركة</h2><span class="live-dot"></span></div>
          <button class="panel-action" data-action="employee-open" aria-label="إضافة موظف جديد">${icons.plus}<span>إضافة موظف</span></button>
        </div>
        <div class="stat-list">
          <button class="stat-row" data-action="stat-open" data-stat-key="total"><span class="stat-icon">${icons.users}</span><span class="stat-label">إجمالي الموظفين</span><span class="stat-value" data-stat="total">0</span></button>
          <button class="stat-row" data-action="stat-open" data-stat-key="active"><span class="stat-icon">${icons.userBlue}</span><span class="stat-label">الموظفون النشطون</span><span class="stat-value" data-stat="active">0</span></button>
          <button class="stat-row" data-action="stat-open" data-stat-key="working"><span class="stat-icon">${icons.userGreen}</span><span class="stat-label">الموظفون يعملون</span><span class="stat-value" data-stat="working">0</span></button>
          <button class="stat-row" data-action="stat-open" data-stat-key="waiting"><span class="stat-icon">${icons.hourglass}</span><span class="stat-label">الموظفون في الانتظار</span><span class="stat-value" data-stat="waiting">0</span></button>
          <button class="stat-row" data-action="stat-open" data-stat-key="break"><span class="stat-icon">${icons.coffee}</span><span class="stat-label">الموظفون في الاستراحة</span><span class="stat-value" data-stat="break">0</span></button>
        </div>
        <div class="panel-divider"></div>
        <div class="section-head"><span>المهام</span><span class="section-icon">${icons.clipboard}</span></div>
        <div class="stat-list">
          <button class="stat-row" data-action="stat-open" data-stat-key="active-tasks"><span class="stat-icon">${icons.playSolid}</span><span class="stat-label">المهام النشطة</span><span class="stat-value" data-stat="active-tasks">0</span></button>
          <button class="stat-row" data-action="stat-open" data-stat-key="completed"><span class="stat-icon">${icons.checkCircle}</span><span class="stat-label">المهام المكتملة</span><span class="stat-value" data-stat="completed">0</span></button>
          <button class="stat-row" data-action="stat-open" data-stat-key="failed"><span class="stat-icon">${icons.xCircle}</span><span class="stat-label">المهام الفاشلة</span><span class="stat-value" data-stat="failed">0</span></button>
        </div>
        <div class="ollama-foot">
          <div class="ollama-line"><strong>Ollama</strong><span class="ollama-state" data-ollama-state>جارٍ الفحص</span></div>
          <div class="ollama-model" data-ollama-model>—</div>
        </div>
      </aside>

      <aside class="glass-panel tasks-panel">
        <div class="panel-head">
          <button class="task-compose" data-action="mission-open" title="توجيه جديد" aria-label="توجيه جديد">${icons.plus}</button>
          <h2>المهام الحالية</h2>
          <span class="panel-icon">${icons.clipboard}</span>
        </div>
        <div class="task-list" data-task-list></div>
      </aside>

      <aside class="glass-panel activity-panel">
        <div class="panel-head"><div class="activity-pages" data-activity-pages></div><h2>النشاط المباشر</h2><span class="panel-icon">${icons.wave}</span></div>
        <div class="activity-list" data-activity-list></div>
      </aside>

      <aside class="glass-panel models-panel">
        <div class="panel-head"><h2>نماذج Ollama المتاحة</h2><span class="panel-icon">${icons.cubeGreen}</span></div>
        <div data-model-list></div>
      </aside>

      <button class="mission-cta" data-action="mission-open">${icons.plus}<span>توجيه جديد</span></button>

      <button class="mission-cta" data-action="employee-open" style="bottom:calc(128 * var(--s));">${icons.users}<span>إدارة الموظفين</span></button>

      <div class="camera-rail">
        <button class="camera-btn" data-action="camera" data-camera="home" title="إعادة ضبط الكاميرا">${icons.zoomHome}</button>
        <button class="camera-btn" data-action="camera" data-camera="orbit" title="دوران 360 درجة">${icons.orbit}</button>
        <button class="camera-btn" data-action="camera" data-camera="in" title="تقريب">${icons.plus}</button>
        <button class="camera-btn" data-action="camera" data-camera="out" title="إبعاد">${icons.minus}</button>
        <button class="camera-btn" data-action="camera" data-camera="focus" title="تركيز على الموظف">${icons.target}</button>
      </div>

      <div class="control-dock">
        <button class="control-btn stop" data-action="control" data-control="stop"><span class="control-icon">${icons.stop}</span><span>إيقاف جميع الوكلاء</span></button>
        <button class="control-btn pause" data-action="control" data-control="pause"><span class="control-icon">${icons.pause}</span><span>إيقاف مؤقت</span></button>
        <button class="control-btn resume" data-action="control" data-control="resume"><span class="control-icon">${icons.play}</span><span>استئناف</span></button>
      </div>
    `;
  }

  private bindEvents(): void {
    this.root.addEventListener("click", (event) => {
      const target = (event.target as HTMLElement).closest<HTMLElement>("[data-action]");
      if (!target) return;
      const action = target.dataset.action;
      if (action === "employee-open") {
        this.openEmployees();
      } else if (action === "nav") {
        this.openPage((target.dataset.tab as PageTab) ?? "office");
      } else if (action === "control") {
        const control = target.dataset.control as "pause" | "resume" | "stop";
        if (control === "stop") {
          void this.confirmAction(
            "إيقاف جميع الوكلاء",
            "سيتم إيقاف كل المهام الجارية ووضع الوكلاء في حالة توقف. ستحتاج إلى الاستئناف لتشغيلهم مجدداً.",
            "إيقاف الكل",
            "danger",
          ).then((confirmed) => {
            if (confirmed) this.callbacks.onControl("stop");
          });
        } else {
          this.callbacks.onControl(control);
        }
      } else if (action === "mission-open") {
        this.openMission();
      } else if (action === "approvals-open") {
        void this.openApprovals();
      } else if (action === "camera") {
        this.callbacks.onCamera((target.dataset.camera as "home" | "in" | "out" | "focus" | "orbit") ?? "home");
      } else if (action === "task-open") {
        const id = target.dataset.id;
        if (id) void this.openTask(id);
      } else if (action === "activity-open") {
        const id = target.dataset.id;
        if (id) this.openActivityDetail(id);
      } else if (action === "activity-page") {
        const page = Number(target.dataset.page ?? 1);
        if (Number.isFinite(page) && page > 0) {
          this.activityPage = page;
          this.renderActivityList();
        }
      } else if (action === "stat-open") {
        this.openStatDetails(target.dataset.statKey ?? "total");
      }
    });

    this.overlay.addEventListener("click", (event) => {
      if (event.target === this.modal) {
        this.closeModal();
        return;
      }
      const target = (event.target as HTMLElement).closest<HTMLElement>("[data-action]");
      if (!target) return;
      const action = target.dataset.action;
      if (action === "close-modal") {
        this.closeModal();
      } else if (action === "mission-open") {
        this.openMission();
      } else if (action === "hire-open") {
        void this.openHireEmployee();
      } else if (action === "close-drawer") {
        this.closeDrawer();
      } else if (action === "confirm-yes") {
        this.resolveConfirm(true);
      } else if (action === "confirm-no") {
        this.resolveConfirm(false);
      } else if (action === "task-open") {
        const id = target.dataset.id;
        if (id) void this.openTask(id);
      } else if (action === "employee-open") {
        const id = target.dataset.id;
        if (id) {
          this.closeModal();
          void this.openEmployee(id);
        }
      } else if (action === "toggle-break") {
        const id = target.dataset.id;
        const onBreak = target.dataset.on === "true";
        if (id) void this.toggleBreak(id, !onBreak);
      } else if (action === "employee-delete") {
        const id = target.dataset.id;
        if (id) void this.archiveEmployee(id);
      } else if (action === "clock-in" || action === "clock-out") {
        const id = target.dataset.id;
        if (id) void this.changeAttendance(id, action === "clock-in");
      } else if (action === "task-approve") {
        const id = target.dataset.id;
        if (id) void this.decideTask(id, true);
      } else if (action === "task-reject") {
        const id = target.dataset.id;
        if (id) void this.decideTask(id, false);
      } else if (action === "task-cancel") {
        const id = target.dataset.id;
        if (id) void this.cancelTask(id);
      } else if (action === "task-retry") {
        const id = target.dataset.id;
        if (id) void this.retryTask(id);
      } else if (action === "task-delete") {
        const id = target.dataset.id;
        if (id) void this.deleteTask(id);
      } else if (action === "task-reassign") {
        const id = target.dataset.id;
        const select = this.modal?.querySelector<HTMLSelectElement>(`[data-reassign="${id}"]`);
        if (id && select?.value) void this.reassignTask(id, select.value);
      } else if (action === "approvals-open") {
        void this.openApprovals();
      } else if (action === "employee-restore") {
        const id = target.dataset.id;
        if (id) void this.restoreEmployee(id);
      } else if (action === "employee-edit") {
        const id = target.dataset.id;
        if (id) void this.openEmployeeEdit(id);
      } else if (action === "permissions-save") {
        const id = target.dataset.id;
        if (id) void this.savePermissions(id);
      } else if (action === "skill-attach") {
        const id = target.dataset.id;
        const select = this.modal?.querySelector<HTMLSelectElement>("[data-skill-select]");
        if (id && select?.value) void this.attachSkill(id, select.value);
      } else if (action === "skill-detach") {
        const id = target.dataset.id;
        const skillId = target.dataset.skill;
        if (id && skillId) void this.detachSkill(id, skillId);
      } else if (action === "meeting-add-item") {
        this.addMeetingActionItem();
      } else if (action === "meeting-new") {
        this.openMeetingStart();
      } else if (action === "meeting-end-open") {
        const id = target.dataset.id;
        if (id) this.openMeetingEnd(id);
      } else if (action === "skill-delete") {
        const id = target.dataset.id;
        if (id) void this.deleteSkill(id);
      } else if (action === "backup-create") {
        void this.createBackup();
      } else if (action === "artifact-preview") {
        const url = target.dataset.url;
        if (url) this.openArtifactPreview(url, target.dataset.name ?? "مخرجة");
      } else if (action === "backup-download") {
        const name = target.dataset.name;
        if (name) window.location.assign(api.backupUrl(name));
      } else if (action === "planning-remove-dependency") {
        const taskId = target.dataset.task;
        const depId = target.dataset.dep;
        if (taskId && depId) void this.removeTaskDependency(taskId, depId);
      } else if (action === "workflow-start-template") {
        const key = target.dataset.key;
        if (key) void this.startTemplateWorkflow(key);
      } else if (action === "workflow-start") {
        const id = target.dataset.id;
        if (id) void this.startWorkflow(id);
      } else if (action === "workflow-run-open") {
        const id = target.dataset.id;
        if (id) void this.openWorkflowRun(id);
      } else if (action === "workflow-cancel") {
        const id = target.dataset.id;
        if (id) void this.cancelWorkflowRun(id);
      } else if (action === "memory-delete") {
        const id = target.dataset.id;
        if (id) void this.deleteMemoryEntry(id);
      }
    });

    this.overlay.addEventListener("submit", (event) => {
      const form = event.target as HTMLFormElement;
      if (form.id === "mission-form") {
        event.preventDefault();
        void this.submitMission(form);
      } else if (form.id === "employee-message-form") {
        event.preventDefault();
        void this.sendEmployeeMessage(form);
      } else if (form.id === "employee-edit-form") {
        event.preventDefault();
        void this.submitEmployeeEdit(form);
      } else if (form.id === "meeting-form") {
        event.preventDefault();
        void this.submitMeeting(form);
      } else if (form.id === "meeting-end-form") {
        event.preventDefault();
        void this.submitMeetingEnd(form);
      } else if (form.id === "audit-filter-form") {
        event.preventDefault();
        void this.openAudit(form);
      } else if (form.id === "report-filter-form") {
        event.preventDefault();
        void this.openReports(this.reportFilters(form));
      } else if (form.id === "settings-form") {
        event.preventDefault();
        void this.saveSettings(form);
      } else if (form.id === "skill-create-form") {
        event.preventDefault();
        void this.createSkill(form);
      } else if (form.id === "planning-schedule-form") {
        event.preventDefault();
        void this.submitTaskSchedule(form);
      } else if (form.id === "planning-dependency-form") {
        event.preventDefault();
        void this.submitTaskDependency(form);
      } else if (form.id === "memory-search-form") {
        event.preventDefault();
        void this.openMemory(form.querySelector<HTMLInputElement>('[name="query"]')?.value ?? "");
      } else if (form.id === "memory-add-form") {
        event.preventDefault();
        void this.submitMemory(form);
      }
    });

    this.overlay.addEventListener("change", (event) => {
      const select = event.target as HTMLSelectElement;
      if (select.dataset.action === "model-select") {
        const id = select.dataset.id;
        if (id) void this.changeModel(id, select.value, select);
      }
    });

    document.addEventListener("keydown", (event) => {
      if (event.key !== "Escape") return;
      if (this.confirmResolver) {
        this.resolveConfirm(false);
      } else if (this.modal) {
        this.closeModal();
      } else if (this.drawerId) {
        this.closeDrawer();
      }
    });
  }

  setConnected(connected: boolean): void {
    this.connected = connected;
    const chip = this.root.querySelector<HTMLElement>("[data-conn]");
    const label = this.root.querySelector<HTMLElement>("[data-conn-label]");
    if (chip) chip.classList.toggle("is-online", connected);
    if (label) label.textContent = connected ? "متصل محلياً" : "انقطع الاتصال";
  }

  render(snapshot: Snapshot): void {
    this.state = snapshot;
    const stats = snapshot.stats;
    const set = (key: string, value: number | string) => {
      const element = this.root.querySelector<HTMLElement>(`[data-stat="${key}"]`);
      if (element) element.textContent = String(value);
    };
    set("total", stats.total_employees);
    set("active", stats.active_employees);
    set("working", stats.working_employees);
    set("waiting", stats.waiting_employees);
    set("break", stats.break_employees);
    set("active-tasks", stats.active_tasks);
    set("completed", stats.completed_tasks);
    set("failed", stats.failed_tasks);

    const ollamaState = this.root.querySelector<HTMLElement>("[data-ollama-state]");
    const ollamaModel = this.root.querySelector<HTMLElement>("[data-ollama-model]");
    if (ollamaState) {
      ollamaState.textContent = snapshot.system.ollama.connected ? "متصل" : "غير متصل";
      ollamaState.classList.toggle("offline", !snapshot.system.ollama.connected);
    }
    if (ollamaModel) {
      const preferred = snapshot.employees[0]?.model ?? snapshot.system.models[0]?.name ?? "—";
      ollamaModel.textContent = modelLabel(preferred);
    }

    this.renderTasks(snapshot);
    this.renderActivity(snapshot.activities);
    this.renderModels(snapshot.system.models, snapshot.system.ollama.connected);
    this.updateControls(snapshot);

    const pending = snapshot.tasks.filter((task) => task.status === "awaiting_approval").length;
    const badge = this.root.querySelector<HTMLElement>("[data-approval-count]");
    if (badge) badge.textContent = String(pending);
    const chip = this.root.querySelector<HTMLElement>(".approvals-chip");
    if (chip) chip.classList.toggle("has-pending", pending > 0);
  }

  private renderTasks(snapshot: Snapshot): void {
    const list = this.root.querySelector<HTMLElement>("[data-task-list]");
    if (!list) return;
    const tasks =
      snapshot.current_tasks.length > 0
        ? snapshot.current_tasks.slice(0, 4)
        : snapshot.tasks.filter((task) => task.status === "completed" || task.status === "failed").slice(0, 3);
    if (tasks.length === 0) {
      list.innerHTML = `<div class="empty-line">لا توجد مهام بعد. أرسل توجيهاً جديداً للبدء.</div>`;
      return;
    }
    list.innerHTML = tasks
      .map(
        (task) => `
        <button class="task-row" data-action="task-open" data-id="${esc(task.id)}">
          <span class="task-title">${esc(task.title)}</span>
          <span class="task-status-icon">${taskIcon(task.status)}</span>
        </button>`,
      )
      .join("");
  }

  private openStatDetails(key: string): void {
    const state = this.state;
    if (!state) return;
    const employeeKeys: Record<string, { title: string; filter: (employee: Employee) => boolean }> = {
      total: { title: "إجمالي الموظفين", filter: () => true },
      active: { title: "الموظفون النشطون", filter: (employee) => employee.online },
      working: { title: "الموظفون يعملون", filter: (employee) => employee.status === "working" || employee.status === "typing" },
      waiting: { title: "الموظفون في الانتظار", filter: (employee) => employee.status === "waiting" },
      break: { title: "الموظفون في الاستراحة", filter: (employee) => employee.status === "break" },
    };
    const taskKeys: Record<string, { title: string; filter: (task: Task) => boolean }> = {
      "active-tasks": { title: "المهام النشطة", filter: (task) => ["queued", "running", "awaiting_approval"].includes(task.status) },
      completed: { title: "المهام المكتملة", filter: (task) => task.status === "completed" },
      failed: { title: "المهام الفاشلة", filter: (task) => task.status === "failed" },
    };
    const employeeView = employeeKeys[key];
    const taskView = taskKeys[key];
    if (employeeView) {
      const employees = state.employees.filter(employeeView.filter);
      const rows = employees.map((employee) => `<button class="mini-task stat-detail-row" data-action="employee-open" data-id="${esc(employee.id)}"><span class="mini-title">${esc(employee.name)} · ${esc(employee.title)}</span>${this.employeePill(employee)}<span class="mini-time">${esc(statusLabel(employee.status))}</span></button>`).join("");
      this.openModal(`<section class="dialog wide" data-page="stat-details"><div class="dialog-head"><div class="dialog-head-copy"><h2 class="dialog-title">${employeeView.title}</h2><div class="dialog-sub">${employees.length} موظفًا مطابقًا للحالة الحالية</div></div><button class="icon-btn" data-action="close-modal">${icons.close}</button></div><div class="dialog-body"><div class="stat-detail-list">${rows || `<div class="empty-line">لا يوجد موظفون في هذه الفئة.</div>`}</div></div></section>`);
      return;
    }
    if (taskView) {
      const tasks = state.tasks.filter(taskView.filter);
      const rows = tasks.map((task) => `<button class="mini-task stat-detail-row" data-action="task-open" data-id="${esc(task.id)}"><span class="mini-title">${esc(task.title)}</span>${taskPill(task.status)}<span class="mini-time">${formatDateTime(task.created_at)}</span></button>`).join("");
      this.openModal(`<section class="dialog wide" data-page="stat-details"><div class="dialog-head"><div class="dialog-head-copy"><h2 class="dialog-title">${taskView.title}</h2><div class="dialog-sub">${tasks.length} مهمة مطابقة للحالة الحالية</div></div><button class="icon-btn" data-action="close-modal">${icons.close}</button></div><div class="dialog-body"><div class="stat-detail-list">${rows || `<div class="empty-line">لا توجد مهام في هذه الفئة.</div>`}</div></div></section>`);
    }
  }

  private renderActivity(activities: Activity[]): void {
    this.activities = activities.slice(0, 80);
    if (
      this.activityDetailId &&
      !this.activities.some((item) => item.id === this.activityDetailId)
    ) {
      this.activityDetailId = null;
    }
    this.renderActivityList();
    // Keep an open details dialog truthful while the snapshot refreshes.
    if (
      this.activityDetailId &&
      this.modal?.querySelector('[data-page="activity-detail"]')
    ) {
      this.openActivityDetail(this.activityDetailId);
    }
  }

  private renderActivityList(): void {
    const list = this.root.querySelector<HTMLElement>("[data-activity-list]");
    const pages = this.root.querySelector<HTMLElement>("[data-activity-pages]");
    if (!list) return;
    if (this.activities.length === 0) {
      list.innerHTML = `<div class="empty-line">سيظهر النشاط الحقيقي للموظفين هنا مباشرة.</div>`;
      if (pages) pages.innerHTML = "";
      return;
    }
    const pageCount = Math.max(1, Math.ceil(this.activities.length / this.activityPageSize));
    this.activityPage = Math.min(Math.max(1, this.activityPage), pageCount);
    const start = (this.activityPage - 1) * this.activityPageSize;
    const rows = this.activities.slice(start, start + this.activityPageSize);
    list.innerHTML = rows
      .map(
        (activity) => `
        <button class="activity-row" data-action="activity-open" data-id="${esc(activity.id)}" title="${esc(activity.message)}">
          <span class="activity-time">${formatTime(activity.created_at)}</span>
          <span class="activity-text">${esc(activity.message)}</span>
        </button>`,
      )
      .join("");
    if (!pages) return;
    const windowSize = 5;
    const firstPage = Math.max(
      1,
      Math.min(this.activityPage - 2, pageCount - windowSize + 1),
    );
    const lastPage = Math.min(pageCount, firstPage + windowSize - 1);
    const pageButtons = Array.from(
      { length: lastPage - firstPage + 1 },
      (_, index) => firstPage + index,
    )
      .map(
        (page) =>
          `<button class="activity-page ${page === this.activityPage ? "active" : ""}" data-action="activity-page" data-page="${page}">${page}</button>`,
      )
      .join("");
    pages.innerHTML = `
      <button class="activity-page" data-action="activity-page" data-page="${Math.max(1, this.activityPage - 1)}" ${this.activityPage === 1 ? "disabled" : ""} aria-label="السابق">‹</button>
      ${firstPage > 1 ? `<span class="activity-page-gap">…</span>` : ""}
      ${pageButtons}
      ${lastPage < pageCount ? `<span class="activity-page-gap">…</span>` : ""}
      <button class="activity-page" data-action="activity-page" data-page="${Math.min(pageCount, this.activityPage + 1)}" ${this.activityPage === pageCount ? "disabled" : ""} aria-label="التالي">›</button>`;
  }

  private openActivityDetail(id: string): void {
    const activity = this.activities.find((item) => item.id === id);
    if (!activity) return;
    this.activityDetailId = id;
    const employee = activity.employee_id ? this.employeeName(activity.employee_id) : "—";
    const task =
      activity.task_id && this.state
        ? this.state.tasks.find((item) => item.id === activity.task_id)
        : null;
    const data =
      activity.data && Object.keys(activity.data).length > 0
        ? JSON.stringify(activity.data, null, 2)
        : "";
    this.openModal(`
      <section class="dialog wide" data-page="activity-detail">
        <div class="dialog-head">
          <div class="dialog-head-copy">
            <h2 class="dialog-title">تفاصيل النشاط المباشر</h2>
            <div class="dialog-sub">${esc(activity.type)} · ${formatDateTime(activity.created_at)}</div>
          </div>
          <button class="icon-btn" data-action="close-modal" aria-label="إغلاق">${icons.close}</button>
        </div>
        <div class="dialog-body">
          <div class="activity-detail-message">${esc(activity.message)}</div>
          <div class="detail-kv"><span>الموظف</span><strong>${esc(employee)}</strong></div>
          <div class="detail-kv"><span>المهمة</span><strong>${task ? esc(task.title) : esc(activity.task_id || "—")}</strong></div>
          ${task ? `<div class="detail-kv"><span>حالة المهمة الآن</span><strong>${taskPill(task.status)}</strong></div>` : ""}
          <div class="detail-kv"><span>نوع الحدث</span><strong>${esc(activity.type)}</strong></div>
          ${
            data
              ? `<h3 class="section-title" style="margin-top:16px">بيانات الحدث</h3>
                 <pre class="activity-detail-json">${esc(data)}</pre>`
              : ""
          }
        </div>
        <div class="dialog-foot">
          ${activity.task_id ? `<button class="btn btn-ghost" data-action="task-open" data-id="${esc(activity.task_id)}">فتح المهمة</button>` : ""}
          <button class="btn btn-ghost" data-action="close-modal">إغلاق</button>
        </div>
      </section>`);
  }

  private pushLiveActivity(liveEvent: LiveEvent): void {
    if (SILENT_EVENT_TYPES.has(liveEvent.type)) return;
    const activity: Activity = {
      id: `live_${Date.now()}_${++this.liveActivitySeq}`,
      type: liveEvent.type,
      employee_id: liveEvent.employee_id ?? null,
      task_id: liveEvent.task_id ?? null,
      message: liveEvent.message ?? liveEvent.type,
      data: (liveEvent.data ?? {}) as Record<string, unknown>,
      created_at: liveEvent.timestamp ?? new Date().toISOString(),
    };
    this.activities = [activity, ...this.activities].slice(0, 80);
    this.activityPage = 1;
    this.renderActivityList();
    if (
      this.activityDetailId &&
      this.modal?.querySelector('[data-page="activity-detail"]')
    ) {
      const current = this.activities.find((item) => item.id === this.activityDetailId);
      if (
        current &&
        (current.task_id === activity.task_id ||
          current.employee_id === activity.employee_id ||
          current.type === activity.type)
      ) {
        this.openActivityDetail(this.activityDetailId);
      }
    }
  }

  private renderModels(models: OllamaModel[], connected: boolean): void {
    const list = this.root.querySelector<HTMLElement>("[data-model-list]");
    if (!list) return;
    const filtered = models.filter((model) => !model.name.toLowerCase().includes("embed")).slice(0, 3);
    if (filtered.length === 0) {
      list.innerHTML = `<div class="empty-line">${connected ? "لا توجد نماذج محلية مثبتة." : "Ollama غير متصل."}</div>`;
      return;
    }
    list.innerHTML = filtered
      .map(
        (model) => `
        <div class="model-row">
          <span class="model-name">${esc(modelLabel(model.name))}</span>
          <span class="model-dot ${connected ? "" : "offline"}"></span>
        </div>`,
      )
      .join("");
  }

  private updateControls(snapshot: Snapshot): void {
    const stop = this.root.querySelector<HTMLButtonElement>('[data-control="stop"]');
    const pause = this.root.querySelector<HTMLButtonElement>('[data-control="pause"]');
    const resume = this.root.querySelector<HTMLButtonElement>('[data-control="resume"]');
    const paused = snapshot.system.paused;
    const stopped = snapshot.system.stopped;
    if (stop) stop.disabled = stopped;
    if (pause) pause.disabled = paused || stopped;
    if (resume) resume.disabled = !paused && !stopped;
  }

  updateNav(tab: PageTab): void {
    this.activePage = tab;
    this.root.querySelectorAll<HTMLElement>('[data-action="nav"]').forEach((item) => {
      item.classList.toggle("active", item.dataset.tab === tab);
    });
  }

  openPage(tab: PageTab): void {
    this.updateNav(tab);
    if (tab === "office") {
      this.closeModal();
      return;
    }
    if (!this.state) return;
    if (tab === "employees") void this.openEmployees();
    else if (tab === "dashboard") this.openDashboard();
    else if (tab === "planning") void this.openPlanning();
    else if (tab === "workflows") void this.openWorkflows();
    else if (tab === "memory") void this.openMemory();
    else if (tab === "reports") void this.openReports();
    else if (tab === "meetings") void this.openMeetings();
    else if (tab === "showcase") void this.openShowcase();
    else if (tab === "audit") void this.openAudit();
    else void this.openSettings();
  }

  private async openEmployees(): Promise<void> {
    let employees: Employee[];
    try {
      employees = await api.employees(true);
    } catch {
      employees = this.state?.employees ?? [];
    }
    const renderRow = (employee: Employee) => `
      <div class="employee-row ${employee.archived ? "archived" : ""}">
        <div class="employee-row-main">
          <div class="agent-avatar">${esc(initials(employee.name))}</div>
          <div class="employee-row-copy">
            <div class="employee-row-name">${esc(employee.name)}${employee.is_manager ? ` <span class="pill blue">مدير</span>` : ""}</div>
            <div class="employee-row-meta">${esc(employee.title)} · ${esc(employee.department || "بدون قسم")}</div>
          </div>
          ${employee.archived ? `<span class="pill red">مؤرشف</span>` : this.employeePill(employee)}
        </div>
        <div class="employee-row-actions">
          ${
            employee.archived
              ? `<button class="btn btn-ghost" data-action="employee-restore" data-id="${esc(employee.id)}">${icons.refresh}<span>استعادة</span></button>`
              : `<button class="btn btn-ghost" data-action="employee-open" data-id="${esc(employee.id)}">تفاصيل</button>
                 <button class="btn btn-ghost" data-action="employee-edit" data-id="${esc(employee.id)}">${icons.navGear}<span>تعديل</span></button>`
          }
        </div>
      </div>`;
    const activeRows = employees.filter((employee) => !employee.archived).map(renderRow).join("");
    const archivedRows = employees.filter((employee) => employee.archived).map(renderRow).join("");
    this.openModal(
      `<section class="dialog wide" data-page="employees">
        <div class="dialog-head">
          <div class="dialog-head-copy">
            <h2 class="dialog-title">إدارة الموظفين</h2>
            <div class="dialog-sub">${employees.filter((employee) => !employee.archived).length} موظفاً نشطاً · ${employees.filter((employee) => employee.archived).length} مؤرشفاً</div>
          </div>
          <button class="icon-btn" data-action="close-modal">${icons.close}</button>
        </div>
        <div class="dialog-body">
          <div class="dialog-foot" style="justify-content:flex-start">
            <button class="btn btn-primary" data-action="hire-open">${icons.plus}<span>إضافة موظف جديد</span></button>
          </div>
          <h3 class="section-title">الفريق النشط</h3>
          <div class="employee-list">${activeRows || `<div class="empty-line">لا يوجد موظفون نشطون.</div>`}</div>
          ${
            archivedRows
              ? `<h3 class="section-title" style="margin-top:22px">الأرشيف</h3><div class="employee-list">${archivedRows}</div>`
              : ""
          }
        </div>
      </section>`,
    );
  }

  private async restoreEmployee(id: string): Promise<void> {
    try {
      await api.restoreEmployee(id);
      this.toast("تمت استعادة الموظف إلى العمل", "success");
      await this.callbacks.onChanged();
      await this.openEmployees();
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر استعادة الموظف", "error");
    }
  }

  private async openEmployeeEdit(id: string, options: { keepScroll?: boolean } = {}): Promise<void> {
    this.openModal(
      `<section class="dialog wide" data-page="employee-edit">
        <div class="dialog-head">
          <div class="dialog-head-copy">
            <h2 class="dialog-title">تعديل الموظف</h2>
            <div class="dialog-sub">جارٍ تحميل البيانات والصلاحيات والمهارات…</div>
          </div>
          <button class="icon-btn" data-action="close-modal">${icons.close}</button>
        </div>
        <div class="dialog-body"><div class="empty-line">جارٍ التحميل…</div></div>
      </section>`,
    );
    try {
      const [detail, tools, skills] = await Promise.all([
        api.employee(id),
        api.tools(),
        api.skills(),
      ]);
      if (!this.modal) return;
      const assigned = new Set(
        detail.effective_tools.length > 0
          ? detail.effective_tools
          : detail.permissions.map((permission) => permission.tool_name),
      );
      const permissionRows = tools
        .map(
          (tool) => `
          <label class="permission-row">
            <input type="checkbox" name="permission" value="${esc(tool.name)}" ${assigned.has(tool.name) ? "checked" : ""} />
            <span class="permission-copy"><code>${esc(tool.name)}</code><span>${esc(tool.description)}</span></span>
          </label>`,
        )
        .join("");
      const assignedSkills = detail.skills
        .map(
          (skill) => `
          <span class="skill-chip">
            <span>${esc(skill.name)}</span>
            <button class="chip-x" data-action="skill-detach" data-id="${esc(detail.id)}" data-skill="${esc(skill.id)}" title="إزالة المهارة">${icons.close}</button>
          </span>`,
        )
        .join("");
      const assignedIds = new Set(detail.skills.map((skill) => skill.id));
      const availableSkills = skills.filter((skill) => !assignedIds.has(skill.id));
      const skillOptions = availableSkills
        .map((skill) => `<option value="${esc(skill.id)}">${esc(skill.name)}</option>`)
        .join("");
      const officeType = detail.office_type === "private" ? "private" : "shared";
      this.modal.innerHTML = `
        <section class="dialog wide" data-page="employee-edit">
          <div class="dialog-head">
            <div class="dialog-head-copy">
              <div class="task-detail-head">
                <h2 class="dialog-title">تعديل ${esc(detail.name)}</h2>
                ${detail.archived ? `<span class="pill red">مؤرشف</span>` : `<span class="pill green">${esc(statusLabel(detail.status))}</span>`}
              </div>
              <div class="dialog-sub">${esc(detail.title_en)} · ${esc(modelLabel(detail.model))}</div>
            </div>
            <button class="icon-btn" data-action="close-modal">${icons.close}</button>
          </div>
          <div class="dialog-body">
            <form id="employee-edit-form" data-id="${esc(detail.id)}">
              <div class="form-grid">
                <div class="field"><label>الاسم بالعربية</label><input name="name" value="${esc(detail.name)}" required /></div>
                <div class="field"><label>الاسم بالإنجليزية</label><input name="name_en" value="${esc(detail.name_en)}" /></div>
                <div class="field"><label>المسمى الوظيفي</label><input name="title" value="${esc(detail.title)}" required /></div>
                <div class="field"><label>المسمى بالإنجليزية</label><input name="title_en" value="${esc(detail.title_en)}" /></div>
                <div class="field"><label>القسم</label><input name="department" value="${esc(detail.department ?? "")}" /></div>
                <div class="field"><label>نوع المكتب</label><select name="office_type"><option value="shared" ${officeType === "shared" ? "selected" : ""}>مكتب مشترك</option><option value="private" ${officeType === "private" ? "selected" : ""}>مكتب منفصل</option></select></div>
              </div>
              <div class="field"><label>الوصف</label><textarea name="description" rows="3">${esc(detail.description ?? "")}</textarea></div>
              <label class="toggle-row"><span>مدير (يستطيع إسناد المهام)</span><input type="checkbox" name="is_manager" ${detail.is_manager ? "checked" : ""} /></label>
              <div class="dialog-foot" style="justify-content:flex-start;padding:14px 0 0">
                <button class="btn btn-primary" type="submit">حفظ بيانات الموظف</button>
              </div>
            </form>
            <h3 class="section-title" style="margin-top:24px">الصلاحيات والأدوات</h3>
            <div class="permission-grid">${permissionRows || `<div class="empty-line">لا توجد أدوات متاحة.</div>`}</div>
            <div class="dialog-foot" style="justify-content:flex-start;padding:14px 0 0">
              <button class="btn btn-primary" data-action="permissions-save" data-id="${esc(detail.id)}">${icons.shield}<span>حفظ الصلاحيات</span></button>
            </div>
            <h3 class="section-title" style="margin-top:24px">المهارات المرتبطة</h3>
            <div class="skill-chip-list" data-skills-list>${assignedSkills || `<span class="empty-line">لا توجد مهارات مرتبطة.</span>`}</div>
            <div class="skill-attach-row">
              <select data-skill-select>${skillOptions || `<option value="">لا توجد مهارات متاحة</option>`}</select>
              <button class="btn btn-ghost" data-action="skill-attach" data-id="${esc(detail.id)}">${icons.plus}<span>إضافة مهارة</span></button>
            </div>
          </div>
          <div class="dialog-foot">
            <button class="btn btn-ghost" data-action="close-modal">إغلاق</button>
          </div>
        </section>`;
      if (options.keepScroll) this.modal.scrollTop = 0;
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر تحميل بيانات الموظف", "error");
      this.closeModal();
    }
  }

  private async submitEmployeeEdit(form: HTMLFormElement): Promise<void> {
    const id = form.dataset.id;
    if (!id) return;
    const data = new FormData(form);
    const submit = form.querySelector<HTMLButtonElement>("button[type=submit]");
    if (submit) submit.disabled = true;
    try {
      await api.updateEmployee(id, {
        name: String(data.get("name") ?? "").trim(),
        name_en: String(data.get("name_en") ?? "").trim(),
        title: String(data.get("title") ?? "").trim(),
        title_en: String(data.get("title_en") ?? "").trim(),
        department: String(data.get("department") ?? "").trim(),
        description: String(data.get("description") ?? ""),
        office_type: String(data.get("office_type") ?? "shared"),
        is_manager: data.get("is_manager") === "on",
      });
      this.toast("تم تحديث بيانات الموظف", "success");
      await this.callbacks.onChanged();
      await this.openEmployeeEdit(id);
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر تحديث الموظف", "error");
      if (submit) submit.disabled = false;
    }
  }

  private async savePermissions(id: string): Promise<void> {
    const boxes = Array.from(
      this.modal?.querySelectorAll<HTMLInputElement>('input[name="permission"]:checked') ?? [],
    );
    const tools = boxes.map((box) => box.value);
    try {
      const result = await api.setPermissions(id, tools);
      const ignored = result.ignored.length > 0 ? ` · تم تجاهل ${result.ignored.length} أداة غير معروفة` : "";
      this.toast(`حُفظت ${result.tools.length} صلاحية${ignored}`, "success");
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر حفظ الصلاحيات", "error");
    }
  }

  private async refreshEmployeeSkills(id: string): Promise<void> {
    try {
      const [detail, skills] = await Promise.all([api.employee(id), api.skills()]);
      const list = this.modal?.querySelector<HTMLElement>("[data-skills-list]");
      const select = this.modal?.querySelector<HTMLSelectElement>("[data-skill-select]");
      if (list) {
        list.innerHTML = detail.skills
          .map(
            (skill) => `
            <span class="skill-chip">
              <span>${esc(skill.name)}</span>
              <button class="chip-x" data-action="skill-detach" data-id="${esc(id)}" data-skill="${esc(skill.id)}" title="إزالة المهارة">${icons.close}</button>
            </span>`,
          )
          .join("") || `<span class="empty-line">لا توجد مهارات مرتبطة.</span>`;
      }
      if (select) {
        const assigned = new Set(detail.skills.map((skill) => skill.id));
        const available = skills.filter((skill) => !assigned.has(skill.id));
        select.innerHTML = available
          .map((skill) => `<option value="${esc(skill.id)}">${esc(skill.name)}</option>`)
          .join("") || `<option value="">لا توجد مهارات متاحة</option>`;
      }
    } catch {
      /* keep the current view */
    }
  }

  private async attachSkill(id: string, skillId: string): Promise<void> {
    try {
      await api.attachSkill(id, skillId);
      this.toast("أُضيفت المهارة إلى الموظف", "success");
      await this.refreshEmployeeSkills(id);
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر إضافة المهارة", "error");
    }
  }

  private async detachSkill(id: string, skillId: string): Promise<void> {
    try {
      await api.detachSkill(id, skillId);
      this.toast("أُزيلت المهارة عن الموظف", "info");
      await this.refreshEmployeeSkills(id);
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر إزالة المهارة", "error");
    }
  }

  private openHireEmployee(): void {
    const models = this.state?.system.models ?? [];
    this.openModal(`<section class="dialog" data-page="hire"><div class="dialog-head"><div class="dialog-head-copy"><h2 class="dialog-title">تعيين موظف جديد</h2><div class="dialog-sub">سيتم تجهيز الوكيل والمكتب تلقائيًا</div></div><button class="icon-btn" data-action="close-modal">${icons.close}</button></div><form id="hire-form" class="dialog-body"><div class="field"><label>اسم الموظف</label><input name="name" required placeholder="أحمد" /></div><div class="field"><label>الاسم بالإنجليزية</label><input name="name_en" placeholder="Ahmed" /></div><div class="field"><label>المسمى الوظيفي</label><input name="job_title" required placeholder="محلل بيانات" /></div><div class="field"><label>القسم</label><input name="department" required placeholder="Data & Analytics" /></div><div class="field"><label>نوع الدور</label><select name="role"><option value="employee">موظف</option><option value="manager">مدير</option></select></div><div class="field"><label>المكتب</label><select name="office_type"><option value="shared">مكتب مشترك</option><option value="private">مكتب منفصل</option></select></div><div class="field"><label>نموذج Ollama</label><select name="model" required>${models.map((model) => `<option value="${esc(model.name)}">${esc(model.name)}</option>`).join("")}</select></div><div class="field"><label>المهارة بصيغة Markdown</label><textarea name="skill" rows="6" placeholder="---\nname: data-analysis\ndescription: Data analysis\n---\n# Responsibilities"></textarea></div><div class="dialog-foot"><button class="btn btn-primary" type="submit" id="hire-submit">تعيين الموظف</button><button class="btn btn-ghost" type="button" data-action="close-modal">إلغاء</button></div></form></section>`);
    this.overlay.querySelector<HTMLFormElement>("#hire-form")?.addEventListener("submit", (event) => { event.preventDefault(); void this.submitHire(event.currentTarget as HTMLFormElement); });
    if (models.length === 0) {
      void api.models().then((result) => {
        const select = this.overlay.querySelector<HTMLSelectElement>('#hire-form select[name="model"]');
        if (select) select.innerHTML = result.models.map((model) => `<option value="${esc(model.name)}">${esc(modelLabel(model.name))}</option>`).join("");
      }).catch(() => undefined);
    }
  }

  private async submitHire(form: HTMLFormElement): Promise<void> {
    const data = new FormData(form);
    const content = String(data.get("skill") ?? "").trim();
    const role = String(data.get("role") ?? "employee");
    const payload = { name: String(data.get("name") ?? "").trim(), name_en: String(data.get("name_en") ?? "").trim(), job_title: String(data.get("job_title") ?? "").trim(), department: String(data.get("department") ?? "").trim(), model: String(data.get("model") ?? ""), avatar_key: role === "manager" ? "businessman" : "businesswoman", is_manager: role === "manager", office_type: String(data.get("office_type") ?? "shared"), permissions: ["read_workspace_file"], skills: content ? [{ filename: "employee-skill.md", content }] : [] };
    const submit = form.querySelector<HTMLButtonElement>("#hire-submit");
    if (submit) submit.disabled = true;
    try { const employee = await api.hireEmployee(payload); this.toast(`تم تجهيز ${employee.name} ومكتبه ثلاثي الأبعاد`, "success", 6000); this.closeModal(); await this.callbacks.onChanged(); } catch (error) { this.toast(error instanceof Error ? error.message : "تعذر تعيين الموظف", "error", 7000); if (submit) submit.disabled = false; }
  }

  private openDashboard(): void {
    const state = this.state;
    if (!state) return;
    const agents = state.employees
      .map(
        (employee) => `
        <button class="agent-card" data-action="employee-open" data-id="${esc(employee.id)}">
          <div class="agent-avatar">${esc(initials(employee.name))}</div>
          <div class="agent-card-copy">
            <div class="agent-card-name">${esc(employee.name)}</div>
            <div class="agent-card-sub">${esc(employee.title_en)} · ${esc(modelLabel(employee.model))}</div>
          </div>
          ${this.employeePill(employee)}
        </button>`,
      )
      .join("");

    const taskRows = state.tasks
      .slice(0, 10)
      .map(
        (task) => `
        <tr data-action="task-open" data-id="${esc(task.id)}" style="cursor:pointer">
          <td>${esc(task.title)}</td>
          <td>${esc(this.employeeName(task.assigned_to))}</td>
          <td>${taskPill(task.status)}</td>
          <td>${formatTime(task.created_at)}</td>
        </tr>`,
      )
      .join("");

    this.openModal(
      `<section class="dialog wide">
        <div class="dialog-head">
          <div class="dialog-head-copy">
            <h2 class="dialog-title">لوحة التحكم</h2>
            <div class="dialog-sub">نظرة حية على الفريق المحلي والمهام المسجلة</div>
          </div>
          <button class="icon-btn" data-action="close-modal" aria-label="إغلاق">${icons.close}</button>
        </div>
        <div class="dialog-body">
          <div class="page-grid">
            <div class="metric-card"><div class="metric-label">إجمالي الموظفين</div><div class="metric-value">${state.stats.total_employees}</div></div>
            <div class="metric-card"><div class="metric-label">الموظفون يعملون</div><div class="metric-value green">${state.stats.working_employees}</div></div>
            <div class="metric-card"><div class="metric-label">المهام النشطة</div><div class="metric-value amber">${state.stats.active_tasks}</div></div>
            <div class="metric-card"><div class="metric-label">المهام المكتملة</div><div class="metric-value green">${state.stats.completed_tasks}</div></div>
          </div>
          <h3 class="section-title">الفريق</h3>
          <div class="agent-grid">${agents}</div>
          <h3 class="section-title" style="margin-top:22px">أحدث المهام</h3>
          <table class="table">
            <thead><tr><th>المهمة</th><th>الموظف</th><th>الحالة</th><th>الوقت</th></tr></thead>
            <tbody>${taskRows || `<tr><td colspan="4" class="empty-line">لا توجد مهام بعد.</td></tr>`}</tbody>
          </table>
        </div>
        <div class="dialog-foot">
          <button class="btn btn-primary" data-action="mission-open">${icons.plus}<span>توجيه جديد</span></button>
          <button class="btn btn-ghost" data-action="close-modal">إغلاق</button>
        </div>
      </section>`,
    );
  }

  private async openPlanning(): Promise<void> {
    this.openModal(
      `<section class="dialog wide">
        <div class="dialog-head">
          <div class="dialog-head-copy">
            <h2 class="dialog-title">التخطيط والاعتماديات والجدولة</h2>
            <div class="dialog-sub">جارٍ تحميل شبكة المهام الحقيقية من قاعدة البيانات المحلية…</div>
          </div>
          <button class="icon-btn" data-action="close-modal">${icons.close}</button>
        </div>
        <div class="dialog-body"><div class="empty-line">جارٍ التحميل…</div></div>
      </section>`,
    );
    try {
      const graph: PlanningGraph = await api.planningGraph(300);
      if (!this.modal) return;
      const titleById = new Map(graph.tasks.map((task) => [task.id, task.title]));
      const openTasks = graph.tasks.filter(
        (task) => !["completed", "cancelled", "failed"].includes(task.status),
      );
      const taskOptions = openTasks
        .map(
          (task) =>
            `<option value="${esc(task.id)}">${esc(task.title)} · ${esc(task.status)}</option>`,
        )
        .join("");
      const waitingRows = graph.waiting.length
        ? graph.waiting
            .map(
              (task) => `
          <tr data-action="task-open" data-id="${esc(task.id)}" style="cursor:pointer">
            <td>${esc(task.title)}</td>
            <td>${esc(this.employeeName(task.assigned_to))}</td>
            <td>${taskPill(task.status)}</td>
            <td>${task.scheduled_at ? formatDateTime(task.scheduled_at) : "—"}</td>
          </tr>`,
            )
            .join("")
        : `<tr><td colspan="4" class="empty-line">لا توجد مهام معطلة أو مجدولة حالياً.</td></tr>`;
      const dependencyRows = graph.dependencies.length
        ? graph.dependencies
            .slice(0, 80)
            .map(
              (edge) => `
          <tr>
            <td>${esc(titleById.get(edge.task_id) ?? edge.task_id)}</td>
            <td>${esc(titleById.get(edge.depends_on_task_id) ?? edge.depends_on_task_id)}</td>
            <td><button class="btn btn-ghost" data-action="planning-remove-dependency" data-task="${esc(edge.task_id)}" data-dep="${esc(edge.depends_on_task_id)}">إزالة</button></td>
          </tr>`,
            )
            .join("")
        : `<tr><td colspan="3" class="empty-line">لا توجد اعتماديات مسجلة بعد.</td></tr>`;
      this.modal.innerHTML = `
        <section class="dialog wide">
          <div class="dialog-head">
            <div class="dialog-head-copy">
              <h2 class="dialog-title">التخطيط والاعتماديات والجدولة</h2>
              <div class="dialog-sub">${graph.tasks.length} مهمة · ${graph.dependencies.length} اعتمادية · ${graph.waiting.length} مهمة بانتظار شرط حقيقي</div>
            </div>
            <button class="icon-btn" data-action="close-modal">${icons.close}</button>
          </div>
          <div class="dialog-body">
            <h3 class="section-title">ربط اعتمادية بين مهمتين</h3>
            <form id="planning-dependency-form" class="filter-bar">
              <label class="filter-field"><span>المهمة التابعة</span><select name="task_id">${taskOptions || `<option value="">لا توجد مهام مفتوحة</option>`}</select></label>
              <label class="filter-field"><span>تعتمد على</span><select name="depends_on_task_id">${taskOptions || `<option value="">لا توجد مهام مفتوحة</option>`}</select></label>
              <button class="btn btn-primary" type="submit">${icons.plus}<span>إضافة اعتمادية</span></button>
            </form>
            <h3 class="section-title" style="margin-top:18px">جدولة مهمة</h3>
            <form id="planning-schedule-form" class="filter-bar">
              <label class="filter-field"><span>المهمة</span><select name="task_id">${taskOptions || `<option value="">لا توجد مهام مفتوحة</option>`}</select></label>
              <label class="filter-field"><span>موعد التنفيذ (اختياري للإزالة)</span><input type="datetime-local" name="scheduled_at" /></label>
              <button class="btn btn-primary" type="submit">${icons.clock}<span>تطبيق الجدولة</span></button>
            </form>
            <h3 class="section-title" style="margin-top:22px">مهام معطلة أو مجدولة</h3>
            <table class="table">
              <thead><tr><th>المهمة</th><th>الموظف</th><th>الحالة</th><th>الموعد</th></tr></thead>
              <tbody>${waitingRows}</tbody>
            </table>
            <h3 class="section-title" style="margin-top:22px">شبكة الاعتماديات</h3>
            <table class="table">
              <thead><tr><th>المهمة</th><th>تعتمد على</th><th></th></tr></thead>
              <tbody>${dependencyRows}</tbody>
            </table>
          </div>
          <div class="dialog-foot"><button class="btn btn-ghost" data-action="close-modal">إغلاق</button></div>
        </section>`;
    } catch (error) {
      if (!this.modal) return;
      this.modal.innerHTML = `<section class="dialog wide"><div class="dialog-head"><div class="dialog-head-copy"><h2 class="dialog-title">التخطيط والجدولة</h2></div><button class="icon-btn" data-action="close-modal">${icons.close}</button></div><div class="dialog-body"><div class="empty-line">${esc(error instanceof Error ? error.message : "تعذر تحميل التخطيط")}</div></div></section>`;
    }
  }

  private async submitTaskSchedule(form: HTMLFormElement): Promise<void> {
    const data = new FormData(form);
    const taskId = String(data.get("task_id") ?? "");
    const raw = String(data.get("scheduled_at") ?? "");
    if (!taskId) return;
    try {
      const iso = raw ? new Date(raw).toISOString() : null;
      const result = await api.scheduleTask(taskId, iso);
      this.toast(`حالة المهمة الآن: ${result.status}`, "success");
      await this.callbacks.onChanged();
      await this.openPlanning();
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر جدولة المهمة", "error");
    }
  }

  private async submitTaskDependency(form: HTMLFormElement): Promise<void> {
    const data = new FormData(form);
    const taskId = String(data.get("task_id") ?? "");
    const dependencyId = String(data.get("depends_on_task_id") ?? "");
    if (!taskId || !dependencyId) return;
    try {
      await api.addTaskDependency(taskId, dependencyId);
      this.toast("أُضيفت الاعتمادية الحقيقية", "success");
      await this.callbacks.onChanged();
      await this.openPlanning();
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر إضافة الاعتمادية", "error");
    }
  }

  private async removeTaskDependency(taskId: string, dependencyId: string): Promise<void> {
    try {
      await api.removeTaskDependency(taskId, dependencyId);
      this.toast("أُزيلت الاعتمادية", "success");
      await this.callbacks.onChanged();
      await this.openPlanning();
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر إزالة الاعتمادية", "error");
    }
  }

  private async openWorkflows(): Promise<void> {
    this.openModal(
      `<section class="dialog wide">
        <div class="dialog-head">
          <div class="dialog-head-copy">
            <h2 class="dialog-title">سير العمل</h2>
            <div class="dialog-sub">جارٍ تحميل القوالب والتشغيلات من قاعدة البيانات المحلية…</div>
          </div>
          <button class="icon-btn" data-action="close-modal">${icons.close}</button>
        </div>
        <div class="dialog-body"><div class="empty-line">جارٍ التحميل…</div></div>
      </section>`,
    );
    try {
      const [templates, workflows, runs] = await Promise.all([
        api.workflowTemplates(),
        api.workflows(),
        api.workflowRuns({ limit: 30 }),
      ]);
      if (!this.modal) return;
      const statusLabel: Record<string, string> = {
        pending: "بالانتظار",
        running: "قيد التشغيل",
        completed: "مكتمل",
        failed: "فاشل",
        cancelled: "ملغى",
      };
      const templateCards = templates
        .map(
          (template: WorkflowTemplate) => `
          <div class="metric-card">
            <div class="metric-label">${esc(template.name)}</div>
            <div class="metric-value">${template.steps.length} خطوات</div>
            <div class="muted">${esc(template.description)}</div>
            <button class="btn btn-primary" data-action="workflow-start-template" data-key="${esc(template.key)}">${icons.play}<span>تشغيل</span></button>
          </div>`,
        )
        .join("");
      const workflowRows = workflows.length
        ? workflows
            .map(
              (workflow: Workflow) => `
          <tr>
            <td>${esc(workflow.name)}</td>
            <td>${esc(workflow.template_key)}</td>
            <td>${workflow.steps.length}</td>
            <td><button class="btn btn-ghost" data-action="workflow-start" data-id="${esc(workflow.id)}">تشغيل</button></td>
          </tr>`,
            )
            .join("")
        : `<tr><td colspan="4" class="empty-line">لا توجد تعريفات سير عمل بعد. شغّل قالباً لإنشائه تلقائياً.</td></tr>`;
      const runRows = runs.length
        ? runs
            .map(
              (run: WorkflowRun) => `
          <tr>
            <td>${esc(run.workflow_name)}</td>
            <td><span class="pill ${run.status === "completed" ? "green" : run.status === "failed" ? "red" : "blue"}">${esc(statusLabel[run.status] ?? run.status)}</span></td>
            <td>${formatDateTime(run.created_at)}</td>
            <td>
              <button class="btn btn-ghost" data-action="workflow-run-open" data-id="${esc(run.id)}">تفاصيل</button>
              ${run.status === "running" || run.status === "pending" ? `<button class="btn btn-ghost" data-action="workflow-cancel" data-id="${esc(run.id)}">إلغاء</button>` : ""}
            </td>
          </tr>`,
            )
            .join("")
        : `<tr><td colspan="4" class="empty-line">لا توجد تشغيلات بعد.</td></tr>`;
      this.modal.innerHTML = `
        <section class="dialog wide">
          <div class="dialog-head">
            <div class="dialog-head-copy">
              <h2 class="dialog-title">سير العمل</h2>
              <div class="dialog-sub">${templates.length} قالب · ${workflows.length} تعريف · ${runs.length} تشغيل مسجل</div>
            </div>
            <button class="icon-btn" data-action="close-modal">${icons.close}</button>
          </div>
          <div class="dialog-body">
            <h3 class="section-title">القوالب الجاهزة</h3>
            <div class="page-grid">${templateCards}</div>
            <h3 class="section-title" style="margin-top:22px">تعريفات سير العمل</h3>
            <table class="table">
              <thead><tr><th>الاسم</th><th>القالب</th><th>الخطوات</th><th></th></tr></thead>
              <tbody>${workflowRows}</tbody>
            </table>
            <h3 class="section-title" style="margin-top:22px">أحدث التشغيلات</h3>
            <table class="table">
              <thead><tr><th>سير العمل</th><th>الحالة</th><th>أُنشئ</th><th></th></tr></thead>
              <tbody>${runRows}</tbody>
            </table>
          </div>
          <div class="dialog-foot"><button class="btn btn-ghost" data-action="close-modal">إغلاق</button></div>
        </section>`;
    } catch (error) {
      if (!this.modal) return;
      this.modal.innerHTML = `<section class="dialog wide"><div class="dialog-head"><div class="dialog-head-copy"><h2 class="dialog-title">سير العمل</h2></div><button class="icon-btn" data-action="close-modal">${icons.close}</button></div><div class="dialog-body"><div class="empty-line">${esc(error instanceof Error ? error.message : "تعذر تحميل سير العمل")}</div></div></section>`;
    }
  }

  private async startTemplateWorkflow(key: string): Promise<void> {
    try {
      const run = await api.startTemplateRun(key, { context: `تشغيل من لوحة سير العمل: ${key}` });
      this.toast("بدأ سير العمل بمهام حقيقية", "success");
      await this.callbacks.onChanged();
      await this.openWorkflowRun(run.id);
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر بدء سير العمل", "error");
    }
  }

  private async startWorkflow(id: string): Promise<void> {
    try {
      const run = await api.startWorkflowRun(id, { context: "تشغيل يدوي من المدير التنفيذي" });
      this.toast("بدأ سير العمل", "success");
      await this.callbacks.onChanged();
      await this.openWorkflowRun(run.id);
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر بدء سير العمل", "error");
    }
  }

  private async openWorkflowRun(id: string): Promise<void> {
    try {
      const run = await api.workflowRun(id);
      const statusLabel: Record<string, string> = {
        pending: "بالانتظار",
        running: "قيد التشغيل",
        completed: "مكتمل",
        failed: "فاشل",
        cancelled: "ملغى",
        skipped: "تم تخطيها",
      };
      const steps = (run.steps ?? [])
        .map(
          (step) => `
        <tr>
          <td>${esc(step.title)}<div class="muted">${esc(step.step_key)}${step.depends_on.length ? ` · يعتمد على: ${esc(step.depends_on.join(", "))}` : ""}</div></td>
          <td>${esc(step.employee_name || step.employee_id || "—")}</td>
          <td>${esc(step.task_title || "—")}</td>
          <td>${taskPill(step.task_status || "queued")}</td>
          <td><span class="pill ${step.status === "completed" ? "green" : step.status === "failed" ? "red" : "blue"}">${esc(statusLabel[step.status] ?? step.status)}</span></td>
          <td>${step.error ? esc(step.error.slice(0, 160)) : "—"}</td>
        </tr>`,
        )
        .join("");
      this.openModal(
        `<section class="dialog wide">
          <div class="dialog-head">
            <div class="dialog-head-copy">
              <h2 class="dialog-title">تشغيل: ${esc(run.workflow_name)}</h2>
              <div class="dialog-sub">${esc(statusLabel[run.status] ?? run.status)} · ${formatDateTime(run.created_at)}</div>
            </div>
            <button class="icon-btn" data-action="close-modal">${icons.close}</button>
          </div>
          <div class="dialog-body">
            ${run.context ? `<div class="muted">${esc(run.context)}</div>` : ""}
            ${run.error ? `<div class="empty-line">${esc(run.error)}</div>` : ""}
            <table class="table">
              <thead><tr><th>الخطوة</th><th>الموظف</th><th>المهمة</th><th>حالة المهمة</th><th>حالة الخطوة</th><th>ملاحظات</th></tr></thead>
              <tbody>${steps || `<tr><td colspan="6" class="empty-line">لا توجد خطوات مسجلة.</td></tr>`}</tbody>
            </table>
          </div>
          <div class="dialog-foot">
            ${run.status === "running" || run.status === "pending" ? `<button class="btn btn-ghost" data-action="workflow-cancel" data-id="${esc(run.id)}">إلغاء التشغيل</button>` : ""}
            <button class="btn btn-ghost" data-action="close-modal">إغلاق</button>
          </div>
        </section>`,
      );
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر تحميل التشغيل", "error");
    }
  }

  private async cancelWorkflowRun(id: string): Promise<void> {
    const confirmed = await this.confirmAction(
      "إلغاء تشغيل سير العمل",
      "سيتم إلغاء المهام التي لم تبدأ والمهام قيد الانتظار ضمن هذا التشغيل. المهام المكتملة تبقى محفوظة كأدلة.",
      "إلغاء التشغيل",
      "danger",
    );
    if (!confirmed) return;
    try {
      await api.cancelWorkflowRun(id, "إلغاء من لوحة التحكم");
      this.toast("أُلغي تشغيل سير العمل", "success");
      await this.callbacks.onChanged();
      await this.openWorkflowRun(id);
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر إلغاء التشغيل", "error");
    }
  }

  private async openMemory(query = ""): Promise<void> {
    this.openModal(
      `<section class="dialog wide">
        <div class="dialog-head">
          <div class="dialog-head-copy">
            <h2 class="dialog-title">الذاكرة طويلة المدى</h2>
            <div class="dialog-sub">جارٍ تحميل الذكريات والبحث المحلي…</div>
          </div>
          <button class="icon-btn" data-action="close-modal">${icons.close}</button>
        </div>
        <div class="dialog-body"><div class="empty-line">جارٍ التحميل…</div></div>
      </section>`,
    );
    try {
      const [stats, result] = await Promise.all([
        api.memoryStats(),
        api.memory({ query, limit: 40 }),
      ]);
      if (!this.modal) return;
      const statsBlock: MemoryStats = stats;
      const employeeOptions = (this.state?.employees ?? [])
        .map((employee) => `<option value="${esc(employee.id)}">${esc(employee.name)}</option>`)
        .join("");
      const kindLabel: Record<string, string> = {
        task_result: "نتيجة مهمة",
        task_failure: "تعثر مهمة",
        meeting: "اجتماع",
        note: "ملاحظة",
        decision: "قرار",
        fact: "حقيقة",
        preference: "تفضيل",
      };
      const entries = result.entries
        .map(
          (entry: MemoryEntry) => `
        <div class="employee-row">
          <div class="employee-row-main">
            <div class="employee-row-copy">
              <div class="employee-row-name">${esc(entry.title)} <span class="pill blue">${esc(kindLabel[entry.kind] ?? entry.kind)}</span></div>
              <div class="employee-row-meta">${esc(entry.content.slice(0, 280))}</div>
              <div class="employee-row-meta">${formatDateTime(entry.created_at)}${entry.employee_id ? ` · ${esc(this.employeeName(entry.employee_id))}` : ""}${entry.has_embedding ? " · تضمين محلي" : " · بحث معجمي"}${entry.score !== undefined ? ` · تطابق ${entry.score}` : ""}</div>
            </div>
          </div>
          <div class="employee-row-actions">
            <button class="btn btn-ghost" data-action="memory-delete" data-id="${esc(entry.id)}">حذف</button>
          </div>
        </div>`,
        )
        .join("");
      this.modal.innerHTML = `
        <section class="dialog wide">
          <div class="dialog-head">
            <div class="dialog-head-copy">
              <h2 class="dialog-title">الذاكرة طويلة المدى / RAG</h2>
              <div class="dialog-sub">${statsBlock.total} ذكرى · ${statsBlock.embedded} بتضمين محلي · ${statsBlock.lexical_only} بحث معجمي${result.embedding_used ? " · تم استخدام التضمين" : ""}</div>
            </div>
            <button class="icon-btn" data-action="close-modal">${icons.close}</button>
          </div>
          <div class="dialog-body">
            <div class="page-grid">
              <div class="metric-card"><div class="metric-label">إجمالي الذكريات</div><div class="metric-value">${statsBlock.total}</div></div>
              <div class="metric-card"><div class="metric-label">بتضمين محلي</div><div class="metric-value green">${statsBlock.embedded}</div></div>
              <div class="metric-card"><div class="metric-label">بحث معجمي</div><div class="metric-value amber">${statsBlock.lexical_only}</div></div>
              <div class="metric-card"><div class="metric-label">النموذج</div><div class="metric-value">${esc(statsBlock.embedding_model || "غير متاح")}</div></div>
            </div>
            <form id="memory-search-form" class="filter-bar">
              <label class="filter-field" style="flex:1"><span>بحث دلالي/معجمي</span><input name="query" value="${esc(query)}" placeholder="ابحث في المهام والاجتماعات والقرارات…" /></label>
              <button class="btn btn-primary" type="submit">${icons.target}<span>بحث</span></button>
            </form>
            <h3 class="section-title" style="margin-top:20px">إضافة ذكرى يدوية</h3>
            <form id="memory-add-form" class="stack-form">
              <label class="filter-field"><span>العنوان</span><input name="title" required /></label>
              <label class="filter-field"><span>المحتوى</span><textarea name="content" rows="3" required></textarea></label>
              <div class="filter-bar">
                <label class="filter-field"><span>النوع</span><select name="kind"><option value="note">ملاحظة</option><option value="decision">قرار</option><option value="fact">حقيقة</option><option value="preference">تفضيل</option></select></label>
                <label class="filter-field"><span>الموظف (اختياري)</span><select name="employee_id"><option value="">عام</option>${employeeOptions}</select></label>
                <label class="filter-field"><span>وسوم (فاصلة)</span><input name="tags" placeholder="architecture, decision" /></label>
                <label class="filter-field"><span>الأهمية</span><input type="number" name="importance" min="0" max="1" step="0.05" value="0.5" /></label>
                <label class="permission-row"><input type="checkbox" name="embed" checked /><span class="permission-copy">استخدام التضمين المحلي إن توفر</span></label>
                <button class="btn btn-primary" type="submit">${icons.plus}<span>حفظ</span></button>
              </div>
            </form>
            <h3 class="section-title" style="margin-top:22px">الذكريات (${result.entries.length})</h3>
            <div class="employee-list">${entries || `<div class="empty-line">لا توجد ذكريات مطابقة بعد.</div>`}</div>
          </div>
          <div class="dialog-foot"><button class="btn btn-ghost" data-action="close-modal">إغلاق</button></div>
        </section>`;
    } catch (error) {
      if (!this.modal) return;
      this.modal.innerHTML = `<section class="dialog wide"><div class="dialog-head"><div class="dialog-head-copy"><h2 class="dialog-title">الذاكرة طويلة المدى</h2></div><button class="icon-btn" data-action="close-modal">${icons.close}</button></div><div class="dialog-body"><div class="empty-line">${esc(error instanceof Error ? error.message : "تعذر تحميل الذاكرة")}</div></div></section>`;
    }
  }

  private async submitMemory(form: HTMLFormElement): Promise<void> {
    const data = new FormData(form);
    const title = String(data.get("title") ?? "").trim();
    const content = String(data.get("content") ?? "").trim();
    if (!title || !content) return;
    const tags = String(data.get("tags") ?? "")
      .split(",")
      .map((tag) => tag.trim())
      .filter(Boolean);
    try {
      await api.addMemory({
        kind: String(data.get("kind") ?? "note"),
        title,
        content,
        employee_id: String(data.get("employee_id") ?? "") || null,
        tags,
        importance: Number(data.get("importance") ?? 0.5),
        embed: data.get("embed") === "on",
      });
      this.toast("حُفظت الذكرى في الذاكرة المحلية", "success");
      await this.callbacks.onChanged();
      await this.openMemory();
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر حفظ الذكرى", "error");
    }
  }

  private async deleteMemoryEntry(id: string): Promise<void> {
    try {
      await api.deleteMemory(id);
      this.toast("حُذفت الذكرى", "success");
      await this.callbacks.onChanged();
      await this.openMemory();
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر حذف الذكرى", "error");
    }
  }

  private async openReports(filters: { start?: string; end?: string; employee_id?: string } = {}): Promise<void> {
    this.openModal(
      `<section class="dialog wide">
        <div class="dialog-head">
          <div class="dialog-head-copy">
            <h2 class="dialog-title">التقارير</h2>
            <div class="dialog-sub">جارٍ تحميل تقرير الأداء الحقيقي من قاعدة البيانات المحلية</div>
          </div>
          <button class="icon-btn" data-action="close-modal">${icons.close}</button>
        </div>
        <div class="dialog-body"><div class="empty-line">جارٍ التحميل…</div></div>
      </section>`,
    );
    const employees = this.state?.employees ?? [];
    try {
      const report = await api.reports(filters);
      if (!this.modal) return;
      const employeeOptions = employees
        .map(
          (employee) =>
            `<option value="${esc(employee.id)}" ${filters.employee_id === employee.id ? "selected" : ""}>${esc(employee.name)}</option>`,
        )
        .join("");
      const rows = report.by_agent
        .map(
          (agent) => `
          <tr>
            <td>${esc(agent.name)}</td>
            <td><span class="pill green">${agent.completed}</span></td>
            <td><span class="pill red">${agent.failed}</span></td>
            <td>${esc(agent.latest?.title ?? "—")}</td>
          </tr>`,
        )
        .join("");
      const recent = report.recent
        .slice(0, 20)
        .map(
          (task) => `
          <tr data-action="task-open" data-id="${esc(task.id)}" style="cursor:pointer">
            <td>${esc(task.title)}</td>
            <td>${esc(this.employeeName(task.assigned_to))}</td>
            <td>${taskPill(task.status)}</td>
            <td>${formatDateTime(task.completed_at ?? task.created_at)}</td>
          </tr>`,
        )
        .join("");
      const artifacts = report.artifacts
        .map((artifact) => this.artifactRow(artifact))
        .join("");
      const csv = api.reportsCsvUrl(filters);
      if (!this.modal) return;
      this.modal.innerHTML = `
        <section class="dialog wide">
          <div class="dialog-head">
            <div class="dialog-head-copy">
              <h2 class="dialog-title">التقارير</h2>
              <div class="dialog-sub">آخر تحديث ${formatDateTime(report.generated_at)} · ${report.recent.length} مهمة ضمن النطاق</div>
            </div>
            <button class="icon-btn" data-action="close-modal">${icons.close}</button>
          </div>
          <div class="dialog-body">
            <form id="report-filter-form" class="filter-bar">
              <label class="filter-field"><span>من تاريخ</span><input type="date" name="start" value="${esc(filters.start ?? "")}" /></label>
              <label class="filter-field"><span>إلى تاريخ</span><input type="date" name="end" value="${esc(filters.end ?? "")}" /></label>
              <label class="filter-field"><span>الموظف</span><select name="employee_id"><option value="">كل الفريق</option>${employeeOptions}</select></label>
              <button class="btn btn-primary" type="submit">${icons.navChart}<span>تطبيق</span></button>
              <a class="btn btn-ghost" href="${esc(csv)}" download>${icons.clipboard}<span>CSV</span></a>
            </form>
            <div class="page-grid">
              <div class="metric-card"><div class="metric-label">المكتملة</div><div class="metric-value green">${report.totals.completed}</div></div>
              <div class="metric-card"><div class="metric-label">الفاشلة</div><div class="metric-value red">${report.totals.failed}</div></div>
              <div class="metric-card"><div class="metric-label">الموظفون</div><div class="metric-value">${report.by_agent.length}</div></div>
              <div class="metric-card"><div class="metric-label">نسبة النجاح</div><div class="metric-value">${report.totals.completed + report.totals.failed > 0 ? `${this.successRate(report)}%` : "—"}</div></div>
            </div>
            <h3 class="section-title">الأداء حسب الموظف</h3>
            <table class="table">
              <thead><tr><th>الموظف</th><th>مكتملة</th><th>فاشلة</th><th>آخر مهمة</th></tr></thead>
              <tbody>${rows || `<tr><td colspan="4" class="empty-line">لا توجد بيانات بعد.</td></tr>`}</tbody>
            </table>
            <h3 class="section-title" style="margin-top:22px">المهام الأخيرة</h3>
            <table class="table">
              <thead><tr><th>المهمة</th><th>الموظف</th><th>الحالة</th><th>التاريخ</th></tr></thead>
              <tbody>${recent || `<tr><td colspan="4" class="empty-line">لا توجد مهام منتهية بعد.</td></tr>`}</tbody>
            </table>
            <div class="detail-block"><h4>الملفات والمخرجات</h4>${artifacts ? `<div class="artifact-list">${artifacts}</div>` : `<p>لا توجد ملفات مرتبطة بالمهام المنتهية.</p>`}</div>
          </div>
          <div class="dialog-foot">
            <button class="btn btn-ghost" data-action="close-modal">إغلاق</button>
          </div>
        </section>`;
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر تحميل التقارير", "error");
      this.closeModal();
    }
  }

  private reportFilters(form: HTMLFormElement): { start?: string; end?: string; employee_id?: string } {
    const data = new FormData(form);
    const filters: { start?: string; end?: string; employee_id?: string } = {};
    const start = String(data.get("start") ?? "").trim();
    const end = String(data.get("end") ?? "").trim();
    const employeeId = String(data.get("employee_id") ?? "").trim();
    if (start) filters.start = start;
    if (end) filters.end = end;
    if (employeeId) filters.employee_id = employeeId;
    return filters;
  }

  private artifactRow(artifact: Artifact): string {
    const previewable = PREVIEWABLE_FILE.test(artifact.name);
    return `<div class="artifact-row">
      <span class="artifact-name">${esc(artifact.name)}</span>
      <span class="artifact-meta">${esc(this.formatBytes(artifact.size))}${artifact.task_title ? ` · ${esc(artifact.task_title)}` : ""}</span>
      ${previewable ? `<button class="btn btn-ghost" data-action="artifact-preview" data-url="${esc(artifact.url)}" data-name="${esc(artifact.name)}">معاينة</button>` : ""}
      <a class="btn btn-ghost" href="${esc(artifact.url)}" download>تنزيل</a>
    </div>`;
  }

  private formatBytes(size: number): string {
    if (!Number.isFinite(size) || size <= 0) return "0 B";
    if (size < 1024) return `${size} B`;
    if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
    return `${(size / (1024 * 1024)).toFixed(1)} MB`;
  }

  private async openArtifactPreview(url: string, name: string): Promise<void> {
    const lower = name.toLowerCase();
    if (/\.(png|jpe?g|webp|gif)$/.test(lower)) {
      this.openModal(
        `<section class="dialog wide"><div class="dialog-head"><div class="dialog-head-copy"><h2 class="dialog-title">${esc(name)}</h2><div class="dialog-sub">معاينة المخرجة</div></div><button class="icon-btn" data-action="close-modal">${icons.close}</button></div><div class="dialog-body"><img class="artifact-image" src="${esc(url)}" alt="${esc(name)}" /></div></section>`,
      );
      return;
    }
    if (lower.endsWith(".pdf")) {
      this.openModal(
        `<section class="dialog wide"><div class="dialog-head"><div class="dialog-head-copy"><h2 class="dialog-title">${esc(name)}</h2><div class="dialog-sub">معاينة المخرجة</div></div><button class="icon-btn" data-action="close-modal">${icons.close}</button></div><div class="dialog-body"><iframe class="artifact-frame" src="${esc(url)}" title="${esc(name)}"></iframe></div></section>`,
      );
      return;
    }
    this.openModal(
      `<section class="dialog wide"><div class="dialog-head"><div class="dialog-head-copy"><h2 class="dialog-title">${esc(name)}</h2><div class="dialog-sub">جارٍ تحميل المحتوى…</div></div><button class="icon-btn" data-action="close-modal">${icons.close}</button></div><div class="dialog-body"><div class="empty-line">جارٍ التحميل…</div></div></section>`,
    );
    try {
      const response = await fetch(url);
      if (!response.ok) throw new Error(`تعذر تحميل الملف (${response.status})`);
      const text = await response.text();
      if (!this.modal) return;
      this.modal.innerHTML = `
        <section class="dialog wide">
          <div class="dialog-head"><div class="dialog-head-copy"><h2 class="dialog-title">${esc(name)}</h2><div class="dialog-sub">معاينة المخرجة</div></div><button class="icon-btn" data-action="close-modal">${icons.close}</button></div>
          <div class="dialog-body"><pre class="artifact-text">${esc(text.slice(0, 200000))}</pre></div>
          <div class="dialog-foot"><a class="btn btn-ghost" href="${esc(url)}" download>تنزيل الملف</a><button class="btn btn-ghost" data-action="close-modal">إغلاق</button></div>
        </section>`;
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر معاينة الملف", "error");
      this.closeModal();
    }
  }

  private successRate(report: ReportData): string {
    const total = report.totals.completed + report.totals.failed;
    if (total === 0) return "—";
    return String(Math.round((report.totals.completed / total) * 100));
  }

  async openShowcase(): Promise<void> {
    let presentations: any[] = [];
    try {
      const res = await api.presentations();
      presentations = res.presentations || [];
    } catch {
      presentations = (this.state?.presentations as any[]) || [];
    }
    const employees = this.state?.employees || [];
    const empName = (id: string) => employees.find((e) => e.id === id)?.name || id;
    const active = presentations.find((p) => p.status === "in_progress") || presentations.find((p) => p.status === "ready") || presentations[0];
    const statusLabel: Record<string, string> = {
      draft: "مسودة", scheduled: "مجدول", ready: "جاهز", in_progress: "قيد العرض", completed: "مكتمل", failed: "فشل", cancelled: "ملغى", awaiting_approval: "بانتظار الاعتماد"
    };
    const qaLabel: Record<string, string> = { pending: "بانتظار QA", passed: "اجتاز QA", failed: "فشل QA", not_required: "غير مطلوب" };
    const decisionLabel: Record<string, string> = { pending: "بانتظار القرار", approved: "معتمد", changes_requested: "مطلوب تعديلات", rejected: "مرفوض" };

    const list = presentations.map((p) => `
      <button class="task-row" data-action="showcase-open" data-id="${esc(p.id)}" style="width:100%;text-align:right">
        <div class="task-row-main">
          <div class="task-row-title">${esc(p.title)}</div>
          <div class="task-row-meta">${esc(empName(p.presenter_employee_id))} • ${esc(statusLabel[p.status] || p.status)}</div>
        </div>
        <span class="pill ${p.status === 'in_progress' ? 'green' : p.status === 'completed' ? 'blue' : 'amber'}">${esc(statusLabel[p.status] || p.status)}</span>
      </button>`).join("");

    const renderActive = (p: any) => {
      if (!p) return `<div class="empty-line">لا توجد عروض بعد. أنشئ عرضاً جديداً.</div>`;
      const slides = Array.isArray(p.slides) ? p.slides : [];
      const idx = Math.max(0, Math.min(Number(p.current_slide || 0), Math.max(0, slides.length - 1)));
      const slide = slides[idx] || null;
      const appUrl = (slide && slide.url) || p.app_url || "";
      const safeUrl = /^https?:\/\//i.test(appUrl) || /^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?\//i.test(appUrl) ? appUrl : "";
      const slidesHtml = slides.map((s: any, i: number) => `
        <button class="btn btn-ghost" data-action="showcase-slide" data-id="${esc(p.id)}" data-slide="${i}" style="justify-content:flex-start;${i===idx?'border-color:var(--green);':''}">
          <span>${i + 1}. ${esc(s.title || "شريحة")}</span>
        </button>`).join("");
      return `
        <div class="tv-showcase" style="display:grid;grid-template-columns:2fr 1fr;gap:16px;align-items:start">
          <div>
            <div style="background:#0b1a12;color:#eaf7f0;border-radius:16px;padding:12px 16px;margin-bottom:12px;display:flex;justify-content:space-between;gap:12px;align-items:center">
              <div>
                <div style="font-size:12px;opacity:.8">Mustafa AI Virtual Company • Company Showcase</div>
                <div style="font-size:24px;font-weight:700">${esc(p.title)}</div>
                <div style="font-size:13px;opacity:.85">${esc(p.project_name || "")} ${p.project_name ? "•" : ""} المقدم: ${esc(empName(p.presenter_employee_id))}</div>
              </div>
              <div style="text-align:left">
                <div class="pill ${p.status==='in_progress'?'green':'amber'}">${esc(statusLabel[p.status] || p.status)}</div>
                <div style="font-size:12px;margin-top:6px;opacity:.85">QA: ${esc(qaLabel[p.qa_status] || p.qa_status)}</div>
              </div>
            </div>
            <div style="background:#111;border-radius:16px;overflow:hidden;min-height:420px;border:1px solid #26352d">
              ${safeUrl ? `<iframe src="${esc(safeUrl)}" title="عرض التطبيق" style="width:100%;height:520px;border:0;background:#fff" sandbox="allow-forms allow-scripts allow-same-origin allow-popups"></iframe>`
                : `<div style="height:420px;display:flex;align-items:center;justify-content:center;color:#d7e7de;padding:24px;text-align:center">
                    <div><div style="font-size:20px;font-weight:700;margin-bottom:8px">لا يوجد رابط تطبيق صالح للعرض</div><div style="opacity:.8">أضف رابط http/https للتطبيق ليظهر هنا داخل شاشة العرض.</div></div>
                  </div>`}
            </div>
            <div style="margin-top:12px;display:flex;gap:8px;flex-wrap:wrap">
              <button class="btn btn-ghost" data-action="showcase-status" data-id="${esc(p.id)}" data-status="scheduled">جدولة</button>
              <button class="btn btn-ghost" data-action="showcase-status" data-id="${esc(p.id)}" data-status="ready">جاهز</button>
              <button class="btn btn-primary" data-action="showcase-status" data-id="${esc(p.id)}" data-status="start">بدء العرض</button>
              ${safeUrl ? `<button class="btn btn-ghost" data-action="showcase-browser" data-url="${esc(safeUrl)}">فتح في المتصفح</button>` : ""}
              <button class="btn btn-ghost" data-action="showcase-prev" data-id="${esc(p.id)}">السابق</button>
              <button class="btn btn-ghost" data-action="showcase-next" data-id="${esc(p.id)}">التالي</button>
              <button class="btn btn-ghost" data-action="showcase-complete" data-id="${esc(p.id)}" data-decision="approved">اعتماد</button>
              <button class="btn btn-ghost" data-action="showcase-complete" data-id="${esc(p.id)}" data-decision="changes_requested">طلب تعديلات</button>
              <button class="btn btn-ghost" data-action="showcase-complete" data-id="${esc(p.id)}" data-decision="rejected">رفض</button>
              <button class="btn btn-ghost" data-action="showcase-status" data-id="${esc(p.id)}" data-status="cancel">إلغاء</button>
            </div>
            <div style="margin-top:12px;background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:12px">
              <div style="font-weight:700;margin-bottom:6px">شرح الشاشة الحالية</div>
              <div style="white-space:pre-wrap">${esc((slide && (slide.content || slide.notes)) || p.summary || "—")}</div>
            </div>
          </div>
          <div>
            <div class="panel" style="padding:12px;margin-bottom:12px">
              <div style="font-weight:700;margin-bottom:8px">جدول الشرائح</div>
              <div style="display:flex;flex-direction:column;gap:8px">${slidesHtml || `<div class="empty-line">لا توجد شرائح.</div>`}</div>
            </div>
            <div class="panel" style="padding:12px;margin-bottom:12px">
              <div style="font-weight:700;margin-bottom:8px">معلومات العرض</div>
              <div class="detail-kv"><span>النوع</span><strong>${esc(p.project_name || "عرض نشاط")}</strong></div>
              <div class="detail-kv"><span>QA</span><strong>${esc(qaLabel[p.qa_status] || p.qa_status)}</strong></div>
              <div class="detail-kv"><span>قرار CEO</span><strong>${esc(decisionLabel[p.ceo_decision] || p.ceo_decision)}</strong></div>
              <div class="detail-kv"><span>الشريحة</span><strong>${slides.length ? (idx + 1) + " / " + slides.length : "—"}</strong></div>
              <div style="margin-top:8px;white-space:pre-wrap;font-size:13px">${esc(p.qa_notes || "")}</div>
            </div>
            <div class="panel" style="padding:12px">
              <div style="font-weight:700;margin-bottom:8px">ملاحظات CEO</div>
              <textarea id="showcase-note" class="input" rows="5" style="width:100%" placeholder="اكتب ملاحظة أو سبب القرار...">${esc(p.ceo_notes || "")}</textarea>
            </div>
          </div>
        </div>`;
    };

    const employeeOptions = employees.filter((e) => !e.archived).map((e) => `<option value="${esc(e.id)}" ${e.id === "developer" ? "selected" : ""}>${esc(e.name)} — ${esc(e.title || "")}</option>`).join("");
    this.openModal(`
      <section class="dialog wide" data-page="showcase" style="max-width:1400px">
        <div class="dialog-head">
          <div class="dialog-head-copy">
            <h2 class="dialog-title">شاشة العروض المركزية</h2>
            <div class="dialog-sub">Company Showcase & Activity Wall — عرض أعمال الموظفين والأنظمة أمام الإدارة</div>
          </div>
          <div style="display:flex;gap:8px;align-items:center">
            <button class="btn btn-primary" data-action="showcase-new">${icons.plus}<span>عرض جديد</span></button>
            <button class="icon-btn" data-action="close-modal">${icons.close}</button>
          </div>
        </div>
        <div class="dialog-body">
          <div id="showcase-active">${renderActive(active)}</div>
          <h3 class="section-title" style="margin-top:20px">سجل العروض</h3>
          <div class="task-list">${list || `<div class="empty-line">لا يوجد سجل عروض.</div>`}</div>
          <details style="margin-top:18px">
            <summary class="btn btn-ghost" style="display:inline-flex">إنشاء عرض جديد</summary>
            <form id="showcase-form" style="margin-top:12px;display:grid;gap:10px">
              <label class="field"><span>عنوان العرض</span><input name="title" class="input" required /></label>
              <label class="field"><span>اسم المشروع/النشاط</span><input name="project_name" class="input" /></label>
              <label class="field"><span>المقدم</span><select name="presenter_employee_id" class="input">${employeeOptions}</select></label>
              <label class="field"><span>رابط التطبيق (http/https)</span><input name="app_url" class="input" placeholder="https://..." /></label>
              <label class="field"><span>الهدف</span><input name="objective" class="input" /></label>
              <label class="field"><span>ملخص</span><textarea name="summary" class="input" rows="3"></textarea></label>
              <label class="field"><span>حالة QA</span><select name="qa_status" class="input"><option value="pending">بانتظار QA</option><option value="passed">اجتاز QA</option><option value="failed">فشل QA</option><option value="not_required">غير مطلوب</option></select></label>
              <label class="field"><span>شرائح (سطر لكل شريحة: العنوان | الوصف | الرابط)</span><textarea name="slides_text" class="input" rows="4" placeholder="المقدمة | نظرة عامة | https://..."></textarea></label>
              <div class="dialog-foot"><button class="btn btn-primary" type="submit">حفظ العرض</button></div>
            </form>
          </details>
        </div>
      </section>`);

    // wire actions
    this.modal?.querySelectorAll<HTMLElement>('[data-action="showcase-open"]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const id = btn.dataset.id || '';
        const p = presentations.find((x) => x.id === id);
        const container = this.modal?.querySelector('#showcase-active');
        if (p && container) container.innerHTML = renderActive(p);
      });
    });
    this.modal?.querySelectorAll<HTMLElement>('[data-action="showcase-status"]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const id = btn.dataset.id || '';
        const status = btn.dataset.status || '';
        try {
          if (status === 'schedule' || status === 'ready' || status === 'start' || status === 'cancel') {
            const note = (this.modal?.querySelector('#showcase-note') as HTMLTextAreaElement | null)?.value || '';
            const result = await api.presentationAction(id, status as any, status === 'cancel' ? { note } : {});
            const feedbackId = (result as any)?.feedback_task_id as string | null | undefined;
            this.toast(feedbackId ? `تم التحديث وأُرسلت الملاحظات للمبرمج كمتطلب ${feedbackId}` : 'تم تحديث حالة العرض', 'success');
            await this.callbacks.onChanged();
            await this.openShowcase();
          }
        } catch (e) { this.toast(e instanceof Error ? e.message : 'فشل تحديث العرض', 'error'); }
      });
    });
    this.modal?.querySelectorAll<HTMLElement>('[data-action="showcase-complete"]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const id = btn.dataset.id || '';
        const decision = btn.dataset.decision || 'pending';
        const note = (this.modal?.querySelector('#showcase-note') as HTMLTextAreaElement | null)?.value || '';
        try {
          const result = await api.presentationAction(id, 'complete', { note, decision });
          const feedbackId = (result as any)?.feedback_task_id as string | null | undefined;
          this.toast(feedbackId ? `تم حفظ القرار وأُرسلت الملاحظات للمبرمج كمتطلب ${feedbackId}` : 'تم حفظ قرار العرض', 'success');
          await this.callbacks.onChanged();
          await this.openShowcase();
        } catch (e) { this.toast(e instanceof Error ? e.message : 'فشل حفظ القرار', 'error'); }
      });
    });
    const slideNav = async (dir: number) => {
      const p = active;
      if (!p) return;
      const slides = Array.isArray(p.slides) ? p.slides : [];
      if (!slides.length) return;
      const idx = Math.max(0, Math.min(slides.length - 1, Number(p.current_slide || 0) + dir));
      try { await api.presentationSlide(p.id, idx); await this.callbacks.onChanged(); await this.openShowcase(); }
      catch (e) { this.toast(e instanceof Error ? e.message : 'فشل تغيير الشريحة', 'error'); }
    };
    this.modal?.querySelectorAll<HTMLElement>('[data-action="showcase-next"]').forEach((b) => b.addEventListener('click', () => void slideNav(1)));
    this.modal?.querySelectorAll<HTMLElement>('[data-action="showcase-prev"]').forEach((b) => b.addEventListener('click', () => void slideNav(-1)));
    this.modal?.querySelectorAll<HTMLElement>('[data-action="showcase-slide"]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const id = btn.dataset.id || '';
        const idx = Number(btn.dataset.slide || '0');
        try { await api.presentationSlide(id, idx); await this.callbacks.onChanged(); await this.openShowcase(); }
        catch (e) { this.toast(e instanceof Error ? e.message : 'فشل تغيير الشريحة', 'error'); }
      });
    });
    this.modal?.querySelectorAll<HTMLElement>('[data-action="showcase-browser"]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const url = btn.dataset.url || '';
        if (url) window.open(url, '_blank', 'noopener');
      });
    });
    this.modal?.querySelector<HTMLFormElement>('#showcase-form')?.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const form = ev.currentTarget as HTMLFormElement;
      const fd = new FormData(form);
      const slidesText = String(fd.get('slides_text') || '');
      const slides = slidesText.split('\n').map((line) => line.trim()).filter(Boolean).map((line) => {
        const [title, content, url] = line.split('|').map((s) => (s || '').trim());
        return { title: title || 'شريحة', content: content || '', url: url || '', notes: '' };
      });
      try {
        await api.createPresentation({
          title: String(fd.get('title') || ''),
          project_name: String(fd.get('project_name') || ''),
          presenter_employee_id: String(fd.get('presenter_employee_id') || ''),
          app_url: String(fd.get('app_url') || ''),
          objective: String(fd.get('objective') || ''),
          summary: String(fd.get('summary') || ''),
          qa_status: String(fd.get('qa_status') || 'pending') as any,
          slides: slides as any,
          requested_by: 'ceo',
          audience: [],
        } as any);
        this.toast('تم إنشاء العرض', 'success');
        await this.callbacks.onChanged();
        await this.openShowcase();
      } catch (e) { this.toast(e instanceof Error ? e.message : 'فشل إنشاء العرض', 'error'); }
    });
    this.modal?.querySelectorAll<HTMLElement>('[data-action="showcase-new"]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const details = this.modal?.querySelector('details');
        if (details) details.open = true;
      });
    });
  }

  private async openSettings(): Promise<void> {
    const state = this.state;
    if (!state) return;
    this.openModal(
      `<section class="dialog wide">
        <div class="dialog-head"><div class="dialog-head-copy"><h2 class="dialog-title">إعدادات النظام</h2><div class="dialog-sub">جارٍ تحميل الإعدادات والنسخ الاحتياطية…</div></div><button class="icon-btn" data-action="close-modal">${icons.close}</button></div>
        <div class="dialog-body"><div class="empty-line">جارٍ التحميل…</div></div>
      </section>`,
    );
    let settings: SettingsResponse | null = null;
    let backups: BackupInfo[] = [];
    let skills: Skill[] = [];
    try {
      const [settingsResult, backupResult, skillResult] = await Promise.all([
        api.settings(),
        api.backups(),
        api.skills(),
      ]);
      settings = settingsResult;
      backups = backupResult;
      skills = skillResult;
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر تحميل الإعدادات", "error");
    }
    if (!this.modal) return;
    const values = settings?.values ?? state.settings ?? null;
    const limits = settings?.limits ?? {};
    const numberField = (key: keyof CompanySettings, label: string, step = "1") => {
      if (!values) return "";
      const limit = limits[key] ?? {};
      return `<label class="field"><span>${esc(label)}</span><input type="number" name="${key}" value="${esc(values[key])}" step="${step}" ${limit.min !== undefined ? `min="${limit.min}"` : ""} ${limit.max !== undefined ? `max="${limit.max}"` : ""} /></label>`;
    };
    const models = state.system.models
      .map(
        (model) => `
        <tr>
          <td>${esc(modelLabel(model.name))}</td>
          <td>${esc(model.parameter_size || "—")}</td>
          <td>${esc(model.family || "—")}</td>
        </tr>`,
      )
      .join("");
    const assignments = state.employees
      .map(
        (employee) => `
        <tr>
          <td>${esc(employee.name)}</td>
          <td>${esc(employee.title_en)}</td>
          <td>${esc(modelLabel(employee.model))}</td>
        </tr>`,
      )
      .join("");
    const settingsForm = values
      ? `<form id="settings-form" class="settings-grid">
          ${numberField("max_steps", "الحد الأقصى لخطوات الوكيل")}
          ${numberField("temperature", "درجة الإبداع (temperature)", "0.05")}
          ${numberField("num_ctx", "نافذة السياق (num_ctx)", "1024")}
          ${numberField("max_concurrency", "أقصى عدد وكلاء متزامنين")}
          ${numberField("reports_limit", "حد صفوف التقارير")}
          <label class="toggle-row settings-toggle"><span>استعادة المهام تلقائياً عند بدء التشغيل</span><input type="checkbox" name="auto_recover" ${values.auto_recover ? "checked" : ""} /></label>
          <label class="toggle-row settings-toggle"><span>طلب موافقة المدير التنفيذي قبل تشغيل الاختبارات</span><input type="checkbox" name="run_tests_requires_approval" ${values.run_tests_requires_approval ? "checked" : ""} /></label>
          <div class="dialog-foot" style="justify-content:flex-start;padding:6px 0 0">
            <button class="btn btn-primary" type="submit">${icons.checkCircle}<span>حفظ الإعدادات</span></button>
          </div>
        </form>`
      : `<div class="empty-line">تعذر تحميل الإعدادات من الخادم.</div>`;
    const skillRows = skills
      .map(
        (skill) => `
        <div class="skill-row">
          <div class="skill-row-copy">
            <div class="skill-row-name">${esc(skill.name)} <span class="pill blue">${esc(skill.version)}</span></div>
            <div class="skill-row-desc">${esc(skill.description || skill.category)}</div>
          </div>
          <button class="btn btn-ghost" data-action="skill-delete" data-id="${esc(skill.id)}">${icons.close}<span>حذف</span></button>
        </div>`,
      )
      .join("");
    const backupRows = backups
      .map(
        (backup) => `
        <div class="backup-row">
          <span class="backup-name">${esc(backup.name)}</span>
          <span class="backup-meta">${esc(this.formatBytes(backup.size))} · ${formatDateTime(backup.created_at)}</span>
          <button class="btn btn-ghost" data-action="backup-download" data-name="${esc(backup.name)}">تنزيل</button>
        </div>`,
      )
      .join("");
    const ollama = state.system.ollama;
    this.modal.innerHTML = `
      <section class="dialog wide">
        <div class="dialog-head">
          <div class="dialog-head-copy">
            <h2 class="dialog-title">إعدادات النظام</h2>
            <div class="dialog-sub">كل التشغيل محلي على هذا الجهاز عبر Ollama — بلا سحابة أو مفاتيح دفع</div>
          </div>
          <button class="icon-btn" data-action="close-modal">${icons.close}</button>
        </div>
        <div class="dialog-body">
          <div class="page-grid">
            <div class="metric-card"><div class="metric-label">حالة Ollama</div><div class="metric-value ${ollama.connected ? "green" : "red"}" style="font-size:20px">${ollama.connected ? "متصل" : "غير متصل"}</div></div>
            <div class="metric-card"><div class="metric-label">عنوان الخدمة</div><div class="metric-value" style="font-size:16px;direction:ltr;text-align:right">${esc(ollama.base_url)}</div></div>
            <div class="metric-card"><div class="metric-label">عدد النماذج</div><div class="metric-value">${ollama.model_count}</div></div>
            <div class="metric-card"><div class="metric-label">حالة التشغيل</div><div class="metric-value" style="font-size:20px">${state.system.stopped ? "متوقف" : state.system.paused ? "موقوف مؤقتاً" : "نشط"}</div></div>
          </div>
          <h3 class="section-title">إعدادات الوكلاء</h3>
          ${settingsForm}
          <h3 class="section-title" style="margin-top:22px">المهارات</h3>
          <div class="skill-list">${skillRows || `<div class="empty-line">لا توجد مهارات مسجلة.</div>`}</div>
          <form id="skill-create-form" class="skill-create-form">
            <div class="form-grid">
              <label class="field"><span>اسم المهارة</span><input name="name" required placeholder="data-analysis" /></label>
              <label class="field"><span>الوصف</span><input name="description" placeholder="تحليل البيانات وإعداد التقارير" /></label>
              <label class="field"><span>الإصدار</span><input name="version" value="1.0.0" /></label>
              <label class="field"><span>التصنيف</span><input name="category" value="general" /></label>
            </div>
            <label class="field"><span>محتوى المهارة (Markdown)</span><textarea name="content" rows="5" required placeholder="# المسؤوليات\n- ..."></textarea></label>
            <div class="dialog-foot" style="justify-content:flex-start;padding:6px 0 0">
              <button class="btn btn-primary" type="submit">${icons.plus}<span>إضافة مهارة</span></button>
            </div>
          </form>
          <h3 class="section-title" style="margin-top:22px">النسخ الاحتياطية</h3>
          <div class="dialog-foot" style="justify-content:flex-start;padding:0 0 12px">
            <button class="btn btn-primary" data-action="backup-create">${icons.refresh}<span>إنشاء نسخة الآن</span></button>
          </div>
          <div class="backup-list">${backupRows || `<div class="empty-line">لا توجد نسخ احتياطية بعد.</div>`}</div>
          <h3 class="section-title" style="margin-top:22px">النماذج المحلية</h3>
          <table class="table">
            <thead><tr><th>النموذج</th><th>الحجم</th><th>العائلة</th></tr></thead>
            <tbody>${models || `<tr><td colspan="3" class="empty-line">لا توجد نماذج.</td></tr>`}</tbody>
          </table>
          <h3 class="section-title" style="margin-top:22px">توزيع النماذج على الفريق</h3>
          <table class="table">
            <thead><tr><th>الموظف</th><th>الدور</th><th>النموذج</th></tr></thead>
            <tbody>${assignments}</tbody>
          </table>
          <h3 class="section-title" style="margin-top:22px">الأمان والصلاحيات</h3>
          <div class="hint-line">${icons.shield}<span>كل عمليات الملفات والأوامر محصورة داخل مساحة عمل معزولة، ولا يوجد تنفيذ أوامر shell حرة. الأدوات محددة لكل دور، والعمليات الحساسة تتطلب موافقة المدير التنفيذي وتُسجَّل في سجل التدقيق.</span></div>
          <div class="hint-line warn" style="margin-top:10px">${icons.shield}<span>التشغيل عبر localhost فقط. لا تُرسل بيانات الشركة أو الملفات إلى أي خدمة خارجية.</span></div>
        </div>
        <div class="dialog-foot">
          <button class="btn btn-ghost" data-action="close-modal">إغلاق</button>
        </div>
      </section>`;
  }

  private async saveSettings(form: HTMLFormElement): Promise<void> {
    const data = new FormData(form);
    const values: Partial<CompanySettings> = {
      max_steps: Number(data.get("max_steps")),
      temperature: Number(data.get("temperature")),
      num_ctx: Number(data.get("num_ctx")),
      max_concurrency: Number(data.get("max_concurrency")),
      reports_limit: Number(data.get("reports_limit")),
      auto_recover: data.get("auto_recover") === "on",
      run_tests_requires_approval: data.get("run_tests_requires_approval") === "on",
    };
    const submit = form.querySelector<HTMLButtonElement>("button[type=submit]");
    if (submit) submit.disabled = true;
    try {
      const result = await api.updateSettings(values);
      this.toast("حُفظت إعدادات الشركة", "success");
      await this.callbacks.onChanged();
      await this.openSettings();
      const state = this.state;
      if (state) state.settings = result.values;
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر حفظ الإعدادات", "error");
      if (submit) submit.disabled = false;
    }
  }

  private async createSkill(form: HTMLFormElement): Promise<void> {
    const data = new FormData(form);
    const payload = {
      name: String(data.get("name") ?? "").trim(),
      description: String(data.get("description") ?? "").trim(),
      version: String(data.get("version") ?? "1.0.0").trim() || "1.0.0",
      category: String(data.get("category") ?? "general").trim() || "general",
      content: String(data.get("content") ?? "").trim(),
    };
    if (!payload.name || !payload.content) {
      this.toast("اسم المهارة ومحتواها مطلوبان", "warn");
      return;
    }
    const submit = form.querySelector<HTMLButtonElement>("button[type=submit]");
    if (submit) submit.disabled = true;
    try {
      await api.createSkill(payload);
      this.toast(`أُضيفت مهارة: ${payload.name}`, "success");
      await this.openSettings();
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر إضافة المهارة", "error");
      if (submit) submit.disabled = false;
    }
  }

  private async deleteSkill(id: string): Promise<void> {
    const confirmed = await this.confirmAction(
      "حذف المهارة",
      "سيتم حذف المهارة وإزالتها من كل الموظفين المرتبطين بها. هل تريد المتابعة؟",
      "حذف المهارة",
      "danger",
    );
    if (!confirmed) return;
    try {
      await api.deleteSkill(id);
      this.toast("حُذفت المهارة", "success");
      await this.openSettings();
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر حذف المهارة", "error");
    }
  }

  private async createBackup(): Promise<void> {
    try {
      const backup = await api.createBackup();
      this.toast(`أُنشئت نسخة احتياطية: ${backup.name}`, "success");
      await this.openSettings();
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر إنشاء النسخة الاحتياطية", "error");
    }
  }

  private async openApprovals(): Promise<void> {
    this.openModal(
      `<section class="dialog wide" data-page="approvals">
        <div class="dialog-head"><div class="dialog-head-copy"><h2 class="dialog-title">طلبات الموافقة</h2><div class="dialog-sub">جارٍ التحميل…</div></div><button class="icon-btn" data-action="close-modal">${icons.close}</button></div>
        <div class="dialog-body"><div class="empty-line">جارٍ التحميل…</div></div>
      </section>`,
    );
    try {
      const approvals = await api.approvals();
      if (!this.modal) return;
      const rows = approvals
        .map((approval) => {
          const action = approval.pending_action ?? {};
          const args = action.args ? JSON.stringify(action.args) : "";
          return `<div class="approval-row">
            <div class="approval-copy">
              <div class="approval-title">${esc(approval.title)}</div>
              <div class="approval-meta">${esc(approval.employee ?? this.employeeName(approval.assigned_to))} · <code>${esc(action.tool ?? "—")}</code></div>
              ${args ? `<pre class="approval-args">${esc(args.slice(0, 600))}</pre>` : ""}
            </div>
            <div class="approval-actions">
              <button class="btn btn-ghost" data-action="task-open" data-id="${esc(approval.id)}">التفاصيل</button>
              <button class="btn btn-primary" data-action="task-approve" data-id="${esc(approval.id)}">${icons.checkCircle}<span>موافقة</span></button>
              <button class="btn btn-danger" data-action="task-reject" data-id="${esc(approval.id)}">${icons.xCircle}<span>رفض</span></button>
            </div>
          </div>`;
        })
        .join("");
      this.modal.innerHTML = `
        <section class="dialog wide" data-page="approvals">
          <div class="dialog-head">
            <div class="dialog-head-copy">
              <h2 class="dialog-title">طلبات الموافقة</h2>
              <div class="dialog-sub">${approvals.length} عملية حساسة بانتظار قرار المدير التنفيذي</div>
            </div>
            <button class="icon-btn" data-action="close-modal">${icons.close}</button>
          </div>
          <div class="dialog-body">
            ${rows || `<div class="empty-line">لا توجد طلبات موافقة حالياً.</div>`}
          </div>
        </section>`;
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر تحميل طلبات الموافقة", "error");
      this.closeModal();
    }
  }

  private async openMeetings(): Promise<void> {
    this.openModal(
      `<section class="dialog wide" data-page="meetings">
        <div class="dialog-head"><div class="dialog-head-copy"><h2 class="dialog-title">الاجتماعات</h2><div class="dialog-sub">جارٍ التحميل…</div></div><button class="icon-btn" data-action="close-modal">${icons.close}</button></div>
        <div class="dialog-body"><div class="empty-line">جارٍ التحميل…</div></div>
      </section>`,
    );
    try {
      const meetings = await api.meetings();
      this.meetingsCache = meetings;
      if (!this.modal) return;
      const active = meetings.filter((meeting) => meeting.active);
      const history = meetings.filter((meeting) => !meeting.active);
      const participantNames = (meeting: Meeting) =>
        meeting.participants.map((id) => this.employeeName(id)).join("، ") || "بدون مشاركين";
      const activeRows = active
        .map(
          (meeting) => `
          <div class="meeting-card active">
            <div class="meeting-card-head">
              <div>
                <div class="meeting-title">${esc(meeting.title)}</div>
                <div class="meeting-meta">بدأ ${formatDateTime(meeting.started_at)} · ${esc(participantNames(meeting))}</div>
              </div>
              <span class="pill green">جارٍ</span>
            </div>
            ${meeting.agenda ? `<div class="meeting-agenda">${esc(meeting.agenda)}</div>` : ""}
            <div class="meeting-actions">
              <button class="btn btn-ghost" data-action="meeting-end-open" data-id="${esc(meeting.id)}">${icons.checkCircle}<span>إنهاء وتسجيل المحضر</span></button>
            </div>
          </div>`,
        )
        .join("");
      const historyRows = history
        .map(
          (meeting) => `
          <div class="meeting-card">
            <div class="meeting-card-head">
              <div>
                <div class="meeting-title">${esc(meeting.title)}</div>
                <div class="meeting-meta">${formatDateTime(meeting.started_at)} → ${formatDateTime(meeting.ended_at)} · ${esc(participantNames(meeting))}</div>
              </div>
              <span class="pill">منتهٍ</span>
            </div>
            ${meeting.minutes ? `<div class="meeting-minutes">${esc(meeting.minutes.slice(0, 600))}</div>` : ""}
          </div>`,
        )
        .join("");
      this.modal.innerHTML = `
        <section class="dialog wide" data-page="meetings">
          <div class="dialog-head">
            <div class="dialog-head-copy">
              <h2 class="dialog-title">الاجتماعات</h2>
              <div class="dialog-sub">${active.length} اجتماع جارٍ · ${history.length} اجتماع منتهٍ</div>
            </div>
            <button class="icon-btn" data-action="close-modal">${icons.close}</button>
          </div>
          <div class="dialog-body">
            <div class="dialog-foot" style="justify-content:flex-start;padding:0 0 14px">
              <button class="btn btn-primary" data-action="meeting-new">${icons.plus}<span>بدء اجتماع جديد</span></button>
            </div>
            <h3 class="section-title">الاجتماعات الجارية</h3>
            <div class="meeting-list">${activeRows || `<div class="empty-line">لا يوجد اجتماع جارٍ.</div>`}</div>
            <h3 class="section-title" style="margin-top:22px">السجل</h3>
            <div class="meeting-list">${historyRows || `<div class="empty-line">لا توجد اجتماعات منتهية.</div>`}</div>
          </div>
        </section>`;
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر تحميل الاجتماعات", "error");
      this.closeModal();
    }
  }

  private openMeetingStart(): void {
    const employees = (this.state?.employees ?? []).filter((employee) => !employee.archived);
    const participants = employees
      .map(
        (employee) => `
        <label class="participant-row">
          <input type="checkbox" name="participants" value="${esc(employee.id)}" ${employee.online ? "checked" : ""} />
          <span>${esc(employee.name)} · ${esc(employee.title)}</span>
        </label>`,
      )
      .join("");
    this.openModal(
      `<section class="dialog" data-page="meeting-start">
        <div class="dialog-head"><div class="dialog-head-copy"><h2 class="dialog-title">بدء اجتماع</h2><div class="dialog-sub">سيُسجَّل الاجتماع وينتقل المشاركون إلى قاعة الاجتماعات في المكتب ثلاثي الأبعاد</div></div><button class="icon-btn" data-action="close-modal">${icons.close}</button></div>
        <form id="meeting-form">
          <div class="dialog-body">
            <label class="field"><span>عنوان الاجتماع</span><input name="title" required placeholder="مراجعة خطة الأسبوع" /></label>
            <label class="field"><span>جدول الأعمال</span><textarea name="agenda" rows="4" placeholder="ما الذي سيُناقش؟"></textarea></label>
            <h3 class="section-title">المشاركون</h3>
            <div class="participant-list">${participants || `<div class="empty-line">لا يوجد موظفون متاحون.</div>`}</div>
          </div>
          <div class="dialog-foot">
            <button class="btn btn-primary" type="submit">${icons.play}<span>بدء الاجتماع</span></button>
            <button class="btn btn-ghost" type="button" data-action="close-modal">إلغاء</button>
          </div>
        </form>
      </section>`,
    );
  }

  private async submitMeeting(form: HTMLFormElement): Promise<void> {
    const data = new FormData(form);
    const title = String(data.get("title") ?? "").trim();
    const agenda = String(data.get("agenda") ?? "").trim();
    const participants = data.getAll("participants").map(String);
    if (!title) {
      this.toast("عنوان الاجتماع مطلوب", "warn");
      return;
    }
    const submit = form.querySelector<HTMLButtonElement>("button[type=submit]");
    if (submit) submit.disabled = true;
    try {
      await api.startMeeting({ title, agenda, participants });
      await this.callbacks.onChanged();
      await this.openMeetings();
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر بدء الاجتماع", "error");
      if (submit) submit.disabled = false;
    }
  }

  private openMeetingEnd(id: string): void {
    const meeting = this.meetingsCache.find((item) => item.id === id);
    if (!meeting) {
      this.toast("الاجتماع غير موجود", "warn");
      return;
    }
    const employees = (this.state?.employees ?? []).filter((employee) => !employee.archived);
    this.openModal(
      `<section class="dialog wide" data-page="meeting-end">
        <div class="dialog-head"><div class="dialog-head-copy"><h2 class="dialog-title">إنهاء الاجتماع: ${esc(meeting.title)}</h2><div class="dialog-sub">سيُسجَّل المحضر وتُنشأ مهام حقيقية للبنود المحددة</div></div><button class="icon-btn" data-action="close-modal">${icons.close}</button></div>
        <form id="meeting-end-form" data-id="${esc(meeting.id)}">
          <div class="dialog-body">
            <label class="field"><span>محضر الاجتماع</span><textarea name="minutes" rows="5" placeholder="القرارات والملاحظات…"></textarea></label>
            <h3 class="section-title">البنود التنفيذية</h3>
            <div class="action-items" data-action-items>${this.meetingActionItemRow(employees)}</div>
            <button class="btn btn-ghost" type="button" data-action="meeting-add-item">${icons.plus}<span>إضافة بند</span></button>
          </div>
          <div class="dialog-foot">
            <button class="btn btn-primary" type="submit">${icons.checkCircle}<span>إنهاء الاجتماع وتسجيل المهام</span></button>
            <button class="btn btn-ghost" type="button" data-action="close-modal">إلغاء</button>
          </div>
        </form>
      </section>`,
    );
  }

  private meetingActionItemRow(employees: Employee[]): string {
    const options = employees
      .map((employee) => `<option value="${esc(employee.id)}">${esc(employee.name)}</option>`)
      .join("");
    return `<div class="action-item-row" data-action-item>
      <input name="title" placeholder="عنوان البند التنفيذي" />
      <select name="assignee">${options || `<option value="">لا يوجد موظفون</option>`}</select>
      <input name="description" placeholder="تفاصيل إضافية (اختياري)" />
    </div>`;
  }

  private addMeetingActionItem(): void {
    const container = this.modal?.querySelector<HTMLElement>("[data-action-items]");
    if (!container) return;
    const employees = (this.state?.employees ?? []).filter((employee) => !employee.archived);
    container.insertAdjacentHTML("beforeend", this.meetingActionItemRow(employees));
  }

  private async submitMeetingEnd(form: HTMLFormElement): Promise<void> {
    const id = form.dataset.id;
    if (!id) return;
    const data = new FormData(form);
    const minutes = String(data.get("minutes") ?? "");
    const rows = Array.from(form.querySelectorAll<HTMLElement>("[data-action-item]"));
    const actionItems = rows
      .map((row) => {
        const title = row.querySelector<HTMLInputElement>('[name="title"]')?.value.trim() ?? "";
        const assignee = row.querySelector<HTMLSelectElement>('[name="assignee"]')?.value ?? "";
        const description = row.querySelector<HTMLInputElement>('[name="description"]')?.value.trim() ?? "";
        return { title, assignee, description };
      })
      .filter((item) => item.title && item.assignee);
    const submit = form.querySelector<HTMLButtonElement>("button[type=submit]");
    if (submit) submit.disabled = true;
    try {
      await api.endMeeting(id, { minutes, action_items: actionItems });
      await this.callbacks.onChanged();
      await this.openMeetings();
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر إنهاء الاجتماع", "error");
      if (submit) submit.disabled = false;
    }
  }

  private async openAudit(filterForm?: HTMLFormElement): Promise<void> {
    const params: Record<string, string> = {};
    if (filterForm) {
      const data = new FormData(filterForm);
      for (const key of ["agent_id", "tool", "status_filter", "start", "end"]) {
        const value = String(data.get(key) ?? "").trim();
        if (value) params[key] = value;
      }
    }
    this.openModal(
      `<section class="dialog wide" data-page="audit">
        <div class="dialog-head"><div class="dialog-head-copy"><h2 class="dialog-title">سجل التدقيق</h2><div class="dialog-sub">جارٍ التحميل…</div></div><button class="icon-btn" data-action="close-modal">${icons.close}</button></div>
        <div class="dialog-body"><div class="empty-line">جارٍ التحميل…</div></div>
      </section>`,
    );
    try {
      const [audit, tools] = await Promise.all([api.audit({ ...params, limit: 200 }), api.tools()]);
      if (!this.modal) return;
      const employees = this.state?.employees ?? [];
      const agentOptions = employees
        .map(
          (employee) =>
            `<option value="${esc(employee.id)}" ${params.agent_id === employee.id ? "selected" : ""}>${esc(employee.name)}</option>`,
        )
        .join("");
      const toolOptions = tools
        .map(
          (tool) =>
            `<option value="${esc(tool.name)}" ${params.tool === tool.name ? "selected" : ""}>${esc(tool.name)}</option>`,
        )
        .join("");
      const statusOptions = Object.entries(AUDIT_STATUS)
        .map(
          ([status, meta]) =>
            `<option value="${status}" ${params.status_filter === status ? "selected" : ""}>${esc(meta.label)}</option>`,
        )
        .join("");
      const rows = audit.items
        .map(
          (entry: AuditEntry) => `
          <tr>
            <td>${formatDateTime(entry.created_at)}</td>
            <td>${esc(entry.agent_name)}</td>
            <td><code>${esc(entry.tool)}</code></td>
            <td>${auditPill(entry.status)}</td>
            <td>${entry.requires_approval ? `<span class="pill ${entry.approved ? "green" : "amber"}">${entry.approved ? "موافق" : "بانتظار"}</span>` : "—"}</td>
            <td class="audit-result">${esc(entry.result.slice(0, 120))}</td>
          </tr>`,
        )
        .join("");
      const csv = api.auditCsvUrl(params);
      this.modal.innerHTML = `
        <section class="dialog wide" data-page="audit">
          <div class="dialog-head">
            <div class="dialog-head-copy">
              <h2 class="dialog-title">سجل التدقيق</h2>
              <div class="dialog-sub">${audit.total} عملية مسجلة · تُعرض ${audit.items.length}</div>
            </div>
            <button class="icon-btn" data-action="close-modal">${icons.close}</button>
          </div>
          <div class="dialog-body">
            <form id="audit-filter-form" class="filter-bar">
              <label class="filter-field"><span>الموظف</span><select name="agent_id"><option value="">الكل</option>${agentOptions}</select></label>
              <label class="filter-field"><span>الأداة</span><select name="tool"><option value="">الكل</option>${toolOptions}</select></label>
              <label class="filter-field"><span>الحالة</span><select name="status_filter"><option value="">الكل</option>${statusOptions}</select></label>
              <label class="filter-field"><span>من</span><input type="date" name="start" value="${esc(params.start ?? "")}" /></label>
              <label class="filter-field"><span>إلى</span><input type="date" name="end" value="${esc(params.end ?? "")}" /></label>
              <button class="btn btn-primary" type="submit">${icons.shield}<span>تصفية</span></button>
              <a class="btn btn-ghost" href="${esc(csv)}" download>${icons.clipboard}<span>CSV</span></a>
            </form>
            <table class="table audit-table">
              <thead><tr><th>الوقت</th><th>الموظف</th><th>الأداة</th><th>الحالة</th><th>الموافقة</th><th>النتيجة</th></tr></thead>
              <tbody>${rows || `<tr><td colspan="6" class="empty-line">لا توجد عمليات مطابقة.</td></tr>`}</tbody>
            </table>
          </div>
        </section>`;
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر تحميل سجل التدقيق", "error");
      this.closeModal();
    }
  }

  private async cancelTask(id: string): Promise<void> {
    const confirmed = await this.confirmAction(
      "إلغاء المهمة",
      "سيتم إيقاف المهمة نهائياً. هل تريد المتابعة؟",
      "إلغاء المهمة",
      "danger",
    );
    if (!confirmed) return;
    try {
      await api.cancelTask(id);
      this.toast("أُلغيت المهمة", "success");
      await this.callbacks.onChanged();
      await this.openTask(id);
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر إلغاء المهمة", "error");
    }
  }

  private async retryTask(id: string): Promise<void> {
    try {
      await api.retryTask(id);
      this.toast("أُعيدت المهمة إلى قائمة الانتظار", "success");
      await this.callbacks.onChanged();
      await this.openTask(id);
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر إعادة المحاولة", "error");
    }
  }

  private async reassignTask(id: string, assignee: string): Promise<void> {
    try {
      await api.reassignTask(id, assignee);
      this.toast("أُعيد إسناد المهمة", "success");
      await this.callbacks.onChanged();
      await this.openTask(id);
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر إعادة الإسناد", "error");
    }
  }

  private async deleteTask(id: string): Promise<void> {
    const confirmed = await this.confirmAction(
      "حذف المهمة",
      "سيتم حذف المهمة وسجل أدواتها نهائياً. هل تريد المتابعة؟",
      "حذف المهمة",
      "danger",
    );
    if (!confirmed) return;
    try {
      await api.deleteTask(id);
      this.toast("حُذفت المهمة", "success");
      this.closeModal();
      await this.callbacks.onChanged();
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر حذف المهمة", "error");
    }
  }

  openMission(): void {
    this.closeModal();
    this.openModal(
      `<section class="dialog">
        <div class="dialog-head">
          <div class="dialog-head-copy">
            <h2 class="dialog-title">توجيه جديد للمدير التنفيذي</h2>
            <div class="dialog-sub">سيُسند التوجيه إلى مساعد المدير التنفيذي، ثم يُوزَّع على الفريق عبر أدوات حقيقية</div>
          </div>
          <button class="icon-btn" data-action="close-modal">${icons.close}</button>
        </div>
        <form id="mission-form">
          <div class="dialog-body">
            <div class="field">
              <label for="mission-title">عنوان التوجيه</label>
              <input id="mission-title" name="title" maxlength="120" required placeholder="مثال: بناء نقطة فحص صحة النظام" />
            </div>
            <div class="field">
              <label for="mission-description">الوصف المطلوب</label>
              <textarea id="mission-description" name="description" required placeholder="اشرح ما تريد إنجازه، والملفات أو السلوك المتوقع…"></textarea>
            </div>
            <div class="field">
              <label for="mission-acceptance">معايير القبول</label>
              <input id="mission-acceptance" name="acceptance" maxlength="240" placeholder="مثال: اختبار pytest ناجح وملف تقرير نهائي" />
            </div>
            <div class="hint-line">${icons.shield}<span>لن تظهر أي حركة أو إنجاز في المكتب قبل تنفيذ حقيقي عبر النماذج المحلية. كل خطوة تُسجَّل في النشاط المباشر.</span></div>
          </div>
          <div class="dialog-foot">
            <button type="submit" class="btn btn-primary" id="mission-submit">${icons.send}<span>إرسال التوجيه</span></button>
            <button type="button" class="btn btn-ghost" data-action="close-modal">إلغاء</button>
          </div>
        </form>
      </section>`,
    );
    setTimeout(() => this.overlay.querySelector<HTMLInputElement>("#mission-title")?.focus(), 80);
  }

  private async submitMission(form: HTMLFormElement): Promise<void> {
    const data = new FormData(form);
    const title = String(data.get("title") ?? "").trim();
    const description = String(data.get("description") ?? "").trim();
    const acceptance = String(data.get("acceptance") ?? "").trim();
    if (!title || !description) {
      this.toast("العنوان والوصف مطلوبان", "warn");
      return;
    }
    const submit = form.querySelector<HTMLButtonElement>("#mission-submit");
    if (submit) {
      submit.disabled = true;
      submit.innerHTML = `<span>جارٍ الإرسال…</span>`;
    }
    try {
      const task = await api.createMission({ title, description, acceptance });
      this.toast(`أُنشئ التوجيه الحقيقي: ${task.title}`, "success");
      this.closeModal();
      await this.callbacks.onChanged();
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر إنشاء التوجيه", "error");
      if (submit) {
        submit.disabled = false;
        submit.innerHTML = `${icons.send}<span>إرسال التوجيه</span>`;
      }
    }
  }

  async openEmployee(id: string): Promise<void> {
    const activeDraft = this.overlay.querySelector<HTMLTextAreaElement>(
      "#employee-message-form textarea",
    );
    if (activeDraft && this.drawerId === id) this.drawerDraft = activeDraft.value;
    this.drawerId = id;
    this.renderDrawerLoading(id);
    try {
      const detail = await api.employee(id);
      if (this.drawerId !== id) return;
      this.renderDrawer(detail);
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر تحميل بيانات الموظف", "error");
      this.closeDrawer();
    }
  }

  private refreshDrawerSoon(): void {
    const id = this.drawerId;
    if (!id) return;
    if (this.drawerRefreshTimer !== null) window.clearTimeout(this.drawerRefreshTimer);
    this.drawerRefreshTimer = window.setTimeout(() => {
      this.drawerRefreshTimer = null;
      if (this.drawerId === id) void this.openEmployee(id);
    }, 450);
  }

  private renderDrawerLoading(id: string): void {
    this.removeDrawer();
    const employee = this.state?.employees.find((item) => item.id === id);
    const drawer = document.createElement("aside");
    drawer.className = "drawer";
    drawer.dataset.drawer = "true";
    drawer.innerHTML = `
      <div class="drawer-head">
        <div class="agent-avatar">${esc(initials(employee?.name ?? "AI"))}</div>
        <div style="flex:1">
          <h3 class="drawer-title">${esc(employee?.name ?? "الموظف")}</h3>
          <div class="drawer-sub">جارٍ تحميل التفاصيل…</div>
        </div>
        <button class="icon-btn" data-action="close-drawer">${icons.close}</button>
      </div>
      <div class="drawer-body"><div class="empty-line">جارٍ التحميل…</div></div>`;
    this.overlay.appendChild(drawer);
  }

  private renderDrawer(detail: EmployeeDetail): void {
    this.removeDrawer();
    const drawer = document.createElement("aside");
    drawer.className = "drawer";
    drawer.dataset.drawer = "true";
    const models = this.state?.system.models ?? [];
    const options = models
      .map(
        (model) =>
          `<option value="${esc(model.name)}" ${model.name === detail.model ? "selected" : ""}>${esc(modelLabel(model.name))}</option>`,
      )
      .join("");
    const tasks = detail.tasks
      .slice(0, 6)
      .map(
        (task) => `
        <div class="mini-task" data-action="task-open" data-id="${esc(task.id)}" style="cursor:pointer">
          <span class="mini-title">${esc(task.title)}</span>
          ${taskPill(task.status)}
          <span class="mini-time">${formatTime(task.created_at)}</span>
        </div>`,
      )
      .join("");
    const activities = detail.activities
      .slice(0, 6)
      .map(
        (activity) => `
        <div class="mini-task">
          <span class="mini-time">${formatTime(activity.created_at)}</span>
          <span class="mini-title">${esc(activity.message)}</span>
        </div>`,
      )
      .join("");
    const tools = detail.tool_executions
      .slice(0, 6)
      .map(
        (tool) => `
        <div class="tool-chip">
          <code>${esc(tool.tool)}</code>
          ${taskPill(tool.status === "success" ? "completed" : tool.status === "error" ? "failed" : "running")}
        </div>`,
      )
      .join("");
    const onBreak = detail.status === "break";
    const messages = [...(detail.messages ?? [])].sort((a, b) =>
      a.created_at.localeCompare(b.created_at),
    );
    const lastMessage = messages[messages.length - 1];
    const thread = messages
      .slice(-30)
      .map((message) => {
        const fromSelf = message.sender_id === detail.id;
        const senderLabel = fromSelf
          ? detail.name
          : message.sender_id === "ceo"
            ? "أنت (CEO)"
            : this.employeeName(message.sender_id) || message.sender_id;
        return `
          <div class="chat-row ${fromSelf ? "chat-in" : "chat-out"}">
            <div class="chat-meta"><span>${esc(senderLabel)}</span><span>${formatTime(message.created_at)}</span></div>
            <div class="chat-bubble">${esc(message.content)}</div>
          </div>`;
      })
      .join("");

    drawer.innerHTML = `
      <div class="drawer-head">
        <div class="agent-avatar">${esc(initials(detail.name))}</div>
        <div style="flex:1">
          <h3 class="drawer-title">${esc(detail.name)}</h3>
          <div class="drawer-sub">${esc(detail.title)} · ${esc(modelLabel(detail.model))}</div>
          <div style="margin-top:7px">
            <span class="pill ${detail.online ? (detail.status === "break" ? "amber" : "green") : "red"}">${esc(statusLabel(detail.status))}</span>
          </div>
        </div>
        <button class="icon-btn" data-action="close-drawer">${icons.close}</button>
      </div>
      <div class="drawer-body">
        <div class="drawer-section">
          <div class="info-grid">
            <div class="info-cell"><span>الدور</span><strong>${esc(detail.title_en)}</strong></div>
            <div class="info-cell"><span>الموقع</span><strong>${esc(this.locationLabel(detail.location))}</strong></div>
            <div class="info-cell"><span>المهام</span><strong>${detail.tasks.length}</strong></div>
            <div class="info-cell"><span>الأدوات المنفذة</span><strong>${detail.tool_executions.length}</strong></div>
          </div>
        </div>
        <div class="drawer-section">
          <div class="drawer-section-title">${icons.cubeGreen}<span>النموذج المحلي</span></div>
          <div class="model-select-row">
            <select data-action="model-select" data-id="${esc(detail.id)}">${options || `<option>${esc(modelLabel(detail.model))}</option>`}</select>
          </div>
          <div class="toggle-row">
            <span>استراحة قهوة</span>
            <button class="switch ${onBreak ? "on" : ""}" data-action="toggle-break" data-id="${esc(detail.id)}" data-on="${onBreak}" aria-label="تبديل الاستراحة"></button>
          </div>
          <div class="drawer-attendance-actions">
            <button class="btn btn-primary" data-action="clock-in" data-id="${esc(detail.id)}">تسجيل حضور</button>
            <button class="btn btn-ghost" data-action="clock-out" data-id="${esc(detail.id)}">تسجيل انصراف</button>
          </div>
        </div>
        <div class="drawer-section">
          <div class="drawer-section-title">${icons.task}<span>المسؤوليات</span></div>
          <div class="resp-list">
            ${detail.responsibilities.map((item) => `<div class="resp-item">${esc(item)}</div>`).join("")}
          </div>
        </div>
        <div class="drawer-section">
          <div class="drawer-section-title">${icons.clipboard}<span>المهام الأخيرة</span></div>
          <div>${tasks || `<div class="empty-line">لا توجد مهام مسجلة.</div>`}</div>
        </div>
        <div class="drawer-section">
          <div class="drawer-section-title">${icons.tool}<span>الأدوات المنفذة</span></div>
          <div>${tools || `<div class="empty-line">لم تُنفذ أدوات بعد.</div>`}</div>
        </div>
        <div class="drawer-section">
          <div class="drawer-section-title">${icons.wave}<span>النشاط</span></div>
          <div>${activities || `<div class="empty-line">لا يوجد نشاط مسجل.</div>`}</div>
        </div>
        <div class="drawer-section drawer-danger-zone">
          <button class="btn btn-danger" data-action="employee-delete" data-id="${esc(detail.id)}">حذف الموظف وتحرير مكتبه</button>
        </div>
        <div class="drawer-section">
          <div class="drawer-section-title">${icons.message}<span>المحادثة والردود</span></div>
          <div class="chat-thread">
            ${thread || `<div class="empty-line">لا توجد رسائل بعد. أرسل رسالة وسيصلك رد الموظف هنا بعد التنفيذ.</div>`}
          </div>
          <form id="employee-message-form" data-recipient="${esc(detail.id)}" data-conversation="${esc(lastMessage?.conversation_id ?? "")}" data-parent="${esc(lastMessage?.id ?? "")}">
            <textarea name="content" rows="3" required placeholder="اكتب له المطلوب: أصلح المهام الفاشلة واشرح سبب الخطأ..."></textarea>
            <button class="btn btn-primary" type="submit">إرسال الرسالة وتنفيذ المطلوب</button>
          </form>
        </div>
      </div>`;
    this.overlay.appendChild(drawer);
    const draftField = drawer.querySelector<HTMLTextAreaElement>(
      "#employee-message-form textarea",
    );
    if (draftField && this.drawerDraft) draftField.value = this.drawerDraft;
  }

  private locationLabel(location: string): string {
    const map: Record<string, string> = {
      desk: "مكتب العمل",
      coffee: "ركن القهوة",
      meeting: "قاعة الاجتماعات",
    };
    return map[location] ?? location ?? "—";
  }

  private removeDrawer(): void {
    this.overlay.querySelectorAll('[data-drawer="true"]').forEach((element) => element.remove());
  }

  closeDrawer(): void {
    const hadDrawer = this.drawerId !== null;
    this.drawerId = null;
    this.removeDrawer();
    if (hadDrawer) this.callbacks.onSelectionCleared?.();
  }

  private async archiveEmployee(id: string): Promise<void> {
    const employee = this.state?.employees.find((item) => item.id === id);
    const confirmed = await this.confirmAction(
      "حذف الموظف",
      `سيتم إخفاء ${employee?.name ?? "الموظف"} وتحرير مكتبه. هل تريد المتابعة؟`,
      "حذف الموظف",
      "danger",
    );
    if (!confirmed) return;
    try {
      await api.archiveEmployee(id);
      this.closeDrawer();
      this.toast("تم حذف الموظف وتحرير مكتبه", "success");
      await this.callbacks.onChanged();
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر حذف الموظف", "error");
    }
  }

  private async sendEmployeeMessage(form: HTMLFormElement): Promise<void> {
    const content = String(new FormData(form).get("content") ?? "").trim();
    const recipientId = form.dataset.recipient;
    if (!content || !recipientId) return;
    const submit = form.querySelector<HTMLButtonElement>("button[type=submit]");
    if (submit) submit.disabled = true;
    try {
      await api.sendMessage({
        recipient_id: recipientId,
        content,
        conversation_id: form.dataset.conversation || undefined,
        parent_message_id: form.dataset.parent || undefined,
      });
      this.drawerDraft = "";
      form.reset();
      this.toast("تم إرسال الرسالة وتحويلها إلى مهمة. سيظهر الرد في المحادثة بعد التنفيذ.", "success", 6000);
      await this.callbacks.onChanged();
      if (this.drawerId === recipientId) await this.openEmployee(recipientId);
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر إرسال الرسالة", "error");
    } finally {
      if (submit) submit.disabled = false;
    }
  }

  private async changeAttendance(id: string, clockIn: boolean): Promise<void> {
    try {
      if (clockIn) await api.clockIn(id);
      else await api.clockOut(id);
      this.toast(clockIn ? "تم تسجيل حضور الموظف" : "تم تسجيل انصراف الموظف", "success");
      await this.callbacks.onChanged();
      await this.openEmployee(id);
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر تحديث الحضور", "error");
    }
  }

  async openTask(id: string): Promise<void> {
    this.openModal(
      `<section class="dialog">
        <div class="dialog-head">
          <div class="dialog-head-copy">
            <h2 class="dialog-title">تفاصيل المهمة</h2>
            <div class="dialog-sub">جارٍ تحميل السجل الحقيقي…</div>
          </div>
          <button class="icon-btn" data-action="close-modal">${icons.close}</button>
        </div>
        <div class="dialog-body"><div class="empty-line">جارٍ التحميل…</div></div>
      </section>`,
    );
    try {
      const task = (await api.task(id)) as unknown as TaskDetail;
      if (!this.modal) return;
      const children = (task.children ?? [])
        .map(
          (child) => `
          <div class="mini-task" data-action="task-open" data-id="${esc(child.id)}" style="cursor:pointer">
            <span class="mini-title">${esc(child.title)}</span>
            ${taskPill(child.status)}
          </div>`,
        )
        .join("");
      const tools = (task.tool_executions ?? [])
        .map(
          (tool) => `
          <div class="tool-chip">
            <code>${esc(tool.tool)}</code>
            ${taskPill(tool.status === "success" ? "completed" : tool.status === "error" ? "failed" : "running")}
            <span style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:#93a1ab">${esc(tool.result.slice(0, 80))}</span>
          </div>`,
        )
        .join("");
      const artifacts = (task.artifacts ?? [])
        .map((artifact) => {
          const previewable = PREVIEWABLE_FILE.test(artifact.name);
          return `<div class="artifact-row">
            <span class="artifact-name">${esc(artifact.name)}</span>
            ${previewable ? `<button class="btn btn-ghost" data-action="artifact-preview" data-url="${esc(artifact.url)}" data-name="${esc(artifact.name)}">معاينة</button>` : ""}
            <a class="btn btn-ghost" href="${esc(artifact.url)}" download>تنزيل</a>
          </div>`;
        })
        .join("");
      const canDecide = task.status === "awaiting_approval";
      const reassignable = !["completed", "cancelled"].includes(task.status);
      const reassignOptions = (this.state?.employees ?? [])
        .filter((employee) => !employee.archived)
        .map(
          (employee) =>
            `<option value="${esc(employee.id)}" ${employee.id === task.assigned_to ? "selected" : ""}>${esc(employee.name)} · ${esc(employee.title)}</option>`,
        )
        .join("");
      const reassignRow = reassignable
        ? `<label class="reassign-row"><span>إعادة الإسناد</span><select data-reassign="${esc(task.id)}">${reassignOptions}</select><button class="btn btn-ghost" data-action="task-reassign" data-id="${esc(task.id)}">تنفيذ</button></label>`
        : "";
      this.modal.innerHTML = `
        <section class="dialog">
          <div class="dialog-head">
            <div class="dialog-head-copy">
              <div class="task-detail-head">
                <h2 class="task-detail-title">${esc(task.title)}</h2>
                <span class="pill ${TASK_STATUS[task.status]?.tone ?? ""}">${esc(TASK_STATUS[task.status]?.label ?? task.status)}</span>
              </div>
              <div class="dialog-sub">${esc(this.employeeName(task.assigned_to))} · ${esc(modelLabel(task.model))} · ${formatDateTime(task.created_at)}</div>
            </div>
            <button class="icon-btn" data-action="close-modal">${icons.close}</button>
          </div>
          <div class="dialog-body">
            <div class="detail-block"><h4>الوصف</h4><p>${esc(task.description || "—")}</p></div>
            <div class="detail-block"><h4>معايير القبول</h4><p>${esc(task.acceptance || "—")}</p></div>
            <div class="detail-block"><h4>النتيجة المسجلة</h4><p>${esc(parseResult(task.result))}</p></div>
            ${task.error ? `<div class="detail-block"><h4>الخطأ</h4><p style="color:#ff9a9d">${esc(task.error)}</p></div>` : ""}
            ${children ? `<div class="detail-block"><h4>المهام الفرعية</h4>${children}</div>` : ""}
            ${tools ? `<div class="detail-block"><h4>الأدوات المنفذة</h4>${tools}</div>` : ""}
            ${artifacts ? `<div class="detail-block"><h4>الملفات والمخرجات</h4><div class="artifact-list">${artifacts}</div></div>` : ""}
            ${reassignRow}
            ${canDecide ? `<div class="field"><label for="decision-note">ملاحظة الموافقة أو الرفض</label><input id="decision-note" placeholder="اختياري" /></div>` : ""}
          </div>
          <div class="dialog-foot">
            ${
              canDecide
                ? `<button class="btn btn-primary" data-action="task-approve" data-id="${esc(task.id)}">${icons.checkCircle}<span>موافقة</span></button>
                   <button class="btn btn-danger" data-action="task-reject" data-id="${esc(task.id)}">${icons.xCircle}<span>رفض</span></button>`
                : ""
            }
            ${
              ["queued", "running", "awaiting_approval"].includes(task.status)
                ? `<button class="btn btn-danger" data-action="task-cancel" data-id="${esc(task.id)}">${icons.stop}<span>إيقاف المهمة</span></button>`
                : ""
            }
            ${
              task.status === "failed" || task.status === "cancelled"
                ? `<button class="btn btn-primary" data-action="task-retry" data-id="${esc(task.id)}">${icons.refresh}<span>إعادة المحاولة</span></button>`
                : ""
            }
            ${
              task.status !== "running"
                ? `<button class="btn btn-ghost" data-action="task-delete" data-id="${esc(task.id)}">${icons.close}<span>حذف</span></button>`
                : ""
            }
            <button class="btn btn-ghost" data-action="close-modal">إغلاق</button>
          </div>
        </section>`;
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر تحميل المهمة", "error");
      this.closeModal();
    }
  }

  private async decideTask(id: string, approve: boolean): Promise<void> {
    const note = this.modal?.querySelector<HTMLInputElement>("#decision-note")?.value ?? "";
    try {
      if (approve) await api.approve(id, note);
      else await api.reject(id, note);
      this.toast(approve ? "تمت الموافقة وتسجيل القرار" : "تم رفض العملية وتسجيل القرار", approve ? "success" : "warn");
      this.closeModal();
      await this.callbacks.onChanged();
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر تنفيذ القرار", "error");
    }
  }

  private async toggleBreak(id: string, onBreak: boolean): Promise<void> {
    try {
      await api.setBreak(id, onBreak);
      this.toast(onBreak ? "بدأت استراحة القهوة" : "عاد الموظف إلى مكتبه", "info");
      await this.callbacks.onChanged();
      if (this.drawerId === id) await this.openEmployee(id);
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر تغيير حالة الاستراحة", "error");
    }
  }

  private async changeModel(id: string, model: string, select: HTMLSelectElement): Promise<void> {
    select.disabled = true;
    try {
      await api.setModel(id, model);
      this.toast(`تم تغيير النموذج إلى ${modelLabel(model)}`, "success");
      await this.callbacks.onChanged();
      if (this.drawerId === id) await this.openEmployee(id);
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر تغيير النموذج", "error");
      select.disabled = false;
    }
  }

  private employeePill(employee: Employee): string {
    if (!employee.online) return `<span class="pill red">متوقف</span>`;
    const tone =
      employee.status === "break" || employee.status === "waiting"
        ? "amber"
        : employee.status === "meeting" || employee.status === "talking" || employee.status === "thinking"
          ? "blue"
          : "green";
    return `<span class="pill ${tone}">${esc(statusLabel(employee.status))}</span>`;
  }

  private employeeName(id: string | null | undefined): string {
    if (!id) return "—";
    if (id === "ceo") return "المدير التنفيذي";
    return this.state?.employees.find((employee) => employee.id === id)?.name ?? id;
  }

  setOrbitActive(active: boolean): void {
    const button = this.root.querySelector<HTMLElement>('[data-camera="orbit"]');
    if (!button) return;
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", active ? "true" : "false");
  }

  toast(message: string, tone: "success" | "error" | "warn" | "info" = "info", ttl = 4200): void {
    const now = Date.now();
    if (message === this.lastToastMessage && now - this.lastToastAt < 2500) return;
    this.lastToastMessage = message;
    this.lastToastAt = now;
    const toast = document.createElement("div");
    toast.className = `toast ${tone}`;
    const icon = tone === "success" ? icons.checkCircle : tone === "error" ? icons.xCircle : tone === "warn" ? icons.hourglass : icons.shield;
    toast.innerHTML = `<span class="toast-icon">${icon}</span><span>${esc(message)}</span>`;
    this.toastStack.appendChild(toast);
    while (this.toastStack.children.length > 4) this.toastStack.firstElementChild?.remove();
    window.setTimeout(() => {
      toast.style.opacity = "0";
      toast.style.transform = "translateY(-8px)";
      toast.style.transition = "opacity .25s ease, transform .25s ease";
      window.setTimeout(() => toast.remove(), 260);
    }, ttl);
  }

  notifyEvent(event: LiveEvent): void {
    if (SILENT_EVENT_TYPES.has(event.type)) return;
    this.pushLiveActivity(event);
    if (this.drawerId) {
      const data = (event.data ?? {}) as Record<string, unknown>;
      const relatesToDrawer =
        event.employee_id === this.drawerId ||
        data.to === this.drawerId ||
        data.from === this.drawerId;
      const arrivedReply =
        event.type === "agent.message_sent" &&
        data.reply === true &&
        relatesToDrawer;
      const finishedTask =
        (event.type === "agent.task_completed" || event.type === "agent.task_failed") &&
        event.employee_id === this.drawerId;
      if (arrivedReply || finishedTask) this.refreshDrawerSoon();
    }
    const employee = event.employee_id ? this.employeeName(event.employee_id) : "";
    if (event.type === "agent.task_completed") {
      this.toast(`${employee}: ${event.message ?? "اكتملت المهمة"}`, "success");
    } else if (event.type === "agent.task_failed") {
      this.toast(`${employee}: ${event.message ?? "فشلت المهمة"}`, "error", 6000);
    } else if (event.type === "agent.approval_requested") {
      this.toast(`${employee}: ${event.message ?? "طلب موافقة جديد"}`, "warn", 6000);
    } else if (event.type === "system.paused") {
      this.toast("تم إيقاف الوكلاء مؤقتاً", "warn");
    } else if (event.type === "system.resumed") {
      this.toast("تم استئناف عمل الوكلاء", "success");
    } else if (event.type === "system.stopped") {
      this.toast("تم إيقاف جميع الوكلاء", "error");
    } else if (event.type === "agent.model_changed") {
      this.toast(event.message ?? "تم تغيير النموذج", "info");
    } else if (event.type === "agent.meeting_started") {
      this.toast(event.message ?? "بدأ اجتماع جديد", "info", 6000);
    } else if (event.type === "agent.meeting_ended") {
      const created = Array.isArray(event.data?.action_items) ? event.data.action_items.length : 0;
      const skipped = Array.isArray(event.data?.skipped_assignees)
        ? event.data.skipped_assignees.length
        : 0;
      const suffix = created ? ` · ${created} مهمة جديدة` : "";
      const warning = skipped ? ` · ${skipped} مسند متجاهل` : "";
      this.toast(`${event.message ?? "انتهى الاجتماع"}${suffix}${warning}`, "success", 6000);
    } else if (event.type === "system.recovered") {
      this.toast(event.message ?? "تمت استعادة الجلسة السابقة", "warn", 7000);
    } else if (event.type === "system.backup_created") {
      this.toast(event.message ?? "أُنشئت نسخة احتياطية", "success");
    } else if (event.type === "system.settings_updated") {
      this.toast(event.message ?? "تم تحديث الإعدادات", "info");
    } else if (event.type.startsWith("employee.")) {
      this.toast(event.message ?? "تم تحديث بيانات الموظف", "info");
    } else if (event.type.startsWith("task.")) {
      this.toast(event.message ?? "تم تحديث المهمة", "info");
    } else if (event.type.startsWith("skill.")) {
      this.toast(event.message ?? "تم تحديث المهارات", "info");
    }
  }

  private removeModal(): void {
    if (this.modal) {
      this.modal.remove();
      this.modal = null;
    }
  }

  private openModal(innerHtml: string): void {
    this.removeModal();
    const backdrop = document.createElement("div");
    backdrop.className = "modal-backdrop";
    backdrop.innerHTML = innerHtml;
    this.overlay.appendChild(backdrop);
    this.modal = backdrop;
  }

  closeModal(): void {
    this.activityDetailId = null;
    if (this.confirmResolver) {
      const resolver = this.confirmResolver;
      this.confirmResolver = null;
      resolver(false);
    }
    this.removeModal();
  }

  private confirmAction(title: string, body: string, confirmLabel: string, tone: "danger" | "primary"): Promise<boolean> {
    this.closeModal();
    return new Promise<boolean>((resolve) => {
      this.confirmResolver = resolve;
      this.openModal(
        `<section class="dialog" style="width:min(520px,90vw)">
          <div class="dialog-head">
            <div class="dialog-head-copy">
              <h2 class="dialog-title">${esc(title)}</h2>
              <div class="dialog-sub">${esc(body)}</div>
            </div>
            <button class="icon-btn" data-action="confirm-no">${icons.close}</button>
          </div>
          <div class="dialog-foot">
            <button class="btn ${tone === "danger" ? "btn-danger" : "btn-primary"}" data-action="confirm-yes">${esc(confirmLabel)}</button>
            <button class="btn btn-ghost" data-action="confirm-no">إلغاء</button>
          </div>
        </section>`,
      );
    });
  }

  private resolveConfirm(value: boolean): void {
    const resolver = this.confirmResolver;
    this.confirmResolver = null;
    this.removeModal();
    resolver?.(value);
  }
}
