from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from typing import Any, Protocol

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.models import BotMcpConnector, McpConnector, VaultSecret
from app.services.vault import decrypt_secret


def make_mcp_qualified_tool_name(connector_id: uuid.UUID, raw_tool_name: str) -> str:
    """Gera identificador único compatível com Gemini FunctionDeclaration e bot_tool_permissions (<=64 chars)."""
    slug = re.sub(r"[^a-zA-Z0-9_]+", "_", raw_tool_name.strip()).strip("_").lower()
    if not slug:
        slug = "tool"
    prefix = f"mcp_{connector_id.hex[:8]}_"
    max_slug = 64 - len(prefix)
    return f"{prefix}{slug[:max_slug]}"


@dataclass
class ResolvedMcpTool:
    connector_id: uuid.UUID
    connector_name: str
    endpoint_url: str
    auth_header: str
    auth_prefix: str
    secret_id: uuid.UUID | None
    raw_name: str
    qualified_name: str
    description: str
    input_schema: dict[str, Any]


class McpClientProtocol(Protocol):
    async def list_tools(self, endpoint_url: str, headers: dict[str, str]) -> list[dict[str, Any]]: ...

    async def call_tool(
        self,
        endpoint_url: str,
        headers: dict[str, str],
        tool_name: str,
        arguments: dict[str, Any],
    ) -> dict[str, Any]: ...


class HttpMcpClient:
    """Cliente MCP nativo (JSON-RPC 2.0 sobre Streamable HTTP) sem expor credenciais no prompt."""

    def __init__(self, timeout_seconds: float = 20.0) -> None:
        self._timeout = timeout_seconds

    def _parse_rpc_response(self, response: httpx.Response) -> dict[str, Any]:
        content_type = response.headers.get("content-type", "").lower()
        if "text/event-stream" in content_type:
            # Extrai o último evento data: {...} da resposta SSE
            last_obj: dict[str, Any] = {}
            for line in response.text.splitlines():
                if line.startswith("data:"):
                    raw = line[5:].strip()
                    if not raw or raw == "[DONE]":
                        continue
                    try:
                        parsed = json.loads(raw)
                        if isinstance(parsed, dict):
                            last_obj = parsed
                    except json.JSONDecodeError:
                        continue
            return last_obj
        data = response.json()
        return data if isinstance(data, dict) else {"result": data}

    async def _rpc(
        self,
        endpoint_url: str,
        headers: dict[str, str],
        method: str,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        req_headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            **headers,
        }
        payload: dict[str, Any] = {
            "jsonrpc": "2.0",
            "id": str(uuid.uuid4()),
            "method": method,
            "params": params or {},
        }
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            resp = await client.post(endpoint_url, json=payload, headers=req_headers)
            resp.raise_for_status()
            body = self._parse_rpc_response(resp)
            if "error" in body and body["error"]:
                err = body["error"]
                msg = err.get("message", str(err)) if isinstance(err, dict) else str(err)
                raise RuntimeError(f"Erro MCP ({method}): {msg}")
            result = body.get("result")
            return result if isinstance(result, dict) else {"result": result}

    async def list_tools(self, endpoint_url: str, headers: dict[str, str]) -> list[dict[str, Any]]:
        # Tenta handshake initialize (alguns servidores stateless dispensam)
        try:
            await self._rpc(
                endpoint_url,
                headers,
                "initialize",
                {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "autobot", "version": "0.1.0"},
                },
            )
        except Exception:
            pass

        result = await self._rpc(endpoint_url, headers, "tools/list", {})
        raw_tools = result.get("tools", [])
        if not isinstance(raw_tools, list):
            return []
        cleaned: list[dict[str, Any]] = []
        for item in raw_tools:
            if not isinstance(item, dict) or not item.get("name"):
                continue
            cleaned.append(
                {
                    "name": str(item["name"]),
                    "description": str(item.get("description", "") or ""),
                    "input_schema": item.get("inputSchema")
                    or item.get("input_schema")
                    or {"type": "object", "properties": {}},
                }
            )
        return cleaned

    async def call_tool(
        self,
        endpoint_url: str,
        headers: dict[str, str],
        tool_name: str,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        result = await self._rpc(
            endpoint_url,
            headers,
            "tools/call",
            {"name": tool_name, "arguments": arguments},
        )
        return {"ok": True, "mcp_result": result}


_default_mcp_client = HttpMcpClient()


def get_mcp_client() -> McpClientProtocol:
    """Dependência FastAPI para injetar o cliente MCP (facilita mocks em testes)."""
    return _default_mcp_client


async def build_connector_headers(
    db: AsyncSession,
    settings: Settings,
    workspace_id: str,
    connector: McpConnector,
) -> dict[str, str]:
    """Descriptografa o segredo do cofre em memória apenas para montar o header HTTP (G13)."""
    if connector.secret_id is None:
        return {}
    stmt = select(VaultSecret).where(
        VaultSecret.id == connector.secret_id,
        VaultSecret.workspace_id == workspace_id,
    )
    secret = (await db.execute(stmt)).scalar_one_or_none()
    if secret is None:
        return {}
    plaintext = decrypt_secret(secret.encrypted_value, settings)
    return {connector.auth_header: f"{connector.auth_prefix}{plaintext}"}


async def load_bot_mcp_tools(
    db: AsyncSession,
    workspace_id: str,
    bot_id: uuid.UUID,
) -> list[ResolvedMcpTool]:
    """Carrega todas as ferramentas MCP dos conectores ativos vinculados ao bot."""
    stmt = (
        select(McpConnector)
        .join(BotMcpConnector, BotMcpConnector.connector_id == McpConnector.id)
        .where(
            BotMcpConnector.workspace_id == workspace_id,
            BotMcpConnector.bot_id == bot_id,
            McpConnector.workspace_id == workspace_id,
            McpConnector.enabled.is_(True),
        )
        .order_by(McpConnector.name.asc())
    )
    connectors = list((await db.execute(stmt)).scalars().all())
    tools: list[ResolvedMcpTool] = []
    for conn in connectors:
        for raw in conn.tools_cache or []:
            if not isinstance(raw, dict) or not raw.get("name"):
                continue
            raw_name = str(raw["name"])
            qualified = make_mcp_qualified_tool_name(conn.id, raw_name)
            schema = raw.get("input_schema")
            tools.append(
                ResolvedMcpTool(
                    connector_id=conn.id,
                    connector_name=conn.name,
                    endpoint_url=conn.endpoint_url,
                    auth_header=conn.auth_header,
                    auth_prefix=conn.auth_prefix,
                    secret_id=conn.secret_id,
                    raw_name=raw_name,
                    qualified_name=qualified,
                    description=str(raw.get("description", "") or f"Ferramenta MCP {raw_name}"),
                    input_schema=schema if isinstance(schema, dict) else {"type": "object", "properties": {}},
                )
            )
    return tools
