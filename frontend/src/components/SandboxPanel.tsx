import { useCallback, useEffect, useState } from "react";
import {
  buildSandboxVncIframeUrl,
  fetchSandboxStatus,
  recycleSandboxBrowser,
  startSandbox,
  stopSandbox,
} from "../api";
import type { Bot, SandboxStatus } from "../types";

interface SandboxPanelProps {
  bot: Bot;
  takeoverActive: boolean;
  onStartTakeover: () => Promise<void>;
  onReleaseTakeover: () => Promise<void>;
}

export function SandboxPanel({
  bot,
  takeoverActive,
  onStartTakeover,
  onReleaseTakeover,
}: SandboxPanelProps) {
  const [status, setStatus] = useState<SandboxStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [iframeKey, setIframeKey] = useState(0);

  const loadStatus = useCallback(async () => {
    try {
      const data = await fetchSandboxStatus(bot.id);
      setStatus(data);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao consultar sandbox.");
    }
  }, [bot.id]);

  useEffect(() => {
    setStatus(null);
    setError(null);
    void loadStatus();
  }, [loadStatus]);

  // Recarrega o iframe noVNC quando o modo view_only muda (assumir / devolver controle)
  useEffect(() => {
    setIframeKey((k) => k + 1);
  }, [takeoverActive]);

  async function handleStart() {
    setBusy(true);
    setError(null);
    try {
      const data = await startSandbox(bot.id);
      setStatus(data);
      setIframeKey((k) => k + 1);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Não foi possível ligar o computador.");
    } finally {
      setBusy(false);
    }
  }

  async function handleStop() {
    setBusy(true);
    setError(null);
    try {
      const data = await stopSandbox(bot.id);
      setStatus(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Não foi possível parar o computador.");
    } finally {
      setBusy(false);
    }
  }

  async function handleRecycle() {
    setBusy(true);
    setError(null);
    try {
      await recycleSandboxBrowser(bot.id);
      await loadStatus();
      setIframeKey((k) => k + 1);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Não foi possível reciclar o navegador.");
    } finally {
      setBusy(false);
    }
  }

  async function handleToggleTakeover() {
    setBusy(true);
    setError(null);
    try {
      if (takeoverActive) {
        await onReleaseTakeover();
      } else {
        await onStartTakeover();
      }
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Não foi possível alternar o controle da tela."
      );
    } finally {
      setBusy(false);
    }
  }

  const isRunning = status?.state === "running";
  const vncUrl = buildSandboxVncIframeUrl(bot.id, !takeoverActive);

  return (
    <div className="flex flex-1 flex-col overflow-hidden">
      <div className="space-y-3 border-b border-zinc-800 p-4">
        <div className="flex items-center justify-between">
          <div>
            <p className="text-xs font-medium text-zinc-200">Computador do bot</p>
            <p className="mt-0.5 text-[11px] text-zinc-500">
              {status
                ? status.state === "running"
                  ? `Ligado · Chromium ${status.browser_ram_mb.toFixed(0)} MB`
                  : status.state === "stopped"
                    ? "Parado (arquivos e cookies preservados)"
                    : "Ainda não inicializado"
                : "Verificando..."}
            </p>
          </div>
          <span
            className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
              takeoverActive
                ? "bg-amber-500/15 text-amber-300"
                : isRunning
                  ? "bg-emerald-500/15 text-emerald-300"
                  : "bg-zinc-800 text-zinc-400"
            }`}
          >
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                takeoverActive
                  ? "bg-amber-400"
                  : isRunning
                    ? "bg-emerald-400"
                    : "bg-zinc-500"
              }`}
            />
            {takeoverActive ? "Você no controle" : isRunning ? "Visualização" : "Parado"}
          </span>
        </div>

        <div className="flex flex-wrap gap-2">
          {!isRunning ? (
            <button
              type="button"
              disabled={busy}
              onClick={() => void handleStart()}
              className="rounded-lg bg-zinc-100 px-3 py-1.5 text-xs font-medium text-zinc-950 hover:bg-white disabled:opacity-50"
            >
              {busy ? "Ligando..." : "Ligar computador"}
            </button>
          ) : (
            <>
              <button
                type="button"
                disabled={busy}
                onClick={() => void handleToggleTakeover()}
                className={`rounded-lg px-3 py-1.5 text-xs font-medium disabled:opacity-50 ${
                  takeoverActive
                    ? "bg-amber-400 text-zinc-950 hover:bg-amber-300"
                    : "bg-zinc-100 text-zinc-950 hover:bg-white"
                }`}
              >
                {takeoverActive ? "Devolver ao bot" : "Assumir controle"}
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => void handleStop()}
                className="rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-200 hover:bg-zinc-800 disabled:opacity-50"
              >
                Parar
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => void handleRecycle()}
                className="rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-200 hover:bg-zinc-800 disabled:opacity-50"
              >
                Reciclar navegador
              </button>
              <a
                href={vncUrl}
                target="_blank"
                rel="noreferrer"
                className="rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-200 hover:bg-zinc-800"
              >
                Abrir em nova aba
              </a>
            </>
          )}
          <button
            type="button"
            disabled={busy}
            onClick={() => void loadStatus()}
            className="rounded-lg border border-zinc-800 px-2.5 py-1.5 text-xs text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200"
          >
            Atualizar
          </button>
        </div>

        {takeoverActive && (
          <p className="rounded-lg border border-amber-500/40 bg-amber-950/30 px-3 py-2 text-[11px] text-amber-200">
            Mouse e teclado liberados na tela abaixo (ideal para login, 2FA ou CAPTCHA). Quando
            terminar, clique em "Devolver ao bot".
          </p>
        )}

        {error && (
          <p className="rounded-lg border border-red-900/60 bg-red-950/40 px-3 py-2 text-xs text-red-300">
            {error}
          </p>
        )}
      </div>

      <div className="flex flex-1 flex-col bg-black p-3">
        {isRunning ? (
          <iframe
            key={iframeKey}
            src={vncUrl}
            title={`Tela ao vivo de ${bot.name}`}
            className="h-full min-h-[340px] w-full rounded-lg border border-zinc-800 bg-black"
          />
        ) : (
          <div className="flex flex-1 flex-col items-center justify-center rounded-lg border border-dashed border-zinc-800 bg-zinc-950 p-6 text-center">
            <p className="text-sm font-medium text-zinc-300">Tela ao vivo indisponível</p>
            <p className="mt-1.5 max-w-xs text-xs text-zinc-500">
              Clique em "Ligar computador" acima ou peça ao bot para executar uma tarefa no
              terminal/navegador para iniciar o sandbox automaticamente.
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
