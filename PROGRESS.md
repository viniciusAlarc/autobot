# Autobot — Progresso

> Memória oficial do projeto (guardrail G5). Toda mudança de código entra aqui,
> na mesma resposta que a produziu. Mais recente no topo.

## 2026-12-01 — Fase 0: fundação do monorepo, documentação e Docker Compose

**O que mudou:** Criada a estrutura inicial do Autobot com documentação de controle, plano das 7 fases, backend FastAPI com endpoint `/api/health` (verificando PostgreSQL/`pgvector`, Redis e presença da chave Gemini sem expô-la), 4 testes unitários em `pytest`, frontend React 19 + TypeScript + Vite + Tailwind exibindo o status dos serviços, e `docker-compose.yml` integrando todos os serviços.
**Arquivos:** `CLAUDE.md`, `PENDENCIAS.md`, `README.md`, `.env.example`, `.gitignore`, `docker-compose.yml`, `docs-dev/painel.json`, `docs-dev/guias/OPERACAO.md`, `docs-dev/a-codar/01-plano-autobot.md`, `backend/` (`pyproject.toml`, `Dockerfile`, `app/core/config.py`, `app/api/health.py`, `app/main.py`, `tests/test_health.py`), `frontend/` (`package.json`, `tsconfig.json`, `vite.config.ts`, `index.html`, `Dockerfile`, `src/index.css`, `src/main.tsx`, `src/App.tsx`).
**Testes:** Sintaxe validada (`docker compose config --quiet`, `python3 -m py_compile`, `python3 -m json.tool`). A suíte `pytest` ainda não foi executada no host porque as dependências vivem no container Docker — executar `docker compose exec backend pytest` após subir o ambiente.
**Aberto:** Criar `.env` com `GEMINI_API_KEY` (`PEND-001`) e validar `docker compose up --build` + tela em `http://localhost:5173` (`PEND-002`).
Falta conferir na vila.
