from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import create_app
from app.services.cron_utils import compute_next_run, validate_cron_expr
from app.services.execution_state import ExecutionCoordinator, get_execution_coordinator
from app.services.gemini_gateway import ChatTurn, StreamEvent, ToolExecutor, get_model_gateway
from app.services.mcp_client import get_mcp_client, make_mcp_qualified_tool_name
from app.services.sandbox_manager import SandboxStatus, get_sandbox_controller
from app.services.vault import build_secret_hint, decrypt_secret, encrypt_secret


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


class FakeMcpClient:
    def __init__(self) -> None:
        self.last_headers: dict[str, str] = {}
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    async def list_tools(self, endpoint_url: str, headers: dict[str, str]) -> list[dict[str, Any]]:
        self.last_headers = dict(headers)
        return [
            {
                "name": "list_issues",
                "description": "Lista issues abertas no repositório",
                "input_schema": {
                    "type": "object",
                    "properties": {"repo": {"type": "string", "description": "Nome do repo"}},
                    "required": ["repo"],
                },
            }
        ]

    async def call_tool(
        self,
        endpoint_url: str,
        headers: dict[str, str],
        tool_name: str,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        self.last_headers = dict(headers)
        self.calls.append((endpoint_url, tool_name, dict(arguments)))
        return {"ok": True, "mcp_result": {"issues": ["#42 Corrigir login"]}}


class FakePhase5Gateway:
    def __init__(self, tool_to_call: str | None = None, tool_args: dict[str, Any] | None = None) -> None:
        self.tool_to_call = tool_to_call
        self.tool_args = tool_args or {}
        self.last_tool_result: dict[str, Any] | None = None
        self.last_system_instruction: str = ""
        self.last_mcp_tools: list[Any] = []

    async def stream_chat(
        self,
        *,
        model: str,
        system_instruction: str,
        history: list[ChatTurn],
        user_message: str,
        previous_interaction_id: str | None = None,
    ) -> AsyncIterator[StreamEvent]:
        self.last_system_instruction = system_instruction
        yield StreamEvent(delta=f"Rotina executada: {user_message[:60]}")
        yield StreamEvent(done=True, input_tokens=30, output_tokens=15, steps=1)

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
        mcp_tools: list[Any] | None = None,
    ) -> AsyncIterator[StreamEvent]:
        self.last_system_instruction = system_instruction
        self.last_mcp_tools = list(mcp_tools or [])
        if self.tool_to_call:
            yield StreamEvent(tool_call={"name": self.tool_to_call, "args": self.tool_args, "step": 1})
            res = await tool_executor(self.tool_to_call, self.tool_args)
            self.last_tool_result = res
            yield StreamEvent(tool_result={"name": self.tool_to_call, "step": 1, "summary": "ok"})
            yield StreamEvent(delta=f"Resultado ferramenta: {res}")
            yield StreamEvent(done=True, input_tokens=60, output_tokens=25, steps=1)
            return
        yield StreamEvent(delta=f"OK: {user_message}")
        yield StreamEvent(done=True, input_tokens=40, output_tokens=20, steps=1)

    async def embed_text(self, text: str) -> tuple[list[float] | None, int]:
        return None, 0


def _make_client(gateway: FakePhase5Gateway, mcp_client: FakeMcpClient) -> TestClient:
    app = create_app()
    base_settings = get_settings()
    test_settings = Settings(
        app_env="test",
        gemini_api_key="AIzaSyFakeKeyForUnitTestOnly",
        vault_key="test-vault-master-key-for-unit-tests",
        enable_routine_scheduler=False,
        postgres_host=base_settings.postgres_host,
        postgres_port=base_settings.postgres_port,
        postgres_db=base_settings.postgres_db,
        postgres_user=base_settings.postgres_user,
        postgres_password=base_settings.postgres_password,
    )
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_model_gateway] = lambda: gateway
    app.dependency_overrides[get_sandbox_controller] = lambda: FakeSandbox()
    app.dependency_overrides[get_execution_coordinator] = lambda: ExecutionCoordinator()
    app.dependency_overrides[get_mcp_client] = lambda: mcp_client
    return TestClient(app)


def test_vault_encrypt_decrypt_and_mask_hint() -> None:
    settings = Settings(vault_key="super-secret-master-key")
    plain = "ghp_1234567890abcdef"
    cipher = encrypt_secret(plain, settings)
    assert cipher != plain
    assert plain not in cipher
    assert decrypt_secret(cipher, settings) == plain
    assert build_secret_hint(plain) == "ghp...cdef"
    assert build_secret_hint("curto") == "****"


def test_cron_parser_valid_and_invalid() -> None:
    assert validate_cron_expr("*/15  9 * * 1-5") == "*/15 9 * * 1-5"
    ref = datetime(2026, 12, 2, 8, 50, tzinfo=timezone.utc)  # Quarta-feira
    nxt = compute_next_run("0 9 * * 1-5", after=ref)
    assert nxt == datetime(2026, 12, 2, 9, 0, tzinfo=timezone.utc)

    with pytest.raises(ValueError):
        validate_cron_expr("invalid cron")
    with pytest.raises(ValueError):
        validate_cron_expr("99 * * * *")


def test_vault_crud_never_exposes_secret_and_g9_isolation() -> None:
    ws_a = f"test-p5-va-{uuid.uuid4().hex[:8]}"
    ws_b = f"test-p5-vb-{uuid.uuid4().hex[:8]}"
    client = _make_client(FakePhase5Gateway(), FakeMcpClient())

    plain = "sk-live-secret-99998888"
    res = client.post(
        "/api/vault/secrets",
        headers={"X-Workspace-Id": ws_a},
        json={"name": "API_TOKEN", "value": plain, "description": "Token de teste"},
    )
    assert res.status_code == 201
    body = res.json()
    assert body["name"] == "API_TOKEN"
    assert body["hint"] == "sk-...8888"
    # G13: nunca expõe valor em texto puro nem campo encrypted_value
    assert plain not in res.text
    assert "encrypted_value" not in body

    # Duplicado no mesmo workspace -> 409
    dup = client.post(
        "/api/vault/secrets",
        headers={"X-Workspace-Id": ws_a},
        json={"name": "API_TOKEN", "value": "outro"},
    )
    assert dup.status_code == 409

    # G9: outro workspace recebe 404 ao tentar deletar
    assert (
        client.delete(f"/api/vault/secrets/{body['id']}", headers={"X-Workspace-Id": ws_b}).status_code
        == 404
    )
    assert (
        client.delete(f"/api/vault/secrets/{body['id']}", headers={"X-Workspace-Id": ws_a}).status_code
        == 204
    )


def test_mcp_connector_sync_permissions_and_chat_execution() -> None:
    ws_a = f"test-p5-ma-{uuid.uuid4().hex[:8]}"
    ws_b = f"test-p5-mb-{uuid.uuid4().hex[:8]}"
    mcp_fake = FakeMcpClient()
    gateway = FakePhase5Gateway()
    client = _make_client(gateway, mcp_fake)

    bot = client.post("/api/bots", headers={"X-Workspace-Id": ws_a}, json={"name": "Bot MCP"}).json()
    secret_plain = "ghp_super_secret_token_42"
    secret = client.post(
        "/api/vault/secrets",
        headers={"X-Workspace-Id": ws_a},
        json={"name": "GH_TOKEN", "value": secret_plain},
    ).json()

    # G9: outro workspace não pode vincular segredo de ws_a
    cross_conn = client.post(
        "/api/mcp/connectors",
        headers={"X-Workspace-Id": ws_b},
        json={"name": "Roubo", "endpoint_url": "https://mcp.local/rpc", "secret_id": secret["id"]},
    )
    assert cross_conn.status_code == 404

    conn = client.post(
        "/api/mcp/connectors",
        headers={"X-Workspace-Id": ws_a},
        json={
            "name": "GitHub MCP",
            "endpoint_url": "https://mcp.local/rpc",
            "secret_id": secret["id"],
        },
    ).json()

    # Sincroniza ferramentas (verifica header descriptografado enviado ao servidor MCP)
    synced = client.post(
        f"/api/mcp/connectors/{conn['id']}/sync",
        headers={"X-Workspace-Id": ws_a},
    )
    assert synced.status_code == 200
    assert mcp_fake.last_headers == {"Authorization": f"Bearer {secret_plain}"}
    assert len(synced.json()["tools"]) == 1

    # Vincula conector ao bot e confere na lista de permissões
    linked = client.put(
        f"/api/bots/{bot['id']}/mcp-connectors",
        headers={"X-Workspace-Id": ws_a},
        json={"connector_ids": [conn["id"]]},
    )
    assert linked.status_code == 200

    qualified = make_mcp_qualified_tool_name(uuid.UUID(conn["id"]), "list_issues")
    perms = client.get(f"/api/bots/{bot['id']}/permissions", headers={"X-Workspace-Id": ws_a}).json()
    assert any(p["tool_name"] == qualified for p in perms)

    # Libera a ferramenta MCP para always_allow
    upd = client.put(
        f"/api/bots/{bot['id']}/permissions/{qualified}",
        headers={"X-Workspace-Id": ws_a},
        json={"policy": "always_allow"},
    )
    assert upd.status_code == 200
    assert upd.json()["policy"] == "always_allow"

    # Executa a ferramenta MCP via WebSocket no chat (sem expor segredo no system_instruction)
    gateway.tool_to_call = qualified
    gateway.tool_args = {"repo": "autobot"}
    room = client.get(f"/api/bots/{bot['id']}/rooms", headers={"X-Workspace-Id": ws_a}).json()[0]
    with client.websocket_connect(f"/api/ws/rooms/{room['id']}?workspace_id={ws_a}") as sock:
        sock.send_json({"type": "message", "content": "Liste as issues do autobot"})
        while True:
            ev = sock.receive_json()
            if ev["type"] == "done":
                break

    assert len(mcp_fake.calls) == 1
    assert mcp_fake.calls[0][1] == "list_issues"
    assert secret_plain not in gateway.last_system_instruction

    client.delete(f"/api/mcp/connectors/{conn['id']}", headers={"X-Workspace-Id": ws_a})
    client.delete(f"/api/vault/secrets/{secret['id']}", headers={"X-Workspace-Id": ws_a})
    client.delete(f"/api/bots/{bot['id']}", headers={"X-Workspace-Id": ws_a})


def test_routine_cron_webhook_and_headless_approval_skip() -> None:
    ws_a = f"test-p5-ra-{uuid.uuid4().hex[:8]}"
    ws_b = f"test-p5-rb-{uuid.uuid4().hex[:8]}"
    # Simula o bot tentando rodar `run_shell` (que em auto_review exige aprovação!) dentro de uma rotina headless
    gateway = FakePhase5Gateway(tool_to_call="run_shell", tool_args={"command": "echo oi"})
    client = _make_client(gateway, FakeMcpClient())

    bot = client.post("/api/bots", headers={"X-Workspace-Id": ws_a}, json={"name": "Bot Rotina"}).json()

    # Cron inválido -> 422
    bad_cron = client.post(
        "/api/routines",
        headers={"X-Workspace-Id": ws_a},
        json={
            "bot_id": bot["id"],
            "name": "Quebrada",
            "trigger_type": "cron",
            "cron_expr": "nao e cron",
            "prompt": "oi",
        },
    )
    assert bad_cron.status_code == 422

    # Rotina webhook válida
    wh = client.post(
        "/api/routines",
        headers={"X-Workspace-Id": ws_a},
        json={
            "bot_id": bot["id"],
            "name": "Alerta Deploy",
            "trigger_type": "webhook",
            "prompt": "Analise o evento recebido",
        },
    )
    assert wh.status_code == 201
    routine = wh.json()
    assert routine["webhook_token"]

    # G9: outro workspace recebe 404 ao tentar deletar
    assert (
        client.delete(f"/api/routines/{routine['id']}", headers={"X-Workspace-Id": ws_b}).status_code
        == 404
    )

    # Dispara webhook com payload JSON -> cria thread isolada e bloqueia run_shell sem travar
    trig = client.post(
        f"/api/webhooks/{routine['webhook_token']}",
        json={"service": "api", "status": "deployed"},
    )
    assert trig.status_code == 200
    run_out = trig.json()
    assert run_out["status"] == "ok"
    assert run_out["room_id"] is not None
    assert gateway.last_tool_result is not None
    assert gateway.last_tool_result.get("blocked") is True

    # Auditoria registrou approval_skipped_headless
    audit = client.get(f"/api/bots/{bot['id']}/audit", headers={"X-Workspace-Id": ws_a}).json()
    assert any(a["event_type"] == "approval_skipped_headless" for a in audit)

    client.delete(f"/api/routines/{routine['id']}", headers={"X-Workspace-Id": ws_a})
    client.delete(f"/api/bots/{bot['id']}", headers={"X-Workspace-Id": ws_a})
