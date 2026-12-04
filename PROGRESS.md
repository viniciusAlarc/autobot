# Autobot — Progresso

> Memória oficial do projeto (guardrail G5). Toda mudança de código entra aqui,
> na mesma resposta que a produziu. Mais recente no topo.

## 2026-12-02 — Fase 5: rotinas (`cron` & webhooks), conectores MCP e cofre criptografado (aguardando migration)

**O que mudou:** Implementada a Fase 5 (rotinas agendadas/webhooks, cliente MCP nativo e cofre criptografado no Postgres):
- Modelos e migration `0004_phase5` (`vault_secrets`, `routines`, `mcp_connectors`, `bot_mcp_connectors`, todos indexados por `workspace_id` — G9).
- Cofre criptografado com Fernet (`cryptography`) em `backend/app/services/vault.py` e `backend/app/api/vault.py` (nunca expõe segredos em texto puro na API, logs ou prompts — G13).
- Parser `cron` de 5 campos (`backend/app/services/cron_utils.py`), executor de rotinas em thread isolada (`Room kind="routine"`) com bloqueio automático de `ask_approval` em modo headless (`approval_skipped_headless`), scheduler assíncrono em background no `lifespan` com trava no Redis (`backend/app/services/routine_runner.py`) e API `/api/routines` + `POST /api/webhooks/{token}` (`backend/app/api/routines.py`).
- Cliente MCP nativo (JSON-RPC 2.0 sobre Streamable HTTP) em `backend/app/services/mcp_client.py` e `backend/app/api/mcp.py`, integrado ao `GeminiGateway`, ao chat WebSocket e à camada de permissões da Fase 3 (`backend/app/services/permissions.py` e `backend/app/api/permissions.py`).
- Frontend atualizado com modal **"Rotinas, conectores MCP e cofre"** (`IntegrationsModal.tsx`) e vínculo de conectores MCP diretamente na aba **"Permissões"** (`PermissionsPanel.tsx`).
**Arquivos:** `.env.example`, `backend/pyproject.toml`, `backend/app/core/config.py`, `backend/app/db/models.py`, `backend/alembic/versions/0004_phase5.py`, `backend/app/schemas/phase5.py`, `backend/app/services/vault.py`, `backend/app/services/cron_utils.py`, `backend/app/services/mcp_client.py`, `backend/app/services/routine_runner.py`, `backend/app/services/permissions.py`, `backend/app/services/gemini_gateway.py`, `backend/app/api/vault.py`, `backend/app/api/routines.py`, `backend/app/api/mcp.py`, `backend/app/api/permissions.py`, `backend/app/api/chat.py`, `backend/app/main.py`, `backend/tests/test_phase5.py`, `frontend/src/types.ts`, `frontend/src/api.ts`, `frontend/src/components/IntegrationsModal.tsx`, `frontend/src/components/PermissionsPanel.tsx`, `frontend/src/App.tsx`.
**Testes:** `py_compile` sem erros; `docker compose exec -T frontend npm run build` (**0 erros**); aguardando confirmação (G3) para aplicar `alembic upgrade head` (`0004_phase5`) e rodar `pytest -v`.
**Aberto:** Aplicar migration `0004_phase5`, rodar `pytest -v` e validar visualmente a Fase 5 em `http://localhost:5173`.
Falta conferir na vila.

## 2026-12-02 — Estruturação do repositório (padrão gestao-financeira / IA)

**O que mudou:** Alinhada a estrutura de governança e documentação do Autobot ao padrão do repositório `gestao-financeira` e do `~/Documents/IA/instalar-projeto.sh`:
- Movidas as instruções do projeto para `AGENTS.md` (fonte única) e simplificado `CLAUDE.md` para importar `@AGENTS.md` (G6).
- Criado `.claude/auditoria-regras.txt` (próxima auditoria agendada para `2027-01-02`).
- Criado `RETRABALHO.md` na raiz (G17) e adicionado à tabela de referência do `AGENTS.md`.
- Instalado e adaptado `scripts/auditar-referencias.py` para a stack Python/FastAPI + React/TypeScript + Sandbox (G12/G16).
- Corrigida a coluna `Pasta` na tabela `Subir (lido pela Fábrica de agentes)` em `docs-dev/guias/OPERACAO.md` para `.` (caminho relativo à raiz, conforme G14 / `guardrails-ia/operacao.md`).
**Arquivos:** `AGENTS.md`, `CLAUDE.md`, `RETRABALHO.md`, `.claude/auditoria-regras.txt`, `scripts/auditar-referencias.py`, `docs-dev/guias/OPERACAO.md`.
**Testes:** `python3 scripts/auditar-referencias.py . --tudo` — 0 referências mortas em `AGENTS.md`, `CLAUDE.md` e `docs-dev/`.
**Aberto:** Nenhum item aberto por esta entrega.

## 2026-12-02 — Fase 4: salas multi-bot (`@menção`) e Chief of Staff

**O que mudou:** Implementada a Fase 4 completa (salas em grupo com múltiplos bots, roteamento por `@menção` e modo Chief of Staff com delegação):
- Modelos e migration `0003_phase4` (`room_participants`, `rooms.coordinator_bot_id` e `messages.delegated_by_bot_id`, todos preparados para escopo `workspace_id` — G9).
- Parser de `@menções` (`@Nome`, `@todos`, ordem preservada e fallback para o Chief of Staff) em `backend/app/services/mentions.py`.
- Endpoints REST em `backend/app/api/rooms.py` (`GET/POST/PATCH/DELETE /api/rooms`, filtrados por `workspace_id` — G9) e enriquecimento de `GET /api/rooms/{id}/messages` com `bot_name`, `bot_avatar` e `delegated_by_bot_id`.
- Orquestração multi-bot e ferramenta `delegate_to_bot` (com trava anti-loop de profundidade máxima = 1 e auditoria `bot_delegated`) em `backend/app/services/gemini_gateway.py` e `backend/app/api/chat.py`.
- Frontend atualizado com seção **"Salas do time"**, modal `GroupRoomModal`, avatar/nome/badges ("Chief of Staff" / "Delegado") no chat, autocomplete de `@menção` e seletor de bot inspecionado no painel direito.
**Arquivos:** `backend/app/db/models.py`, `backend/alembic/versions/0003_phase4.py`, `backend/app/schemas/phase1.py`, `backend/app/schemas/phase4.py`, `backend/app/services/mentions.py`, `backend/app/services/gemini_gateway.py`, `backend/app/api/rooms.py`, `backend/app/api/bots.py`, `backend/app/api/chat.py`, `backend/app/main.py`, `backend/tests/test_phase4.py`, `frontend/src/types.ts`, `frontend/src/api.ts`, `frontend/src/components/GroupRoomModal.tsx`, `frontend/src/App.tsx`.
**Testes:** `alembic upgrade head` (`0002_phase3 -> 0003_phase4`) aplicado com sucesso; `docker compose exec -T backend pytest -v` (**21 passed** em 9.29s, incluindo parser de `@menções`, CRUD/isolamento G9, roteamento WebSocket multi-bot, delegação pelo Chief of Staff e bloqueio anti-loop); `docker compose exec -T frontend npm run build` (**0 erros**).
**Aberto:** Nenhum item bloqueante da Fase 4.
Conferido na vila pelo usuário em 02/12/2026.

## 2026-12-01 — Fase 3: permissões por ferramenta, aprovações no chat e Human Takeover

**O que mudou:** Implementada a Fase 3 completa e aplicada a migration `0002_phase3` (`bot_tool_permissions`, `execution_runs`, `tool_approvals`, `audit_logs`, todas com `workspace_id` indexado — G9):
- Máquina de estados formal (G10) em `backend/app/services/execution_state.py` (`IDLE → AGENT_ACTIVE ↔ WAITING_APPROVAL ↔ HUMAN_TAKEOVER → COMPLETED / FAILED`) com idempotência em aprovações e takeover.
- Políticas por ferramenta (`always_allow`, `auto_review`, `ask_approval`, `blocked`) com `auto_review` determinístico (leitura liberada; escrita/comando/input pede aprovação) + trilha de auditoria em `backend/app/services/permissions.py`.
- Endpoints REST em `backend/app/api/permissions.py` (`/permissions`, `/approvals/{id}/decide`, `/takeover/start`, `/takeover/release`, `/audit`, todos filtrados por `workspace_id` — G9) e integração no WebSocket de chat (`backend/app/api/chat.py`).
- Frontend atualizado com cartões interativos de aprovação no chat (Aprovar / Negar / Assumir controle), botões **"Assumir controle"** / **"Devolver ao bot"** no noVNC alternando `view_only=1/0`, e aba **"Permissões"** com regras por ferramenta e auditoria recente.
**Arquivos:** `backend/app/db/models.py`, `backend/alembic/versions/0002_phase3.py`, `backend/app/schemas/phase3.py`, `backend/app/services/execution_state.py`, `backend/app/services/permissions.py`, `backend/app/api/permissions.py`, `backend/app/api/chat.py`, `backend/app/main.py`, `backend/tests/test_phase1.py`, `backend/tests/test_phase2.py`, `backend/tests/test_phase3.py`, `frontend/src/types.ts`, `frontend/src/api.ts`, `frontend/src/components/PermissionsPanel.tsx`, `frontend/src/components/SandboxPanel.tsx`, `frontend/src/App.tsx`.
**Testes:** `alembic upgrade head` (`0001_phase1 -> 0002_phase3`) aplicado com sucesso; `docker compose exec -T backend pytest -v` (**17 passed** em 7.13s, incluindo máquina de estados G10, isolamento G9, aprovação/negação/bloqueio via WebSocket e idempotência); `docker compose exec -T frontend npm run build` (**0 erros**).
**Aberto:** Nenhum item bloqueante da Fase 3.
Conferido na vila pelo usuário em 02/12/2026.

## 2026-12-01 — Fase 2 (ajuste): corrigido caminho do WebSocket do noVNC no iframe

**O que mudou:** Corrigido erro "Falha ao conectar ao servidor" no noVNC. O cliente noVNC resolve o parâmetro `path` relativo à URL atual (`new URL(path, location.href)`), o que duplicava `/api/bots/{id}/sandbox/vnc/` e gerava HTTP 403 no handshake WebSocket. Ajustado `buildSandboxVncIframeUrl` para passar `path=websockify`.
**Arquivos:** `frontend/src/api.ts`.
**Testes:** `docker compose exec -T frontend npm run build` (**0 erros**); teste WebSocket ponta-a-ponta via proxy Vite → FastAPI → sandbox recebendo banner `RFB 003.008` (`subprotocol: binary`).
**Aberto:** Nenhum item bloqueante da Fase 2.
Conferido na vila pelo usuário em 01/12/2026.

## 2026-12-01 — Fase 2: computador persistente (Sandbox Docker + Computer Use + tela noVNC ao vivo)

**O que mudou:** Implementada a Fase 2 completa: imagem `autobot-sandbox:latest` (`Xvfb` 1280×800 + `Fluxbox` + `x11vnc` + `noVNC` + `Chromium` + `xdotool` + `scrot` + daemon FastAPI interno na porta `7000`), gerenciador `DockerSandboxManager` criando 1 container e 1 volume persistente (`/data/workspace` e `/data/profile`) por bot na rede interna `autobot_net`, proxy autenticado HTTP/WebSocket para o noVNC (filtrado por `workspace_id`, G9), loop de ferramentas e Computer Use no Gemini (`run_shell`, `list_files`, `read_file`, `write_file`, `browser_open`, `browser_screenshot`, `browser_click`, `browser_type`, `browser_key`, `browser_scroll`, `browser_recycle`), e aba **"Computador"** no frontend com tela ao vivo e controle de ligar/parar/reciclar navegador.
**Arquivos:** `sandbox/` (`Dockerfile`, `entrypoint.sh`, `daemon.py`), `docker-compose.yml`, `docs-dev/guias/OPERACAO.md`, `backend/pyproject.toml`, `backend/app/core/config.py`, `backend/app/services/sandbox_manager.py`, `backend/app/services/gemini_gateway.py`, `backend/app/api/sandbox.py`, `backend/app/api/chat.py`, `backend/app/main.py`, `backend/tests/test_phase2.py`, `frontend/src/` (`types.ts`, `api.ts`, `App.tsx`, `components/SandboxPanel.tsx`, `components/MemoryPanel.tsx`).
**Testes:** `docker build -t autobot-sandbox:latest sandbox/` concluído; `docker compose exec -T backend pytest -v` (**13 passed** em 3.53s, incluindo ciclo de vida do sandbox, isolamento G9 e loop de ferramentas no WebSocket); `docker compose exec -T frontend npm run build` (**0 erros**).
**Aberto:** Nenhum item bloqueante da Fase 2.
Conferido na vila pelo usuário em 01/12/2026.

## 2026-12-01 — Fase 1 (ajuste): catálogo de modelos atualizado para família Gemini 3.8 / 4

**O que mudou:** Atualizado o modelo padrão e o catálogo de modelos de `gemini-2.5-flash` (descontinuado para novas contas — `404 NOT_FOUND`) para os modelos ativos confirmados na conta (`gemini-3.8-flash`, `gemini-3.5-flash-lite`, `gemini-3.7-flash`, `gemini-4-neon`, `gemini-4-argon`), e ajustado o modal de edição de bot para cair automaticamente no modelo padrão válido caso o bot tenha um modelo legado.
**Arquivos:** `backend/app/core/config.py`, `backend/app/services/cost_guard.py`, `backend/app/db/models.py`, `backend/app/schemas/phase1.py`, `backend/tests/test_phase1.py`, `frontend/src/components/BotFormModal.tsx`.
**Testes:** Chamada real validada com `gemini-3.8-flash` (`OK`); `pytest -v` e `npm run build` reexecutados após o ajuste.
**Aberto:** Nenhum item bloqueante da Fase 1.
Conferido na vila pelo usuário em 01/12/2026.

## 2026-12-01 — Fase 1: bots, chat em tempo real via WebSocket, memória pgvector e guarda de custos

**O que mudou:** Implementada a Fase 1 completa: SQLAlchemy async + Alembic com migration `0001_phase1` (`bots`, `rooms`, `messages`, `usage_logs`, `memories` com `pgvector`), gateway interno do Gemini (`google-genai` com streaming e embeddings), guarda de custos (orçamento diário global e por bot + teto de passos), memória persistente (`user.md`, `memory.md` e busca semântica vetorial), CRUD REST com isolamento por `workspace_id` (G9, 404 cross-escopo), WebSocket `WS /api/ws/rooms/{room_id}` com streaming e interface web React completa em 3 colunas (lista de bots, chat em tempo real, painel de memória e resumo de gasto diário).
**Arquivos:** `docker-compose.yml`, `docs-dev/guias/OPERACAO.md`, `backend/pyproject.toml`, `backend/Dockerfile`, `backend/alembic.ini`, `backend/alembic/env.py`, `backend/alembic/versions/0001_phase1.py`, `backend/app/core/config.py`, `backend/app/db/` (`base.py`, `session.py`, `models.py`), `backend/app/schemas/phase1.py`, `backend/app/services/` (`cost_guard.py`, `gemini_gateway.py`, `memory_service.py`), `backend/app/api/` (`deps.py`, `bots.py`, `usage.py`, `chat.py`), `backend/app/main.py`, `backend/tests/test_phase1.py`, `frontend/vite.config.ts`, `frontend/src/` (`types.ts`, `api.ts`, `App.tsx`, `components/BotFormModal.tsx`, `components/MemoryPanel.tsx`).
**Testes:** `alembic upgrade head` aplicado com sucesso; `docker compose exec -T backend pytest -v` (**11 passed** em 6.59s, incluindo isolamento G9, busca semântica `pgvector`, streaming WebSocket e bloqueio por orçamento); `docker compose exec -T frontend npm run build` (**0 erros**).
**Aberto:** Nenhum item bloqueante da Fase 1.
Conferido na vila pelo usuário em 01/12/2026.

## 2026-12-01 — Fase 0: ambiente Docker subido, testes verdes e porta Postgres ajustada

**O que mudou:** Ajustada a porta padrão do PostgreSQL no host para `5433` (a `5432` já estava em uso no WSL2). Subidos os 4 containers (`postgres`, `redis`, `backend`, `frontend`) e validados backend, proxy do frontend, `pgvector` e chave Gemini configurada.
**Arquivos:** `.env.example`, `docker-compose.yml`, `docs-dev/guias/OPERACAO.md`, `PENDENCIAS.md`.
**Testes:** `docker compose exec -T backend pytest -v` (4 passed em 1.04s), `docker compose exec -T frontend npm run build` (`tsc -b && vite build`, 0 erros), `GET http://localhost:8000/api/health` e `GET http://localhost:5173/api/health` retornando HTTP 200 (`status: ok`, `gemini_configured: true`, `pgvector disponível`, `redis: ok`).
**Aberto:** Nenhum item bloqueante da Fase 0.
Conferido na vila pelo usuário em 01/12/2026.

## 2026-12-01 — Fase 0: fundação do monorepo, documentação e Docker Compose

**O que mudou:** Criada a estrutura inicial do Autobot com documentação de controle, plano das 7 fases, backend FastAPI com endpoint `/api/health` (verificando PostgreSQL/`pgvector`, Redis e presença da chave Gemini sem expô-la), 4 testes unitários em `pytest`, frontend React 19 + TypeScript + Vite + Tailwind exibindo o status dos serviços, e `docker-compose.yml` integrando todos os serviços.
**Arquivos:** `CLAUDE.md`, `PENDENCIAS.md`, `README.md`, `.env.example`, `.gitignore`, `docker-compose.yml`, `docs-dev/painel.json`, `docs-dev/guias/OPERACAO.md`, `docs-dev/a-codar/01-plano-autobot.md`, `backend/` (`pyproject.toml`, `Dockerfile`, `app/core/config.py`, `app/api/health.py`, `app/main.py`, `tests/test_health.py`), `frontend/` (`package.json`, `tsconfig.json`, `vite.config.ts`, `index.html`, `Dockerfile`, `src/index.css`, `src/main.tsx`, `src/App.tsx`).
**Testes:** Sintaxe validada (`docker compose config --quiet`, `python3 -m py_compile`, `python3 -m json.tool`). A suíte `pytest` ainda não foi executada no host porque as dependências vivem no container Docker — executar `docker compose exec backend pytest` após subir o ambiente.
**Aberto:** Criar `.env` com `GEMINI_API_KEY` (`PEND-001`) e validar `docker compose up --build` + tela em `http://localhost:5173` (`PEND-002`).
Falta conferir na vila.
