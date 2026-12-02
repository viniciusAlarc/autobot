from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Any

from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import create_app
from app.services.gemini_gateway import ChatTurn, StreamEvent, ToolExecutor, get_model_gateway
from app.services.sandbox_manager import SandboxStatus, get_sandbox_controller


class FakeSandboxController:
    """Controlador de sandbox em memória para testes rápidos sem subir containers reais."""

    def __init__(self) -> None:
        self.states: dict[uuid.UUID, str] = {}
        self.tool_calls: list[tuple[uuid.UUID, str, dict[str, Any]]] = []
        self.recycled_count: int = 0

    async def get_status(self, bot_id: uuid.UUID) -> SandboxStatus:
        state = self.states.get(bot_id, "missing")
        return SandboxStatus(
            state=state,
            container_name=f"autobot-sandbox-{bot_id.hex[:12]}",
            volume_name=f"autobot_sandbox_data_{bot_id.hex[:12]}",
            browser_running=(state == "running"),
            browser_ram_mb=128.5 if state == "running" else 0.0,
            detail="ok" if state == "running" else "",
        )

    async def start(self, bot_id: uuid.UUID) -> SandboxStatus:
        self.states[bot_id] = "running"
        return await self.get_status(bot_id)

    async def stop(self, bot_id: uuid.UUID) -> SandboxStatus:
        self.states[bot_id] = "stopped"
        return await self.get_status(bot_id)

    async def recycle_browser(self, bot_id: uuid.UUID) -> dict[str, object]:
        self.recycled_count += 1
        return {"ok": True, "browser_running": True, "browser_ram_mb": 95.0}

    async def exec_tool(
        self,
        bot_id: uuid.UUID,
        tool_name: str,
        args: dict[str, Any],
    ) -> dict[str, Any]:
        self.states[bot_id] = "running"
        self.tool_calls.append((bot_id, tool_name, args))
        if tool_name == "write_file":
            return {"path": args.get("path"), "bytes": len(str(args.get("content", "")))}
        if tool_name == "browser_open":
            return {"ok": True, "url": args.get("url"), "screenshot_base64": "ZmFrZV9wbmc="}
        return {"exit_code": 0, "stdout": "ok", "stderr": ""}

    def get_novnc_http_base(self, bot_id: uuid.UUID) -> str:
        return "http://127.0.0.1:1"

    def get_novnc_ws_url(self, bot_id: uuid.UUID) -> str:
        return "ws://127.0.0.1:1/websockify"


class FakeToolUsingGateway:
    """Simula o Gemini chamando 2 ferramentas no sandbox antes de responder ao usuário."""

    async def stream_chat(
        self,
        *,
        model: str,
        system_instruction: str,
        history: list[ChatTurn],
        user_message: str,
        previous_interaction_id: str | None = None,
    ) -> AsyncIterator[StreamEvent]:
        yield StreamEvent(delta="resposta direta")
        yield StreamEvent(done=True, input_tokens=100, output_tokens=50, steps=1)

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
    ) -> AsyncIterator[StreamEvent]:
        yield StreamEvent(tool_call={"name": "write_file", "args": {"path": "nota.txt", "content": "oi"}, "step": 1})
        res1 = await tool_executor("write_file", {"path": "nota.txt", "content": "oi"})
        yield StreamEvent(tool_result={"name": "write_file", "step": 1, "summary": f"salvo ({res1['bytes']} bytes)", "has_screenshot": False})

        yield StreamEvent(tool_call={"name": "browser_open", "args": {"url": "https://example.com"}, "step": 2})
        res2 = await tool_executor("browser_open", {"url": "https://example.com"})
        yield StreamEvent(tool_result={"name": "browser_open", "step": 2, "summary": "tela capturada", "has_screenshot": bool(res2.get("screenshot_base64"))})

        yield StreamEvent(delta="Arquivo salvo e site aberto com sucesso.")
        yield StreamEvent(done=True, input_tokens=500, output_tokens=120, steps=2)

    async def embed_text(self, text: str) -> tuple[list[float] | None, int]:
        return None, 0


def _make_client(sandbox: FakeSandboxController, gateway: FakeToolUsingGateway) -> TestClient:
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
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_sandbox_controller] = lambda: sandbox
    app.dependency_overrides[get_model_gateway] = lambda: gateway
    return TestClient(app)


def test_sandbox_lifecycle_and_g9_isolation() -> None:
    ws_a = f"test-sb-a-{uuid.uuid4().hex[:8]}"
    ws_b = f"test-sb-b-{uuid.uuid4().hex[:8]}"
    sandbox = FakeSandboxController()
    client = _make_client(sandbox, FakeToolUsingGateway())

    bot_id = client.post(
        "/api/bots",
        headers={"X-Workspace-Id": ws_a},
        json={"name": "Bot Sandbox"},
    ).json()["id"]

    try:
        # Estado inicial: missing
        st0 = client.get(f"/api/bots/{bot_id}/sandbox/status", headers={"X-Workspace-Id": ws_a})
        assert st0.status_code == 200
        assert st0.json()["state"] == "missing"

        # G9: outro workspace sempre recebe 404
        assert client.get(f"/api/bots/{bot_id}/sandbox/status", headers={"X-Workspace-Id": ws_b}).status_code == 404
        assert client.post(f"/api/bots/{bot_id}/sandbox/start", headers={"X-Workspace-Id": ws_b}).status_code == 404
        assert client.post(f"/api/bots/{bot_id}/sandbox/stop", headers={"X-Workspace-Id": ws_b}).status_code == 404
        assert (
            client.post(f"/api/bots/{bot_id}/sandbox/recycle-browser", headers={"X-Workspace-Id": ws_b}).status_code
            == 404
        )
        assert (
            client.get(f"/api/bots/{bot_id}/sandbox/vnc/vnc.html", headers={"X-Workspace-Id": ws_b}).status_code
            == 404
        )

        # Liga, recicla navegador e para no workspace dono
        st_start = client.post(f"/api/bots/{bot_id}/sandbox/start", headers={"X-Workspace-Id": ws_a})
        assert st_start.status_code == 200
        assert st_start.json()["state"] == "running"

        rec = client.post(f"/api/bots/{bot_id}/sandbox/recycle-browser", headers={"X-Workspace-Id": ws_a})
        assert rec.status_code == 200
        assert rec.json()["ok"] is True
        assert sandbox.recycled_count == 1

        st_stop = client.post(f"/api/bots/{bot_id}/sandbox/stop", headers={"X-Workspace-Id": ws_a})
        assert st_stop.status_code == 200
        assert st_stop.json()["state"] == "stopped"

        # Path traversal no proxy noVNC é rejeitado com 400
        bad_vnc = client.get(
            f"/api/bots/{bot_id}/sandbox/vnc/..%2Fetc%2Fpasswd",
            headers={"X-Workspace-Id": ws_a},
        )
        assert bad_vnc.status_code in (400, 404)
    finally:
        client.delete(f"/api/bots/{bot_id}", headers={"X-Workspace-Id": ws_a})


def test_chat_websocket_executes_sandbox_tools_and_streams_events() -> None:
    ws = f"test-sb-chat-{uuid.uuid4().hex[:8]}"
    sandbox = FakeSandboxController()
    gateway = FakeToolUsingGateway()
    client = _make_client(sandbox, gateway)

    bot_id = client.post(
        "/api/bots",
        headers={"X-Workspace-Id": ws},
        json={"name": "Bot Computer Use"},
    ).json()["id"]
    # Na Fase 3, o padrão auto_review pede aprovação para write_file; libera aqui para testar o fluxo direto da Fase 2
    perm_res = client.put(
        f"/api/bots/{bot_id}/permissions/write_file",
        headers={"X-Workspace-Id": ws},
        json={"policy": "always_allow"},
    )
    assert perm_res.status_code == 200
    room_id = client.get(f"/api/bots/{bot_id}/rooms", headers={"X-Workspace-Id": ws}).json()[0]["id"]

    try:
        with client.websocket_connect(f"/api/ws/rooms/{room_id}?workspace_id={ws}") as websocket:
            websocket.send_json({"type": "message", "content": "Crie nota.txt e abra example.com"})
            events = []
            while True:
                ev = websocket.receive_json()
                events.append(ev)
                if ev["type"] == "done":
                    break

        event_types = [e["type"] for e in events]
        assert "user_message" in event_types
        assert event_types.count("tool_call") == 2
        assert event_types.count("tool_result") == 2
        assert "chunk" in event_types
        assert events[-1]["message"]["content"] == "Arquivo salvo e site aberto com sucesso."
        assert len(sandbox.tool_calls) == 2
        assert sandbox.tool_calls[0][1] == "write_file"
        assert sandbox.tool_calls[1][1] == "browser_open"
    finally:
        client.delete(f"/api/bots/{bot_id}", headers={"X-Workspace-Id": ws})
