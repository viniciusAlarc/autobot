# Autobot — Instruções do projeto

**Stack:** Python 3.12 · FastAPI · `google-genai` · MCP · React 19 + TypeScript + Vite + Tailwind · PostgreSQL 16 (`pgvector`) · Redis 7 · Docker Compose

> **Fonte das regras.** As regras universais, as convenções da CNR e o perfil do dono moram em `~/Documents/IA`
> (`~/Documents/IA/guardrails-ia/guardrails-core.md`, `~/Documents/IA/cnr/como-trabalhamos.md` e
> `~/Documents/IA/pessoal/sobre-mim.md`). O `CLAUDE.md` daqui só importa este arquivo, para Claude Code e outros
> agentes carregarem a mesma coisa. Aqui ficam **só** as regras que dependem deste projeto. Em conflito, este
> arquivo vence.

---

## O que este sistema é

O **Autobot** é um ecossistema self-hosted de agentes autônomos persistentes inspirado no Grok Bot, usando o **Gemini** como motor principal. Ele permite criar um time de bots especializados com computador persistente (navegador, terminal e arquivos em Docker), salas multi-bot com `@menções`, rotinas agendadas/webhooks, conectores MCP, aprovações humanas (incluindo assumir a tela ao vivo), ensino por demonstração (*Teach-a-Task*) e *Pages* (relatórios/dashboards vivos).

Uso inicial: pessoal/local no WSL2 via Docker Compose, arquitetado para poder subir em VPS própria depois.

## Estado atual

- **Fases 0, 1, 2, 3 e 4** concluídas e validadas (Docker Compose, Alembic + `pgvector`, CRUD de bots, chat WebSocket com `gemini-3.8-flash`, memória persistente, guarda de custos, sandbox Docker persistente, ferramentas/Computer Use, tela noVNC ao vivo, máquina de estados G10, permissões por ferramenta, aprovações no chat, Human Takeover, salas multi-bot com `@menção` e Chief of Staff).
- **Fase 5** (rotinas cron/webhooks, conectores MCP e cofre criptografado de credenciais) em andamento.

## Documentos de referência — consultar antes de implementar

| Documento | Quando consultar |
|---|---|
| `PENDENCIAS.md` | **Antes de codar qualquer coisa** — rastreador único do que está aberto (G6) |
| `PROGRESS.md` | Memória oficial: o que foi feito e quando (G5) |
| `RETRABALHO.md` | Lições de retrabalho para não repetir o mesmo erro (G17) |
| `docs-dev/a-codar/01-plano-autobot.md` | Roadmap aprovado das 7 fases, stack e decisões de arquitetura (G7) |
| `docs-dev/painel.json` | Acompanhamento das fases lido pela Fábrica de agentes (G14) |
| `docs-dev/guias/OPERACAO.md` | Como subir, testar e derrubar o ambiente local (G14) |

---

## Regras técnicas deste projeto — invioláveis

1. **Isolamento de dados (G9):** uso inicial single-user local, mas toda tabela principal nasce preparada para escopo por `workspace_id` quando evoluir para VPS multi-usuário. Em endpoints com escopo, recurso de outro escopo responde `404` (nunca `403`).
2. **Segurança de segredos (G13):** `GEMINI_API_KEY`, chaves de conectores MCP e credenciais OAuth vivem apenas em `.env` (local, fora do git) ou no cofre criptografado do Postgres — **nunca** entram em logs, prompts enviados ao Gemini ou arquivos versionados.
3. **Camada de saída e custos:** toda chamada ao Gemini passa pelo gateway interno de modelos (a partir da Fase 1), com contagem de tokens/custo, teto de passos por execução e orçamento diário configurável.
4. **Máquina de estados antes do código (G10):** nenhuma transição de execução com efeito colateral, aprovação humana ou takeover de sandbox é codada antes de validar a tabela de estados com o usuário (Fase 3).
5. **Ações irreversíveis (G3):** migrations destrutivas, `docker compose down -v` (apaga volumes/banco) e `git push` exigem confirmação explícita antes de executar.
6. **Como rodar os testes (G4):**
   - Backend (dentro do container): `docker compose exec backend pytest`
   - Backend (local com venv): `cd /home/vinicius/Documents/Projetos-pessoais/autobot/backend && pytest`
   - Frontend (build/typecheck): `docker compose exec frontend npm run build`
   - Auditoria de referências (G12/G16): `python3 scripts/auditar-referencias.py . --tudo`
7. **Como subir o ambiente local:**
   - Copiar `.env.example` para `.env` na raiz e preencher `GEMINI_API_KEY`.
   - Rodar `docker compose up --build` em `/home/vinicius/Documents/Projetos-pessoais/autobot`.
   - Backend: `http://localhost:8000` (health: `/api/health`) · Frontend: `http://localhost:5173`.
8. **Schema de banco:** migrations versionadas com **Alembic** (introduzidas na Fase 1); nunca usar `create_all()` em produção/VPS nem alterar schema manualmente fora de migration.
9. **Padrões de UI (G19):** títulos, menus e mensagens usam só a primeira letra maiúscula ("Criar bot", não "Criar Bot"). Sem filete colorido decorativo em aresta de card/painel.

## Regras de processo deste projeto

- **Ao final de cada sessão que mude código:** atualizar `PROGRESS.md` (G5), `PENDENCIAS.md` se abriu/fechou item (G6) e `docs-dev/painel.json` se avançou/fechou fase (G14).
- **Gate de fechamento de fase (G11):** suíte de testes verde (sucesso + entrada inválida por endpoint), regras da fase conferidas contra `docs-dev/a-codar/01-plano-autobot.md` e validação manual na interface.
