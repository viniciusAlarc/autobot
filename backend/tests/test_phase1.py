from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.db.models import EMBEDDING_DIMENSIONS, Bot, Memory
from app.main import create_app
from app.services.cost_guard import estimate_cost_usd
from app.services.gemini_gateway import ChatTurn, StreamEvent, get_model_gateway
from app.services.memory_service import build_system_instruction


class FakeModelGateway:
    """Gateway determinístico para testes rápidos e offline sem consumir créditos do Gemini."""

    def __init__(self, *, chunks: list[str] | None = None, input_tokens: int = 1200, output_tokens: int = 400) -> None:
        self.chunks = chunks or ["Olá! ", "Sou o Autobot."]
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.chat_calls: int = 0
        self.last_system_instruction: str = ""

    async def stream_chat(
        self,
        *,
        model: str,
        system_instruction: str,
        history: list[ChatTurn],
        user_message: str,
        previous_interaction_id: str | None = None,
    ) -> AsyncIterator[StreamEvent]:
        self.chat_calls += 1
        self.last_system_instruction = system_instruction
        for delta in self.chunks:
            yield StreamEvent(delta=delta)
        yield StreamEvent(
            done=True,
            input_tokens=self.input_tokens,
            output_tokens=self.output_tokens,
            interaction_id="fake-interaction-1",
        )

    async def embed_text(self, text: str) -> tuple[list[float] | None, int]:
        # Gera vetor simples de 768 dimensões onde palavras-chave puxam direções distintas
        vec = [0.0] * EMBEDDING_DIMENSIONS
        lower = text.lower()
        if "python" in lower or "fastapi" in lower:
            vec[0] = 1.0
        elif "finanças" in lower or "orçamento" in lower:
            vec[1] = 1.0
        else:
            vec[2] = 1.0
        return vec, max(1, len(text) // 4)


def _make_client(gateway: FakeModelGateway | None = None, *, daily_budget_usd: float = 5.0) -> TestClient:
    app = create_app()
    fake = gateway or FakeModelGateway()
    base_settings = get_settings()
    test_settings = Settings(
        app_env="test",
        gemini_api_key="AIzaSyFakeKeyForUnitTestOnly",
        gemini_daily_budget_usd=daily_budget_usd,
        postgres_host=base_settings.postgres_host,
        postgres_port=base_settings.postgres_port,
        postgres_db=base_settings.postgres_db,
        postgres_user=base_settings.postgres_user,
        postgres_password=base_settings.postgres_password,
    )
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_model_gateway] = lambda: fake
    return TestClient(app)


# --- Testes unitários puros ---


def test_estimate_cost_usd_known_model_and_embedding() -> None:
    # 1M input (0.30) + 1M output (2.50) em gemini-3.8-flash = 2.80
    assert estimate_cost_usd("gemini-3.8-flash", 1_000_000, 1_000_000) == pytest.approx(2.80)
    # Embedding: 1M tokens = 0.15
    assert estimate_cost_usd("gemini-embedding-001", 1_000_000, 0, operation="embedding") == pytest.approx(0.15)
    # Tokens negativos não geram custo negativo
    assert estimate_cost_usd("gemini-3.8-flash", -10, -5) == 0.0


def test_build_system_instruction_combines_profile_and_memories() -> None:
    bot = Bot(
        id=uuid.uuid4(),
        workspace_id="ws",
        name="Analista",
        avatar="📊",
        system_prompt="Responda em português.",
        default_model="gemini-2.5-flash",
        daily_budget_usd=1.0,
        max_steps=10,
        user_memory="Usuário prefere respostas curtas.",
        bot_memory="Projeto atual: Autobot.",
    )
    memories = [
        Memory(id=uuid.uuid4(), workspace_id="ws", bot_id=bot.id, content="Banco usa porta 5433.", source="manual")
    ]
    prompt = build_system_instruction(bot, memories)
    assert "Responda em português." in prompt
    assert "Usuário prefere respostas curtas." in prompt
    assert "Projeto atual: Autobot." in prompt
    assert "Banco usa porta 5433." in prompt


def test_create_bot_rejects_invalid_payload() -> None:
    client = _make_client()
    res = client.post(
        "/api/bots",
        json={"name": "", "daily_budget_usd": -1, "max_steps": 0},
    )
    assert res.status_code == 422


def test_list_models_endpoint() -> None:
    client = _make_client()
    res = client.get("/api/models")
    assert res.status_code == 200
    models = res.json()["models"]
    assert any(m["id"] == "gemini-3.8-flash" for m in models)


# --- Testes de integração (Postgres + pgvector + WebSocket + G9) ---


def test_bot_crud_and_cross_workspace_isolation_g9() -> None:
    ws_a = f"test-a-{uuid.uuid4().hex[:8]}"
    ws_b = f"test-b-{uuid.uuid4().hex[:8]}"
    client = _make_client()

    # Cria bot no workspace A
    create_res = client.post(
        "/api/bots",
        headers={"X-Workspace-Id": ws_a},
        json={
            "name": "Dev Python",
            "avatar": "🐍",
            "system_prompt": "Ajude com Python e FastAPI.",
            "default_model": "gemini-3.8-flash",
            "daily_budget_usd": 2.5,
            "max_steps": 8,
        },
    )
    assert create_res.status_code == 201
    bot = create_res.json()
    bot_id = bot["id"]

    try:
        # Lista no workspace A encontra o bot
        list_a = client.get("/api/bots", headers={"X-Workspace-Id": ws_a})
        assert list_a.status_code == 200
        assert any(b["id"] == bot_id for b in list_a.json())

        # Workspace B não enxerga nem consegue acessar/alterar/apagar (sempre 404 — G9)
        assert client.get(f"/api/bots/{bot_id}", headers={"X-Workspace-Id": ws_b}).status_code == 404
        assert (
            client.patch(
                f"/api/bots/{bot_id}",
                headers={"X-Workspace-Id": ws_b},
                json={"name": "Invasor"},
            ).status_code
            == 404
        )
        assert client.delete(f"/api/bots/{bot_id}", headers={"X-Workspace-Id": ws_b}).status_code == 404
        assert client.get(f"/api/bots/{bot_id}/rooms", headers={"X-Workspace-Id": ws_b}).status_code == 404
        assert (
            client.post(
                f"/api/bots/{bot_id}/rooms",
                headers={"X-Workspace-Id": ws_b},
                json={"title": "Sala indevida"},
            ).status_code
            == 404
        )

        # Atualiza memória estruturada (user.md e memory.md) no workspace A
        patch_res = client.patch(
            f"/api/bots/{bot_id}",
            headers={"X-Workspace-Id": ws_a},
            json={
                "user_memory": "Nome: Vinícius",
                "bot_memory": "Stack: FastAPI + React",
            },
        )
        assert patch_res.status_code == 200
        assert patch_res.json()["user_memory"] == "Nome: Vinícius"
        assert patch_res.json()["bot_memory"] == "Stack: FastAPI + React"
    finally:
        del_res = client.delete(f"/api/bots/{bot_id}", headers={"X-Workspace-Id": ws_a})
        assert del_res.status_code == 204


def test_memories_semantic_search_and_isolation() -> None:
    ws_a = f"test-mem-a-{uuid.uuid4().hex[:8]}"
    ws_b = f"test-mem-b-{uuid.uuid4().hex[:8]}"
    client = _make_client()

    bot_id = client.post(
        "/api/bots",
        headers={"X-Workspace-Id": ws_a},
        json={"name": "Bot Memória"},
    ).json()["id"]

    try:
        m1 = client.post(
            f"/api/bots/{bot_id}/memories",
            headers={"X-Workspace-Id": ws_a},
            json={"content": "Usamos Python com FastAPI no backend."},
        )
        m2 = client.post(
            f"/api/bots/{bot_id}/memories",
            headers={"X-Workspace-Id": ws_a},
            json={"content": "Orçamento mensal de finanças revisado toda sexta."},
        )
        assert m1.status_code == 201
        assert m2.status_code == 201
        assert m1.json()["has_embedding"] is True

        # Busca semântica deve rankear a memória de Python primeiro
        search = client.get(
            f"/api/bots/{bot_id}/memories/search",
            headers={"X-Workspace-Id": ws_a},
            params={"q": "dúvida sobre python"},
        )
        assert search.status_code == 200
        results = search.json()
        assert len(results) == 2
        assert "Python" in results[0]["content"]

        # Outro workspace recebe 404
        assert (
            client.delete(
                f"/api/bots/{bot_id}/memories/{m1.json()['id']}",
                headers={"X-Workspace-Id": ws_b},
            ).status_code
            == 404
        )
        # Workspace dono consegue apagar
        assert (
            client.delete(
                f"/api/bots/{bot_id}/memories/{m1.json()['id']}",
                headers={"X-Workspace-Id": ws_a},
            ).status_code
            == 204
        )
    finally:
        client.delete(f"/api/bots/{bot_id}", headers={"X-Workspace-Id": ws_a})


def test_websocket_chat_streaming_and_cost_guard() -> None:
    ws = f"test-ws-{uuid.uuid4().hex[:8]}"
    # Custo de cada resposta com 1M tokens input/output em flash seria 2.80;
    # com 100_000 in + 100_000 out = 0.03 + 0.25 = US$ 0.28 por turno.
    gateway = FakeModelGateway(
        chunks=["Parte 1 ", "Parte 2"],
        input_tokens=100_000,
        output_tokens=100_000,
    )
    client = _make_client(gateway=gateway)

    # Teto diário do bot = US$ 0.20 (1a chamada passa, 2a é bloqueada pela guarda de custos!)
    bot = client.post(
        "/api/bots",
        headers={"X-Workspace-Id": ws},
        json={
            "name": "Bot Econômico",
            "daily_budget_usd": 0.20,
            "user_memory": "Preferência por exemplos práticos.",
        },
    ).json()
    bot_id = bot["id"]
    rooms = client.get(f"/api/bots/{bot_id}/rooms", headers={"X-Workspace-Id": ws}).json()
    room_id = rooms[0]["id"]

    try:
        # 1. Mensagem normal via WebSocket faz streaming e grava histórico + uso
        with client.websocket_connect(f"/api/ws/rooms/{room_id}?workspace_id={ws}") as websocket:
            websocket.send_json({"type": "message", "content": "Oi bot"})
            events = []
            while True:
                ev = websocket.receive_json()
                events.append(ev)
                if ev["type"] == "done":
                    break

            ev_user = next(e for e in events if e["type"] == "user_message")
            assert ev_user["message"]["content"] == "Oi bot"

            chunks = [e for e in events if e["type"] == "chunk"]
            assert chunks == [
                {"type": "chunk", "delta": "Parte 1 "},
                {"type": "chunk", "delta": "Parte 2"},
            ]

            ev_done = events[-1]
            assert ev_done["type"] == "done"
            assert ev_done["message"]["content"] == "Parte 1 Parte 2"
            assert ev_done["usage"]["cost_usd"] == pytest.approx(0.28)
            assert "Preferência por exemplos práticos." in gateway.last_system_instruction

            # 2. Segunda mensagem deve ser bloqueada pela guarda de custos
            websocket.send_json({"type": "message", "content": "Mais uma"})
            ev_err = websocket.receive_json()
            assert ev_err["type"] == "error"
            assert ev_err["code"] == "budget_exceeded"
            assert gateway.chat_calls == 1

        # Verifica histórico persistido e resumo de uso
        msgs = client.get(f"/api/rooms/{room_id}/messages", headers={"X-Workspace-Id": ws}).json()
        assert len(msgs) == 2
        assert msgs[0]["role"] == "user"
        assert msgs[1]["role"] == "assistant"

        summary = client.get("/api/usage/summary", headers={"X-Workspace-Id": ws}).json()
        assert summary["today_cost_usd"] == pytest.approx(0.28)
        assert len(summary["by_bot"]) == 1
    finally:
        client.delete(f"/api/bots/{bot_id}", headers={"X-Workspace-Id": ws})
