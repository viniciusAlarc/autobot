from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass
from typing import Any, Protocol

import docker
import httpx
from docker.errors import ImageNotFound, NotFound

from app.core.config import Settings, get_settings


@dataclass
class SandboxStatus:
    state: str  # "running" | "stopped" | "missing"
    container_name: str
    volume_name: str
    browser_running: bool = False
    browser_ram_mb: float = 0.0
    detail: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "state": self.state,
            "container_name": self.container_name,
            "volume_name": self.volume_name,
            "browser_running": self.browser_running,
            "browser_ram_mb": self.browser_ram_mb,
            "detail": self.detail,
        }


class SandboxController(Protocol):
    """Contrato do controlador de sandbox (facilita testes isolados sem Docker)."""

    async def get_status(self, bot_id: uuid.UUID) -> SandboxStatus: ...
    async def start(self, bot_id: uuid.UUID) -> SandboxStatus: ...
    async def stop(self, bot_id: uuid.UUID) -> SandboxStatus: ...
    async def recycle_browser(self, bot_id: uuid.UUID) -> dict[str, object]: ...
    async def exec_tool(self, bot_id: uuid.UUID, tool_name: str, args: dict[str, Any]) -> dict[str, Any]: ...
    def get_novnc_http_base(self, bot_id: uuid.UUID) -> str: ...
    def get_novnc_ws_url(self, bot_id: uuid.UUID) -> str: ...


class DockerSandboxManager:
    """Gerencia 1 container autobot-sandbox persistente por bot na rede Docker interna."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    @staticmethod
    def container_name(bot_id: uuid.UUID) -> str:
        return f"autobot-sandbox-{bot_id.hex[:12]}"

    @staticmethod
    def volume_name(bot_id: uuid.UUID) -> str:
        return f"autobot_sandbox_data_{bot_id.hex[:12]}"

    def _daemon_base(self, bot_id: uuid.UUID) -> str:
        return f"http://{self.container_name(bot_id)}:7000"

    def get_novnc_http_base(self, bot_id: uuid.UUID) -> str:
        return f"http://{self.container_name(bot_id)}:6080"

    def get_novnc_ws_url(self, bot_id: uuid.UUID) -> str:
        return f"ws://{self.container_name(bot_id)}:6080/websockify"

    def _docker_client(self) -> docker.DockerClient:
        return docker.from_env()

    async def _fetch_daemon_health(self, bot_id: uuid.UUID) -> dict[str, Any] | None:
        try:
            async with httpx.AsyncClient(timeout=2.5) as client:
                res = await client.get(f"{self._daemon_base(bot_id)}/health")
                if res.status_code == 200:
                    return dict(res.json())
        except Exception:
            return None
        return None

    async def get_status(self, bot_id: uuid.UUID) -> SandboxStatus:
        cname = self.container_name(bot_id)
        vname = self.volume_name(bot_id)
        try:
            client = self._docker_client()
            container = await asyncio.to_thread(client.containers.get, cname)
        except NotFound:
            return SandboxStatus(state="missing", container_name=cname, volume_name=vname)
        except Exception as exc:
            return SandboxStatus(
                state="missing",
                container_name=cname,
                volume_name=vname,
                detail=f"Docker indisponível: {type(exc).__name__}",
            )

        if container.status == "running":
            health = await self._fetch_daemon_health(bot_id)
            return SandboxStatus(
                state="running",
                container_name=cname,
                volume_name=vname,
                browser_running=bool(health.get("browser_running")) if health else False,
                browser_ram_mb=float(health.get("browser_ram_mb", 0.0)) if health else 0.0,
                detail="ok" if health else "iniciando daemon...",
            )
        return SandboxStatus(state="stopped", container_name=cname, volume_name=vname)

    async def start(self, bot_id: uuid.UUID) -> SandboxStatus:
        cname = self.container_name(bot_id)
        vname = self.volume_name(bot_id)
        client = self._docker_client()

        def _ensure_running() -> None:
            try:
                container = client.containers.get(cname)
                if container.status != "running":
                    container.start()
            except NotFound:
                try:
                    client.containers.run(
                        self._settings.sandbox_image,
                        name=cname,
                        detach=True,
                        network=self._settings.sandbox_network,
                        volumes={vname: {"bind": "/data", "mode": "rw"}},
                        mem_limit=self._settings.sandbox_mem_limit,
                        shm_size="512m",
                        labels={"autobot.managed": "true", "autobot.bot_id": str(bot_id)},
                    )
                except ImageNotFound as exc:
                    raise RuntimeError(
                        f"Imagem '{self._settings.sandbox_image}' não encontrada. "
                        "Construa a imagem do sandbox antes de ligar."
                    ) from exc

        await asyncio.to_thread(_ensure_running)

        # Aguarda o daemon interno ficar pronto
        for _ in range(30):
            health = await self._fetch_daemon_health(bot_id)
            if health is not None:
                return SandboxStatus(
                    state="running",
                    container_name=cname,
                    volume_name=vname,
                    browser_running=bool(health.get("browser_running")),
                    browser_ram_mb=float(health.get("browser_ram_mb", 0.0)),
                    detail="ok",
                )
            await asyncio.sleep(0.5)

        return await self.get_status(bot_id)

    async def stop(self, bot_id: uuid.UUID) -> SandboxStatus:
        cname = self.container_name(bot_id)
        vname = self.volume_name(bot_id)
        client = self._docker_client()

        def _stop_container() -> None:
            try:
                container = client.containers.get(cname)
                if container.status == "running":
                    container.stop(timeout=5)
            except NotFound:
                return

        await asyncio.to_thread(_stop_container)
        return SandboxStatus(state="stopped", container_name=cname, volume_name=vname)

    async def recycle_browser(self, bot_id: uuid.UUID) -> dict[str, object]:
        status = await self.get_status(bot_id)
        if status.state != "running":
            await self.start(bot_id)
        async with httpx.AsyncClient(timeout=20.0) as client:
            res = await client.post(f"{self._daemon_base(bot_id)}/browser/recycle")
            res.raise_for_status()
            return dict(res.json())

    async def exec_tool(
        self,
        bot_id: uuid.UUID,
        tool_name: str,
        args: dict[str, Any],
    ) -> dict[str, Any]:
        """Garante sandbox ativo e executa a ferramenta solicitada no daemon interno."""
        status = await self.get_status(bot_id)
        if status.state != "running":
            await self.start(bot_id)

        base = self._daemon_base(bot_id)
        async with httpx.AsyncClient(timeout=125.0) as client:
            if tool_name == "run_shell":
                res = await client.post(
                    f"{base}/shell",
                    json={
                        "command": str(args.get("command", "")),
                        "timeout_seconds": int(args.get("timeout_seconds", 30)),
                    },
                )
            elif tool_name == "list_files":
                res = await client.get(f"{base}/files", params={"path": str(args.get("path", ""))})
            elif tool_name == "read_file":
                res = await client.post(f"{base}/files/read", json={"path": str(args.get("path", ""))})
            elif tool_name == "write_file":
                res = await client.post(
                    f"{base}/files/write",
                    json={"path": str(args.get("path", "")), "content": str(args.get("content", ""))},
                )
            elif tool_name == "browser_open":
                res = await client.post(f"{base}/browser/open", json={"url": str(args.get("url", ""))})
            elif tool_name == "browser_screenshot":
                res = await client.get(f"{base}/browser/screenshot")
            elif tool_name == "browser_click":
                res = await client.post(
                    f"{base}/browser/click",
                    json={
                        "x": int(args.get("x", 0)),
                        "y": int(args.get("y", 0)),
                        "button": str(args.get("button", "left")),
                    },
                )
            elif tool_name == "browser_type":
                res = await client.post(
                    f"{base}/browser/type",
                    json={
                        "text": str(args.get("text", "")),
                        "press_enter": bool(args.get("press_enter", False)),
                    },
                )
            elif tool_name == "browser_key":
                res = await client.post(f"{base}/browser/key", json={"key": str(args.get("key", "Return"))})
            elif tool_name == "browser_scroll":
                res = await client.post(
                    f"{base}/browser/scroll",
                    json={
                        "x": int(args.get("x", 640)),
                        "y": int(args.get("y", 400)),
                        "clicks": int(args.get("clicks", -3)),
                    },
                )
            elif tool_name == "browser_recycle":
                res = await client.post(f"{base}/browser/recycle")
            else:
                return {"error": f"Ferramenta desconhecida: {tool_name}"}

            if res.status_code >= 400:
                return {"error": f"Erro no sandbox ({res.status_code}): {res.text[:500]}"}
            return dict(res.json())


def get_sandbox_controller() -> SandboxController:
    return DockerSandboxManager(get_settings())
