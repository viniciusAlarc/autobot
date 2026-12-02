from __future__ import annotations

import asyncio
import uuid

import httpx
import websockets
from fastapi import APIRouter, Depends, HTTPException, Query, Response, WebSocket, WebSocketDisconnect, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_workspace_id
from app.core.config import Settings, get_settings
from app.db.models import Bot
from app.db.session import get_db
from app.services.sandbox_manager import SandboxController, get_sandbox_controller

router = APIRouter(prefix="/api", tags=["sandbox"])


async def _get_bot_or_404(db: AsyncSession, workspace_id: str, bot_id: uuid.UUID) -> Bot:
    """Resolve o bot já filtrando por workspace_id (G9: outro escopo sempre 404)."""
    stmt = select(Bot).where(Bot.id == bot_id, Bot.workspace_id == workspace_id)
    bot = (await db.execute(stmt)).scalar_one_or_none()
    if bot is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bot não encontrado.")
    return bot


@router.get("/bots/{bot_id}/sandbox/status")
async def sandbox_status(
    bot_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
    sandbox: SandboxController = Depends(get_sandbox_controller),
) -> dict[str, object]:
    await _get_bot_or_404(db, workspace_id, bot_id)
    st = await sandbox.get_status(bot_id)
    return st.to_dict()


@router.post("/bots/{bot_id}/sandbox/start")
async def sandbox_start(
    bot_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
    sandbox: SandboxController = Depends(get_sandbox_controller),
) -> dict[str, object]:
    await _get_bot_or_404(db, workspace_id, bot_id)
    try:
        st = await sandbox.start(bot_id)
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    return st.to_dict()


@router.post("/bots/{bot_id}/sandbox/stop")
async def sandbox_stop(
    bot_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
    sandbox: SandboxController = Depends(get_sandbox_controller),
) -> dict[str, object]:
    await _get_bot_or_404(db, workspace_id, bot_id)
    st = await sandbox.stop(bot_id)
    return st.to_dict()


@router.post("/bots/{bot_id}/sandbox/recycle-browser")
async def sandbox_recycle_browser(
    bot_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
    sandbox: SandboxController = Depends(get_sandbox_controller),
) -> dict[str, object]:
    await _get_bot_or_404(db, workspace_id, bot_id)
    try:
        return await sandbox.recycle_browser(bot_id)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Não foi possível reciclar o navegador: {exc}",
        ) from exc


@router.websocket("/bots/{bot_id}/sandbox/vnc/websockify")
async def sandbox_vnc_ws_proxy(
    websocket: WebSocket,
    bot_id: uuid.UUID,
    workspace_id: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    sandbox: SandboxController = Depends(get_sandbox_controller),
    settings: Settings = Depends(get_settings),
) -> None:
    """Proxy WebSocket autenticado para o noVNC do container do bot."""
    scoped_workspace = (
        workspace_id.strip()[:64]
        if workspace_id and workspace_id.strip()
        else settings.default_workspace_id
    )
    stmt = select(Bot).where(Bot.id == bot_id, Bot.workspace_id == scoped_workspace)
    bot = (await db.execute(stmt)).scalar_one_or_none()
    if bot is None:
        await websocket.close(code=4404, reason="Bot não encontrado.")
        return

    subprotocols = websocket.scope.get("subprotocols") or []
    chosen_subprotocol = "binary" if "binary" in subprotocols else (subprotocols[0] if subprotocols else None)
    await websocket.accept(subprotocol=chosen_subprotocol)

    upstream_url = sandbox.get_novnc_ws_url(bot_id)
    try:
        async with websockets.connect(
            upstream_url,
            subprotocols=["binary"] if chosen_subprotocol == "binary" else None,
            max_size=None,
        ) as upstream:

            async def client_to_upstream() -> None:
                while True:
                    msg = await websocket.receive()
                    if msg["type"] == "websocket.disconnect":
                        break
                    if msg.get("bytes") is not None:
                        await upstream.send(msg["bytes"])
                    elif msg.get("text") is not None:
                        await upstream.send(msg["text"])

            async def upstream_to_client() -> None:
                async for data in upstream:
                    if isinstance(data, bytes):
                        await websocket.send_bytes(data)
                    else:
                        await websocket.send_text(data)

            task_a = asyncio.create_task(client_to_upstream())
            task_b = asyncio.create_task(upstream_to_client())
            done, pending = await asyncio.wait({task_a, task_b}, return_when=asyncio.FIRST_COMPLETED)
            for t in pending:
                t.cancel()
            for t in done:
                _ = t.exception()
    except (WebSocketDisconnect, Exception):
        try:
            await websocket.close()
        except Exception:
            pass


@router.get("/bots/{bot_id}/sandbox/vnc/{asset_path:path}")
async def sandbox_vnc_http_proxy(
    bot_id: uuid.UUID,
    asset_path: str,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
    sandbox: SandboxController = Depends(get_sandbox_controller),
) -> Response:
    """Proxy HTTP autenticado para os arquivos estáticos do noVNC do bot."""
    await _get_bot_or_404(db, workspace_id, bot_id)
    safe_path = asset_path.lstrip("/") or "vnc.html"
    if ".." in safe_path:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Caminho inválido.")

    url = f"{sandbox.get_novnc_http_base(bot_id)}/{safe_path}"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            upstream = await client.get(url)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Sandbox não está respondendo no noVNC: {type(exc).__name__}",
        ) from exc

    content_type = upstream.headers.get("content-type", "application/octet-stream")
    return Response(content=upstream.content, status_code=upstream.status_code, media_type=content_type)
