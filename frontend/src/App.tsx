import { useCallback, useEffect, useState } from "react";

interface ServiceStatus {
  ok: boolean;
  detail: string;
}

interface HealthResponse {
  status: "ok" | "degraded";
  app: string;
  env: string;
  gemini_configured: boolean;
  services: {
    postgres: ServiceStatus;
    redis: ServiceStatus;
  };
}

function StatusBadge({ ok, okLabel = "Ativo", failLabel = "Indisponível" }: { ok: boolean; okLabel?: string; failLabel?: string }) {
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium ${
        ok
          ? "bg-emerald-500/15 text-emerald-300 ring-1 ring-inset ring-emerald-500/30"
          : "bg-amber-500/15 text-amber-300 ring-1 ring-inset ring-amber-500/30"
      }`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${ok ? "bg-emerald-400" : "bg-amber-400"}`} />
      {ok ? okLabel : failLabel}
    </span>
  );
}

export default function App() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const fetchHealth = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch("/api/health");
      const data = (await res.json()) as HealthResponse;
      setHealth(data);
    } catch {
      setHealth(null);
      setError("Não foi possível alcançar o backend em /api/health.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void fetchHealth();
  }, [fetchHealth]);

  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-100">
      <div className="mx-auto max-w-3xl px-6 py-12">
        <header className="flex items-center justify-between gap-4 border-b border-zinc-800 pb-6">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight text-zinc-50">Autobot</h1>
            <p className="mt-1 text-sm text-zinc-400">
              Ambiente local de agentes autônomos com Gemini · Fase 0
            </p>
          </div>
          <button
            type="button"
            onClick={() => void fetchHealth()}
            disabled={loading}
            className="rounded-lg border border-zinc-700 bg-zinc-900 px-3.5 py-2 text-sm font-medium text-zinc-200 transition hover:bg-zinc-800 disabled:opacity-50"
          >
            {loading ? "Verificando..." : "Atualizar status"}
          </button>
        </header>

        <main className="mt-8 space-y-6">
          <section className="rounded-xl border border-zinc-800 bg-zinc-900/60 p-6">
            <div className="flex items-center justify-between gap-4">
              <h2 className="text-base font-medium text-zinc-100">Status dos serviços</h2>
              {health && (
                <StatusBadge
                  ok={health.status === "ok"}
                  okLabel="Ambiente saudável"
                  failLabel="Ambiente degradado"
                />
              )}
            </div>

            {error && (
              <p className="mt-4 rounded-lg border border-red-900/60 bg-red-950/40 px-4 py-3 text-sm text-red-300">
                {error}
              </p>
            )}

            {health && (
              <dl className="mt-5 divide-y divide-zinc-800 text-sm">
                <div className="flex items-center justify-between py-3">
                  <dt className="text-zinc-300">Backend FastAPI ({health.env})</dt>
                  <dd>
                    <StatusBadge ok={true} />
                  </dd>
                </div>
                <div className="flex items-center justify-between py-3">
                  <div>
                    <dt className="text-zinc-300">PostgreSQL</dt>
                    <p className="text-xs text-zinc-500">{health.services.postgres.detail}</p>
                  </div>
                  <dd>
                    <StatusBadge ok={health.services.postgres.ok} />
                  </dd>
                </div>
                <div className="flex items-center justify-between py-3">
                  <div>
                    <dt className="text-zinc-300">Redis</dt>
                    <p className="text-xs text-zinc-500">{health.services.redis.detail}</p>
                  </div>
                  <dd>
                    <StatusBadge ok={health.services.redis.ok} />
                  </dd>
                </div>
                <div className="flex items-center justify-between py-3">
                  <div>
                    <dt className="text-zinc-300">Chave da API do Gemini</dt>
                    <p className="text-xs text-zinc-500">
                      {health.gemini_configured
                        ? "Configurada no arquivo .env"
                        : "Pendente — preencha GEMINI_API_KEY no .env para a Fase 1"}
                    </p>
                  </div>
                  <dd>
                    <StatusBadge
                      ok={health.gemini_configured}
                      okLabel="Configurada"
                      failLabel="Pendente"
                    />
                  </dd>
                </div>
              </dl>
            )}
          </section>

          <section className="rounded-xl border border-zinc-800 bg-zinc-900/40 p-6">
            <h2 className="text-base font-medium text-zinc-100">Próximo passo do roadmap</h2>
            <p className="mt-2 text-sm text-zinc-400">
              Com PostgreSQL e Redis saudáveis aqui, avançamos para a <strong className="text-zinc-200">Fase 1</strong>:
              cadastro de bots, chat em tempo real com Gemini, memória persistente e controle de custos.
            </p>
          </section>
        </main>
      </div>
    </div>
  );
}
