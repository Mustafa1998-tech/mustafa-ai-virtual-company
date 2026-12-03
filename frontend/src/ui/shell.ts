import { api } from "../services/api";
import type {
  Activity,
  Employee,
  EmployeeDetail,
  LiveEvent,
  OllamaModel,
  ReportData,
  Snapshot,
  Task,
} from "../types";
import { icons } from "../components/icons";

type PageTab = "office" | "employees" | "dashboard" | "reports" | "settings";

interface TaskDetail extends Task {
  children: Task[];
  tool_executions: Array<{ id: string; tool: string; status: string; result: string }>;
  artifacts?: Array<{ name: string; path: string; url: string }>;
}

interface ShellCallbacks {
  onControl: (action: "pause" | "resume" | "stop") => void;
  onCamera: (action: "home" | "in" | "out" | "focus" | "orbit") => void;
  onChanged: () => Promise<void> | void;
  onSelectionCleared?: () => void;
}

const NAV_ITEMS: Array<{ tab: PageTab; label: string; icon: string }> = [
  { tab: "office", label: "المكتب الافتراضي", icon: icons.navHome },
  { tab: "dashboard", label: "لوحة التحكم", icon: icons.navGrid },
  { tab: "reports", label: "التقارير", icon: icons.navChart },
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
};

const TASK_STATUS: Record<string, { label: string; tone: string }> = {
  queued: { label: "في الانتظار", tone: "amber" },
  running: { label: "قيد التنفيذ", tone: "blue" },
  completed: { label: "مكتملة", tone: "green" },
  failed: { label: "فاشلة", tone: "red" },
  awaiting_approval: { label: "بانتظار الموافقة", tone: "amber" },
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
        <div class="panel-head"><h2>النشاط المباشر</h2><span class="panel-icon">${icons.wave}</span></div>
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
      } else if (action === "camera") {
        this.callbacks.onCamera((target.dataset.camera as "home" | "in" | "out" | "focus" | "orbit") ?? "home");
      } else if (action === "task-open") {
        const id = target.dataset.id;
        if (id) void this.openTask(id);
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
      } else if (action === "task-approve") {
        const id = target.dataset.id;
        if (id) void this.decideTask(id, true);
      } else if (action === "task-reject") {
        const id = target.dataset.id;
        if (id) void this.decideTask(id, false);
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
    const list = this.root.querySelector<HTMLElement>("[data-activity-list]");
    if (!list) return;
    const rows = activities.slice(0, 4);
    if (rows.length === 0) {
      list.innerHTML = `<div class="empty-line">سيظهر النشاط الحقيقي للموظفين هنا مباشرة.</div>`;
      return;
    }
    list.innerHTML = rows
      .map(
        (activity) => `
        <div class="activity-row">
          <span class="activity-time">${formatTime(activity.created_at)}</span>
          <span class="activity-text" title="${esc(activity.message)}">${esc(activity.message)}</span>
        </div>`,
      )
      .join("");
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
    if (tab === "employees") this.openEmployees();
    else if (tab === "dashboard") this.openDashboard();
    else if (tab === "reports") void this.openReports();
    else this.openSettings();
  }

  private openEmployees(): void {
    const employees = this.state?.employees ?? [];
    const rows = employees.map((employee) => `<div class="mini-task"><span class="mini-title">${esc(employee.name)} · ${esc(employee.title)}</span>${this.employeePill(employee)}<button class="btn btn-ghost" data-action="employee-open" data-id="${esc(employee.id)}">تفاصيل</button></div>`).join("");
    this.openModal(`<section class="dialog" data-page="employees"><div class="dialog-head"><div class="dialog-head-copy"><h2 class="dialog-title">إدارة الموظفين</h2><div class="dialog-sub">الموظفون الافتراضيون وحالات التجهيز</div></div><button class="icon-btn" data-action="close-modal">${icons.close}</button></div><div class="dialog-body"><div class="dialog-foot" style="justify-content:flex-start"><button class="btn btn-primary" data-action="hire-open">${icons.plus}<span>إضافة موظف جديد</span></button></div>${rows || `<div class="empty-line">لا يوجد موظفون.</div>`}</div></section>`);
    this.modal?.addEventListener("click", (event) => { if ((event.target as HTMLElement).closest("[data-action=hire-open]")) void this.openHireEmployee(); });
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

  private async openReports(): Promise<void> {
    const artifacts = "";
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
    try {
      const report = await api.reports();
      if (!this.modal) return;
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
        .slice(0, 12)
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
      if (!this.modal) return;
      this.modal.innerHTML = `
        <section class="dialog wide">
          <div class="dialog-head">
            <div class="dialog-head-copy">
              <h2 class="dialog-title">التقارير</h2>
              <div class="dialog-sub">آخر تحديث ${formatDateTime(report.generated_at)}</div>
            </div>
            <button class="icon-btn" data-action="close-modal">${icons.close}</button>
          </div>
          <div class="dialog-body">
            <div class="page-grid">
              <div class="metric-card"><div class="metric-label">المكتملة</div><div class="metric-value green">${report.totals.completed}</div></div>
              <div class="metric-card"><div class="metric-label">الفاشلة</div><div class="metric-value red">${report.totals.failed}</div></div>
              <div class="metric-card"><div class="metric-label">الموظفون</div><div class="metric-value">${report.by_agent.length}</div></div>
              <div class="metric-card"><div class="metric-label">نسبة النجاح</div><div class="metric-value">${this.successRate(report)}%</div></div>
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
          </div>
          <div class="detail-block"><h4>الملفات والمخرجات</h4>${artifacts ? `<div class="artifact-list">${artifacts}</div>` : `<p>لا توجد ملفات مرتبطة بهذه المهمة.</p>`}</div>
          <div class="dialog-foot">
            <button class="btn btn-ghost" data-action="close-modal">إغلاق</button>
          </div>
        </section>`;
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر تحميل التقارير", "error");
      this.closeModal();
    }
  }

  private successRate(report: ReportData): string {
    const total = report.totals.completed + report.totals.failed;
    if (total === 0) return "—";
    return String(Math.round((report.totals.completed / total) * 100));
  }

  private openSettings(): void {
    const state = this.state;
    if (!state) return;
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
    const ollama = state.system.ollama;
    this.openModal(
      `<section class="dialog wide">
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
          <h3 class="section-title">النماذج المحلية</h3>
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
      </section>`,
    );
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
          <div class="drawer-section-title">${icons.message}<span>مراسلة الموظف وتكليفه</span></div>
          <form id="employee-message-form" data-recipient="${esc(detail.id)}">
            <textarea name="content" rows="3" required placeholder="اكتب له المطلوب: أصلح المهام الفاشلة واشرح سبب الخطأ..."></textarea>
            <button class="btn btn-primary" type="submit">إرسال الرسالة وتنفيذ المطلوب</button>
          </form>
        </div>
      </div>`;
    this.overlay.appendChild(drawer);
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
      await api.sendMessage({ recipient_id: recipientId, content });
      form.reset();
      this.toast("تم إرسال الرسالة وتحويلها إلى مهمة للموظف", "success");
      await this.callbacks.onChanged();
    } catch (error) {
      this.toast(error instanceof Error ? error.message : "تعذر إرسال الرسالة", "error");
    } finally {
      if (submit) submit.disabled = false;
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
        .map((artifact) => `<div class="artifact-row"><span class="artifact-name">${esc(artifact.name)}</span><a class="btn btn-ghost" href="${esc(artifact.url)}" download>تنزيل</a>${artifact.name.toLowerCase().endsWith(".pdf") ? `<button class="btn btn-ghost" data-action="artifact-preview" data-url="${esc(artifact.url)}" data-name="${esc(artifact.name)}">معاينة</button>` : ""}</div>`)
        .join("");
      const canDecide = task.status === "awaiting_approval";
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
            ${canDecide ? `<div class="field"><label for="decision-note">ملاحظة الموافقة أو الرفض</label><input id="decision-note" placeholder="اختياري" /></div>` : ""}
          </div>
          <div class="dialog-foot">
            ${
              canDecide
                ? `<button class="btn btn-primary" data-action="task-approve" data-id="${esc(task.id)}">${icons.checkCircle}<span>موافقة</span></button>
                   <button class="btn btn-danger" data-action="task-reject" data-id="${esc(task.id)}">${icons.xCircle}<span>رفض</span></button>`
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
