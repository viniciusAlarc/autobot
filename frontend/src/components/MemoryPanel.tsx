import { FormEvent, useEffect, useState } from "react";
import {
  createBotMemory,
  deleteBotMemory,
  fetchBotMemories,
  searchBotMemories,
  updateBot,
} from "../api";
import type { Bot, MemoryItem } from "../types";

interface MemoryPanelProps {
  bot: Bot;
  onBotUpdated: (updated: Bot) => void;
}

export function MemoryPanel({ bot, onBotUpdated }: MemoryPanelProps) {
  const [userMemory, setUserMemory] = useState(bot.user_memory);
  const [botMemory, setBotMemory] = useState(bot.bot_memory);
  const [savingDocs, setSavingDocs] = useState(false);
  const [docStatus, setDocStatus] = useState<string | null>(null);

  const [memories, setMemories] = useState<MemoryItem[]>([]);
  const [newMemory, setNewMemory] = useState("");
  const [searchQuery, setSearchQuery] = useState("");
  const [addingMemory, setAddingMemory] = useState(false);

  useEffect(() => {
    setUserMemory(bot.user_memory);
    setBotMemory(bot.bot_memory);
    setDocStatus(null);
    setSearchQuery("");
    void fetchBotMemories(bot.id)
      .then(setMemories)
      .catch(() => setMemories([]));
  }, [bot.id, bot.user_memory, bot.bot_memory]);

  async function handleSaveDocs() {
    setSavingDocs(true);
    setDocStatus(null);
    try {
      const updated = await updateBot(bot.id, {
        user_memory: userMemory,
        bot_memory: botMemory,
      });
      onBotUpdated(updated);
      setDocStatus("Memória salva.");
    } catch {
      setDocStatus("Erro ao salvar memória.");
    } finally {
      setSavingDocs(false);
    }
  }

  async function handleAddMemory(e: FormEvent) {
    e.preventDefault();
    if (!newMemory.trim()) return;
    setAddingMemory(true);
    try {
      const item = await createBotMemory(bot.id, newMemory.trim());
      setMemories((prev) => [item, ...prev]);
      setNewMemory("");
    } finally {
      setAddingMemory(false);
    }
  }

  async function handleSearch(e: FormEvent) {
    e.preventDefault();
    const q = searchQuery.trim();
    if (!q) {
      const all = await fetchBotMemories(bot.id);
      setMemories(all);
      return;
    }
    const found = await searchBotMemories(bot.id, q);
    setMemories(found);
  }

  async function handleDeleteMemory(memoryId: string) {
    await deleteBotMemory(bot.id, memoryId);
    setMemories((prev) => prev.filter((item) => item.id !== memoryId));
  }

  return (
    <div className="flex flex-1 flex-col overflow-hidden">
      <div className="flex-1 space-y-5 overflow-y-auto p-4">
        <section className="space-y-3">
          <div>
            <label className="block text-xs font-medium text-zinc-400">
              Sobre você (user.md)
            </label>
            <textarea
              rows={3}
              value={userMemory}
              onChange={(e) => setUserMemory(e.target.value)}
              placeholder="Preferências, estilo de resposta, contexto pessoal..."
              className="mt-1.5 w-full rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-2 text-xs text-zinc-200 outline-none focus:border-zinc-600"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-zinc-400">
              Notas do bot (memory.md)
            </label>
            <textarea
              rows={4}
              value={botMemory}
              onChange={(e) => setBotMemory(e.target.value)}
              placeholder="Fatos persistentes, decisões e contexto de longo prazo..."
              className="mt-1.5 w-full rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-2 text-xs text-zinc-200 outline-none focus:border-zinc-600"
            />
          </div>

          <div className="flex items-center justify-between gap-2">
            <button
              type="button"
              disabled={savingDocs}
              onClick={() => void handleSaveDocs()}
              className="rounded-lg bg-zinc-100 px-3 py-1.5 text-xs font-medium text-zinc-950 hover:bg-white disabled:opacity-50"
            >
              {savingDocs ? "Salvando..." : "Salvar memória"}
            </button>
            {docStatus && <span className="text-xs text-emerald-400">{docStatus}</span>}
          </div>
        </section>

        <section className="border-t border-zinc-800 pt-4">
          <h3 className="text-xs font-semibold text-zinc-200">Memória semântica (pgvector)</h3>

          <form onSubmit={(e) => void handleAddMemory(e)} className="mt-2.5 space-y-2">
            <textarea
              rows={2}
              value={newMemory}
              onChange={(e) => setNewMemory(e.target.value)}
              placeholder="Registrar um fato para busca semântica..."
              className="w-full rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-2 text-xs text-zinc-200 outline-none focus:border-zinc-600"
            />
            <button
              type="submit"
              disabled={addingMemory || !newMemory.trim()}
              className="w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:bg-zinc-800 disabled:opacity-50"
            >
              {addingMemory ? "Indexando..." : "Adicionar memória"}
            </button>
          </form>

          <form onSubmit={(e) => void handleSearch(e)} className="mt-3 flex gap-1.5">
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Buscar por significado..."
              className="min-w-0 flex-1 rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1.5 text-xs text-zinc-200 outline-none focus:border-zinc-600"
            />
            <button
              type="submit"
              className="rounded-lg border border-zinc-700 px-2.5 py-1.5 text-xs text-zinc-300 hover:bg-zinc-800"
            >
              Buscar
            </button>
          </form>

          <ul className="mt-3 space-y-2">
            {memories.length === 0 && (
              <li className="text-xs text-zinc-500">Nenhuma memória registrada ainda.</li>
            )}
            {memories.map((item) => (
              <li
                key={item.id}
                className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-2.5 text-xs text-zinc-300"
              >
                <p className="whitespace-pre-wrap leading-relaxed">{item.content}</p>
                <div className="mt-2 flex items-center justify-between text-[11px] text-zinc-500">
                  <span>{item.has_embedding ? "Vetorizado" : "Texto"}</span>
                  <button
                    type="button"
                    onClick={() => void handleDeleteMemory(item.id)}
                    className="text-zinc-500 hover:text-red-400"
                  >
                    Remover
                  </button>
                </div>
              </li>
            ))}
          </ul>
        </section>
      </div>
    </div>
  );
}
