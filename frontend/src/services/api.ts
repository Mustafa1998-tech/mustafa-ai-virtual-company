const BASE = "";

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch(`${BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(options?.headers ?? {}) },
    ...options,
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

export const api = {
  state: () => request<import("../types").Snapshot>("/api/state"),
  health: () => request<Record<string, unknown>>("/api/health"),
  employee: (id: string) => request<import("../types").EmployeeDetail>(`/api/employees/${id}`),
  archiveEmployee: (id: string) => request<{ ok: boolean }>(`/api/employees/${id}/archive`, { method: "POST" }),
  sendMessage: (payload: { recipient_id: string; content: string; sender_id?: string }) =>
    request<{ id: string; task_id: string }>("/api/messages", { method: "POST", body: JSON.stringify(payload) }),
  models: () =>
    request<{ ollama: Record<string, unknown>; models: import("../types").OllamaModel[] }>("/api/models"),
  createMission: (payload: { title: string; description: string; acceptance: string }) =>
    request<import("../types").Task>("/api/tasks", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  setModel: (id: string, model: string) =>
    request<import("../types").Employee>(`/api/employees/${id}/model`, {
      method: "PATCH",
      body: JSON.stringify({ model }),
    }),
  setBreak: (id: string, onBreak: boolean) =>
    request<{ ok: boolean }>(`/api/employees/${id}/break`, {
      method: "POST",
      body: JSON.stringify({ on_break: onBreak }),
    }),
  pause: () => request<{ ok: boolean }>("/api/control/pause", { method: "POST" }),
  resume: () => request<{ ok: boolean }>("/api/control/resume", { method: "POST" }),
  stop: () => request<{ ok: boolean }>("/api/control/stop", { method: "POST" }),
  startMeeting: (payload: { title: string; participants: string[] }) =>
    request<{ id: string; title: string; participants: string[] }>("/api/meetings", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  endMeeting: (id: string) => request<{ ok: boolean }>(`/api/meetings/${id}/end`, { method: "POST" }),
  reports: () => request<import("../types").ReportData>("/api/reports"),
  task: (id: string) => request<Record<string, unknown>>(`/api/tasks/${id}`),
  approve: (id: string, note = "") =>
    request<import("../types").Task>(`/api/tasks/${id}/approve`, {
      method: "POST",
      body: JSON.stringify({ note }),
    }),
  reject: (id: string, note = "") =>
    request<import("../types").Task>(`/api/tasks/${id}/reject`, {
      method: "POST",
      body: JSON.stringify({ note }),
    }),
  activity: () => request<import("../types").Activity[]>("/api/activity?limit=80"),
  hireEmployee: (payload: unknown) => request<import("../types").Employee>("/api/employees", { method: "POST", body: JSON.stringify(payload) }),
  skills: () => request<Array<{ id: string; name: string; description: string; version: string; category: string }>>("/api/skills"),
  workstations: () => request<Array<Record<string, unknown>>>("/api/office/workstations"),
};
