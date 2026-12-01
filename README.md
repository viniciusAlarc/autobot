# Autobot

Ecossistema self-hosted de agentes autônomos persistentes com **Gemini**, rodando localmente via Docker Compose e preparado para VPS.

## Subir o ambiente local

1. Crie o `.env` a partir do modelo:
   ```bash
   cp .env.example .env
   ```
2. Preencha `GEMINI_API_KEY` no `.env` (obrigatório a partir da Fase 1).
3. Suba os serviços:
   ```bash
   docker compose up --build
   ```
4. Acesse:
   - Interface web: `http://localhost:5173`
   - API (healthcheck): `http://localhost:8000/api/health`
   - Documentação interativa da API: `http://localhost:8000/docs`

## Documentação de desenvolvimento

- [Plano completo (7 fases)](docs-dev/a-codar/01-plano-autobot.md)
- [Guia de operação local](docs-dev/guias/OPERACAO.md)
- [Progresso](PROGRESS.md) e [Pendências](PENDENCIAS.md)
