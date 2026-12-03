export type AgentStatus =
  | "offline"
  | "idle"
  | "waiting"
  | "walking"
  | "thinking"
  | "typing"
  | "talking"
  | "meeting"
  | "break"
  | "working"
  | "error";

export type AnimationState =
  | "idle"
  | "walking"
  | "thinking"
  | "typing"
  | "talking"
  | "meeting"
  | "coffee"
  | "celebrate"
  | "offline";

export interface Employee {
  id: string;
  name: string;
  name_en: string;
  title: string;
  title_en: string;
  model: string;
  status: AgentStatus;
  animation_state: AnimationState;
  online: boolean;
  current_task_id: string | null;
  location: string;
  avatar_key: string;
  desk: { x: number; y: number; z: number };
  facing: number;
  responsibilities: string[];
  department?: string;
  description?: string;
  workspace_path?: string;
  provisioning_status?: string;
  archived?: boolean;
  is_manager?: boolean;
  office_type?: "shared" | "private" | string;
}

export interface Task {
  id: string;
  title: string;
  description: string;
  acceptance: string;
  status: "queued" | "running" | "completed" | "failed" | "awaiting_approval" | string;
  priority: number;
  assigned_to: string | null;
  created_by: string;
  parent_task_id: string | null;
  model: string;
  result: string;
  error: string;
  steps: number;
  created_at: string | null;
  started_at: string | null;
  completed_at: string | null;
}

export interface Activity {
  id: string;
  type: string;
  employee_id: string | null;
  task_id: string | null;
  message: string;
  data: Record<string, unknown>;
  created_at: string;
}

export interface Message {
  id: string;
  sender_id: string;
  recipient_id: string;
  task_id: string | null;
  content: string;
  created_at: string;
}

export interface OllamaModel {
  name: string;
  size: number;
  parameter_size: string;
  family: string;
  modified_at: string;
}

export interface Stats {
  total_employees: number;
  active_employees: number;
  working_employees: number;
  waiting_employees: number;
  break_employees: number;
  active_tasks: number;
  completed_tasks: number;
  failed_tasks: number;
}

export interface SystemInfo {
  paused: boolean;
  stopped: boolean;
  ollama: {
    connected: boolean;
    base_url: string;
    version?: string;
    model_count: number;
    error?: string;
  };
  models: OllamaModel[];
}

export interface Snapshot {
  employees: Employee[];
  tasks: Task[];
  current_tasks: Task[];
  activities: Activity[];
  messages: Message[];
  meetings: Array<{ id: string; title: string; participants: string[] }>;
  stats: Stats;
  system: SystemInfo;
}

export interface EmployeeDetail extends Employee {
  tasks: Task[];
  activities: Activity[];
  messages: Message[];
  tool_executions: Array<{
    id: string;
    tool: string;
    status: string;
    result: string;
    created_at: string;
  }>;
}

export interface LiveEvent {
  type: string;
  employee_id?: string | null;
  task_id?: string | null;
  message?: string;
  data?: Record<string, unknown>;
  timestamp?: string;
}

export interface ReportData {
  generated_at: string;
  by_agent: Array<{
    employee_id: string;
    name: string;
    completed: number;
    failed: number;
    latest: Task | null;
  }>;
  recent: Task[];
  totals: { completed: number; failed: number };
}
