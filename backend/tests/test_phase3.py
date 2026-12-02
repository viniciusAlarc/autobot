from __future__ import annotations

import threading
import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import create_app
from app.services.execution_state import (
    ExecutionCoordinator,
    ExecutionState,
    InvalidStateTransitionError,
    get_execution_coordinator,
    validate_transition,
)
from app.services.gemini_gateway import ChatTurn, StreamEvent, ToolExecutor, get_model_gateway
from app.services.permissions import ToolPolicy, evaluate_tool_policy
from app.services.sandbox_manager import SandboxStatus, get_sandbox_controller


class FakeSandbox:
    def __init__(self) -> None:
        self.calls: list[tuple[uuid.UUID, str, dict[str, Any]]] = []

    async def get_status(self, bot_id: uuid.UUID) -> SandboxStatus:
        return SandboxStatus(
            state="running",
            container_name=f"autobot-sandbox-{bot_id.hex[:12]}",
            volume_name=f"autobot_sandbox_data_{bot_id.hex[:12]}",
            browser_running=True,
            browser_ram_mb=90.0,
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
        return {"ok": True, "browser_running": True, "browser_ram_mb": 80.0}

    async def exec_tool(self, bot_id: uuid.UUID, tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((bot_id, tool_name, args))
        return {"ok": True, "tool": tool_name}

    def get_novnc_http_base(self, bot_id: uuid.UUID) -> str:
        return "http://127.0.0.1:1"

    def get_novnc_ws_url(self, bot_id: uuid.UUID) -> str:
        return "ws://127.0.0.1:1/websockify"


class FakeSingleToolGateway:
    """Chama uma ferramenta configurável e devolve o resultado recebido como texto."""

    def __init__(self, tool_name: str, tool_args: dict[str, Any]) -> None:
        self.tool_name = tool_name
        self.tool_args = tool_args
        self.last_tool_result: dict[str, Any] | None = None

    async def stream_chat(
        self,
        *,
        model: str,
        system_instruction: str,
        history: list[ChatTurn],
        user_message: str,
        previous_interaction_id: str | None = None,
    ) -> AsyncIterator[StreamEvent]:
        yield StreamEvent(delta="direto")
        yield StreamEvent(done=True, input_tokens=10, output_tokens=5, steps=1)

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
        yield StreamEvent(tool_call={"name": self.tool_name, "args": self.tool_args, "step": 1})
        res = await tool_executor(self.tool_name, self.tool_args)
        self.last_tool_result = res
        yield StreamEvent(tool_result={"name": self.tool_name, "step": 1, "summary": str(res.get("ok"))})
        yield StreamEvent(delta=f"Resultado: {res}")
        yield StreamEvent(done=True, input_tokens=100, output_tokens=40, steps=1)

    async def embed_text(self, text: str) -> tuple[list[float] | None, int]:
        return None, 0


def _make_client(
    sandbox: FakeSandbox,
    gateway: FakeSingleToolGateway,
    coordinator: ExecutionCoordinator | None = None,
) -> TestClient:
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
    coord = coordinator or ExecutionCoordinator()
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_sandbox_controller] = lambda: sandbox
    app.dependency_overrides[get_model_gateway] = lambda: gateway
    app.dependency_overrides[get_execution_coordinator] = lambda: coord
    return TestClient(app)


def test_g10_state_machine_transitions_and_takeover_idempotency() -> None:
    # Transições válidas
    assert validate_transition(ExecutionState.IDLE, ExecutionState.AGENT_ACTIVE) == ExecutionState.AGENT_ACTIVE
    assert validate_transition(ExecutionState.AGENT_ACTIVE, ExecutionState.WAITING_APPROVAL) == ExecutionState.WAITING_APPROVAL
    assert validate_transition(ExecutionState.WAITING_APPROVAL, ExecutionState.AGENT_ACTIVE) == ExecutionState.AGENT_ACTIVE
    assert validate_transition(ExecutionState.WAITING_APPROVAL, ExecutionState.HUMAN_TAKEOVER) == ExecutionState.HUMAN_TAKEOVER
    assert validate_transition(ExecutionState.HUMAN_TAKEOVER, ExecutionState.AGENT_ACTIVE) == ExecutionState.AGENT_ACTIVE
    assert validate_transition(ExecutionState.AGENT_ACTIVE, ExecutionState.COMPLETED) == ExecutionState.COMPLETED

    # Transições proibidas
    with pytest.raises(InvalidStateTransitionError):
        validate_transition(ExecutionState.IDLE, ExecutionState.WAITING_APPROVAL)
    with pytest.raises(InvalidStateTransitionError):
        validate_transition(ExecutionState.COMPLETED, ExecutionState.AGENT_ACTIVE)
    with pytest.raises(InvalidStateTransitionError):
        validate_transition(ExecutionState.FAILED, ExecutionState.HUMAN_TAKEOVER)

    # Idempotência de takeover / devolver (desfazer só roda se fazer rodou)
    coord = ExecutionCoordinator()
    bot_id = uuid.uuid4()

    changed_rel0, state_rel0 = coord.release_takeover(bot_id)
    assert changed_rel0 is False
    assert state_rel0 == ExecutionState.IDLE

    changed_start1, _, state_start1 = coord.start_takeover(bot_id)
    assert changed_start1 is True
    assert state_start1 == ExecutionState.HUMAN_TAKEOVER

    changed_start2, _, state_start2 = coord.start_takeover(bot_id)
    assert changed_start2 is False
    assert state_start2 == ExecutionState.HUMAN_TAKEOVER

    changed_rel1, state_rel1 = coord.release_takeover(bot_id)
    assert changed_rel1 is True
    assert state_rel1 == ExecutionState.IDLE

    changed_rel2, state_rel2 = coord.release_takeover(bot_id)
    assert changed_rel2 is False
    assert state_rel2 == ExecutionState.IDLE


def test_evaluate_tool_policy_rules() -> None:
    assert evaluate_tool_policy(ToolPolicy.ALWAYS_ALLOW, "run_shell") == "allow"
    assert evaluate_tool_policy(ToolPolicy.BLOCKED, "list_files") == "block"
    assert evaluate_tool_policy(ToolPolicy.ASK_APPROVAL, "list_files") == "ask_approval"
    # Auto-revisão (D2): leitura liberada; escrita/comando/input pede aprovação
    assert evaluate_tool_policy(ToolPolicy.AUTO_REVIEW, "list_files") == "allow"
    assert evaluate_tool_policy(ToolPolicy.AUTO_REVIEW, "browser_open") == "allow"
    assert evaluate_tool_policy(ToolPolicy.AUTO_REVIEW, "run_shell") == "ask_approval"
    assert evaluate_tool_policy(ToolPolicy.AUTO_REVIEW, "write_file") == "ask_approval"


def test_permissions_takeover_audit_and_g9_isolation() -> None:
    ws_a = f"test-p3-a-{uuid.uuid4().hex[:8]}"
    ws_b = f"test-p3-b-{uuid.uuid4().hex[:8]}"
    client = _make_client(FakeSandbox(), FakeSingleToolGateway("list_files", {}))

    bot_id = client.post(
        "/api/bots",
        headers={"X-Workspace-Id": ws_a},
        json={"name": "Bot Permissões"},
    ).json()["id"]

    try:
        # Lista padrão com 11 ferramentas em auto_review
        perms = client.get(f"/api/bots/{bot_id}/permissions", headers={"X-Workspace-Id": ws_a})
        assert perms.status_code == 200
        assert len(perms.json()) == 11
        assert all(p["policy"] == "auto_review" for p in perms.json())

        # Atualiza permissão válida
        upd = client.put(
            f"/api/bots/{bot_id}/permissions/run_shell",
            headers={"X-Workspace-Id": ws_a},
            json={"policy": "blocked"},
        )
        assert upd.status_code == 200
        assert upd.json()["policy"] == "blocked"

        # Entrada inválida: ferramenta inexistente (400) e política inválida (422)
        assert (
            client.put(
                f"/api/bots/{bot_id}/permissions/ferramenta_invalida",
                headers={"X-Workspace-Id": ws_a},
                json={"policy": "blocked"},
            ).status_code
            == 400
        )
        assert (
            client.put(
                f"/api/bots/{bot_id}/permissions/run_shell",
                headers={"X-Workspace-Id": ws_a},
                json={"policy": "invalida"},
            ).status_code
            == 422
        )

        # Takeover start + idempotência + release
        t1 = client.post(f"/api/bots/{bot_id}/takeover/start", headers={"X-Workspace-Id": ws_a})
        assert t1.status_code == 200
        assert t1.json()["takeover_active"] is True
        assert t1.json()["changed"] is True

        t2 = client.post(f"/api/bots/{bot_id}/takeover/start", headers={"X-Workspace-Id": ws_a})
        assert t2.status_code == 200
        assert t2.json()["changed"] is False

        r1 = client.post(f"/api/bots/{bot_id}/takeover/release", headers={"X-Workspace-Id": ws_a})
        assert r1.status_code == 200
        assert r1.json()["takeover_active"] is False
        assert r1.json()["changed"] is True

        # Auditoria registrou permissão + takeover_started + takeover_released
        audit = client.get(f"/api/bots/{bot_id}/audit", headers={"X-Workspace-Id": ws_a})
        assert audit.status_code == 200
        event_types = {e["event_type"] for e in audit.json()}
        assert {"permission_updated", "takeover_started", "takeover_released"}.issubset(event_types)

        # G9: outro workspace sempre recebe 404
        assert client.get(f"/api/bots/{bot_id}/permissions", headers={"X-Workspace-Id": ws_b}).status_code == 404
        assert (
            client.put(
                f"/api/bots/{bot_id}/permissions/run_shell",
                headers={"X-Workspace-Id": ws_b},
                json={"policy": "always_allow"},
            ).status_code
            == 404
        )
        assert client.get(f"/api/bots/{bot_id}/approvals", headers={"X-Workspace-Id": ws_b}).status_code == 404
        assert client.get(f"/api/bots/{bot_id}/takeover", headers={"X-Workspace-Id": ws_b}).status_code == 404
        assert client.post(f"/api/bots/{bot_id}/takeover/start", headers={"X-Workspace-Id": ws_b}).status_code == 404
        assert client.post(f"/api/bots/{bot_id}/takeover/release", headers={"X-Workspace-Id": ws_b}).status_code == 404
        assert client.get(f"/api/bots/{bot_id}/audit", headers={"X-Workspace-Id": ws_b}).status_code == 404
    finally:
        client.delete(f"/api/bots/{bot_id}", headers={"X-Workspace-Id": ws_a})


def test_websocket_approval_approve_and_deny_and_blocked() -> None:
    ws_a = f"test-p3-ws-a-{uuid.uuid4().hex[:8]}"
    ws_b = f"test-p3-ws-b-{uuid.uuid4().hex[:8]}"
    sandbox = FakeSandbox()
    gateway = FakeSingleToolGateway("run_shell", {"command": "echo oi"})
    coord = ExecutionCoordinator()
    client = _make_client(sandbox, gateway, coord)

    bot_id = client.post(
        "/api/bots",
        headers={"X-Workspace-Id": ws_a},
        json={"name": "Bot Aprovação"},
    ).json()["id"]
    room_id = client.get(f"/api/bots/{bot_id}/rooms", headers={"X-Workspace-Id": ws_a}).json()[0]["id"]

    try:
        # 1. Fluxo de APROVAÇÃO via cartão no chat (run_shell sob auto_review)
        with client.websocket_connect(f"/api/ws/rooms/{room_id}?workspace_id={ws_a}") as websocket:
            websocket.send_json({"type": "message", "content": "Execute echo oi"})
            approval_id: str | None = None
            events: list[dict[str, Any]] = []
            while True:
                ev = websocket.receive_json()
                events.append(ev)
                if ev["type"] == "approval_request":
                    approval_id = ev["approval"]["id"]
                    # G9: outro workspace recebe 404 ao tentar decidir
                    assert (
                        client.post(
                            f"/api/approvals/{approval_id}/decide",
                            headers={"X-Workspace-Id": ws_b},
                            json={"decision": "approved"},
                        ).status_code
                        == 404
                    )

                    # Aprova em thread paralela (e repete para testar idempotência)
                    def _approve() -> None:
                        r1 = client.post(
                            f"/api/approvals/{approval_id}/decide",
                            headers={"X-Workspace-Id": ws_a},
                            json={"decision": "approved"},
                        )
                        assert r1.status_code == 200
                        assert r1.json()["status"] == "approved"
                        r2 = client.post(
                            f"/api/approvals/{approval_id}/decide",
                            headers={"X-Workspace-Id": ws_a},
                            json={"decision": "denied"},
                        )
                        # Idempotente: mantém approved
                        assert r2.status_code == 200
                        assert r2.json()["status"] == "approved"

                    t = threading.Thread(target=_approve)
                    t.start()
                    t.join(timeout=5)
                if ev["type"] == "done":
                    break

        assert approval_id is not None
        assert len(sandbox.calls) == 1
        assert sandbox.calls[0][1] == "run_shell"

        # 2. Fluxo de NEGAÇÃO: ferramenta não executa
        with client.websocket_connect(f"/api/ws/rooms/{room_id}?workspace_id={ws_a}") as websocket:
            websocket.send_json({"type": "message", "content": "Execute de novo"})
            while True:
                ev = websocket.receive_json()
                if ev["type"] == "approval_request":
                    aid = ev["approval"]["id"]
                    t = threading.Thread(
                        target=lambda: client.post(
                            f"/api/approvals/{aid}/decide",
                            headers={"X-Workspace-Id": ws_a},
                            json={"decision": "denied"},
                        )
                    )
                    t.start()
                    t.join(timeout=5)
                if ev["type"] == "done":
                    break

        assert len(sandbox.calls) == 1  # não executou a segunda vez
        assert gateway.last_tool_result is not None
        assert gateway.last_tool_result.get("denied") is True

        # 3. Fluxo de BLOQUEADO: não pede aprovação nem executa
        client.put(
            f"/api/bots/{bot_id}/permissions/run_shell",
            headers={"X-Workspace-Id": ws_a},
            json={"policy": "blocked"},
        )
        with client.websocket_connect(f"/api/ws/rooms/{room_id}?workspace_id={ws_a}") as websocket:
            websocket.send_json({"type": "message", "content": "Tente bloqueado"})
            seen_types: list[str] = []
            while True:
                ev = websocket.receive_json()
                seen_types.append(ev["type"])
                if ev["type"] == "done":
                    break

        assert "approval_request" not in seen_types
        assert len(sandbox.calls) == 1
        assert gateway.last_tool_result is not None
        assert gateway.last_tool_result.get("blocked") is True
    finally:
        client.delete(f"/api/bots/{bot_id}", headers={"X-Workspace-Id": ws_a})
