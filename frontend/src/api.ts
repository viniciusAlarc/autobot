import type {
  AuditLogItem,
  Bot,
  BotPayload,
  ChatMessage,
  GroupRoom,
  GroupRoomPayload,
  HealthResponse,
  McpConnector,
  McpConnectorPayload,
  MemoryItem,
  ModelOption,
  Room,
  Routine,
  RoutinePayload,
  RoutineRunResult,
  SandboxStatus,
  TakeoverState,
  ToolApproval,
  ToolPermission,
  ToolPolicy,
  UsageSummary,
  VaultSecret,
} from "./types";

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
    ...init,
  });
  if (!res.ok) {
    let detail = `Erro HTTP ${res.status}`;
    try {
      const body = (await res.json()) as { detail?: string };
      if (body.detail) detail = body.detail;
    } catch {
      // mantém mensagem padrão
    }
    throw new Error(detail);
  }
  if (res.status === 204) {
    return undefined as T;
  }
  return (await res.json()) as T;
}

export function fetchHealth(): Promise<HealthResponse> {
  return requestJson<HealthResponse>("/api/health");
}

export async function fetchModels(): Promise<ModelOption[]> {
  const data = await requestJson<{ models: ModelOption[] }>("/api/models");
  return data.models;
}

export function fetchBots(): Promise<Bot[]> {
  return requestJson<Bot[]>("/api/bots");
}

export function createBot(payload: BotPayload): Promise<Bot> {
  return requestJson<Bot>("/api/bots", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateBot(botId: string, payload: Partial<BotPayload>): Promise<Bot> {
  return requestJson<Bot>(`/api/bots/${botId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function deleteBot(botId: string): Promise<void> {
  return requestJson<void>(`/api/bots/${botId}`, {
    method: "DELETE",
  });
}

export function fetchBotRooms(botId: string): Promise<Room[]> {
  return requestJson<Room[]>(`/api/bots/${botId}/rooms`);
}

export function createBotRoom(botId: string, title: string): Promise<Room> {
  return requestJson<Room>(`/api/bots/${botId}/rooms`, {
    method: "POST",
    body: JSON.stringify({ title }),
  });
}

export function fetchRoomMessages(roomId: string): Promise<ChatMessage[]> {
  return requestJson<ChatMessage[]>(`/api/rooms/${roomId}/messages`);
}

export function fetchBotMemories(botId: string): Promise<MemoryItem[]> {
  return requestJson<MemoryItem[]>(`/api/bots/${botId}/memories`);
}

export function createBotMemory(botId: string, content: string): Promise<MemoryItem> {
  return requestJson<MemoryItem>(`/api/bots/${botId}/memories`, {
    method: "POST",
    body: JSON.stringify({ content, source: "manual" }),
  });
}

export function searchBotMemories(botId: string, query: string): Promise<MemoryItem[]> {
  const encoded = encodeURIComponent(query);
  return requestJson<MemoryItem[]>(`/api/bots/${botId}/memories/search?q=${encoded}`);
}

export function deleteBotMemory(botId: string, memoryId: string): Promise<void> {
  return requestJson<void>(`/api/bots/${botId}/memories/${memoryId}`, {
    method: "DELETE",
  });
}

export function fetchUsageSummary(): Promise<UsageSummary> {
  return requestJson<UsageSummary>("/api/usage/summary");
}

export function buildRoomWsUrl(roomId: string): string {
  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${protocol}//${window.location.host}/api/ws/rooms/${roomId}`;
}

export function fetchSandboxStatus(botId: string): Promise<SandboxStatus> {
  return requestJson<SandboxStatus>(`/api/bots/${botId}/sandbox/status`);
}

export function startSandbox(botId: string): Promise<SandboxStatus> {
  return requestJson<SandboxStatus>(`/api/bots/${botId}/sandbox/start`, {
    method: "POST",
  });
}

export function stopSandbox(botId: string): Promise<SandboxStatus> {
  return requestJson<SandboxStatus>(`/api/bots/${botId}/sandbox/stop`, {
    method: "POST",
  });
}

export function recycleSandboxBrowser(botId: string): Promise<{
  ok: boolean;
  browser_running: boolean;
  browser_ram_mb: number;
}> {
  return requestJson(`/api/bots/${botId}/sandbox/recycle-browser`, {
    method: "POST",
  });
}

export function buildSandboxVncIframeUrl(botId: string, viewOnly = true): string {
  // noVNC resolve `path` relativo a `location.href` (que já está em `/api/bots/{id}/sandbox/vnc/vnc.html`)
  const vo = viewOnly ? "1" : "0";
  return `/api/bots/${botId}/sandbox/vnc/vnc.html?path=websockify&autoconnect=1&resize=scale&view_only=${vo}`;
}

export function fetchBotPermissions(botId: string): Promise<ToolPermission[]> {
  return requestJson<ToolPermission[]>(`/api/bots/${botId}/permissions`);
}

export function updateBotPermission(
  botId: string,
  toolName: string,
  policy: ToolPolicy
): Promise<ToolPermission> {
  return requestJson<ToolPermission>(`/api/bots/${botId}/permissions/${encodeURIComponent(toolName)}`, {
    method: "PUT",
    body: JSON.stringify({ policy }),
  });
}

export function decideToolApproval(
  approvalId: string,
  decision: "approved" | "denied",
  reason?: string
): Promise<ToolApproval> {
  return requestJson<ToolApproval>(`/api/approvals/${approvalId}/decide`, {
    method: "POST",
    body: JSON.stringify({ decision, reason }),
  });
}

export function fetchTakeoverState(botId: string): Promise<TakeoverState> {
  return requestJson<TakeoverState>(`/api/bots/${botId}/takeover`);
}

export function startHumanTakeover(botId: string): Promise<TakeoverState> {
  return requestJson<TakeoverState>(`/api/bots/${botId}/takeover/start`, {
    method: "POST",
  });
}

export function releaseHumanTakeover(botId: string): Promise<TakeoverState> {
  return requestJson<TakeoverState>(`/api/bots/${botId}/takeover/release`, {
    method: "POST",
  });
}

export function fetchBotAuditLogs(botId: string): Promise<AuditLogItem[]> {
  return requestJson<AuditLogItem[]>(`/api/bots/${botId}/audit`);
}

export function fetchGroupRooms(): Promise<GroupRoom[]> {
  return requestJson<GroupRoom[]>("/api/rooms");
}

export function createGroupRoom(payload: GroupRoomPayload): Promise<GroupRoom> {
  return requestJson<GroupRoom>("/api/rooms", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateGroupRoom(
  roomId: string,
  payload: Partial<GroupRoomPayload>
): Promise<GroupRoom> {
  return requestJson<GroupRoom>(`/api/rooms/${roomId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function deleteGroupRoom(roomId: string): Promise<void> {
  return requestJson<void>(`/api/rooms/${roomId}`, {
    method: "DELETE",
  });
}

export function fetchVaultSecrets(): Promise<VaultSecret[]> {
  return requestJson<VaultSecret[]>("/api/vault/secrets");
}

export function createVaultSecret(payload: {
  name: string;
  value: string;
  description?: string;
}): Promise<VaultSecret> {
  return requestJson<VaultSecret>("/api/vault/secrets", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function deleteVaultSecret(secretId: string): Promise<void> {
  return requestJson<void>(`/api/vault/secrets/${secretId}`, {
    method: "DELETE",
  });
}

export function fetchRoutines(): Promise<Routine[]> {
  return requestJson<Routine[]>("/api/routines");
}

export function createRoutine(payload: RoutinePayload): Promise<Routine> {
  return requestJson<Routine>("/api/routines", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateRoutine(
  routineId: string,
  payload: Partial<{ name: string; cron_expr: string; prompt: string; enabled: boolean }>
): Promise<Routine> {
  return requestJson<Routine>(`/api/routines/${routineId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function deleteRoutine(routineId: string): Promise<void> {
  return requestJson<void>(`/api/routines/${routineId}`, {
    method: "DELETE",
  });
}

export function runRoutineNow(routineId: string): Promise<RoutineRunResult> {
  return requestJson<RoutineRunResult>(`/api/routines/${routineId}/run`, {
    method: "POST",
  });
}

export function fetchMcpConnectors(): Promise<McpConnector[]> {
  return requestJson<McpConnector[]>("/api/mcp/connectors");
}

export function createMcpConnector(payload: McpConnectorPayload): Promise<McpConnector> {
  return requestJson<McpConnector>("/api/mcp/connectors", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function deleteMcpConnector(connectorId: string): Promise<void> {
  return requestJson<void>(`/api/mcp/connectors/${connectorId}`, {
    method: "DELETE",
  });
}

export function syncMcpConnector(connectorId: string): Promise<McpConnector> {
  return requestJson<McpConnector>(`/api/mcp/connectors/${connectorId}/sync`, {
    method: "POST",
  });
}

export function fetchBotMcpConnectors(botId: string): Promise<string[]> {
  return requestJson<string[]>(`/api/bots/${botId}/mcp-connectors`);
}

export function setBotMcpConnectors(botId: string, connectorIds: string[]): Promise<string[]> {
  return requestJson<string[]>(`/api/bots/${botId}/mcp-connectors`, {
    method: "PUT",
    body: JSON.stringify({ connector_ids: connectorIds }),
  });
}
