import { FormEvent, useState } from "react";
import type { Bot, BotPayload, ModelOption } from "../types";

interface BotFormModalProps {
  bot?: Bot | null;
  models: ModelOption[];
  onClose: () => void;
  onSave: (payload: BotPayload) => Promise<void>;
  onDelete?: () => Promise<void>;
}

const AVATAR_SUGGESTIONS = ["🤖", "🧠", "⚡", "🛠️", "📊", "🔎", "✍️", "🐍"];

export function BotFormModal({ bot, models, onClose, onSave, onDelete }: BotFormModalProps) {
  const [name, setName] = useState(bot?.name ?? "");
  const [avatar, setAvatar] = useState(bot?.avatar ?? "🤖");
  const initialModel =
    bot?.default_model && models.some((m) => m.id === bot.default_model)
      ? bot.default_model
      : models[0]?.id ?? "gemini-3.8-flash";
  const [defaultModel, setDefaultModel] = useState(initialModel);
  const [systemPrompt, setSystemPrompt] = useState(
    bot?.system_prompt ?? "Você é um assistente útil, claro e direto. Responda em português."
  );
  const [dailyBudget, setDailyBudget] = useState(String(bot?.daily_budget_usd ?? 1.0));
  const [maxSteps, setMaxSteps] = useState(String(bot?.max_steps ?? 10));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    const trimmedName = name.trim();
    if (!trimmedName) {
      setError("Informe o nome do bot.");
      return;
    }
    const parsedBudget = Number(dailyBudget);
    const parsedSteps = Number(maxSteps);
    if (!Number.isFinite(parsedBudget) || parsedBudget <= 0) {
      setError("O teto diário deve ser maior que zero.");
      return;
    }
    if (!Number.isInteger(parsedSteps) || parsedSteps < 1) {
      setError("O teto de passos deve ser um número inteiro maior que zero.");
      return;
    }

    setSaving(true);
    try {
      await onSave({
        name: trimmedName,
        avatar: avatar.trim() || "🤖",
        default_model: defaultModel,
        system_prompt: systemPrompt,
        daily_budget_usd: parsedBudget,
        max_steps: parsedSteps,
      });
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Não foi possível salvar o bot.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
      <div className="w-full max-w-lg rounded-xl border border-zinc-800 bg-zinc-900 p-6 shadow-xl">
        <div className="flex items-center justify-between border-b border-zinc-800 pb-4">
          <h2 className="text-lg font-semibold text-zinc-100">
            {bot ? "Editar bot" : "Criar bot"}
          </h2>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg px-2 py-1 text-sm text-zinc-400 hover:bg-zinc-800 hover:text-zinc-200"
          >
            Fechar
          </button>
        </div>

        <form onSubmit={(e) => void handleSubmit(e)} className="mt-5 space-y-4">
          <div className="grid grid-cols-4 gap-3">
            <div className="col-span-3">
              <label className="block text-xs font-medium text-zinc-400">Nome do bot</label>
              <input
                type="text"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Ex.: Assistente técnico"
                className="mt-1.5 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 outline-none focus:border-zinc-500"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-zinc-400">Avatar</label>
              <input
                type="text"
                value={avatar}
                onChange={(e) => setAvatar(e.target.value)}
                maxLength={8}
                className="mt-1.5 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-center text-base text-zinc-100 outline-none focus:border-zinc-500"
              />
            </div>
          </div>

          <div className="flex flex-wrap gap-1.5">
            {AVATAR_SUGGESTIONS.map((emoji) => (
              <button
                key={emoji}
                type="button"
                onClick={() => setAvatar(emoji)}
                className={`rounded-md border px-2 py-1 text-sm transition ${
                  avatar === emoji
                    ? "border-zinc-500 bg-zinc-800"
                    : "border-zinc-800 bg-zinc-950 hover:bg-zinc-800"
                }`}
              >
                {emoji}
              </button>
            ))}
          </div>

          <div>
            <label className="block text-xs font-medium text-zinc-400">Modelo padrão</label>
            <select
              value={defaultModel}
              onChange={(e) => setDefaultModel(e.target.value)}
              className="mt-1.5 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 outline-none focus:border-zinc-500"
            >
              {models.map((model) => (
                <option key={model.id} value={model.id}>
                  {model.label}
                </option>
              ))}
            </select>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-medium text-zinc-400">
                Teto diário (US$)
              </label>
              <input
                type="number"
                step="0.10"
                min="0.01"
                value={dailyBudget}
                onChange={(e) => setDailyBudget(e.target.value)}
                className="mt-1.5 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 outline-none focus:border-zinc-500"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-zinc-400">Teto de passos</label>
              <input
                type="number"
                min="1"
                max="100"
                value={maxSteps}
                onChange={(e) => setMaxSteps(e.target.value)}
                className="mt-1.5 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 outline-none focus:border-zinc-500"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-zinc-400">
              Papel e instruções de sistema
            </label>
            <textarea
              rows={4}
              value={systemPrompt}
              onChange={(e) => setSystemPrompt(e.target.value)}
              className="mt-1.5 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 outline-none focus:border-zinc-500"
            />
          </div>

          {error && (
            <p className="rounded-lg border border-red-900/60 bg-red-950/40 px-3 py-2 text-xs text-red-300">
              {error}
            </p>
          )}

          <div className="flex items-center justify-between pt-2">
            {bot && onDelete ? (
              <button
                type="button"
                disabled={saving}
                onClick={() => void onDelete()}
                className="rounded-lg border border-red-900/60 px-3 py-2 text-xs font-medium text-red-300 hover:bg-red-950/40 disabled:opacity-50"
              >
                Excluir bot
              </button>
            ) : (
              <span />
            )}

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={onClose}
                className="rounded-lg border border-zinc-700 px-3.5 py-2 text-sm text-zinc-300 hover:bg-zinc-800"
              >
                Cancelar
              </button>
              <button
                type="submit"
                disabled={saving}
                className="rounded-lg bg-zinc-100 px-4 py-2 text-sm font-medium text-zinc-950 hover:bg-white disabled:opacity-50"
              >
                {saving ? "Salvando..." : bot ? "Salvar alterações" : "Criar bot"}
              </button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}
