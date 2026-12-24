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
  | "planning"
  | "typing"
  | "coding"
  | "testing"
  | "reviewing"
  | "talking"
  | "meeting"
  | "coffee"
  | "celebrate"
  | "waiting"
  | "error"
  | "handoff"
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
  origin?: "seed" | "dynamic" | "manual" | string;
  role_key?: string;
  lifecycle_status?: string;
  goal_id?: string | null;
}

export interface Task {
  id: string;
  title: string;
  description: string;
  acceptance: string;
  status:
    | "queued"
    | "running"
    | "completed"
    | "failed"
    | "awaiting_approval"
    | "cancelled"
    | "blocked"
    | "scheduled"
    | "dependency_failed"
    | string;
  priority: number;
  assigned_to: string | null;
  created_by: string;
  parent_task_id: string | null;
  model: string;
  result: string;
  error: string;
  steps: number;
  scheduled_at?: string | null;
  workflow_run_id?: string | null;
  workflow_step_key?: string | null;
  created_at: string | null;
  started_at: string | null;
  completed_at: string | null;
}

export interface TaskDependencySummary {
  id: string;
  title: string;
  status: string;
  assigned_to: string | null;
  scheduled_at: string | null;
}

export interface WorkflowStepInput {
  key: string;
  title: string;
  role: string;
  description?: string;
  acceptance?: string;
  depends_on?: string[];
}

export interface Workflow {
  id: string;
  name: string;
  description: string;
  template_key: string;
  status: string;
  created_by: string;
  steps: WorkflowStepInput[];
  created_at: string | null;
  updated_at: string | null;
}

export interface WorkflowTemplate {
  key: string;
  name: string;
  description: string;
  steps: WorkflowStepInput[];
}

export interface WorkflowStepRun {
  id: string;
  step_key: string;
  title: string;
  employee_id: string | null;
  employee_name: string;
  task_id: string | null;
  task_title: string;
  task_status: string;
  status: string;
  depends_on: string[];
  result: string;
  error: string;
  started_at: string | null;
  completed_at: string | null;
}

export interface WorkflowRun {
  id: string;
  workflow_id: string;
  workflow_name: string;
  template_key: string;
  status: string;
  triggered_by: string;
  context: string;
  error: string;
  started_at: string | null;
  completed_at: string | null;
  created_at: string | null;
  steps?: WorkflowStepRun[];
}

export interface MemoryEntry {
  id: string;
  kind: string;
  title: string;
  content: string;
  employee_id: string | null;
  task_id: string | null;
  source_type: string;
  source_id: string;
  tags: string[];
  importance: number;
  embedding_model: string;
  has_embedding: boolean;
  created_at: string | null;
  score?: number;
}

export interface MemorySearchResult {
  entries: MemoryEntry[];
  embedding_used: boolean;
  model: string;
  query: string;
}

export interface MemoryStats {
  total: number;
  embedded: number;
  lexical_only: number;
  by_kind?: Record<string, number>;
  embedding_model?: string;
  latest_at?: string | null;
}

export interface PlanningGraph {
  tasks: Task[];
  dependencies: Array<{ task_id: string; depends_on_task_id: string }>;
  waiting: Task[];
  scheduled: Task[];
}

export interface PendingAction {
  tool?: string;
  args?: Record<string, unknown>;
}

export interface Meeting {
  id: string;
  title: string;
  participants: string[];
  agenda: string;
  minutes: string;
  started_at: string | null;
  ended_at: string | null;
  active: boolean;
}

export interface ConversationMessage {
  id: string;
  conversation_id: string;
  speaker_id: string;
  speaker_name: string;
  content: string;
  kind: "text" | "system";
  meta?: Record<string, unknown>;
  created_at: string;
}

export interface Conversation {
  id: string;
  kind: "ambient" | "work_discussion" | "meeting" | "direct" | "manager_announcement" | "emergency_alert";
  status: "active" | "ended" | "cancelled";
  topic: string;
  context: string;
  task_id: string | null;
  project_ref: string;
  participants: string[];
  participant_names: string[];
  started_by: string;
  turn_count: number;
  max_turns: number;
  last_message_at: string | null;
  started_at: string;
  ended_at: string | null;
  end_reason: string;
  messages?: ConversationMessage[];
}

export interface PresentationSlide {
  title: string;
  content: string;
  url: string;
  notes: string;
}

export interface Presentation {
  id: string;
  title: string;
  project_name: string;
  presenter_employee_id: string;
  presenter_name: string;
  requested_by: string;
  audience: string[];
  status: "draft" | "scheduled" | "ready" | "in_progress" | "completed" | "failed" | "cancelled" | "awaiting_approval";
  app_url: string;
  summary: string;
  objective: string;
  slides: PresentationSlide[];
  current_slide: number;
  qa_status: "pending" | "passed" | "failed" | "not_required";
  qa_notes: string;
  ceo_decision: "pending" | "approved" | "changes_requested" | "rejected";
  ceo_notes: string;
  linked_task_id: string | null;
  scheduled_at: string | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface CompanySettings {
  max_steps: number;
  temperature: number;
  num_ctx: number;
  max_concurrency: number;
  reports_limit: number;
  auto_recover: boolean;
  run_tests_requires_approval: boolean;
  conversations_ambient_enabled?: boolean;
  conversations_ambient_level?: "low" | "medium" | "high";
  conversations_spatial_range?: number;
  conversations_dialogue_style?: "natural" | "professional" | "mixed";
  conversations_language?: "ar" | "en" | "mixed";
  conversations_mode?: "event-driven";
  voice_enabled?: boolean;
}

export interface Artifact {
  name: string;
  path: string;
  size: number;
  task_id: string;
  task_title?: string;
  url: string;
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
  conversation_id?: string;
  message_type?: string;
  parent_message_id?: string | null;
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
  meetings: Meeting[];
  conversations?: Conversation[];
  presentations?: Presentation[];
  workflow_runs?: WorkflowRun[];
  memory?: MemoryStats;
  settings?: CompanySettings;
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
    requires_approval?: boolean;
    approved?: boolean;
    result: string;
    created_at: string;
  }>;
  skills: Array<{ id: string; name: string; description: string; version: string; category: string }>;
  permissions: Array<{ tool_name: string; permission_level: string }>;
  effective_tools: string[];
}

export interface Skill {
  id: string;
  name: string;
  description: string;
  version: string;
  category: string;
  content?: string;
}

export interface ToolInfo {
  name: string;
  description: string;
}

export interface AuditEntry {
  id: string;
  agent_id: string;
  agent_name: string;
  task_id: string | null;
  tool: string;
  status: string;
  requires_approval: boolean;
  approved: boolean;
  args: Record<string, unknown>;
  result: string;
  created_at: string;
}

export interface AuditResponse {
  total: number;
  items: AuditEntry[];
}

export interface BackupInfo {
  name: string;
  size: number;
  created_at: string;
}

export interface SettingsResponse {
  values: CompanySettings;
  limits: Record<string, { min?: number; max?: number; type: string }>;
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
  artifacts: Artifact[];
  totals: { completed: number; failed: number };
  filters: { start: string | null; end: string | null; employee_id: string | null };
}

export interface VoiceProfile {
  employee_id: string;
  voice_ar: string;
  voice_en: string;
  pitch: number;
  rate: number;
  style: string;
  enabled: boolean;
  updated_at: string | null;
}

export interface AudioStatus {
  available: boolean;
  high_quality: boolean;
  provider: string;
  reason: string;
  voices: Array<{ key: string; name: string; language: string }>;
}

export interface SpeechClip {
  filename: string;
  url: string;
  duration: number;
  provider: string;
  language: string;
  voice: string;
  cached: boolean;
}

export interface SpeechResponse {
  employee_id: string;
  text: string;
  clip: SpeechClip;
  pitch: number;
  rate: number;
}
