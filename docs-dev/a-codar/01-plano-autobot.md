# Plano de desenvolvimento — Autobot

> Aprovado em 2026-12-01. Referência de escopo, stack e fases do projeto.

## 1. Objetivo

Construir do zero o **Autobot**, um ecossistema self-hosted inspirado no **Grok Bot** usando **Gemini** como cérebro principal, rodando inicialmente local no WSL2 via Docker Compose e preparado para subir em VPS própria no futuro.

## 2. Stack aprovada

- **Backend / Orquestrador:** Python 3.12 · FastAPI · `google-genai` · `mcp` · SQLAlchemy async + Alembic (a partir da Fase 1)
- **Frontend Web:** React 19 · TypeScript · Vite · Tailwind CSS
- **Banco de dados e memória:** PostgreSQL 16 com extensão `pgvector`
- **Filas e eventos em tempo real:** Redis 7 + worker `async` (ARQ/Taskiq)
- **Sandbox persistente ("Computador do bot"):** Container Docker próprio (`Xvfb` + `Fluxbox` + `x11vnc` + `noVNC` + `Chromium` + `Playwright` + `ffmpeg` + daemon interno) com volume persistente
- **Acesso ao Gemini:** Gemini Developer API (`GEMINI_API_KEY`), abstraído pelo SDK `google-genai` (permite trocar para Vertex AI alterando só configuração)

## 3. Fases do projeto

### Fase 0 — Fundação do projeto e Docker local
- Estrutura de monorepo (`backend/`, `frontend/`, `docs-dev/`), `CLAUDE.md`, `PROGRESS.md`, `PENDENCIAS.md`, `docs-dev/painel.json`, `docs-dev/guias/OPERACAO.md`.
- `docker-compose.yml` com PostgreSQL 16 (`pgvector`), Redis 7, FastAPI e React/Vite.
- Endpoint `/api/health` verificando status da API, Postgres e Redis, exibido na página inicial do frontend.
- Suíte inicial de testes automatizados (`pytest`) rodando no backend.

### Fase 1 — Bots, chat em tempo real, memória e controle de custos
- Migrations com Alembic e modelos base (`bots`, `rooms`, `messages`, `usage_logs`, `memories`).
- CRUD de bots (nome, avatar, papel/prompt de sistema, modelo padrão, teto de gasto diário).
- Chat com streaming em tempo real via WebSocket usando `google-genai` (`Interactions API`).
- Roteamento de modelos + guarda de custo (contagem de tokens/custo, teto de passos, limite diário).
- Memória persistente por bot (`user.md` / `memory.md` + busca semântica via `pgvector`).

### Fase 2 — Computador persistente (Sandbox + Computer Use + tela ao vivo)
- Imagem `autobot-sandbox` com Linux, Xvfb, Chromium, Playwright, noVNC e daemon interno.
- Volume persistente por bot para arquivos e perfil do navegador (cookies/sessões).
- Ferramentas de terminal, arquivos e **Gemini Computer Use** (screenshot → ação → screenshot).
- Tela do sandbox ao vivo embutida no web app via proxy autenticado do backend.
- Reciclagem limpa do Chromium para evitar vazamento de RAM.

### Fase 3 — Permissões, aprovações e assumir a tela (Human-in-the-Loop)
- **Máquina de estados formal (G10)** validada antes do código (`IDLE → AGENT_ACTIVE ↔ WAITING_APPROVAL ↔ HUMAN_TAKEOVER → COMPLETED / FAILED`).
- Regras por ferramenta e por bot (`Sempre permitir`, `Auto-revisão`, `Pedir aprovação`, `Bloqueado`) + auditoria.
- Cartões interativos de aprovação no chat.
- Botão **"Assumir controle"** no painel do noVNC para login/2FA/CAPTCHA e **"Devolver ao bot"**.

### Fase 4 — Time de bots, salas multi-bot (`@menção`) e Chief of Staff
- Salas em grupo com múltiplos bots e humanos.
- Roteamento por `@menção`.
- Modo Coordenador (*Chief of Staff*) delegando subtarefas e consolidando respostas.

### Fase 5 — Rotinas (cron & webhooks) e conectores MCP
- Agendamentos (`cron`) e webhooks rodando em threads isoladas no worker.
- Cliente MCP nativo + tela de conectores e permissões por ferramenta MCP.
- Cofre criptografado de credenciais no Postgres (nunca exposto no prompt).
- *(Opcional)* Ponte para notificações/aprovações no Telegram ou Discord.

### Fase 6 — Teach-a-Task (gravar demonstração → Skill reutilizável)
- Botão **"Ensinar tarefa"** gravando vídeo do display (`ffmpeg`) + log de eventos no navegador.
- Pipeline com **Gemini Agentic Video Understanding** gerando Skill híbrida (passos semânticos + fallback visual).
- Biblioteca de Skills com editor, modo teste (*dry-run*) e correção passo a passo.

### Fase 7 — Pages (dashboards vivos) e endurecimento para VPS
- Ferramenta e biblioteca de **Pages** (relatórios e dashboards interativos com versões e compartilhamento).
- Endurecimento para VPS: autenticação, proxy reverso (Caddy + HTTPS), filtro de egress nos sandboxes, pausa automática de containers ociosos e backup.
