export interface ServiceStatus {
  ok: boolean;
  detail: string;
}

export interface HealthResponse {
  status: "ok" | "degraded";
  app: string;
  env: string;
  gemini_configured: boolean;
  services: {
    postgres: ServiceStatus;
    redis: ServiceStatus;
  };
}

export interface ModelOption {
  id: string;
  label: string;
  input_per_million_usd: number;
  output_per_million_usd: number;
}

export interface Bot {
  id: string;
  workspace_id: string;
  name: string;
  avatar: string;
  system_prompt: string;
  default_model: string;
  daily_budget_usd: number;
  max_steps: number;
  user_memory: string;
  bot_memory: string;
  created_at: string;
  updated_at: string;
}

export interface BotPayload {
  name: string;
  avatar: string;
  system_prompt: string;
  default_model: string;
  daily_budget_usd: number;
  max_steps: number;
  user_memory?: string;
  bot_memory?: string;
}

export interface Room {
  id: string;
  workspace_id: string;
  bot_id: string | null;
  title: string;
  kind: string;
  created_at: string;
  updated_at: string;
}

export interface ChatMessage {
  id: string;
  room_id: string;
  bot_id?: string | null;
  bot_name?: string | null;
  bot_avatar?: string | null;
  delegated_by_bot_id?: string | null;
  role: "user" | "assistant" | "system";
  content: string;
  model?: string | null;
  input_tokens?: number;
  output_tokens?: number;
  cost_usd?: number;
  created_at: string;
}

export interface RoomParticipant {
  bot_id: string;
  bot_name: string;
  bot_avatar: string;
  default_model: string;
  is_coordinator: boolean;
}

export interface GroupRoom {
  id: string;
  workspace_id: string;
  title: string;
  kind: string;
  coordinator_bot_id: string | null;
  participants: RoomParticipant[];
  created_at: string;
  updated_at: string;
}

export interface GroupRoomPayload {
  title: string;
  bot_ids: string[];
  coordinator_bot_id?: string | null;
  clear_coordinator?: boolean;
}

export interface MemoryItem {
  id: string;
  bot_id: string;
  content: string;
  source: string;
  has_embedding: boolean;
  created_at: string;
}

export interface BotUsage {
  bot_id: string;
  bot_name: string;
  daily_budget_usd: number;
  today_cost_usd: number;
  today_input_tokens: number;
  today_output_tokens: number;
}

export interface UsageSummary {
  workspace_id: string;
  daily_budget_usd: number;
  today_cost_usd: number;
  today_input_tokens: number;
  today_output_tokens: number;
  total_cost_usd: number;
  total_input_tokens: number;
  total_output_tokens: number;
  by_bot: BotUsage[];
}

export interface SandboxStatus {
  state: "running" | "stopped" | "missing";
  container_name: string;
  volume_name: string;
  browser_running: boolean;
  browser_ram_mb: number;
  detail: string;
}

export interface ToolActivity {
  step: number;
  name: string;
  summary: string;
  done: boolean;
}

export type ToolPolicy = "always_allow" | "auto_review" | "ask_approval" | "blocked";

export type ExecutionState =
  | "IDLE"
  | "AGENT_ACTIVE"
  | "WAITING_APPROVAL"
  | "HUMAN_TAKEOVER"
  | "COMPLETED"
  | "FAILED";

export interface ToolPermission {
  tool_name: string;
  category: string;
  description: string;
  policy: ToolPolicy;
  auto_review_safe: boolean;
}

export interface ToolApproval {
  id: string;
  run_id: string;
  bot_id: string;
  bot_name?: string | null;
  room_id: string | null;
  tool_name: string;
  tool_args: Record<string, unknown>;
  status: "pending" | "approved" | "denied" | "cancelled_by_takeover" | "expired";
  decision_reason?: string | null;
  executed?: boolean;
  created_at: string;
  decided_at?: string | null;
}

export interface TakeoverState {
  bot_id: string;
  state: ExecutionState;
  active_run_id: string | null;
  takeover_active: boolean;
  changed?: boolean;
}

export interface AuditLogItem {
  id: string;
  bot_id: string | null;
  run_id: string | null;
  event_type: string;
  tool_name: string | null;
  detail: string;
  actor: string;
  created_at: string;
}

export interface VaultSecret {
  id: string;
  workspace_id: string;
  name: string;
  description: string;
  hint: string;
  created_at: string;
  updated_at: string;
}

export interface Routine {
  id: string;
  workspace_id: string;
  bot_id: string;
  bot_name?: string | null;
  name: string;
  trigger_type: "cron" | "webhook";
  cron_expr: string | null;
  webhook_token: string | null;
  prompt: string;
  enabled: boolean;
  next_run_at: string | null;
  last_run_at: string | null;
  last_status: string | null;
  last_error: string | null;
  last_room_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface RoutinePayload {
  bot_id: string;
  name: string;
  trigger_type: "cron" | "webhook";
  cron_expr?: string | null;
  prompt: string;
  enabled?: boolean;
}

export interface RoutineRunResult {
  routine_id: string;
  room_id: string | null;
  status: string;
  reply?: string | null;
  error?: string | null;
}

export interface McpToolSpec {
  name: string;
  qualified_name: string;
  description: string;
  input_schema: Record<string, unknown>;
}

export interface McpConnector {
  id: string;
  workspace_id: string;
  name: string;
  endpoint_url: string;
  auth_header: string;
  auth_prefix: string;
  secret_id: string | null;
  secret_name?: string | null;
  enabled: boolean;
  tools: McpToolSpec[];
  last_sync_at: string | null;
  last_error: string | null;
  created_at: string;
  updated_at: string;
}

export interface McpConnectorPayload {
  name: string;
  endpoint_url: string;
  auth_header?: string;
  auth_prefix?: string;
  secret_id?: string | null;
  enabled?: boolean;
}
