from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Any

from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.db.models import Bot
from app.main import create_app
from app.services.execution_state import ExecutionCoordinator, get_execution_coordinator
from app.services.gemini_gateway import ChatTurn, StreamEvent, ToolExecutor, get_model_gateway
from app.services.mentions import parse_mentioned_bots, resolve_target_bots
from app.services.sandbox_manager import SandboxStatus, get_sandbox_controller


class FakeSandbox:
    async def get_status(self, bot_id: uuid.UUID) -> SandboxStatus:
        return SandboxStatus(
            state="running",
            container_name=f"autobot-sandbox-{bot_id.hex[:12]}",
            volume_name=f"autobot_sandbox_data_{bot_id.hex[:12]}",
            browser_running=True,
            browser_ram_mb=80.0,
            detail="ok",
        )

    async def start(self, bot_id: uuid.UUID) -> SandboxStatus:
        return await self.get_status(bot_id)

    async def stop(self, bot_id: uuid.UUID) -> SandboxStatus:
        return SandboxStatus(
            state="stopped",
            container_name=f"autobot-sandbox-{bot_id.hex[:12]}",
            volume_name=f"autobot_sandbox_data_{bot_id.hex[:12]}",
        )

    async def recycle_browser(self, bot_id: uuid.UUID) -> dict[str, object]:
        return {"ok": True, "browser_running": True, "browser_ram_mb": 70.0}

    async def exec_tool(self, bot_id: uuid.UUID, tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True, "tool": tool_name}

    def get_novnc_http_base(self, bot_id: uuid.UUID) -> str:
        return "http://127.0.0.1:1"

    def get_novnc_ws_url(self, bot_id: uuid.UUID) -> str:
        return "ws://127.0.0.1:1/websockify"


class FakeMultiBotGateway:
    """Gateway determinístico para testar @menções e delegação do Chief of Staff (incluindo anti-loop)."""

    def __init__(self, *, delegate_target: str | None = None, attempt_recursive: bool = False) -> None:
        self.delegate_target = delegate_target
        self.attempt_recursive = attempt_recursive
        self.recursive_error: str | None = None

    async def stream_chat(
        self,
        *,
        model: str,
        system_instruction: str,
        history: list[ChatTurn],
        user_message: str,
        previous_interaction_id: str | None = None,
    ) -> AsyncIterator[StreamEvent]:
        yield StreamEvent(delta=f"Eco: {user_message}")
        yield StreamEvent(done=True, input_tokens=20, output_tokens=10, steps=1)

    async def run_agent_turn(
        self,
        *,
        model: str,
        system_instruction: str,
        history: list[ChatTurn],
        user_message: str,
        tool_executor: ToolExecutor,
        max_steps: int = 10,
        previous_interaction_id: str | None = None,
        allow_delegation: bool = False,
    ) -> AsyncIterator[StreamEvent]:
        if allow_delegation and self.delegate_target:
            yield StreamEvent(
                tool_call={
                    "name": "delegate_to_bot",
                    "args": {"bot_name": self.delegate_target, "task": "Levantar dados do tema"},
                    "step": 1,
                }
            )
            res = await tool_executor(
                "delegate_to_bot",
                {"bot_name": self.delegate_target, "task": "Levantar dados do tema"},
            )
            yield StreamEvent(
                tool_result={
                    "name": "delegate_to_bot",
                    "step": 1,
                    "summary": f"delegado para {res.get('delegated_bot')}",
                }
            )
            yield StreamEvent(delta=f"Consolidado pelo Chief: {res.get('response')}")
            yield StreamEvent(done=True, input_tokens=80, output_tokens=30, steps=2)
            return

        if not allow_delegation and self.attempt_recursive:
            res = await tool_executor(
                "delegate_to_bot",
                {"bot_name": "Outro", "task": "Tentar loop"},
            )
            self.recursive_error = str(res.get("error", ""))

        # Identifica o nome do bot no system_instruction para retornar resposta distinguível
        marker = "como '"
        bot_label = "Bot"
        if marker in system_instruction:
            bot_label = system_instruction.split(marker, 1)[1].split("'", 1)[0]
        yield StreamEvent(delta=f"Resposta de {bot_label}: {user_message}")
        yield StreamEvent(done=True, input_tokens=50, output_tokens=20, steps=1)

    async def embed_text(self, text: str) -> tuple[list[float] | None, int]:
        return None, 0


def _make_client(gateway: FakeMultiBotGateway) -> TestClient:
    app = create_app()
    base_settings = get_settings()
    test_settings = Settings(
        app_env="test",
        gemini_api_key="AIzaSyFakeKeyForUnitTestOnly",
        postgres_host=base_settings.postgres_host,
        postgres_port=base_settings.postgres_port,
        postgres_db=base_settings.postgres_db,
        postgres_user=base_settings.postgres_user,
        postgres_password=base_settings.postgres_password,
    )
    coordinator = ExecutionCoordinator()
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_model_gateway] = lambda: gateway
    app.dependency_overrides[get_sandbox_controller] = lambda: FakeSandbox()
    app.dependency_overrides[get_execution_coordinator] = lambda: coordinator
    return TestClient(app)


def test_parse_mentioned_bots_and_routing_modes() -> None:
    b1 = Bot(id=uuid.uuid4(), workspace_id="w", name="Pesquisador", avatar="🔎", system_prompt="")
    b2 = Bot(id=uuid.uuid4(), workspace_id="w", name="Ana Silva", avatar="👩‍💻", system_prompt="")
    b3 = Bot(id=uuid.uuid4(), workspace_id="w", name="Chief", avatar="🧠", system_prompt="")
    participants = [b1, b2, b3]

    # Ordem preservada e case/acento tolerante
    assert parse_mentioned_bots("@Ana Silva e @pesquisador analisem isso", participants) == [b2, b1]
    assert parse_mentioned_bots("@todos façam um resumo", participants) == participants

    # Sem menção + com Chief -> Chief assume
    targets, mode = resolve_target_bots("Organize a sprint de hoje", participants, b3)
    assert mode == "coordinator"
    assert targets == [b3]

    # Sem menção + sem Chief -> no_target
    targets_none, mode_none = resolve_target_bots("Alguém responde?", participants, None)
    assert mode_none == "no_target"
    assert targets_none == []


def test_group_room_crud_validation_and_g9_isolation() -> None:
    ws_a = f"test-p4-a-{uuid.uuid4().hex[:8]}"
    ws_b = f"test-p4-b-{uuid.uuid4().hex[:8]}"
    client = _make_client(FakeMultiBotGateway())

    bot_a1 = client.post("/api/bots", headers={"X-Workspace-Id": ws_a}, json={"name": "Pesquisador"}).json()
    bot_a2 = client.post("/api/bots", headers={"X-Workspace-Id": ws_a}, json={"name": "Dev"}).json()
    bot_b1 = client.post("/api/bots", headers={"X-Workspace-Id": ws_b}, json={"name": "Invasor"}).json()

    # Entrada inválida (lista vazia de bots) -> 422
    bad = client.post(
        "/api/rooms",
        headers={"X-Workspace-Id": ws_a},
        json={"title": "Vazia", "bot_ids": []},
    )
    assert bad.status_code == 422

    # G9: tentar incluir bot de outro workspace -> 404 (nunca 403)
    cross_create = client.post(
        "/api/rooms",
        headers={"X-Workspace-Id": ws_a},
        json={"title": "Misturada", "bot_ids": [bot_a1["id"], bot_b1["id"]]},
    )
    assert cross_create.status_code == 404

    # Criar sala válida com Chief of Staff
    created = client.post(
        "/api/rooms",
        headers={"X-Workspace-Id": ws_a},
        json={
            "title": "Sala Produto",
            "bot_ids": [bot_a1["id"], bot_a2["id"]],
            "coordinator_bot_id": bot_a1["id"],
        },
    )
    assert created.status_code == 201
    room = created.json()
    assert room["kind"] == "group"
    assert room["coordinator_bot_id"] == bot_a1["id"]
    assert len(room["participants"]) == 2

    # G9: outro workspace recebe 404 em GET / PATCH / DELETE
    assert client.get(f"/api/rooms/{room['id']}", headers={"X-Workspace-Id": ws_b}).status_code == 404
    assert (
        client.patch(
            f"/api/rooms/{room['id']}",
            headers={"X-Workspace-Id": ws_b},
            json={"title": "Hack"},
        ).status_code
        == 404
    )
    assert client.delete(f"/api/rooms/{room['id']}", headers={"X-Workspace-Id": ws_b}).status_code == 404

    # Editar sala limpando o coordenador
    patched = client.patch(
        f"/api/rooms/{room['id']}",
        headers={"X-Workspace-Id": ws_a},
        json={"title": "Sala Atualizada", "clear_coordinator": True},
    )
    assert patched.status_code == 200
    assert patched.json()["title"] == "Sala Atualizada"
    assert patched.json()["coordinator_bot_id"] is None

    # Listar e apagar
    listed = client.get("/api/rooms", headers={"X-Workspace-Id": ws_a})
    assert listed.status_code == 200
    assert any(r["id"] == room["id"] for r in listed.json())

    deleted = client.delete(f"/api/rooms/{room['id']}", headers={"X-Workspace-Id": ws_a})
    assert deleted.status_code == 204

    client.delete(f"/api/bots/{bot_a1['id']}", headers={"X-Workspace-Id": ws_a})
    client.delete(f"/api/bots/{bot_a2['id']}", headers={"X-Workspace-Id": ws_a})
    client.delete(f"/api/bots/{bot_b1['id']}", headers={"X-Workspace-Id": ws_b})


def test_group_chat_websocket_mentions_and_no_mention_error() -> None:
    ws = f"test-p4-ws-{uuid.uuid4().hex[:8]}"
    client = _make_client(FakeMultiBotGateway())

    b1 = client.post("/api/bots", headers={"X-Workspace-Id": ws}, json={"name": "Pesquisador", "avatar": "🔎"}).json()
    b2 = client.post("/api/bots", headers={"X-Workspace-Id": ws}, json={"name": "Dev", "avatar": "💻"}).json()

    room = client.post(
        "/api/rooms",
        headers={"X-Workspace-Id": ws},
        json={"title": "Sala Sem Chief", "bot_ids": [b1["id"], b2["id"]]},
    ).json()

    with client.websocket_connect(f"/api/ws/rooms/{room['id']}?workspace_id={ws}") as sock:
        # 1. Sem menção e sem Chief -> erro orientando o usuário
        sock.send_json({"type": "message", "content": "Olá pessoal"})
        err_ev = sock.receive_json()
        assert err_ev["type"] == "error"
        assert err_ev["code"] == "no_mention"

        # 2. Mencionar @Dev e @Pesquisador nessa ordem
        sock.send_json({"type": "message", "content": "@Dev e @Pesquisador revisem o plano"})
        done_messages: list[dict[str, Any]] = []
        while True:
            ev = sock.receive_json()
            if ev["type"] == "done":
                done_messages.append(ev["message"])
            if ev["type"] == "turn_complete":
                break

    assert [m["bot_name"] for m in done_messages] == ["Dev", "Pesquisador"]
    assert done_messages[0]["bot_avatar"] == "💻"
    assert done_messages[1]["bot_avatar"] == "🔎"

    # Histórico persistido traz bot_name e bot_avatar
    history = client.get(f"/api/rooms/{room['id']}/messages", headers={"X-Workspace-Id": ws}).json()
    assistant_msgs = [m for m in history if m["role"] == "assistant"]
    assert [m["bot_name"] for m in assistant_msgs] == ["Dev", "Pesquisador"]

    client.delete(f"/api/rooms/{room['id']}", headers={"X-Workspace-Id": ws})
    client.delete(f"/api/bots/{b1['id']}", headers={"X-Workspace-Id": ws})
    client.delete(f"/api/bots/{b2['id']}", headers={"X-Workspace-Id": ws})


def test_chief_of_staff_delegates_and_blocks_recursive_delegation() -> None:
    ws = f"test-p4-chief-{uuid.uuid4().hex[:8]}"
    gateway = FakeMultiBotGateway(delegate_target="Pesquisador", attempt_recursive=True)
    client = _make_client(gateway)

    chief = client.post("/api/bots", headers={"X-Workspace-Id": ws}, json={"name": "Chief", "avatar": "🧠"}).json()
    spec = client.post("/api/bots", headers={"X-Workspace-Id": ws}, json={"name": "Pesquisador", "avatar": "🔎"}).json()

    room = client.post(
        "/api/rooms",
        headers={"X-Workspace-Id": ws},
        json={
            "title": "Sala Chief",
            "bot_ids": [chief["id"], spec["id"]],
            "coordinator_bot_id": chief["id"],
        },
    ).json()

    with client.websocket_connect(f"/api/ws/rooms/{room['id']}?workspace_id={ws}") as sock:
        # Mensagem sem @menção vai automaticamente para o Chief of Staff
        sock.send_json({"type": "message", "content": "Monte um dossiê sobre concorrentes"})
        done_messages: list[dict[str, Any]] = []
        while True:
            ev = sock.receive_json()
            if ev["type"] == "done":
                done_messages.append(ev["message"])
            if ev["type"] == "turn_complete":
                break

    # Primeiro sai a entrega do Pesquisador (delegado pelo Chief), depois a consolidação do Chief
    assert len(done_messages) == 2
    assert done_messages[0]["bot_name"] == "Pesquisador"
    assert done_messages[0]["delegated_by_bot_id"] == chief["id"]
    assert done_messages[1]["bot_name"] == "Chief"
    assert done_messages[1]["delegated_by_bot_id"] is None
    assert "Consolidado pelo Chief:" in done_messages[1]["content"]

    # Trava anti-loop: especialista não pôde delegar recursivamente
    assert gateway.recursive_error is not None
    assert "profundidade máxima" in gateway.recursive_error

    client.delete(f"/api/rooms/{room['id']}", headers={"X-Workspace-Id": ws})
    client.delete(f"/api/bots/{chief['id']}", headers={"X-Workspace-Id": ws})
    client.delete(f"/api/bots/{spec['id']}", headers={"X-Workspace-Id": ws})
