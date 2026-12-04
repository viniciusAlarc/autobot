import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import {
  buildRoomWsUrl,
  createBot,
  createBotRoom,
  createGroupRoom,
  decideToolApproval,
  deleteBot,
  deleteGroupRoom,
  fetchBotRooms,
  fetchBots,
  fetchGroupRooms,
  fetchHealth,
  fetchModels,
  fetchRoomMessages,
  fetchTakeoverState,
  fetchUsageSummary,
  releaseHumanTakeover,
  startHumanTakeover,
  updateBot,
  updateGroupRoom,
} from "./api";
import { BotFormModal } from "./components/BotFormModal";
import { GroupRoomModal } from "./components/GroupRoomModal";
import { IntegrationsModal } from "./components/IntegrationsModal";
import { MemoryPanel } from "./components/MemoryPanel";
import { PermissionsPanel } from "./components/PermissionsPanel";
import { SandboxPanel } from "./components/SandboxPanel";
import type {
  Bot,
  BotPayload,
  ChatMessage,
  ExecutionState,
  GroupRoom,
  GroupRoomPayload,
  HealthResponse,
  ModelOption,
  Room,
  ToolActivity,
  ToolApproval,
  UsageSummary,
} from "./types";

function formatUsd(value: number): string {
  return `US$ ${value.toFixed(4)}`;
}

interface StreamingBotInfo {
  id: string;
  name: string;
  avatar: string;
  delegated: boolean;
}

export default function App() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [models, setModels] = useState<ModelOption[]>([]);
  const [bots, setBots] = useState<Bot[]>([]);
  const [groupRooms, setGroupRooms] = useState<GroupRoom[]>([]);

  const [selectedBotId, setSelectedBotId] = useState<string | null>(null);
  const [selectedGroupRoomId, setSelectedGroupRoomId] = useState<string | null>(null);
  const [inspectedBotId, setInspectedBotId] = useState<string | null>(null);

  const [rooms, setRooms] = useState<Room[]>([]);
  const [selectedRoomId, setSelectedRoomId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [usage, setUsage] = useState<UsageSummary | null>(null);

  const [input, setInput] = useState("");
  const [streamingText, setStreamingText] = useState("");
  const [streamingBot, setStreamingBot] = useState<StreamingBotInfo | null>(null);
  const [toolActivities, setToolActivities] = useState<ToolActivity[]>([]);
  const [pendingApprovals, setPendingApprovals] = useState<ToolApproval[]>([]);
  const [decidingApprovalId, setDecidingApprovalId] = useState<string | null>(null);
  const [executionState, setExecutionState] = useState<ExecutionState>("IDLE");
  const [takeoverActive, setTakeoverActive] = useState(false);
  const [enableTools, setEnableTools] = useState(true);
  const [isStreaming, setIsStreaming] = useState(false);
  const [chatError, setChatError] = useState<string | null>(null);
  const [wsConnected, setWsConnected] = useState(false);

  const [showBotModal, setShowBotModal] = useState(false);
  const [editingBot, setEditingBot] = useState<Bot | null>(null);
  const [showGroupModal, setShowGroupModal] = useState(false);
  const [editingGroupRoom, setEditingGroupRoom] = useState<GroupRoom | null>(null);
  const [showIntegrationsModal, setShowIntegrationsModal] = useState(false);
  const [rightTab, setRightTab] = useState<"sandbox" | "permissions" | "memory" | null>("sandbox");
  const [showHealthModal, setShowHealthModal] = useState(false);

  const wsRef = useRef<WebSocket | null>(null);
  const messagesEndRef = useRef<HTMLDivElement | null>(null);

  const selectedGroupRoom = groupRooms.find((r) => r.id === selectedGroupRoomId) ?? null;
  const isGroupMode = selectedGroupRoom !== null;
  const selectedBot = bots.find((b) => b.id === selectedBotId) ?? null;

  // Bot ativo no painel direito (Computador / Permissões / Memória)
  const panelBot: Bot | null = isGroupMode
    ? bots.find((b) => b.id === inspectedBotId) ??
      bots.find((b) => b.id === selectedGroupRoom.participants[0]?.bot_id) ??
      null
    : selectedBot;

  const activeWsRoomId = isGroupMode ? selectedGroupRoom.id : selectedRoomId;

  const refreshUsage = useCallback(async () => {
    try {
      const data = await fetchUsageSummary();
      setUsage(data);
    } catch {
      // mantém estado anterior
    }
  }, []);

  const loadInitial = useCallback(async () => {
    const [healthRes, modelsRes, botsRes, usageRes, groupRoomsRes] = await Promise.allSettled([
      fetchHealth(),
      fetchModels(),
      fetchBots(),
      fetchUsageSummary(),
      fetchGroupRooms(),
    ]);
    if (healthRes.status === "fulfilled") setHealth(healthRes.value);
    if (modelsRes.status === "fulfilled") setModels(modelsRes.value);
    if (usageRes.status === "fulfilled") setUsage(usageRes.value);
    if (groupRoomsRes.status === "fulfilled") setGroupRooms(groupRoomsRes.value);
    if (botsRes.status === "fulfilled") {
      setBots(botsRes.value);
      if (botsRes.value.length > 0) {
        setSelectedBotId((prev) => prev ?? botsRes.value[0].id);
      }
    }
  }, []);

  useEffect(() => {
    void loadInitial();
  }, [loadInitial]);

  // Carrega conversas diretas quando o bot selecionado muda (no modo direto)
  useEffect(() => {
    if (isGroupMode) return;
    if (!selectedBotId) {
      setRooms([]);
      setSelectedRoomId(null);
      return;
    }
    void fetchBotRooms(selectedBotId)
      .then((list) => {
        setRooms(list);
        setSelectedRoomId(list[0]?.id ?? null);
      })
      .catch(() => {
        setRooms([]);
        setSelectedRoomId(null);
      });
  }, [selectedBotId, isGroupMode]);

  // Garante um bot selecionado para o painel direito ao entrar em sala em grupo
  useEffect(() => {
    if (!selectedGroupRoom) return;
    const validIds = new Set(selectedGroupRoom.participants.map((p) => p.bot_id));
    if (!inspectedBotId || !validIds.has(inspectedBotId)) {
      setInspectedBotId(
        selectedGroupRoom.coordinator_bot_id ?? selectedGroupRoom.participants[0]?.bot_id ?? null
      );
    }
  }, [selectedGroupRoom, inspectedBotId]);

  // Carrega estado de takeover do bot atualmente exibido no painel direito
  useEffect(() => {
    if (!panelBot) {
      setTakeoverActive(false);
      setExecutionState("IDLE");
      return;
    }
    void fetchTakeoverState(panelBot.id)
      .then((st) => {
        setTakeoverActive(st.takeover_active);
        setExecutionState(st.state);
      })
      .catch(() => {
        setTakeoverActive(false);
        setExecutionState("IDLE");
      });
  }, [panelBot?.id]);

  // Carrega mensagens e abre WebSocket quando a sala ativa (direta ou grupo) muda
  useEffect(() => {
    wsRef.current?.close();
    wsRef.current = null;
    setWsConnected(false);
    setStreamingText("");
    setStreamingBot(null);
    setToolActivities([]);
    setPendingApprovals([]);
    setIsStreaming(false);
    setChatError(null);

    if (!activeWsRoomId) {
      setMessages([]);
      return;
    }

    void fetchRoomMessages(activeWsRoomId)
      .then(setMessages)
      .catch(() => setMessages([]));

    const ws = new WebSocket(buildRoomWsUrl(activeWsRoomId));
    wsRef.current = ws;

    ws.onopen = () => setWsConnected(true);
    ws.onclose = () => setWsConnected(false);
    ws.onerror = () => setWsConnected(false);

    ws.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data as string) as Record<string, unknown>;
        if (data.type === "user_message" && data.message) {
          const msg = data.message as ChatMessage;
          setMessages((prev) => [...prev, msg]);
        } else if (data.type === "bot_turn_start") {
          setStreamingText("");
          setToolActivities([]);
          setStreamingBot({
            id: String(data.bot_id ?? ""),
            name: String(data.bot_name ?? "Bot"),
            avatar: String(data.bot_avatar ?? "🤖"),
            delegated: Boolean(data.delegated_by_bot_id),
          });
        } else if (data.type === "run_state" && typeof data.state === "string") {
          const nextState = data.state as ExecutionState;
          setExecutionState(nextState);
          setTakeoverActive(nextState === "HUMAN_TAKEOVER");
        } else if (data.type === "approval_request" && data.approval) {
          const approval = data.approval as ToolApproval;
          setPendingApprovals((prev) => [
            ...prev.filter((item) => item.id !== approval.id),
            approval,
          ]);
        } else if (data.type === "approval_resolved" && typeof data.approval_id === "string") {
          const resolvedId = data.approval_id;
          setPendingApprovals((prev) => prev.filter((item) => item.id !== resolvedId));
        } else if (data.type === "tool_call") {
          const step = Number(data.step ?? 1);
          const name = String(data.name ?? "ferramenta");
          setToolActivities((prev) => [
            ...prev,
            { step, name, summary: "Executando...", done: false },
          ]);
        } else if (data.type === "tool_result") {
          const step = Number(data.step ?? 1);
          const name = String(data.name ?? "ferramenta");
          const summary = String(data.summary ?? "Concluído");
          setToolActivities((prev) =>
            prev.map((item) =>
              item.step === step && item.name === name && !item.done
                ? { ...item, summary, done: true }
                : item
            )
          );
        } else if (data.type === "chunk" && typeof data.delta === "string") {
          setStreamingText((prev) => prev + data.delta);
        } else if (data.type === "done" && data.message) {
          const msg = data.message as ChatMessage;
          setMessages((prev) => [...prev, msg]);
          setStreamingText("");
          setToolActivities([]);
          setStreamingBot(null);
          if (!isGroupMode) {
            setIsStreaming(false);
          }
          void refreshUsage();
        } else if (data.type === "turn_complete") {
          setStreamingText("");
          setToolActivities([]);
          setStreamingBot(null);
          setIsStreaming(false);
        } else if (data.type === "error") {
          setChatError(String(data.detail ?? "Erro ao processar mensagem."));
          setStreamingText("");
          setToolActivities([]);
          setStreamingBot(null);
          setIsStreaming(false);
        }
      } catch {
        setIsStreaming(false);
      }
    };

    return () => {
      ws.close();
    };
  }, [activeWsRoomId, isGroupMode, refreshUsage]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, streamingText]);

  async function handleSaveBot(payload: BotPayload) {
    if (editingBot) {
      const updated = await updateBot(editingBot.id, payload);
      setBots((prev) => prev.map((b) => (b.id === updated.id ? updated : b)));
      const refreshedGroups = await fetchGroupRooms();
      setGroupRooms(refreshedGroups);
    } else {
      const created = await createBot(payload);
      setBots((prev) => [...prev, created]);
      setSelectedGroupRoomId(null);
      setSelectedBotId(created.id);
    }
    await refreshUsage();
  }

  async function handleDeleteBot() {
    if (!editingBot) return;
    await deleteBot(editingBot.id);
    const remaining = bots.filter((b) => b.id !== editingBot.id);
    setBots(remaining);
    setSelectedBotId(remaining[0]?.id ?? null);
    const refreshedGroups = await fetchGroupRooms();
    setGroupRooms(refreshedGroups);
    setShowBotModal(false);
    setEditingBot(null);
    await refreshUsage();
  }

  async function handleSaveGroupRoom(payload: GroupRoomPayload) {
    if (editingGroupRoom) {
      const updated = await updateGroupRoom(editingGroupRoom.id, payload);
      setGroupRooms((prev) => prev.map((r) => (r.id === updated.id ? updated : r)));
      setSelectedGroupRoomId(updated.id);
    } else {
      const created = await createGroupRoom(payload);
      setGroupRooms((prev) => [created, ...prev]);
      setSelectedGroupRoomId(created.id);
    }
  }

  async function handleDeleteGroupRoom() {
    if (!editingGroupRoom) return;
    await deleteGroupRoom(editingGroupRoom.id);
    setGroupRooms((prev) => prev.filter((r) => r.id !== editingGroupRoom.id));
    setSelectedGroupRoomId(null);
    setShowGroupModal(false);
    setEditingGroupRoom(null);
  }

  async function handleNewRoom() {
    if (!selectedBot) return;
    const room = await createBotRoom(selectedBot.id, `Conversa ${rooms.length + 1}`);
    setRooms((prev) => [room, ...prev]);
    setSelectedRoomId(room.id);
  }

  async function handleStartTakeover(targetBotId?: string) {
    const botId = targetBotId ?? panelBot?.id;
    if (!botId) return;
    if (isGroupMode) {
      setInspectedBotId(botId);
    }
    const st = await startHumanTakeover(botId);
    setTakeoverActive(st.takeover_active);
    setExecutionState(st.state);
    setPendingApprovals((prev) => prev.filter((item) => item.bot_id !== botId));
    setRightTab("sandbox");
  }

  async function handleReleaseTakeover() {
    if (!panelBot) return;
    const st = await releaseHumanTakeover(panelBot.id);
    setTakeoverActive(st.takeover_active);
    setExecutionState(st.state);
  }

  async function handleDecideApproval(approvalId: string, decision: "approved" | "denied") {
    setDecidingApprovalId(approvalId);
    setChatError(null);
    try {
      await decideToolApproval(approvalId, decision);
      setPendingApprovals((prev) => prev.filter((item) => item.id !== approvalId));
    } catch (err) {
      setChatError(err instanceof Error ? err.message : "Erro ao registrar aprovação.");
    } finally {
      setDecidingApprovalId(null);
    }
  }

  function handleSendMessage(e: FormEvent) {
    e.preventDefault();
    const content = input.trim();
    if (!content || isStreaming) return;
    if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) {
      setChatError("Conexão em tempo real indisponível. Recarregue a conversa.");
      return;
    }
    setChatError(null);
    setIsStreaming(true);
    setStreamingText("");
    setStreamingBot(null);
    setToolActivities([]);
    wsRef.current.send(JSON.stringify({ type: "message", content, enable_tools: enableTools }));
    setInput("");
  }

  // Sugestões de @menção no modo sala em grupo
  const mentionMatch = isGroupMode ? input.match(/(?:^|\s)@([^\s@]*)$/) : null;
  const mentionQuery = mentionMatch ? mentionMatch[1].toLowerCase() : null;
  const mentionOptions =
    isGroupMode && mentionQuery !== null
      ? [
          ...selectedGroupRoom.participants
            .filter((p) => p.bot_name.toLowerCase().includes(mentionQuery))
            .map((p) => ({
              label: `@${p.bot_name}`,
              avatar: p.bot_avatar,
              insert: `@${p.bot_name} `,
            })),
          ...("todos".includes(mentionQuery)
            ? [{ label: "@todos", avatar: "👥", insert: "@todos " }]
            : []),
        ]
      : [];

  function insertMention(insertText: string) {
    setInput((prev) => prev.replace(/(^|\s)@[^\s@]*$/, `$1${insertText}`));
  }

  const selectedBotUsage = usage?.by_bot.find((b) => b.bot_id === selectedBot?.id);
  const workspaceSpendPct =
    usage && usage.daily_budget_usd > 0
      ? Math.min(100, (usage.today_cost_usd / usage.daily_budget_usd) * 100)
      : 0;

  return (
    <div className="flex h-screen bg-zinc-950 text-zinc-100">
      {/* Barra lateral esquerda: bots, salas do time e custos */}
      <aside className="flex w-68 shrink-0 flex-col border-r border-zinc-800 bg-zinc-950">
        <div className="flex items-center justify-between border-b border-zinc-800 px-4 py-3.5">
          <div>
            <h1 className="text-base font-semibold tracking-tight text-zinc-50">Autobot</h1>
            <p className="text-[11px] text-zinc-500">Fase 5 · Rotinas e MCP</p>
          </div>
          <button
            type="button"
            onClick={() => setShowHealthModal(true)}
            className="inline-flex items-center gap-1.5 rounded-full border border-zinc-800 bg-zinc-900 px-2.5 py-1 text-[11px] text-zinc-300 hover:bg-zinc-800"
          >
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                health?.status === "ok" ? "bg-emerald-400" : "bg-amber-400"
              }`}
            />
            {health?.status === "ok" ? "Online" : "Status"}
          </button>
        </div>

        <div className="space-y-2 p-3">
          <div className="grid grid-cols-2 gap-2">
            <button
              type="button"
              onClick={() => {
                setEditingBot(null);
                setShowBotModal(true);
              }}
              className="rounded-lg bg-zinc-100 px-2.5 py-2 text-xs font-medium text-zinc-950 transition hover:bg-white"
            >
              Criar bot
            </button>
            <button
              type="button"
              disabled={bots.length === 0}
              onClick={() => {
                setEditingGroupRoom(null);
                setShowGroupModal(true);
              }}
              className="rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-2 text-xs font-medium text-zinc-200 transition hover:bg-zinc-800 disabled:opacity-40"
            >
              Nova sala
            </button>
          </div>
          <button
            type="button"
            onClick={() => setShowIntegrationsModal(true)}
            className="w-full rounded-lg border border-zinc-800 bg-zinc-900/70 px-2.5 py-2 text-xs font-medium text-zinc-200 transition hover:bg-zinc-800"
          >
            Rotinas, MCP e cofre
          </button>
        </div>

        <nav className="flex-1 space-y-4 overflow-y-auto px-2 pb-3">
          {/* Seção: Salas do time */}
          <div>
            <p className="px-2 pb-1 text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
              Salas do time
            </p>
            {groupRooms.length === 0 ? (
              <p className="px-2 py-2 text-xs text-zinc-500">
                Nenhuma sala em grupo. Clique em "Nova sala" para reunir bots.
              </p>
            ) : (
              <div className="space-y-1">
                {groupRooms.map((room) => {
                  const active = room.id === selectedGroupRoomId;
                  return (
                    <button
                      key={room.id}
                      type="button"
                      onClick={() => setSelectedGroupRoomId(room.id)}
                      className={`flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-sm transition ${
                        active
                          ? "bg-zinc-800 text-zinc-50"
                          : "text-zinc-300 hover:bg-zinc-900 hover:text-zinc-100"
                      }`}
                    >
                      <span className="text-base">👥</span>
                      <div className="min-w-0 flex-1">
                        <p className="truncate font-medium">{room.title}</p>
                        <p className="truncate text-[11px] text-zinc-500">
                          {room.participants.length} bots
                          {room.coordinator_bot_id ? " · Chief" : ""}
                        </p>
                      </div>
                    </button>
                  );
                })}
              </div>
            )}
          </div>

          {/* Seção: Bots (conversas diretas) */}
          <div>
            <p className="px-2 pb-1 text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
              Bots
            </p>
            {bots.length === 0 && (
              <p className="px-2 py-2 text-xs text-zinc-500">
                Nenhum bot criado ainda. Clique em "Criar bot" para começar.
              </p>
            )}
            <div className="space-y-1">
              {bots.map((bot) => {
                const active = !isGroupMode && bot.id === selectedBotId;
                return (
                  <button
                    key={bot.id}
                    type="button"
                    onClick={() => {
                      setSelectedGroupRoomId(null);
                      setSelectedBotId(bot.id);
                    }}
                    className={`flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-sm transition ${
                      active
                        ? "bg-zinc-800 text-zinc-50"
                        : "text-zinc-300 hover:bg-zinc-900 hover:text-zinc-100"
                    }`}
                  >
                    <span className="text-base">{bot.avatar}</span>
                    <div className="min-w-0 flex-1">
                      <p className="truncate font-medium">{bot.name}</p>
                      <p className="truncate text-[11px] text-zinc-500">{bot.default_model}</p>
                    </div>
                  </button>
                );
              })}
            </div>
          </div>
        </nav>

        {/* Resumo de custos do workspace */}
        <div className="border-t border-zinc-800 p-4">
          <div className="flex items-center justify-between text-xs">
            <span className="text-zinc-400">Gasto diário</span>
            <span className="font-mono text-zinc-200">
              {usage ? formatUsd(usage.today_cost_usd) : "US$ 0.0000"}
            </span>
          </div>
          <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-zinc-800">
            <div
              className="h-full rounded-full bg-emerald-400 transition-all"
              style={{ width: `${workspaceSpendPct}%` }}
            />
          </div>
          <p className="mt-1.5 text-[11px] text-zinc-500">
            Teto diário: US$ {(usage?.daily_budget_usd ?? 5).toFixed(2)}
          </p>
        </div>
      </aside>

      {/* Área central: chat em tempo real (direto ou sala em grupo) */}
      <main className="flex min-w-0 flex-1 flex-col">
        {isGroupMode || selectedBot ? (
          <>
            <header className="flex items-center justify-between gap-4 border-b border-zinc-800 px-5 py-3">
              {isGroupMode ? (
                <div className="flex min-w-0 items-center gap-3">
                  <span className="text-xl">👥</span>
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <h2 className="truncate text-sm font-semibold text-zinc-100">
                        {selectedGroupRoom.title}
                      </h2>
                      <span
                        className={`h-2 w-2 rounded-full ${
                          wsConnected ? "bg-emerald-400" : "bg-zinc-600"
                        }`}
                        title={wsConnected ? "WebSocket conectado" : "Desconectado"}
                      />
                    </div>
                    <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[11px] text-zinc-400">
                      {selectedGroupRoom.participants.map((p) => (
                        <button
                          key={p.bot_id}
                          type="button"
                          onClick={() => setInspectedBotId(p.bot_id)}
                          className={`inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 transition ${
                            panelBot?.id === p.bot_id
                              ? "border-zinc-600 bg-zinc-800 text-zinc-100"
                              : "border-zinc-800 bg-zinc-900 text-zinc-400 hover:text-zinc-200"
                          }`}
                          title="Clique para inspecionar o computador, permissões e memória deste bot"
                        >
                          <span>{p.bot_avatar}</span>
                          <span>{p.bot_name}</span>
                          {p.is_coordinator && (
                            <span className="rounded bg-zinc-700 px-1 text-[10px] text-zinc-200">
                              Chief
                            </span>
                          )}
                        </button>
                      ))}
                    </div>
                  </div>
                </div>
              ) : selectedBot ? (
                <div className="flex min-w-0 items-center gap-3">
                  <span className="text-xl">{selectedBot.avatar}</span>
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <h2 className="truncate text-sm font-semibold text-zinc-100">
                        {selectedBot.name}
                      </h2>
                      <span
                        className={`h-2 w-2 rounded-full ${
                          wsConnected ? "bg-emerald-400" : "bg-zinc-600"
                        }`}
                        title={wsConnected ? "WebSocket conectado" : "Desconectado"}
                      />
                      {executionState !== "IDLE" && executionState !== "COMPLETED" && (
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                            executionState === "WAITING_APPROVAL"
                              ? "bg-amber-500/15 text-amber-300"
                              : executionState === "HUMAN_TAKEOVER"
                                ? "bg-amber-500/15 text-amber-200"
                                : executionState === "FAILED"
                                  ? "bg-red-500/15 text-red-300"
                                  : "bg-emerald-500/15 text-emerald-300"
                          }`}
                        >
                          {executionState === "WAITING_APPROVAL"
                            ? "Aguardando aprovação"
                            : executionState === "HUMAN_TAKEOVER"
                              ? "Controle humano"
                              : executionState === "FAILED"
                                ? "Falhou"
                                : "Agente ativo"}
                        </span>
                      )}
                    </div>
                    <p className="text-xs text-zinc-500">
                      {selectedBot.default_model} · Hoje:{" "}
                      {formatUsd(selectedBotUsage?.today_cost_usd ?? 0)} / US${" "}
                      {selectedBot.daily_budget_usd.toFixed(2)}
                    </p>
                  </div>
                </div>
              ) : null}

              <div className="flex items-center gap-2">
                {isGroupMode ? (
                  <button
                    type="button"
                    onClick={() => {
                      setEditingGroupRoom(selectedGroupRoom);
                      setShowGroupModal(true);
                    }}
                    className="rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1.5 text-xs text-zinc-200 hover:bg-zinc-800"
                  >
                    Editar sala
                  </button>
                ) : (
                  <>
                    <select
                      value={selectedRoomId ?? ""}
                      onChange={(e) => setSelectedRoomId(e.target.value)}
                      className="max-w-44 rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1.5 text-xs text-zinc-200 outline-none"
                    >
                      {rooms.map((room) => (
                        <option key={room.id} value={room.id}>
                          {room.title}
                        </option>
                      ))}
                    </select>
                    <button
                      type="button"
                      onClick={() => void handleNewRoom()}
                      className="rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1.5 text-xs text-zinc-200 hover:bg-zinc-800"
                    >
                      Nova conversa
                    </button>
                    {selectedBot && (
                      <button
                        type="button"
                        onClick={() => {
                          setEditingBot(selectedBot);
                          setShowBotModal(true);
                        }}
                        className="rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1.5 text-xs text-zinc-200 hover:bg-zinc-800"
                      >
                        Editar bot
                      </button>
                    )}
                  </>
                )}

                <button
                  type="button"
                  onClick={() =>
                    setRightTab((prev) => (prev === "sandbox" ? null : "sandbox"))
                  }
                  className={`rounded-lg border px-2.5 py-1.5 text-xs ${
                    rightTab === "sandbox"
                      ? "border-zinc-600 bg-zinc-800 text-zinc-100"
                      : "border-zinc-800 bg-zinc-900 text-zinc-200 hover:bg-zinc-800"
                  }`}
                >
                  Computador
                </button>
                <button
                  type="button"
                  onClick={() =>
                    setRightTab((prev) => (prev === "permissions" ? null : "permissions"))
                  }
                  className={`rounded-lg border px-2.5 py-1.5 text-xs ${
                    rightTab === "permissions"
                      ? "border-zinc-600 bg-zinc-800 text-zinc-100"
                      : "border-zinc-800 bg-zinc-900 text-zinc-200 hover:bg-zinc-800"
                  }`}
                >
                  Permissões
                </button>
                <button
                  type="button"
                  onClick={() =>
                    setRightTab((prev) => (prev === "memory" ? null : "memory"))
                  }
                  className={`rounded-lg border px-2.5 py-1.5 text-xs ${
                    rightTab === "memory"
                      ? "border-zinc-600 bg-zinc-800 text-zinc-100"
                      : "border-zinc-800 bg-zinc-900 text-zinc-200 hover:bg-zinc-800"
                  }`}
                >
                  Memória
                </button>
              </div>
            </header>

            <div className="flex-1 space-y-4 overflow-y-auto px-6 py-5">
              {messages.length === 0 && !streamingText && (
                <div className="mx-auto mt-16 max-w-md rounded-xl border border-zinc-800 bg-zinc-900/40 p-6 text-center">
                  <p className="text-2xl">{isGroupMode ? "👥" : selectedBot?.avatar}</p>
                  <h3 className="mt-2 text-sm font-medium text-zinc-100">
                    {isGroupMode
                      ? `Sala ${selectedGroupRoom.title}`
                      : `Comece uma conversa com ${selectedBot?.name}`}
                  </h3>
                  <p className="mt-1 text-xs text-zinc-400">
                    {isGroupMode
                      ? selectedGroupRoom.coordinator_bot_id
                        ? "Envie um pedido livre para o Chief of Staff coordenar o time, ou mencione um bot com @Nome."
                        : "Mencione um bot específico com @Nome (ou @todos) para acionar quem deve responder."
                      : "As respostas chegam em tempo real via WebSocket e respeitam o teto de gasto diário configurado."}
                  </p>
                </div>
              )}

              {messages.map((msg) => {
                const isCoordinatorMsg =
                  isGroupMode &&
                  msg.bot_id !== null &&
                  msg.bot_id === selectedGroupRoom.coordinator_bot_id;
                const isDelegatedMsg = Boolean(msg.delegated_by_bot_id);
                return (
                  <div
                    key={msg.id}
                    className={`flex ${msg.role === "user" ? "justify-end" : "justify-start"}`}
                  >
                    <div
                      className={`max-w-2xl rounded-xl px-4 py-3 text-sm leading-relaxed ${
                        msg.role === "user"
                          ? "bg-zinc-100 text-zinc-950"
                          : "border border-zinc-800 bg-zinc-900 text-zinc-100"
                      }`}
                    >
                      {msg.role === "assistant" && isGroupMode && (
                        <div className="mb-1.5 flex items-center gap-2 text-xs">
                          <span>{msg.bot_avatar ?? "🤖"}</span>
                          <span className="font-semibold text-zinc-200">
                            {msg.bot_name ?? "Bot"}
                          </span>
                          {isCoordinatorMsg && (
                            <span className="rounded bg-zinc-800 px-1.5 py-0.5 text-[10px] text-zinc-300">
                              Chief of Staff
                            </span>
                          )}
                          {isDelegatedMsg && (
                            <span className="rounded bg-zinc-800 px-1.5 py-0.5 text-[10px] text-emerald-300">
                              Delegado
                            </span>
                          )}
                        </div>
                      )}
                      <p className="whitespace-pre-wrap">{msg.content}</p>
                      {msg.role === "assistant" && (msg.input_tokens || msg.output_tokens) ? (
                        <p className="mt-2 text-[11px] text-zinc-500">
                          {msg.model} · {msg.input_tokens ?? 0} in / {msg.output_tokens ?? 0} out ·{" "}
                          {formatUsd(msg.cost_usd ?? 0)}
                        </p>
                      ) : null}
                    </div>
                  </div>
                );
              })}

              {isStreaming && (
                <div className="flex justify-start">
                  <div className="max-w-2xl space-y-2 rounded-xl border border-zinc-800 bg-zinc-900 px-4 py-3 text-sm leading-relaxed text-zinc-100">
                    {streamingBot && isGroupMode && (
                      <div className="flex items-center gap-2 text-xs text-zinc-300">
                        <span>{streamingBot.avatar}</span>
                        <span className="font-semibold">{streamingBot.name}</span>
                        {streamingBot.delegated && (
                          <span className="rounded bg-zinc-800 px-1.5 py-0.5 text-[10px] text-emerald-300">
                            Delegado
                          </span>
                        )}
                      </div>
                    )}
                    {toolActivities.length > 0 && (
                      <ul className="space-y-1 border-b border-zinc-800 pb-2 text-xs text-zinc-400">
                        {toolActivities.map((act, idx) => (
                          <li key={`${act.step}-${act.name}-${idx}`} className="flex items-center gap-2">
                            <span
                              className={`h-1.5 w-1.5 rounded-full ${
                                act.done ? "bg-emerald-400" : "bg-amber-400"
                              }`}
                            />
                            <span className="font-mono text-zinc-200">{act.name}</span>
                            <span className="truncate text-zinc-500">{act.summary}</span>
                          </li>
                        ))}
                      </ul>
                    )}
                    <p className="whitespace-pre-wrap">
                      {streamingText || "Pensando..."}
                    </p>
                  </div>
                </div>
              )}

              {pendingApprovals.map((approval) => (
                <div key={approval.id} className="flex justify-start">
                  <div className="w-full max-w-2xl rounded-xl border border-amber-500/40 bg-zinc-900 p-4 text-sm">
                    <div className="flex items-center justify-between gap-2">
                      <p className="text-xs font-semibold text-amber-300">
                        Aprovação necessária
                      </p>
                      <span className="rounded-md bg-zinc-800 px-2 py-0.5 font-mono text-[11px] text-zinc-200">
                        {approval.tool_name}
                      </span>
                    </div>
                    <p className="mt-1.5 text-xs text-zinc-400">
                      {approval.bot_name ?? panelBot?.name ?? "O bot"} quer executar esta ação no
                      computador. Você permite?
                    </p>
                    <pre className="mt-2.5 max-h-40 overflow-auto rounded-lg border border-zinc-800 bg-zinc-950 p-2.5 font-mono text-[11px] text-zinc-300">
                      {JSON.stringify(approval.tool_args, null, 2)}
                    </pre>
                    <div className="mt-3 flex flex-wrap gap-2">
                      <button
                        type="button"
                        disabled={decidingApprovalId === approval.id}
                        onClick={() => void handleDecideApproval(approval.id, "approved")}
                        className="rounded-lg bg-emerald-500 px-3 py-1.5 text-xs font-medium text-zinc-950 hover:bg-emerald-400 disabled:opacity-50"
                      >
                        Aprovar
                      </button>
                      <button
                        type="button"
                        disabled={decidingApprovalId === approval.id}
                        onClick={() => void handleDecideApproval(approval.id, "denied")}
                        className="rounded-lg border border-zinc-700 bg-zinc-800 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:bg-zinc-700 disabled:opacity-50"
                      >
                        Negar
                      </button>
                      <button
                        type="button"
                        disabled={decidingApprovalId === approval.id}
                        onClick={() => void handleStartTakeover(approval.bot_id)}
                        className="rounded-lg border border-amber-500/40 bg-amber-950/30 px-3 py-1.5 text-xs font-medium text-amber-200 hover:bg-amber-950/50 disabled:opacity-50"
                      >
                        Assumir controle
                      </button>
                    </div>
                  </div>
                </div>
              ))}

              {chatError && (
                <div className="mx-auto max-w-2xl rounded-lg border border-red-900/60 bg-red-950/40 px-4 py-2.5 text-xs text-red-300">
                  {chatError}
                </div>
              )}

              <div ref={messagesEndRef} />
            </div>

            <form
              onSubmit={handleSendMessage}
              className="border-t border-zinc-800 bg-zinc-950 px-5 py-3.5"
            >
              <div className="mx-auto max-w-3xl space-y-2">
                {mentionOptions.length > 0 && (
                  <div className="flex flex-wrap items-center gap-1.5">
                    {mentionOptions.map((opt) => (
                      <button
                        key={opt.label}
                        type="button"
                        onClick={() => insertMention(opt.insert)}
                        className="inline-flex items-center gap-1 rounded-md border border-zinc-700 bg-zinc-900 px-2 py-1 text-xs text-zinc-200 hover:bg-zinc-800"
                      >
                        <span>{opt.avatar}</span>
                        <span>{opt.label}</span>
                      </button>
                    ))}
                  </div>
                )}

                <div className="flex items-end gap-2.5">
                  <textarea
                    rows={2}
                    value={input}
                    onChange={(e) => setInput(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" && !e.shiftKey) {
                        e.preventDefault();
                        handleSendMessage(e);
                      }
                    }}
                    placeholder={
                      isGroupMode
                        ? "Digite @Nome para chamar um bot, @todos ou envie para o Chief of Staff... (Enter para enviar)"
                        : `Escreva para ${selectedBot?.name ?? "o bot"}... (Enter para enviar)`
                    }
                    className="min-w-0 flex-1 resize-none rounded-xl border border-zinc-800 bg-zinc-900 px-3.5 py-2.5 text-sm text-zinc-100 outline-none focus:border-zinc-600"
                  />
                  <button
                    type="submit"
                    disabled={isStreaming || !input.trim()}
                    className="rounded-xl bg-zinc-100 px-4 py-2.5 text-sm font-medium text-zinc-950 hover:bg-white disabled:opacity-50"
                  >
                    {isStreaming ? "Respondendo..." : "Enviar"}
                  </button>
                </div>
                <label className="inline-flex items-center gap-2 text-xs text-zinc-400">
                  <input
                    type="checkbox"
                    checked={enableTools}
                    onChange={(e) => setEnableTools(e.target.checked)}
                    className="rounded border-zinc-700 bg-zinc-900"
                  />
                  Permitir uso do computador (terminal, arquivos e navegador)
                </label>
              </div>
            </form>
          </>
        ) : (
          <div className="flex flex-1 flex-col items-center justify-center p-8 text-center">
            <h2 className="text-lg font-semibold text-zinc-100">Bem-vindo ao Autobot</h2>
            <p className="mt-2 max-w-md text-sm text-zinc-400">
              Crie seu primeiro bot para conversar com o Gemini em tempo real, registrar memórias
              persistentes e acompanhar o custo por conversa.
            </p>
            <button
              type="button"
              onClick={() => {
                setEditingBot(null);
                setShowBotModal(true);
              }}
              className="mt-5 rounded-lg bg-zinc-100 px-4 py-2 text-sm font-medium text-zinc-950 hover:bg-white"
            >
              Criar primeiro bot
            </button>
          </div>
        )}
      </main>

      {/* Painel direito: computador ao vivo, permissões ou memória do bot */}
      {panelBot && rightTab && (
        <aside
          className={`flex h-full shrink-0 flex-col border-l border-zinc-800 bg-zinc-950/80 ${
            rightTab === "sandbox" ? "w-[460px]" : "w-96"
          }`}
        >
          {isGroupMode && selectedGroupRoom.participants.length > 1 && (
            <div className="flex items-center justify-between gap-2 border-b border-zinc-800 px-3 py-2 text-xs">
              <span className="text-zinc-500">Bot inspecionado</span>
              <select
                value={panelBot.id}
                onChange={(e) => setInspectedBotId(e.target.value)}
                className="rounded-md border border-zinc-800 bg-zinc-900 px-2 py-1 text-xs text-zinc-200 outline-none"
              >
                {selectedGroupRoom.participants.map((p) => (
                  <option key={p.bot_id} value={p.bot_id}>
                    {p.bot_avatar} {p.bot_name}
                  </option>
                ))}
              </select>
            </div>
          )}

          <div className="flex border-b border-zinc-800">
            <button
              type="button"
              onClick={() => setRightTab("sandbox")}
              className={`flex-1 py-2.5 text-xs font-medium ${
                rightTab === "sandbox"
                  ? "bg-zinc-900 text-zinc-100"
                  : "text-zinc-500 hover:text-zinc-300"
              }`}
            >
              Computador
            </button>
            <button
              type="button"
              onClick={() => setRightTab("permissions")}
              className={`flex-1 py-2.5 text-xs font-medium ${
                rightTab === "permissions"
                  ? "bg-zinc-900 text-zinc-100"
                  : "text-zinc-500 hover:text-zinc-300"
              }`}
            >
              Permissões
            </button>
            <button
              type="button"
              onClick={() => setRightTab("memory")}
              className={`flex-1 py-2.5 text-xs font-medium ${
                rightTab === "memory"
                  ? "bg-zinc-900 text-zinc-100"
                  : "text-zinc-500 hover:text-zinc-300"
              }`}
            >
              Memória
            </button>
          </div>
          {rightTab === "sandbox" ? (
            <SandboxPanel
              bot={panelBot}
              takeoverActive={takeoverActive}
              onStartTakeover={() => handleStartTakeover(panelBot.id)}
              onReleaseTakeover={handleReleaseTakeover}
            />
          ) : rightTab === "permissions" ? (
            <PermissionsPanel bot={panelBot} />
          ) : (
            <MemoryPanel
              bot={panelBot}
              onBotUpdated={(updated) =>
                setBots((prev) => prev.map((b) => (b.id === updated.id ? updated : b)))
              }
            />
          )}
        </aside>
      )}

      {/* Modal criar/editar bot */}
      {showBotModal && (
        <BotFormModal
          bot={editingBot}
          models={models}
          onClose={() => {
            setShowBotModal(false);
            setEditingBot(null);
          }}
          onSave={handleSaveBot}
          onDelete={editingBot ? handleDeleteBot : undefined}
        />
      )}

      {/* Modal criar/editar sala do time */}
      {showGroupModal && (
        <GroupRoomModal
          room={editingGroupRoom}
          bots={bots}
          onClose={() => {
            setShowGroupModal(false);
            setEditingGroupRoom(null);
          }}
          onSave={handleSaveGroupRoom}
          onDelete={editingGroupRoom ? handleDeleteGroupRoom : undefined}
        />
      )}

      {/* Modal rotinas, conectores MCP e cofre */}
      {showIntegrationsModal && (
        <IntegrationsModal
          bots={bots}
          onClose={() => setShowIntegrationsModal(false)}
          onRoutineRan={() => {
            void refreshUsage();
            if (selectedBotId) {
              void fetchBotRooms(selectedBotId).then(setRooms).catch(() => {});
            }
          }}
        />
      )}

      {/* Modal de status dos serviços */}
      {showHealthModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
          <div className="w-full max-w-md rounded-xl border border-zinc-800 bg-zinc-900 p-5">
            <div className="flex items-center justify-between border-b border-zinc-800 pb-3">
              <h2 className="text-sm font-semibold text-zinc-100">Status dos serviços</h2>
              <button
                type="button"
                onClick={() => setShowHealthModal(false)}
                className="text-xs text-zinc-400 hover:text-zinc-200"
              >
                Fechar
              </button>
            </div>
            {health ? (
              <dl className="mt-4 space-y-3 text-xs">
                <div className="flex justify-between">
                  <dt className="text-zinc-400">PostgreSQL</dt>
                  <dd className={health.services.postgres.ok ? "text-emerald-400" : "text-amber-400"}>
                    {health.services.postgres.detail}
                  </dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-zinc-400">Redis</dt>
                  <dd className={health.services.redis.ok ? "text-emerald-400" : "text-amber-400"}>
                    {health.services.redis.detail}
                  </dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-zinc-400">Chave Gemini</dt>
                  <dd className={health.gemini_configured ? "text-emerald-400" : "text-amber-400"}>
                    {health.gemini_configured ? "Configurada" : "Pendente"}
                  </dd>
                </div>
              </dl>
            ) : (
              <p className="mt-4 text-xs text-zinc-400">Carregando status...</p>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
