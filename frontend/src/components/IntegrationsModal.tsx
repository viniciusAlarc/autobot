import { FormEvent, useCallback, useEffect, useState } from "react";
import {
  createMcpConnector,
  createRoutine,
  createVaultSecret,
  deleteMcpConnector,
  deleteRoutine,
  deleteVaultSecret,
  fetchMcpConnectors,
  fetchRoutines,
  fetchVaultSecrets,
  runRoutineNow,
  syncMcpConnector,
  updateRoutine,
} from "../api";
import type { Bot, McpConnector, Routine, VaultSecret } from "../types";

interface IntegrationsModalProps {
  bots: Bot[];
  onClose: () => void;
  onRoutineRan?: () => void;
}

export function IntegrationsModal({ bots, onClose, onRoutineRan }: IntegrationsModalProps) {
  const [tab, setTab] = useState<"routines" | "mcp" | "vault">("routines");
  const [routines, setRoutines] = useState<Routine[]>([]);
  const [connectors, setConnectors] = useState<McpConnector[]>([]);
  const [secrets, setSecrets] = useState<VaultSecret[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Form: Rotina
  const [rName, setRName] = useState("");
  const [rBotId, setRBotId] = useState(bots[0]?.id ?? "");
  const [rTrigger, setRTrigger] = useState<"cron" | "webhook">("cron");
  const [rCron, setRCron] = useState("0 9 * * 1-5");
  const [rPrompt, setRPrompt] = useState("");
  const [runningId, setRunningId] = useState<string | null>(null);

  // Form: MCP
  const [mName, setMName] = useState("");
  const [mUrl, setMUrl] = useState("");
  const [mHeader, setMHeader] = useState("Authorization");
  const [mPrefix, setMPrefix] = useState("Bearer ");
  const [mSecretId, setMSecretId] = useState("");
  const [syncingId, setSyncingId] = useState<string | null>(null);

  // Form: Cofre
  const [vName, setVName] = useState("");
  const [vDesc, setVDesc] = useState("");
  const [vValue, setVValue] = useState("");

  const loadAll = useCallback(async () => {
    try {
      const [r, c, s] = await Promise.all([
        fetchRoutines(),
        fetchMcpConnectors(),
        fetchVaultSecrets(),
      ]);
      setRoutines(r);
      setConnectors(c);
      setSecrets(s);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao carregar integrações.");
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  async function handleCreateRoutine(e: FormEvent) {
    e.preventDefault();
    if (!rBotId || !rName.trim() || !rPrompt.trim()) return;
    setError(null);
    setNotice(null);
    try {
      const created = await createRoutine({
        bot_id: rBotId,
        name: rName.trim(),
        trigger_type: rTrigger,
        cron_expr: rTrigger === "cron" ? rCron.trim() : null,
        prompt: rPrompt.trim(),
        enabled: true,
      });
      setRoutines((prev) => [created, ...prev]);
      setRName("");
      setRPrompt("");
      setNotice(`Rotina "${created.name}" criada.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao criar rotina.");
    }
  }

  async function handleRunRoutine(routine: Routine) {
    setRunningId(routine.id);
    setError(null);
    setNotice(null);
    try {
      const res = await runRoutineNow(routine.id);
      if (res.status === "ok") {
        setNotice(`Rotina "${routine.name}" executada em thread isolada.`);
      } else {
        setError(res.error ?? "Falha ao executar rotina.");
      }
      await loadAll();
      onRoutineRan?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao executar rotina.");
    } finally {
      setRunningId(null);
    }
  }

  async function handleToggleRoutine(routine: Routine) {
    try {
      const updated = await updateRoutine(routine.id, { enabled: !routine.enabled });
      setRoutines((prev) => prev.map((r) => (r.id === updated.id ? updated : r)));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao atualizar rotina.");
    }
  }

  async function handleDeleteRoutine(routineId: string) {
    await deleteRoutine(routineId);
    setRoutines((prev) => prev.filter((r) => r.id !== routineId));
  }

  async function handleCreateConnector(e: FormEvent) {
    e.preventDefault();
    if (!mName.trim() || !mUrl.trim()) return;
    setError(null);
    setNotice(null);
    try {
      const created = await createMcpConnector({
        name: mName.trim(),
        endpoint_url: mUrl.trim(),
        auth_header: mHeader.trim() || "Authorization",
        auth_prefix: mPrefix,
        secret_id: mSecretId || null,
        enabled: true,
      });
      setConnectors((prev) => [created, ...prev]);
      setMName("");
      setMUrl("");
      setMSecretId("");
      setNotice(`Conector "${created.name}" salvo. Clique em "Sincronizar" para descobrir ferramentas.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao criar conector MCP.");
    }
  }

  async function handleSyncConnector(connectorId: string) {
    setSyncingId(connectorId);
    setError(null);
    setNotice(null);
    try {
      const updated = await syncMcpConnector(connectorId);
      setConnectors((prev) => prev.map((c) => (c.id === updated.id ? updated : c)));
      if (updated.last_error) {
        setError(updated.last_error);
      } else {
        setNotice(`${updated.tools.length} ferramenta(s) sincronizada(s) em "${updated.name}".`);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao sincronizar conector MCP.");
    } finally {
      setSyncingId(null);
    }
  }

  async function handleDeleteConnector(connectorId: string) {
    await deleteMcpConnector(connectorId);
    setConnectors((prev) => prev.filter((c) => c.id !== connectorId));
  }

  async function handleCreateSecret(e: FormEvent) {
    e.preventDefault();
    if (!vName.trim() || !vValue.trim()) return;
    setError(null);
    setNotice(null);
    try {
      const created = await createVaultSecret({
        name: vName.trim(),
        description: vDesc.trim(),
        value: vValue,
      });
      setSecrets((prev) => [...prev, created].sort((a, b) => a.name.localeCompare(b.name)));
      setVName("");
      setVDesc("");
      setVValue("");
      setNotice(`Segredo "${created.name}" criptografado no cofre.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao salvar segredo no cofre.");
    }
  }

  async function handleDeleteSecret(secretId: string) {
    await deleteVaultSecret(secretId);
    setSecrets((prev) => prev.filter((s) => s.id !== secretId));
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4">
      <div className="flex max-h-[88vh] w-full max-w-3xl flex-col rounded-xl border border-zinc-800 bg-zinc-900 text-zinc-100">
        <div className="flex items-center justify-between border-b border-zinc-800 px-5 py-3.5">
          <div>
            <h2 className="text-sm font-semibold">Rotinas, conectores MCP e cofre</h2>
            <p className="text-[11px] text-zinc-500">
              Agendamentos automáticos, webhooks, ferramentas externas e credenciais criptografadas
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="text-xs text-zinc-400 hover:text-zinc-200"
          >
            Fechar
          </button>
        </div>

        <div className="flex border-b border-zinc-800 px-5">
          {(
            [
              ["routines", `Rotinas (${routines.length})`],
              ["mcp", `Conectores MCP (${connectors.length})`],
              ["vault", `Cofre (${secrets.length})`],
            ] as const
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              onClick={() => {
                setTab(id);
                setError(null);
                setNotice(null);
              }}
              className={`border-b-2 px-4 py-2.5 text-xs font-medium transition ${
                tab === id
                  ? "border-zinc-100 text-zinc-100"
                  : "border-transparent text-zinc-500 hover:text-zinc-300"
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto p-5">
          {error && (
            <p className="rounded-lg border border-red-900/60 bg-red-950/40 px-3 py-2 text-xs text-red-300">
              {error}
            </p>
          )}
          {notice && (
            <p className="rounded-lg border border-emerald-900/60 bg-emerald-950/40 px-3 py-2 text-xs text-emerald-300">
              {notice}
            </p>
          )}

          {/* ABA ROTINAS */}
          {tab === "routines" && (
            <div className="space-y-5">
              <form
                onSubmit={(e) => void handleCreateRoutine(e)}
                className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-950/60 p-4"
              >
                <p className="text-xs font-medium text-zinc-200">Nova rotina</p>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  <input
                    type="text"
                    value={rName}
                    onChange={(e) => setRName(e.target.value)}
                    placeholder="Nome (ex.: Resumo matinal)"
                    className="rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 outline-none focus:border-zinc-600"
                  />
                  <select
                    value={rBotId}
                    onChange={(e) => setRBotId(e.target.value)}
                    className="rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 outline-none"
                  >
                    {bots.map((b) => (
                      <option key={b.id} value={b.id}>
                        {b.avatar} {b.name}
                      </option>
                    ))}
                  </select>
                  <select
                    value={rTrigger}
                    onChange={(e) => setRTrigger(e.target.value as "cron" | "webhook")}
                    className="rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 outline-none"
                  >
                    <option value="cron">Agendamento (cron)</option>
                    <option value="webhook">Webhook (POST)</option>
                  </select>
                </div>

                {rTrigger === "cron" && (
                  <div className="flex items-center gap-3">
                    <input
                      type="text"
                      value={rCron}
                      onChange={(e) => setRCron(e.target.value)}
                      placeholder="0 9 * * 1-5"
                      className="w-48 rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 font-mono text-xs text-zinc-100 outline-none focus:border-zinc-600"
                    />
                    <span className="text-[11px] text-zinc-500">
                      Formato UTC: minuto hora dia mês dia_semana (ex.: */30 * * * *)
                    </span>
                  </div>
                )}

                <textarea
                  rows={2}
                  value={rPrompt}
                  onChange={(e) => setRPrompt(e.target.value)}
                  placeholder="Instrução que o bot deve executar automaticamente..."
                  className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 outline-none focus:border-zinc-600"
                />

                <button
                  type="submit"
                  disabled={bots.length === 0 || !rName.trim() || !rPrompt.trim()}
                  className="rounded-lg bg-zinc-100 px-3.5 py-2 text-xs font-medium text-zinc-950 hover:bg-white disabled:opacity-50"
                >
                  Criar rotina
                </button>
              </form>

              <div className="space-y-2">
                {routines.length === 0 ? (
                  <p className="text-xs text-zinc-500">Nenhuma rotina cadastrada ainda.</p>
                ) : (
                  routines.map((rt) => (
                    <div
                      key={rt.id}
                      className="rounded-xl border border-zinc-800 bg-zinc-950/50 p-3.5 text-xs"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div>
                          <span className="font-semibold text-zinc-100">{rt.name}</span>
                          <span className="ml-2 text-zinc-500">
                            {rt.bot_name ?? "Bot"} ·{" "}
                            {rt.trigger_type === "cron" ? `cron: ${rt.cron_expr}` : "webhook"}
                          </span>
                        </div>
                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            disabled={runningId === rt.id}
                            onClick={() => void handleRunRoutine(rt)}
                            className="rounded-md bg-zinc-100 px-2.5 py-1 text-[11px] font-medium text-zinc-950 hover:bg-white disabled:opacity-50"
                          >
                            {runningId === rt.id ? "Executando..." : "Executar agora"}
                          </button>
                          <button
                            type="button"
                            onClick={() => void handleToggleRoutine(rt)}
                            className="rounded-md border border-zinc-700 bg-zinc-900 px-2.5 py-1 text-[11px] text-zinc-300 hover:bg-zinc-800"
                          >
                            {rt.enabled ? "Pausar" : "Ativar"}
                          </button>
                          <button
                            type="button"
                            onClick={() => void handleDeleteRoutine(rt.id)}
                            className="rounded-md border border-red-900/60 px-2 py-1 text-[11px] text-red-300 hover:bg-red-950/40"
                          >
                            Excluir
                          </button>
                        </div>
                      </div>
                      <p className="mt-1.5 text-zinc-400">{rt.prompt}</p>
                      {rt.webhook_token && (
                        <div className="mt-2 flex items-center gap-2 rounded-md border border-zinc-800 bg-zinc-900 px-2.5 py-1.5 font-mono text-[11px] text-zinc-300">
                          <span className="truncate">
                            POST {window.location.origin}/api/webhooks/{rt.webhook_token}
                          </span>
                          <button
                            type="button"
                            onClick={() => {
                              void navigator.clipboard.writeText(
                                `${window.location.origin}/api/webhooks/${rt.webhook_token}`
                              );
                              setNotice("URL do webhook copiada.");
                            }}
                            className="shrink-0 rounded bg-zinc-800 px-2 py-0.5 text-[10px] text-zinc-200 hover:bg-zinc-700"
                          >
                            Copiar
                          </button>
                        </div>
                      )}
                      {rt.last_status && (
                        <p className="mt-1.5 text-[11px] text-zinc-500">
                          Última execução:{" "}
                          <span
                            className={
                              rt.last_status === "ok" ? "text-emerald-400" : "text-amber-400"
                            }
                          >
                            {rt.last_status}
                          </span>
                          {rt.last_error ? ` · ${rt.last_error}` : ""}
                        </p>
                      )}
                    </div>
                  ))
                )}
              </div>
            </div>
          )}

          {/* ABA CONECTORES MCP */}
          {tab === "mcp" && (
            <div className="space-y-5">
              <form
                onSubmit={(e) => void handleCreateConnector(e)}
                className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-950/60 p-4"
              >
                <p className="text-xs font-medium text-zinc-200">Novo conector MCP (HTTP)</p>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <input
                    type="text"
                    value={mName}
                    onChange={(e) => setMName(e.target.value)}
                    placeholder="Nome (ex.: GitHub MCP)"
                    className="rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 outline-none focus:border-zinc-600"
                  />
                  <input
                    type="url"
                    value={mUrl}
                    onChange={(e) => setMUrl(e.target.value)}
                    placeholder="https://servidor-mcp.exemplo/mcp"
                    className="rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 outline-none focus:border-zinc-600"
                  />
                </div>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  <input
                    type="text"
                    value={mHeader}
                    onChange={(e) => setMHeader(e.target.value)}
                    placeholder="Header (Authorization)"
                    className="rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 font-mono text-xs text-zinc-100 outline-none"
                  />
                  <input
                    type="text"
                    value={mPrefix}
                    onChange={(e) => setMPrefix(e.target.value)}
                    placeholder="Prefixo (Bearer )"
                    className="rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 font-mono text-xs text-zinc-100 outline-none"
                  />
                  <select
                    value={mSecretId}
                    onChange={(e) => setMSecretId(e.target.value)}
                    className="rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 outline-none"
                  >
                    <option value="">Sem segredo do cofre</option>
                    {secrets.map((s) => (
                      <option key={s.id} value={s.id}>
                        🔐 {s.name} ({s.hint})
                      </option>
                    ))}
                  </select>
                </div>
                <button
                  type="submit"
                  disabled={!mName.trim() || !mUrl.trim()}
                  className="rounded-lg bg-zinc-100 px-3.5 py-2 text-xs font-medium text-zinc-950 hover:bg-white disabled:opacity-50"
                >
                  Adicionar conector
                </button>
              </form>

              <div className="space-y-2">
                {connectors.length === 0 ? (
                  <p className="text-xs text-zinc-500">Nenhum conector MCP cadastrado ainda.</p>
                ) : (
                  connectors.map((conn) => (
                    <div
                      key={conn.id}
                      className="rounded-xl border border-zinc-800 bg-zinc-950/50 p-3.5 text-xs"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="min-w-0">
                          <p className="font-semibold text-zinc-100">{conn.name}</p>
                          <p className="truncate font-mono text-[11px] text-zinc-500">
                            {conn.endpoint_url}
                            {conn.secret_name ? ` · 🔐 ${conn.secret_name}` : ""}
                          </p>
                        </div>
                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            disabled={syncingId === conn.id}
                            onClick={() => void handleSyncConnector(conn.id)}
                            className="rounded-md bg-zinc-100 px-2.5 py-1 text-[11px] font-medium text-zinc-950 hover:bg-white disabled:opacity-50"
                          >
                            {syncingId === conn.id ? "Sincronizando..." : "Sincronizar"}
                          </button>
                          <button
                            type="button"
                            onClick={() => void handleDeleteConnector(conn.id)}
                            className="rounded-md border border-red-900/60 px-2 py-1 text-[11px] text-red-300 hover:bg-red-950/40"
                          >
                            Excluir
                          </button>
                        </div>
                      </div>
                      {conn.tools.length > 0 && (
                        <div className="mt-2 flex flex-wrap gap-1.5">
                          {conn.tools.map((t) => (
                            <span
                              key={t.qualified_name}
                              className="rounded bg-zinc-800 px-2 py-0.5 font-mono text-[10px] text-zinc-300"
                              title={t.description}
                            >
                              {t.name}
                            </span>
                          ))}
                        </div>
                      )}
                      {conn.last_error && (
                        <p className="mt-1.5 text-[11px] text-amber-400">{conn.last_error}</p>
                      )}
                    </div>
                  ))
                )}
              </div>
              <p className="text-[11px] text-zinc-500">
                Depois de sincronizar um conector, vincule-o ao bot na aba <strong>Permissões</strong>{" "}
                do painel direito para escolher quais ferramentas o bot pode usar.
              </p>
            </div>
          )}

          {/* ABA COFRE */}
          {tab === "vault" && (
            <div className="space-y-5">
              <form
                onSubmit={(e) => void handleCreateSecret(e)}
                className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-950/60 p-4"
              >
                <p className="text-xs font-medium text-zinc-200">Novo segredo criptografado</p>
                <p className="text-[11px] text-zinc-500">
                  O valor é criptografado no PostgreSQL e nunca é exibido novamente nem enviado ao
                  prompt do Gemini.
                </p>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <input
                    type="text"
                    value={vName}
                    onChange={(e) => setVName(e.target.value)}
                    placeholder="Nome (ex.: GITHUB_TOKEN)"
                    className="rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 font-mono text-xs text-zinc-100 outline-none focus:border-zinc-600"
                  />
                  <input
                    type="text"
                    value={vDesc}
                    onChange={(e) => setVDesc(e.target.value)}
                    placeholder="Descrição opcional"
                    className="rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 outline-none focus:border-zinc-600"
                  />
                </div>
                <input
                  type="password"
                  value={vValue}
                  onChange={(e) => setVValue(e.target.value)}
                  placeholder="Valor secreto (token, API key...)"
                  className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 font-mono text-xs text-zinc-100 outline-none focus:border-zinc-600"
                />
                <button
                  type="submit"
                  disabled={!vName.trim() || !vValue.trim()}
                  className="rounded-lg bg-zinc-100 px-3.5 py-2 text-xs font-medium text-zinc-950 hover:bg-white disabled:opacity-50"
                >
                  Salvar no cofre
                </button>
              </form>

              <div className="space-y-2">
                {secrets.length === 0 ? (
                  <p className="text-xs text-zinc-500">Nenhum segredo cadastrado no cofre.</p>
                ) : (
                  secrets.map((sec) => (
                    <div
                      key={sec.id}
                      className="flex items-center justify-between gap-2 rounded-xl border border-zinc-800 bg-zinc-950/50 px-3.5 py-2.5 text-xs"
                    >
                      <div>
                        <p className="font-mono font-medium text-zinc-100">{sec.name}</p>
                        <p className="text-[11px] text-zinc-500">
                          {sec.hint}
                          {sec.description ? ` · ${sec.description}` : ""}
                        </p>
                      </div>
                      <button
                        type="button"
                        onClick={() => void handleDeleteSecret(sec.id)}
                        className="rounded-md border border-red-900/60 px-2.5 py-1 text-[11px] text-red-300 hover:bg-red-950/40"
                      >
                        Remover
                      </button>
                    </div>
                  ))
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
