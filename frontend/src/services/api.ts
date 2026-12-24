import type {
  Artifact,
  AuditResponse,
  BackupInfo,
  CompanySettings,
  Employee,
  EmployeeDetail,
  Meeting,
  Conversation,
  ConversationMessage,
  Presentation,
  OllamaModel,
  PendingAction,
  ReportData,
  SettingsResponse,
  Skill,
  Snapshot,
  Task,
  TaskDependencySummary,
  ToolInfo,
  Workflow,
  WorkflowRun,
  WorkflowTemplate,
  MemoryEntry,
  MemorySearchResult,
  MemoryStats,
  PlanningGraph,
} from "../types";

const BASE = "";

export function storedApiKey(): string {
  try {
    return window.localStorage.getItem("enterprise_api_key") ?? "";
  } catch {
    return "";
  }
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const key = storedApiKey();
  const response = await fetch(`${BASE}${path}`, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(key ? { "X-API-Key": key } : {}),
      ...(options?.headers ?? {}),
    },
  });
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = await response.json();
      detail = body.detail ?? detail;
    } catch {
      /* ignore */
    }
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

function query(params: Record<string, string | number | boolean | null | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === null || value === undefined || value === "") continue;
    search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

export const api = {
  state: () => request<Snapshot>("/api/state"),
  health: () => request<Record<string, unknown>>("/api/health"),
  createGoal: (prompt: string, approveOverLimit = false) =>
    request<{
      goal_id: string;
      title: string;
      status: string;
      regulated: boolean;
      agents: Array<{
        employee_id: string; name: string; title: string;
        created: boolean; reused: boolean; regulated: boolean;
      }>;
      tasks: Array<{
        task_id: string; title: string; assigned_name: string; status: string;
      }>;
    }>("/api/goals", {
      method: "POST",
      body: JSON.stringify({ prompt, approve_over_limit: approveOverLimit, auto_execute: true }),
    }),
  browserHealth: () =>
    request<{ runtime: string; running_sessions: number; queued_sessions: number }>(
      "/api/browser/health",
    ),
  browserSessions: () =>
    request<Array<{ id: string; status: string; current_url: string; runtime: string }>>(
      "/api/browser/sessions",
    ),
  createBrowserSession: () =>
    request<{ id: string; status: string }>("/api/browser/sessions", {
      method: "POST",
      body: JSON.stringify({}),
    }),
  stopBrowserSession: (id: string) =>
    request(`/api/browser/sessions/${id}/stop`, { method: "POST" }),
  resumeBrowserSession: (id: string) =>
    request(`/api/browser/sessions/${id}/resume`, { method: "POST" }),
  metrics: () =>
    request<{
      tasks: {
        total: number;
        by_status: Record<string, number>;
        success_rate: number | null;
        pending_approvals: number;
        avg_completion_seconds: number | null;
      };
      employees: { total: number; online: number; working: number };
      tool_executions: { total: number; error_rate: number | null };
    }>("/api/metrics"),
  employees: (includeArchived = false) =>
    request<Employee[]>(`/api/employees${query({ include_archived: includeArchived })}`),
  employee: (id: string) => request<EmployeeDetail>(`/api/employees/${encodeURIComponent(id)}`),
  updateEmployee: (id: string, payload: Record<string, unknown>) =>
    request<Employee>(`/api/employees/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  archiveEmployee: (id: string) =>
    request<{ ok: boolean }>(`/api/employees/${encodeURIComponent(id)}/archive`, { method: "POST" }),
  restoreEmployee: (id: string) =>
    request<Employee>(`/api/employees/${encodeURIComponent(id)}/restore`, { method: "POST" }),
  permissions: (id: string) =>
    request<Array<{ tool_name: string; permission_level: string }>>(
      `/api/employees/${encodeURIComponent(id)}/permissions`,
    ),
  setPermissions: (id: string, tools: string[]) =>
    request<{ ok: boolean; tools: string[]; ignored: string[] }>(
      `/api/employees/${encodeURIComponent(id)}/permissions`,
      { method: "PUT", body: JSON.stringify({ tools }) },
    ),
  attachSkill: (id: string, skillId: string) =>
    request<{ ok: boolean }>(`/api/employees/${encodeURIComponent(id)}/skills`, {
      method: "POST",
      body: JSON.stringify({ skill_id: skillId }),
    }),
  detachSkill: (id: string, skillId: string) =>
    request<{ ok: boolean }>(
      `/api/employees/${encodeURIComponent(id)}/skills/${encodeURIComponent(skillId)}`,
      { method: "DELETE" },
    ),
  sendMessage: (payload: { recipient_id: string; content: string; sender_id?: string; conversation_id?: string; message_type?: string; idempotency_key?: string; parent_message_id?: string }) =>
    request<{ id: string; task_id: string }>("/api/messages", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  clockIn: (id: string) => request<{ status: string }>(`/api/workforce/attendance/clock-in/${id}`, { method: "POST" }),
  clockOut: (id: string) => request<{ status: string }>(`/api/workforce/attendance/clock-out/${id}`, { method: "POST" }),
  models: () => request<{ ollama: Record<string, unknown>; models: OllamaModel[] }>("/api/models"),
  tools: () => request<ToolInfo[]>("/api/tools"),
  createMission: (payload: { title: string; description: string; acceptance: string }) =>
    request<Task>("/api/tasks", { method: "POST", body: JSON.stringify(payload) }),
  tasks: (params: Record<string, string | number | null | undefined> = {}) =>
    request<Task[]>(`/api/tasks${query(params)}`),
  task: (id: string) => request<Record<string, unknown>>(`/api/tasks/${encodeURIComponent(id)}`),
  updateTask: (id: string, payload: Record<string, unknown>) =>
    request<Task>(`/api/tasks/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  cancelTask: (id: string) =>
    request<{ ok: boolean }>(`/api/tasks/${encodeURIComponent(id)}/cancel`, { method: "POST" }),
  retryTask: (id: string) =>
    request<Task>(`/api/tasks/${encodeURIComponent(id)}/retry`, { method: "POST" }),
  reassignTask: (id: string, assignee: string, note = "") =>
    request<Task>(`/api/tasks/${encodeURIComponent(id)}/reassign`, {
      method: "POST",
      body: JSON.stringify({ assignee, note }),
    }),
  deleteTask: (id: string) =>
    request<{ ok: boolean }>(`/api/tasks/${encodeURIComponent(id)}`, { method: "DELETE" }),
  approvals: () =>
    request<Array<Task & { pending_action: PendingAction; employee: string | null }>>(
      "/api/approvals",
    ),
  approve: (id: string, note = "") =>
    request<{ ok: boolean; approved: boolean; executed: boolean }>(
      `/api/tasks/${encodeURIComponent(id)}/approve`,
      { method: "POST", body: JSON.stringify({ note }) },
    ),
  reject: (id: string, note = "") =>
    request<{ ok: boolean; approved: boolean }>(`/api/tasks/${encodeURIComponent(id)}/reject`, {
      method: "POST",
      body: JSON.stringify({ note }),
    }),
  artifactUrl: (taskId: string, path: string) =>
    `/api/tasks/${encodeURIComponent(taskId)}/artifacts/${path.split("/").map(encodeURIComponent).join("/")}`,
  setModel: (id: string, model: string) =>
    request<Employee>(`/api/employees/${encodeURIComponent(id)}/model`, {
      method: "PATCH",
      body: JSON.stringify({ model }),
    }),
  setBreak: (id: string, onBreak: boolean) =>
    request<{ ok: boolean }>(`/api/employees/${encodeURIComponent(id)}/break`, {
      method: "POST",
      body: JSON.stringify({ on_break: onBreak }),
    }),
  pause: () => request<{ ok: boolean }>("/api/control/pause", { method: "POST" }),
  resume: () => request<{ ok: boolean }>("/api/control/resume", { method: "POST" }),
  stop: () => request<{ ok: boolean }>("/api/control/stop", { method: "POST" }),
  meetings: (activeOnly = false) =>
    request<Meeting[]>(`/api/meetings${query({ active_only: activeOnly })}`),
  startMeeting: (payload: { title: string; agenda: string; participants: string[] }) =>
    request<Meeting>("/api/meetings", { method: "POST", body: JSON.stringify(payload) }),
  endMeeting: (
    id: string,
    payload: {
      minutes: string;
      action_items: Array<{ title: string; assignee: string; description?: string; acceptance?: string }>;
    },
  ) =>
    request<{
      ok: boolean;
      meeting_id: string;
      minutes: string;
      action_items: Array<{ task_id: string; assignee: string; title: string }>;
      skipped_assignees: string[];
    }>(`/api/meetings/${encodeURIComponent(id)}/end`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  conversations: (activeOnly = false) =>
    request<{ conversations: Conversation[] }>(`/api/conversations${query({ active_only: activeOnly })}`),
  startConversation: (payload: {
    kind: Conversation["kind"];
    topic?: string;
    context?: string;
    participants: string[];
    started_by?: string;
    task_id?: string | null;
    project_ref?: string;
    max_turns?: number;
  }) => request<Conversation>("/api/conversations", { method: "POST", body: JSON.stringify(payload) }),
  conversation: (id: string) => request<Conversation>(`/api/conversations/${encodeURIComponent(id)}`),
  addConversationMessage: (id: string, payload: { speaker_id: string; content: string; kind?: "text" | "system"; meta?: Record<string, unknown> }) =>
    request<ConversationMessage>(`/api/conversations/${encodeURIComponent(id)}/messages`, { method: "POST", body: JSON.stringify(payload) }),
  endConversation: (id: string, reason = "completed") =>
    request<Conversation>(`/api/conversations/${encodeURIComponent(id)}/end`, { method: "POST", body: JSON.stringify({ reason }) }),
  presentations: (status?: string) => request<{ presentations: Presentation[] }>(`/api/presentations${query({ status: status || null })}`),
  createPresentation: (payload: Partial<Presentation> & { title: string; presenter_employee_id: string }) =>
    request<Presentation>("/api/presentations", { method: "POST", body: JSON.stringify(payload) }),
  updatePresentation: (id: string, payload: Partial<Presentation>) =>
    request<Presentation>(`/api/presentations/${encodeURIComponent(id)}`, { method: "PATCH", body: JSON.stringify(payload) }),
  presentationAction: (id: string, action: "schedule" | "ready" | "start" | "cancel" | "complete", payload: Record<string, unknown> = {}) =>
    request<Presentation>(`/api/presentations/${encodeURIComponent(id)}/${action}`, { method: "POST", body: JSON.stringify(payload) }),
  presentationSlide: (id: string, slide_index: number) =>
    request<Presentation>(`/api/presentations/${encodeURIComponent(id)}/slide`, { method: "POST", body: JSON.stringify({ slide_index }) }),
  reports: (params: { start?: string; end?: string; employee_id?: string } = {}) =>
    request<ReportData>(`/api/reports${query(params)}`),
  reportsCsvUrl: (params: { start?: string; end?: string; employee_id?: string } = {}) =>
    `/api/reports.csv${query(params)}`,
  artifactsUrl: (taskId: string, name: string) =>
    `/api/tasks/${encodeURIComponent(taskId)}/artifacts/${encodeURIComponent(name)}`,
  audit: (params: Record<string, string | number | null | undefined> = {}) =>
    request<AuditResponse>(`/api/audit${query(params)}`),
  auditCsvUrl: (params: Record<string, string | number | null | undefined> = {}) =>
    `/api/audit.csv${query(params)}`,
  settings: () => request<SettingsResponse>("/api/settings"),
  updateSettings: (values: Partial<CompanySettings>) =>
    request<{ ok: boolean; values: CompanySettings }>("/api/settings", {
      method: "PUT",
      body: JSON.stringify({ values }),
    }),
  backups: () => request<BackupInfo[]>("/api/backups"),
  createBackup: () =>
    request<{ ok: boolean; name: string; size: number }>("/api/backups", { method: "POST" }),
  backupUrl: (name: string) => `/api/backups/${encodeURIComponent(name)}`,
  activity: () => request<import("../types").Activity[]>("/api/activity?limit=80"),
  hireEmployee: (payload: unknown) =>
    request<Employee>("/api/employees", { method: "POST", body: JSON.stringify(payload) }),
  skills: (includeArchived = true) =>
    request<Skill[]>(`/api/skills${query({ include_archived: includeArchived })}`),
  createSkill: (payload: {
    name: string;
    description?: string;
    version?: string;
    category?: string;
    content: string;
  }) => request<Skill>("/api/skills", { method: "POST", body: JSON.stringify(payload) }),
  deleteSkill: (id: string) =>
    request<{ ok: boolean }>(`/api/skills/${encodeURIComponent(id)}`, { method: "DELETE" }),
  workstations: () => request<Array<Record<string, unknown>>>("/api/office/workstations"),
  audioStatus: () => request<import("../types").AudioStatus>("/api/audio/status"),
  audioProfiles: () => request<{ profiles: import("../types").VoiceProfile[] }>("/api/audio/profiles"),
  updateAudioProfile: (employeeId: string, payload: Partial<import("../types").VoiceProfile>) =>
    request<import("../types").VoiceProfile>(`/api/audio/profiles/${encodeURIComponent(employeeId)}`, { method: "PUT", body: JSON.stringify(payload) }),
  speak: (employeeId: string, text: string) =>
    request<import("../types").SpeechResponse>("/api/audio/speak", { method: "POST", body: JSON.stringify({ employee_id: employeeId, text }) }),
  planningGraph: (limit = 200) => request<PlanningGraph>(`/api/planning/graph${query({ limit })}`),
  taskDependencies: (id: string) =>
    request<{
      task_id: string;
      depends_on: TaskDependencySummary[];
      dependents: TaskDependencySummary[];
    }>(`/api/tasks/${encodeURIComponent(id)}/dependencies`),
  addTaskDependency: (id: string, dependsOnTaskId: string) =>
    request<{ task_id: string; depends_on_task_id: string; status: string }>(
      `/api/tasks/${encodeURIComponent(id)}/dependencies`,
      { method: "POST", body: JSON.stringify({ depends_on_task_id: dependsOnTaskId }) },
    ),
  removeTaskDependency: (id: string, dependsOnTaskId: string) =>
    request<{ ok: boolean }>(
      `/api/tasks/${encodeURIComponent(id)}/dependencies/${encodeURIComponent(dependsOnTaskId)}`,
      { method: "DELETE" },
    ),
  scheduleTask: (id: string, scheduledAt: string | null) =>
    request<{ task_id: string; scheduled_at: string | null; status: string }>(
      `/api/tasks/${encodeURIComponent(id)}/schedule`,
      { method: "POST", body: JSON.stringify({ scheduled_at: scheduledAt }) },
    ),
  workflowTemplates: () => request<WorkflowTemplate[]>("/api/workflows/templates"),
  workflows: (limit = 100) => request<Workflow[]>(`/api/workflows${query({ limit })}`),
  createWorkflow: (payload: {
    name: string;
    description?: string;
    template_key?: string;
    steps?: Array<{
      key: string;
      title: string;
      role: string;
      description?: string;
      acceptance?: string;
      depends_on?: string[];
    }>;
  }) => request<Workflow>("/api/workflows", { method: "POST", body: JSON.stringify(payload) }),
  deleteWorkflow: (id: string) =>
    request<{ ok: boolean }>(`/api/workflows/${encodeURIComponent(id)}`, { method: "DELETE" }),
  workflowRuns: (params: { workflow_id?: string; limit?: number } = {}) =>
    request<WorkflowRun[]>(`/api/workflows/runs${query(params)}`),
  workflowRun: (id: string) => request<WorkflowRun>(`/api/workflows/runs/${encodeURIComponent(id)}`),
  startWorkflowRun: (id: string, payload: { context?: string; triggered_by?: string } = {}) =>
    request<WorkflowRun>(`/api/workflows/${encodeURIComponent(id)}/runs`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  startTemplateRun: (templateKey: string, payload: { context?: string; triggered_by?: string } = {}) =>
    request<WorkflowRun>(`/api/workflows/templates/${encodeURIComponent(templateKey)}/runs`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  cancelWorkflowRun: (id: string, note = "") =>
    request<WorkflowRun>(`/api/workflows/runs/${encodeURIComponent(id)}/cancel`, {
      method: "POST",
      body: JSON.stringify({ note }),
    }),
  memory: (params: { query?: string; kind?: string; employee_id?: string; limit?: number } = {}) =>
    request<MemorySearchResult>(`/api/memory${query(params)}`),
  addMemory: (payload: {
    kind?: string;
    title: string;
    content: string;
    employee_id?: string | null;
    task_id?: string | null;
    tags?: string[];
    importance?: number;
    embed?: boolean;
  }) =>
    request<MemoryEntry>("/api/memory", { method: "POST", body: JSON.stringify(payload) }),
  deleteMemory: (id: string) =>
    request<{ ok: boolean }>(`/api/memory/${encodeURIComponent(id)}`, { method: "DELETE" }),
  memoryStats: () => request<MemoryStats>("/api/memory/stats"),
};

export type { Artifact };
