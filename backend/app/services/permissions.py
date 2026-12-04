from __future__ import annotations

import uuid
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AuditLog, BotToolPermission
from app.services.mcp_client import load_bot_mcp_tools


class ToolPolicy(StrEnum):
    """Políticas de permissão por ferramenta (spec Fase 3)."""

    ALWAYS_ALLOW = "always_allow"
    AUTO_REVIEW = "auto_review"
    ASK_APPROVAL = "ask_approval"
    BLOCKED = "blocked"


@dataclass(frozen=True)
class ToolCatalogItem:
    name: str
    category: str
    description: str
    auto_review_safe: bool


# Catálogo oficial das 11 ferramentas do sandbox (Fase 2) + critério determinístico de auto_review (D2)
SANDBOX_TOOLS: tuple[ToolCatalogItem, ...] = (
    ToolCatalogItem("list_files", "arquivos", "Listar arquivos em /data/workspace", True),
    ToolCatalogItem("read_file", "arquivos", "Ler arquivo texto em /data/workspace", True),
    ToolCatalogItem("write_file", "arquivos", "Criar ou sobrescrever arquivo", False),
    ToolCatalogItem("run_shell", "terminal", "Executar comando bash no sandbox", False),
    ToolCatalogItem("browser_open", "navegador", "Abrir URL no Chromium", True),
    ToolCatalogItem("browser_screenshot", "navegador", "Capturar screenshot da tela", True),
    ToolCatalogItem("browser_scroll", "navegador", "Rolar a página no navegador", True),
    ToolCatalogItem("browser_click", "navegador", "Clicar em coordenada da tela", False),
    ToolCatalogItem("browser_type", "navegador", "Digitar texto na tela", False),
    ToolCatalogItem("browser_key", "navegador", "Enviar tecla ou atalho", False),
    ToolCatalogItem("browser_recycle", "navegador", "Reiniciar o processo do Chromium", False),
)

TOOL_CATALOG_MAP: dict[str, ToolCatalogItem] = {item.name: item for item in SANDBOX_TOOLS}
AUTO_REVIEW_READ_TOOLS: frozenset[str] = frozenset(
    item.name for item in SANDBOX_TOOLS if item.auto_review_safe
)
DEFAULT_TOOL_POLICY = ToolPolicy.AUTO_REVIEW


def evaluate_tool_policy(
    policy: ToolPolicy | str,
    tool_name: str,
) -> Literal["allow", "ask_approval", "block"]:
    """Decide se uma chamada de ferramenta executa direto, pede aprovação ou é bloqueada."""
    resolved = ToolPolicy(policy)
    if resolved == ToolPolicy.ALWAYS_ALLOW:
        return "allow"
    if resolved == ToolPolicy.BLOCKED:
        return "block"
    if resolved == ToolPolicy.ASK_APPROVAL:
        return "ask_approval"
    # AUTO_REVIEW (D2): leitura/visualização liberada; escrita/comando/input pede aprovação
    if tool_name in AUTO_REVIEW_READ_TOOLS:
        return "allow"
    return "ask_approval"


async def get_bot_tool_policies(
    db: AsyncSession,
    workspace_id: str,
    bot_id: uuid.UUID,
) -> list[dict[str, object]]:
    """Retorna a lista completa de ferramentas do bot com a política efetiva (padrão auto_review)."""
    stmt = select(BotToolPermission).where(
        BotToolPermission.workspace_id == workspace_id,
        BotToolPermission.bot_id == bot_id,
    )
    rows = (await db.execute(stmt)).scalars().all()
    saved_map = {row.tool_name: row.policy for row in rows}

    result: list[dict[str, object]] = []
    for item in SANDBOX_TOOLS:
        policy = saved_map.get(item.name, DEFAULT_TOOL_POLICY.value)
        result.append(
            {
                "tool_name": item.name,
                "category": item.category,
                "description": item.description,
                "policy": policy,
                "auto_review_safe": item.auto_review_safe,
            }
        )

    mcp_tools = await load_bot_mcp_tools(db, workspace_id, bot_id)
    for mcp_tool in mcp_tools:
        policy = saved_map.get(mcp_tool.qualified_name, DEFAULT_TOOL_POLICY.value)
        result.append(
            {
                "tool_name": mcp_tool.qualified_name,
                "category": f"MCP · {mcp_tool.connector_name}",
                "description": mcp_tool.description or mcp_tool.raw_name,
                "policy": policy,
                "auto_review_safe": False,
            }
        )
    return result


async def get_effective_tool_policy(
    db: AsyncSession,
    workspace_id: str,
    bot_id: uuid.UUID,
    tool_name: str,
) -> ToolPolicy:
    """Resolve a política configurada para uma ferramenta específica do bot."""
    stmt = select(BotToolPermission).where(
        BotToolPermission.workspace_id == workspace_id,
        BotToolPermission.bot_id == bot_id,
        BotToolPermission.tool_name == tool_name,
    )
    row = (await db.execute(stmt)).scalar_one_or_none()
    if row is None:
        return DEFAULT_TOOL_POLICY
    try:
        return ToolPolicy(row.policy)
    except ValueError:
        return DEFAULT_TOOL_POLICY


async def set_bot_tool_policy(
    db: AsyncSession,
    workspace_id: str,
    bot_id: uuid.UUID,
    tool_name: str,
    policy: ToolPolicy,
) -> BotToolPermission:
    """Cria ou atualiza a política de uma ferramenta para um bot e registra auditoria."""
    stmt = select(BotToolPermission).where(
        BotToolPermission.workspace_id == workspace_id,
        BotToolPermission.bot_id == bot_id,
        BotToolPermission.tool_name == tool_name,
    )
    row = (await db.execute(stmt)).scalar_one_or_none()
    if row is None:
        row = BotToolPermission(
            workspace_id=workspace_id,
            bot_id=bot_id,
            tool_name=tool_name,
            policy=policy.value,
        )
        db.add(row)
    else:
        row.policy = policy.value

    await record_audit_event(
        db,
        workspace_id=workspace_id,
        bot_id=bot_id,
        event_type="permission_updated",
        tool_name=tool_name,
        detail=f"Regra alterada para {policy.value}",
        actor="user",
        commit=False,
    )
    await db.commit()
    await db.refresh(row)
    return row


async def record_audit_event(
    db: AsyncSession,
    *,
    workspace_id: str,
    bot_id: uuid.UUID | None,
    event_type: str,
    detail: str,
    tool_name: str | None = None,
    run_id: uuid.UUID | None = None,
    actor: str = "system",
    commit: bool = True,
) -> AuditLog:
    """Grava uma entrada na trilha de auditoria do workspace."""
    entry = AuditLog(
        workspace_id=workspace_id,
        bot_id=bot_id,
        run_id=run_id,
        event_type=event_type,
        tool_name=tool_name,
        detail=detail[:2000],
        actor=actor,
    )
    db.add(entry)
    if commit:
        await db.commit()
        await db.refresh(entry)
    return entry
