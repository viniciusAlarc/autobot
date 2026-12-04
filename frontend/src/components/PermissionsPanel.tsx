import { useCallback, useEffect, useState } from "react";
import {
  fetchBotAuditLogs,
  fetchBotMcpConnectors,
  fetchBotPermissions,
  fetchMcpConnectors,
  setBotMcpConnectors,
  updateBotPermission,
} from "../api";
import type { AuditLogItem, Bot, McpConnector, ToolPermission, ToolPolicy } from "../types";

interface PermissionsPanelProps {
  bot: Bot;
}

const POLICY_OPTIONS: { value: ToolPolicy; label: string }[] = [
  { value: "always_allow", label: "Sempre permitir" },
  { value: "auto_review", label: "Auto-revisão" },
  { value: "ask_approval", label: "Pedir aprovação" },
  { value: "blocked", label: "Bloqueado" },
];

const AUDIT_LABELS: Record<string, string> = {
  permission_updated: "Permissão alterada",
  tool_allowed: "Ferramenta liberada",
  tool_blocked: "Ferramenta bloqueada",
  approval_requested: "Aprovação pedida",
  approval_approved: "Aprovado",
  approval_denied: "Negado",
  takeover_started: "Controle assumido",
  takeover_released: "Devolvido ao bot",
  bot_delegated: "Subtarefa delegada",
  approval_skipped_headless: "Bloqueado em rotina (sem humano)",
};

export function PermissionsPanel({ bot }: PermissionsPanelProps) {
  const [permissions, setPermissions] = useState<ToolPermission[]>([]);
  const [auditLogs, setAuditLogs] = useState<AuditLogItem[]>([]);
  const [allConnectors, setAllConnectors] = useState<McpConnector[]>([]);
  const [linkedConnectorIds, setLinkedConnectorIds] = useState<string[]>([]);
  const [savingTool, setSavingTool] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    try {
      const [perms, logs, connectors, linked] = await Promise.all([
        fetchBotPermissions(bot.id),
        fetchBotAuditLogs(bot.id),
        fetchMcpConnectors(),
        fetchBotMcpConnectors(bot.id),
      ]);
      setPermissions(perms);
      setAuditLogs(logs);
      setAllConnectors(connectors);
      setLinkedConnectorIds(linked);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao carregar permissões.");
    }
  }, [bot.id]);

  async function handleToggleConnector(connectorId: string) {
    const next = linkedConnectorIds.includes(connectorId)
      ? linkedConnectorIds.filter((id) => id !== connectorId)
      : [...linkedConnectorIds, connectorId];
    try {
      await setBotMcpConnectors(bot.id, next);
      setLinkedConnectorIds(next);
      const perms = await fetchBotPermissions(bot.id);
      setPermissions(perms);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao vincular conector MCP.");
    }
  }

  useEffect(() => {
    void loadData();
  }, [loadData]);

  async function handlePolicyChange(toolName: string, policy: ToolPolicy) {
    setSavingTool(toolName);
    setError(null);
    try {
      const updated = await updateBotPermission(bot.id, toolName, policy);
      setPermissions((prev) =>
        prev.map((item) => (item.tool_name === toolName ? updated : item))
      );
      const logs = await fetchBotAuditLogs(bot.id);
      setAuditLogs(logs);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Não foi possível salvar a permissão.");
    } finally {
      setSavingTool(null);
    }
  }

  return (
    <div className="flex flex-1 flex-col overflow-y-auto p-4 space-y-5">
      {allConnectors.length > 0 && (
        <div className="border-b border-zinc-800 pb-4">
          <p className="text-xs font-medium text-zinc-200">Conectores MCP vinculados</p>
          <div className="mt-2 space-y-1.5">
            {allConnectors.map((conn) => {
              const checked = linkedConnectorIds.includes(conn.id);
              return (
                <label
                  key={conn.id}
                  className="flex cursor-pointer items-center justify-between gap-2 rounded-lg border border-zinc-800 bg-zinc-900/50 px-2.5 py-2 text-xs"
                >
                  <span className="flex items-center gap-2 text-zinc-200">
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() => void handleToggleConnector(conn.id)}
                      className="rounded border-zinc-700 bg-zinc-950"
                    />
                    <span>{conn.name}</span>
                  </span>
                  <span className="text-[10px] text-zinc-500">{conn.tools.length} ferr.</span>
                </label>
              );
            })}
          </div>
        </div>
      )}

      <div>
        <div className="flex items-center justify-between">
          <p className="text-xs font-medium text-zinc-200">Regras por ferramenta</p>
          <button
            type="button"
            onClick={() => void loadData()}
            className="text-[11px] text-zinc-400 hover:text-zinc-200"
          >
            Atualizar
          </button>
        </div>
        <p className="mt-1 text-[11px] text-zinc-500">
          Auto-revisão libera leitura/navegação e pede aprovação no chat para escrita, comandos e
          cliques.
        </p>

        {error && (
          <p className="mt-2 rounded-lg border border-red-900/60 bg-red-950/40 px-3 py-2 text-xs text-red-300">
            {error}
          </p>
        )}

        <div className="mt-3 space-y-2">
          {permissions.map((perm) => (
            <div
              key={perm.tool_name}
              className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-2.5"
            >
              <div className="flex items-center justify-between gap-2">
                <div className="min-w-0">
                  <p className="truncate font-mono text-xs text-zinc-100">{perm.tool_name}</p>
                  <p className="truncate text-[11px] text-zinc-500">{perm.description}</p>
                </div>
                <select
                  value={perm.policy}
                  disabled={savingTool === perm.tool_name}
                  onChange={(e) =>
                    void handlePolicyChange(perm.tool_name, e.target.value as ToolPolicy)
                  }
                  className="shrink-0 rounded-md border border-zinc-700 bg-zinc-950 px-2 py-1 text-[11px] text-zinc-200 outline-none disabled:opacity-50"
                >
                  {POLICY_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          ))}
        </div>
      </div>

      <div className="border-t border-zinc-800 pt-4">
        <p className="text-xs font-medium text-zinc-200">Auditoria recente</p>
        {auditLogs.length === 0 ? (
          <p className="mt-2 text-[11px] text-zinc-500">Nenhum evento registrado ainda.</p>
        ) : (
          <ul className="mt-2 space-y-1.5">
            {auditLogs.slice(0, 15).map((log) => (
              <li
                key={log.id}
                className="rounded-lg border border-zinc-800/80 bg-zinc-900/40 px-2.5 py-2 text-[11px]"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium text-zinc-200">
                    {AUDIT_LABELS[log.event_type] ?? log.event_type}
                    {log.tool_name ? ` · ${log.tool_name}` : ""}
                  </span>
                  <span className="text-[10px] text-zinc-500">
                    {new Date(log.created_at).toLocaleTimeString("pt-BR", {
                      hour: "2-digit",
                      minute: "2-digit",
                      second: "2-digit",
                    })}
                  </span>
                </div>
                {log.detail && <p className="mt-0.5 text-zinc-400">{log.detail}</p>}
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
