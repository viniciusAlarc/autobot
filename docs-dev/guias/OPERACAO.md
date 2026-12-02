# Operação local — subir, derrubar e reiniciar

> Como o sistema sobe na máquina de desenvolvimento. A tabela logo abaixo é lida pela Fábrica de agentes
> (G14, `~/Documents/IA/guardrails-ia/operacao.md`); o resto é para gente.

## Subir (lido pela Fábrica de agentes)

<!-- Uma linha por lado. Comando que fica em primeiro plano: sem &, sem kill, sem tail -f. Pipe = \|.
     Célula de comando vazia = a Fábrica não liga aquele lado. -->

| Lado | Pasta | Comando | Porta |
|------|-------|---------|-------|
| back | `.` | `docker compose up backend postgres redis` | 8000 |
| front | `.` | `docker compose up frontend` | 5173 |

## Pré-requisitos

- Docker Engine + Docker Compose v2/v5 no WSL2.
- Arquivo `.env` na raiz `/home/vinicius/Documents/Projetos-pessoais/autobot/.env` criado a partir de `.env.example` (nunca versionar segredos — G13).
- Chave `GEMINI_API_KEY` preenchida no `.env` (obrigatória a partir da Fase 1; na Fase 0 o healthcheck sobe sem ela).

## Subir tudo de uma vez (uso diário)

```bash
cd /home/vinicius/Documents/Projetos-pessoais/autobot && docker compose up --build
```

- Web app: `http://localhost:5173`
- API FastAPI: `http://localhost:8000` (Swagger: `http://localhost:8000/docs`, health: `http://localhost:8000/api/health`)

## Ver o que está rodando

```bash
docker compose -f /home/vinicius/Documents/Projetos-pessoais/autobot/docker-compose.yml ps
lsof -nP -iTCP -sTCP:LISTEN | grep -E ':(8000|5173|5433|6379) '
```

## Desligar e subir de novo

```bash
cd /home/vinicius/Documents/Projetos-pessoais/autobot && docker compose down && docker compose up --build
```

> Atenção (G3): **nunca** rodar `docker compose down -v` sem confirmação explícita — a flag `-v` apaga os volumes do PostgreSQL e do Redis.

## Rodar migrations e testes

```bash
# Construir/atualizar a imagem do computador sandbox dos bots (Fase 2)
docker build -t autobot-sandbox:latest /home/vinicius/Documents/Projetos-pessoais/autobot/sandbox

# Aplicar migrations do Alembic no PostgreSQL local (sempre com confirmação G3)
docker compose -f /home/vinicius/Documents/Projetos-pessoais/autobot/docker-compose.yml exec -T backend alembic upgrade head

# Rodar suíte de testes do backend
docker compose -f /home/vinicius/Documents/Projetos-pessoais/autobot/docker-compose.yml exec -T backend pytest -v

# Validar build e TypeScript do frontend
docker compose -f /home/vinicius/Documents/Projetos-pessoais/autobot/docker-compose.yml exec -T frontend npm run build
```

## Quando alguma coisa não sobe

- **Porta 5432 ou 6379 já em uso no WSL2:** ajuste `POSTGRES_PORT` ou `REDIS_PORT` no `.env` (os containers internos continuam conversando nas portas padrão `5432` e `6379` da rede Docker).
- **Frontend não alcança `/api/health`:** verifique se o container `backend` está saudável (`docker compose logs backend`).
