import { FormEvent, useState } from "react";
import type { Bot, GroupRoom, GroupRoomPayload } from "../types";

interface GroupRoomModalProps {
  room: GroupRoom | null;
  bots: Bot[];
  onClose: () => void;
  onSave: (payload: GroupRoomPayload) => Promise<void>;
  onDelete?: () => Promise<void>;
}

export function GroupRoomModal({
  room,
  bots,
  onClose,
  onSave,
  onDelete,
}: GroupRoomModalProps) {
  const [title, setTitle] = useState(room?.title ?? "");
  const [selectedBotIds, setSelectedBotIds] = useState<string[]>(
    room ? room.participants.map((p) => p.bot_id) : bots.slice(0, 2).map((b) => b.id)
  );
  const [coordinatorBotId, setCoordinatorBotId] = useState<string>(
    room?.coordinator_bot_id ?? ""
  );
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function toggleBot(botId: string) {
    setSelectedBotIds((prev) => {
      const next = prev.includes(botId)
        ? prev.filter((id) => id !== botId)
        : [...prev, botId];
      if (!next.includes(coordinatorBotId)) {
        setCoordinatorBotId("");
      }
      return next;
    });
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!title.trim()) {
      setError("Informe um nome para a sala.");
      return;
    }
    if (selectedBotIds.length === 0) {
      setError("Selecione pelo menos um bot participante.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await onSave({
        title: title.trim(),
        bot_ids: selectedBotIds,
        coordinator_bot_id: coordinatorBotId || null,
        clear_coordinator: !coordinatorBotId,
      });
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao salvar sala.");
    } finally {
      setSaving(false);
    }
  }

  const selectedBots = bots.filter((b) => selectedBotIds.includes(b.id));

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
      <div className="w-full max-w-lg rounded-xl border border-zinc-800 bg-zinc-900 p-5 text-zinc-100">
        <div className="flex items-center justify-between border-b border-zinc-800 pb-3">
          <h2 className="text-sm font-semibold">
            {room ? "Editar sala do time" : "Nova sala do time"}
          </h2>
          <button
            type="button"
            onClick={onClose}
            className="text-xs text-zinc-400 hover:text-zinc-200"
          >
            Fechar
          </button>
        </div>

        <form onSubmit={(e) => void handleSubmit(e)} className="mt-4 space-y-4">
          <div>
            <label className="block text-xs font-medium text-zinc-300">
              Nome da sala
            </label>
            <input
              type="text"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="Ex.: Time de pesquisa e dev"
              className="mt-1.5 w-full rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 outline-none focus:border-zinc-600"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-zinc-300">
              Bots participantes ({selectedBotIds.length})
            </label>
            <div className="mt-1.5 max-h-48 space-y-1.5 overflow-y-auto rounded-lg border border-zinc-800 bg-zinc-950 p-2">
              {bots.length === 0 ? (
                <p className="p-2 text-xs text-zinc-500">
                  Crie pelo menos um bot antes de montar uma sala.
                </p>
              ) : (
                bots.map((bot) => {
                  const checked = selectedBotIds.includes(bot.id);
                  return (
                    <label
                      key={bot.id}
                      className={`flex cursor-pointer items-center gap-2.5 rounded-lg px-2.5 py-2 text-xs transition ${
                        checked ? "bg-zinc-800/80 text-zinc-100" : "text-zinc-400 hover:bg-zinc-900"
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggleBot(bot.id)}
                        className="rounded border-zinc-700 bg-zinc-900"
                      />
                      <span className="text-base">{bot.avatar}</span>
                      <div className="min-w-0 flex-1">
                        <p className="truncate font-medium text-zinc-100">{bot.name}</p>
                        <p className="truncate text-[11px] text-zinc-500">{bot.default_model}</p>
                      </div>
                    </label>
                  );
                })
              )}
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-zinc-300">
              Chief of Staff (coordenador opcional)
            </label>
            <select
              value={coordinatorBotId}
              onChange={(e) => setCoordinatorBotId(e.target.value)}
              className="mt-1.5 w-full rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 outline-none focus:border-zinc-600"
            >
              <option value="">Nenhum (apenas @menções)</option>
              {selectedBots.map((bot) => (
                <option key={bot.id} value={bot.id}>
                  {bot.avatar} {bot.name}
                </option>
              ))}
            </select>
            <p className="mt-1 text-[11px] text-zinc-500">
              Quando definido, mensagens sem @menção vão para o Chief of Staff, que pode delegar
              subtarefas aos outros bots da sala.
            </p>
          </div>

          {error && (
            <p className="rounded-lg border border-red-900/60 bg-red-950/40 px-3 py-2 text-xs text-red-300">
              {error}
            </p>
          )}

          <div className="flex items-center justify-between pt-2">
            {room && onDelete ? (
              <button
                type="button"
                disabled={saving}
                onClick={() => void onDelete()}
                className="rounded-lg border border-red-900/60 bg-red-950/30 px-3 py-2 text-xs font-medium text-red-300 hover:bg-red-950/60 disabled:opacity-50"
              >
                Excluir sala
              </button>
            ) : (
              <span />
            )}

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={onClose}
                className="rounded-lg border border-zinc-800 bg-zinc-950 px-3.5 py-2 text-xs text-zinc-300 hover:bg-zinc-800"
              >
                Cancelar
              </button>
              <button
                type="submit"
                disabled={saving || bots.length === 0}
                className="rounded-lg bg-zinc-100 px-4 py-2 text-xs font-medium text-zinc-950 hover:bg-white disabled:opacity-50"
              >
                {saving ? "Salvando..." : room ? "Salvar alterações" : "Criar sala"}
              </button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}
