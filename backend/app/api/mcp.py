from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_workspace_id
from app.core.config import Settings, get_settings
from app.db.models import Bot, BotMcpConnector, McpConnector, VaultSecret
from app.db.session import get_db
from app.schemas.phase5 import (
    BotMcpConnectorsUpdate,
    McpConnectorCreate,
    McpConnectorOut,
    McpConnectorUpdate,
    McpToolSpec,
)
from app.services.mcp_client import (
    McpClientProtocol,
    build_connector_headers,
    get_mcp_client,
    make_mcp_qualified_tool_name,
)

router = APIRouter(prefix="/api", tags=["mcp"])


async def _get_bot_or_404(db: AsyncSession, workspace_id: str, bot_id: uuid.UUID) -> Bot:
    stmt = select(Bot).where(Bot.id == bot_id, Bot.workspace_id == workspace_id)
    bot = (await db.execute(stmt)).scalar_one_or_none()
    if bot is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bot não encontrado.")
    return bot


async def _get_secret_or_404(db: AsyncSession, workspace_id: str, secret_id: uuid.UUID) -> VaultSecret:
    stmt = select(VaultSecret).where(VaultSecret.id == secret_id, VaultSecret.workspace_id == workspace_id)
    secret = (await db.execute(stmt)).scalar_one_or_none()
    if secret is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Segredo do cofre não encontrado.")
    return secret


async def _get_connector_or_404(
    db: AsyncSession,
    workspace_id: str,
    connector_id: uuid.UUID,
) -> McpConnector:
    stmt = select(McpConnector).where(
        McpConnector.id == connector_id,
        McpConnector.workspace_id == workspace_id,
    )
    conn = (await db.execute(stmt)).scalar_one_or_none()
    if conn is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conector MCP não encontrado.")
    return conn


def _serialize_connector(conn: McpConnector, secret_name: str | None) -> McpConnectorOut:
    tools: list[McpToolSpec] = []
    for raw in conn.tools_cache or []:
        if not isinstance(raw, dict) or not raw.get("name"):
            continue
        raw_name = str(raw["name"])
        schema = raw.get("input_schema")
        tools.append(
            McpToolSpec(
                name=raw_name,
                qualified_name=make_mcp_qualified_tool_name(conn.id, raw_name),
                description=str(raw.get("description", "") or ""),
                input_schema=schema if isinstance(schema, dict) else {},
            )
        )
    return McpConnectorOut(
        id=conn.id,
        workspace_id=conn.workspace_id,
        name=conn.name,
        endpoint_url=conn.endpoint_url,
        auth_header=conn.auth_header,
        auth_prefix=conn.auth_prefix,
        secret_id=conn.secret_id,
        secret_name=secret_name,
        enabled=conn.enabled,
        tools=tools,
        last_sync_at=conn.last_sync_at,
        last_error=conn.last_error,
        created_at=conn.created_at,
        updated_at=conn.updated_at,
    )


@router.get("/mcp/connectors", response_model=list[McpConnectorOut])
async def list_mcp_connectors(
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
) -> list[McpConnectorOut]:
    stmt = (
        select(McpConnector)
        .where(McpConnector.workspace_id == workspace_id)
        .order_by(McpConnector.created_at.desc())
    )
    rows = list((await db.execute(stmt)).scalars().all())
    secret_ids = {c.secret_id for c in rows if c.secret_id is not None}
    secrets_by_id: dict[uuid.UUID, str] = {}
    if secret_ids:
        s_stmt = select(VaultSecret).where(
            VaultSecret.workspace_id == workspace_id,
            VaultSecret.id.in_(secret_ids),
        )
        secrets_by_id = {s.id: s.name for s in (await db.execute(s_stmt)).scalars().all()}
    return [_serialize_connector(c, secrets_by_id.get(c.secret_id) if c.secret_id else None) for c in rows]


@router.post("/mcp/connectors", response_model=McpConnectorOut, status_code=status.HTTP_201_CREATED)
async def create_mcp_connector(
    payload: McpConnectorCreate,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
) -> McpConnectorOut:
    secret_name: str | None = None
    if payload.secret_id is not None:
        sec = await _get_secret_or_404(db, workspace_id, payload.secret_id)
        secret_name = sec.name

    url = payload.endpoint_url.strip()
    if not (url.startswith("http://") or url.startswith("https://")):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A URL do conector MCP deve começar com http:// ou https://.",
        )

    conn = McpConnector(
        workspace_id=workspace_id,
        name=payload.name.strip(),
        endpoint_url=url,
        auth_header=payload.auth_header.strip(),
        auth_prefix=payload.auth_prefix,
        secret_id=payload.secret_id,
        enabled=payload.enabled,
    )
    db.add(conn)
    await db.commit()
    await db.refresh(conn)
    return _serialize_connector(conn, secret_name)


@router.patch("/mcp/connectors/{connector_id}", response_model=McpConnectorOut)
async def update_mcp_connector(
    connector_id: uuid.UUID,
    payload: McpConnectorUpdate,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
) -> McpConnectorOut:
    conn = await _get_connector_or_404(db, workspace_id, connector_id)

    if payload.name is not None:
        conn.name = payload.name.strip()
    if payload.endpoint_url is not None:
        url = payload.endpoint_url.strip()
        if not (url.startswith("http://") or url.startswith("https://")):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="A URL do conector MCP deve começar com http:// ou https://.",
            )
        conn.endpoint_url = url
    if payload.auth_header is not None:
        conn.auth_header = payload.auth_header.strip()
    if payload.auth_prefix is not None:
        conn.auth_prefix = payload.auth_prefix
    if payload.enabled is not None:
        conn.enabled = payload.enabled

    if payload.clear_secret:
        conn.secret_id = None
    elif payload.secret_id is not None:
        await _get_secret_or_404(db, workspace_id, payload.secret_id)
        conn.secret_id = payload.secret_id

    await db.commit()
    await db.refresh(conn)

    secret_name = None
    if conn.secret_id is not None:
        sec = await _get_secret_or_404(db, workspace_id, conn.secret_id)
        secret_name = sec.name
    return _serialize_connector(conn, secret_name)


@router.delete("/mcp/connectors/{connector_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_mcp_connector(
    connector_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
) -> Response:
    conn = await _get_connector_or_404(db, workspace_id, connector_id)
    await db.delete(conn)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/mcp/connectors/{connector_id}/sync", response_model=McpConnectorOut)
async def sync_mcp_connector(
    connector_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
    settings: Settings = Depends(get_settings),
    mcp_client: McpClientProtocol = Depends(get_mcp_client),
) -> McpConnectorOut:
    """Conecta ao servidor MCP (usando segredo do cofre) e atualiza o catálogo de ferramentas."""
    conn = await _get_connector_or_404(db, workspace_id, connector_id)
    headers = await build_connector_headers(db, settings, workspace_id, conn)

    try:
        tools = await mcp_client.list_tools(conn.endpoint_url, headers)
        conn.tools_cache = tools
        conn.last_sync_at = datetime.now(timezone.utc)
        conn.last_error = None
    except Exception as exc:
        conn.last_error = f"{type(exc).__name__}: {exc}"
    await db.commit()
    await db.refresh(conn)

    secret_name = None
    if conn.secret_id is not None:
        s_stmt = select(VaultSecret).where(
            VaultSecret.id == conn.secret_id,
            VaultSecret.workspace_id == workspace_id,
        )
        sec = (await db.execute(s_stmt)).scalar_one_or_none()
        secret_name = sec.name if sec else None
    return _serialize_connector(conn, secret_name)


@router.get("/bots/{bot_id}/mcp-connectors", response_model=list[uuid.UUID])
async def list_bot_mcp_connectors(
    bot_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
) -> list[uuid.UUID]:
    await _get_bot_or_404(db, workspace_id, bot_id)
    stmt = select(BotMcpConnector.connector_id).where(
        BotMcpConnector.workspace_id == workspace_id,
        BotMcpConnector.bot_id == bot_id,
    )
    return list((await db.execute(stmt)).scalars().all())


@router.put("/bots/{bot_id}/mcp-connectors", response_model=list[uuid.UUID])
async def set_bot_mcp_connectors(
    bot_id: uuid.UUID,
    payload: BotMcpConnectorsUpdate,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
) -> list[uuid.UUID]:
    await _get_bot_or_404(db, workspace_id, bot_id)
    unique_ids = list(dict.fromkeys(payload.connector_ids))
    if unique_ids:
        c_stmt = select(McpConnector.id).where(
            McpConnector.workspace_id == workspace_id,
            McpConnector.id.in_(unique_ids),
        )
        found = set((await db.execute(c_stmt)).scalars().all())
        if len(found) != len(unique_ids):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Um ou mais conectores MCP informados não foram encontrados.",
            )

    await db.execute(
        delete(BotMcpConnector).where(
            BotMcpConnector.workspace_id == workspace_id,
            BotMcpConnector.bot_id == bot_id,
        )
    )
    for cid in unique_ids:
        db.add(BotMcpConnector(workspace_id=workspace_id, bot_id=bot_id, connector_id=cid))
    await db.commit()
    return unique_ids
