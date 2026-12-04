from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_workspace_id
from app.db.models import AuditLog, Bot, ExecutionRun, ToolApproval
from app.db.session import get_db
from app.schemas.phase3 import (
    ApprovalDecisionIn,
    AuditLogOut,
    TakeoverStateOut,
    ToolApprovalOut,
    ToolPermissionOut,
    ToolPermissionUpdate,
)
from app.services.execution_state import (
    ExecutionCoordinator,
    ExecutionState,
    InvalidStateTransitionError,
    get_execution_coordinator,
)
from app.services.mcp_client import load_bot_mcp_tools
from app.services.permissions import (
    TOOL_CATALOG_MAP,
    ToolPolicy,
    get_bot_tool_policies,
    record_audit_event,
    set_bot_tool_policy,
)

router = APIRouter(prefix="/api", tags=["permissions"])


async def _get_bot_or_404(db: AsyncSession, workspace_id: str, bot_id: uuid.UUID) -> Bot:
    """Resolve o bot já filtrando por workspace_id na consulta (G9: outro escopo sempre 404)."""
    stmt = select(Bot).where(Bot.id == bot_id, Bot.workspace_id == workspace_id)
    bot = (await db.execute(stmt)).scalar_one_or_none()
    if bot is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bot não encontrado.")
    return bot


@router.get("/bots/{bot_id}/permissions", response_model=list[ToolPermissionOut])
async def list_bot_permissions(
    bot_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
) -> list[dict[str, object]]:
    await _get_bot_or_404(db, workspace_id, bot_id)
    return await get_bot_tool_policies(db, workspace_id, bot_id)


@router.put("/bots/{bot_id}/permissions/{tool_name}", response_model=ToolPermissionOut)
async def update_bot_permission(
    bot_id: uuid.UUID,
    tool_name: str,
    payload: ToolPermissionUpdate,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
) -> dict[str, object]:
    await _get_bot_or_404(db, workspace_id, bot_id)
    catalog_item = TOOL_CATALOG_MAP.get(tool_name)
    if catalog_item is not None:
        row = await set_bot_tool_policy(db, workspace_id, bot_id, tool_name, ToolPolicy(payload.policy))
        return {
            "tool_name": catalog_item.name,
            "category": catalog_item.category,
            "description": catalog_item.description,
            "policy": row.policy,
            "auto_review_safe": catalog_item.auto_review_safe,
        }

    mcp_tools = await load_bot_mcp_tools(db, workspace_id, bot_id)
    mcp_match = next((t for t in mcp_tools if t.qualified_name == tool_name), None)
    if mcp_match is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Ferramenta desconhecida: {tool_name}.",
        )
    row = await set_bot_tool_policy(db, workspace_id, bot_id, tool_name, ToolPolicy(payload.policy))
    return {
        "tool_name": mcp_match.qualified_name,
        "category": f"MCP · {mcp_match.connector_name}",
        "description": mcp_match.description or mcp_match.raw_name,
        "policy": row.policy,
        "auto_review_safe": False,
    }


@router.get("/bots/{bot_id}/approvals", response_model=list[ToolApprovalOut])
async def list_bot_approvals(
    bot_id: uuid.UUID,
    only_pending: bool = Query(default=False),
    limit: int = Query(default=30, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
) -> list[ToolApproval]:
    await _get_bot_or_404(db, workspace_id, bot_id)
    stmt = select(ToolApproval).where(
        ToolApproval.workspace_id == workspace_id,
        ToolApproval.bot_id == bot_id,
    )
    if only_pending:
        stmt = stmt.where(ToolApproval.status == "pending")
    stmt = stmt.order_by(ToolApproval.created_at.desc()).limit(limit)
    return list((await db.execute(stmt)).scalars().all())


@router.post("/approvals/{approval_id}/decide", response_model=ToolApprovalOut)
async def decide_tool_approval(
    approval_id: uuid.UUID,
    payload: ApprovalDecisionIn,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
    coordinator: ExecutionCoordinator = Depends(get_execution_coordinator),
) -> ToolApproval:
    """Aprova ou nega uma chamada de ferramenta (idempotente — G10; escopo na query — G9)."""
    stmt = select(ToolApproval).where(
        ToolApproval.id == approval_id,
        ToolApproval.workspace_id == workspace_id,
    )
    approval = (await db.execute(stmt)).scalar_one_or_none()
    if approval is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aprovação não encontrada.")

    # Idempotência (G10): decisão já registrada não é reaplicada
    if approval.status != "pending":
        return approval

    approval.status = payload.decision
    approval.decision_reason = payload.reason.strip() if payload.reason else None
    approval.decided_at = datetime.now(timezone.utc)

    event_type = "approval_approved" if payload.decision == "approved" else "approval_denied"
    await record_audit_event(
        db,
        workspace_id=workspace_id,
        bot_id=approval.bot_id,
        run_id=approval.run_id,
        event_type=event_type,
        tool_name=approval.tool_name,
        detail=approval.decision_reason or f"Decisão humana: {payload.decision}",
        actor="user",
        commit=False,
    )
    await db.commit()
    await db.refresh(approval)

    # Desbloqueia o loop do agente se estiver aguardando esta aprovação
    coordinator.resolve_approval(approval.bot_id, approval.id, payload.decision)
    return approval


@router.get("/bots/{bot_id}/takeover", response_model=TakeoverStateOut)
async def get_takeover_state(
    bot_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
    coordinator: ExecutionCoordinator = Depends(get_execution_coordinator),
) -> TakeoverStateOut:
    await _get_bot_or_404(db, workspace_id, bot_id)
    snap = coordinator.get_snapshot(bot_id)
    active_run_id = snap["active_run_id"]
    return TakeoverStateOut(
        bot_id=bot_id,
        state=str(snap["state"]),
        active_run_id=uuid.UUID(str(active_run_id)) if active_run_id else None,
        takeover_active=bool(snap["takeover_active"]),
        changed=False,
    )


@router.post("/bots/{bot_id}/takeover/start", response_model=TakeoverStateOut)
async def start_human_takeover(
    bot_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
    coordinator: ExecutionCoordinator = Depends(get_execution_coordinator),
) -> TakeoverStateOut:
    """Ativa o controle humano sobre a tela noVNC (idempotente — G10)."""
    await _get_bot_or_404(db, workspace_id, bot_id)
    try:
        changed, cancelled_ids, new_state = coordinator.start_takeover(bot_id)
    except InvalidStateTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    snap = coordinator.get_snapshot(bot_id)
    active_run_id_str = snap["active_run_id"]
    active_run_id = uuid.UUID(str(active_run_id_str)) if active_run_id_str else None

    if changed:
        if cancelled_ids:
            appr_stmt = select(ToolApproval).where(
                ToolApproval.workspace_id == workspace_id,
                ToolApproval.id.in_(cancelled_ids),
                ToolApproval.status == "pending",
            )
            for appr in (await db.execute(appr_stmt)).scalars().all():
                appr.status = "cancelled_by_takeover"
                appr.decided_at = datetime.now(timezone.utc)

        if active_run_id is not None:
            run_stmt = select(ExecutionRun).where(
                ExecutionRun.id == active_run_id,
                ExecutionRun.workspace_id == workspace_id,
            )
            run = (await db.execute(run_stmt)).scalar_one_or_none()
            if run is not None:
                run.state = ExecutionState.HUMAN_TAKEOVER.value

        await record_audit_event(
            db,
            workspace_id=workspace_id,
            bot_id=bot_id,
            run_id=active_run_id,
            event_type="takeover_started",
            detail="Usuário assumiu o controle da tela noVNC.",
            actor="user",
            commit=False,
        )
        await db.commit()

    return TakeoverStateOut(
        bot_id=bot_id,
        state=new_state.value,
        active_run_id=active_run_id,
        takeover_active=True,
        changed=changed,
    )


@router.post("/bots/{bot_id}/takeover/release", response_model=TakeoverStateOut)
async def release_human_takeover(
    bot_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
    coordinator: ExecutionCoordinator = Depends(get_execution_coordinator),
) -> TakeoverStateOut:
    """Devolve o controle da tela ao bot (idempotente: desfazer só roda se fazer rodou — G10)."""
    await _get_bot_or_404(db, workspace_id, bot_id)
    try:
        changed, new_state = coordinator.release_takeover(bot_id)
    except InvalidStateTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    snap = coordinator.get_snapshot(bot_id)
    active_run_id_str = snap["active_run_id"]
    active_run_id = uuid.UUID(str(active_run_id_str)) if active_run_id_str else None

    if changed:
        if active_run_id is not None:
            run_stmt = select(ExecutionRun).where(
                ExecutionRun.id == active_run_id,
                ExecutionRun.workspace_id == workspace_id,
            )
            run = (await db.execute(run_stmt)).scalar_one_or_none()
            if run is not None:
                run.state = new_state.value

        await record_audit_event(
            db,
            workspace_id=workspace_id,
            bot_id=bot_id,
            run_id=active_run_id,
            event_type="takeover_released",
            detail="Usuário devolveu o controle da tela ao bot.",
            actor="user",
            commit=False,
        )
        await db.commit()

    return TakeoverStateOut(
        bot_id=bot_id,
        state=new_state.value,
        active_run_id=active_run_id,
        takeover_active=False,
        changed=changed,
    )


@router.get("/bots/{bot_id}/audit", response_model=list[AuditLogOut])
async def list_bot_audit_logs(
    bot_id: uuid.UUID,
    limit: int = Query(default=40, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
) -> list[AuditLog]:
    await _get_bot_or_404(db, workspace_id, bot_id)
    stmt = (
        select(AuditLog)
        .where(AuditLog.workspace_id == workspace_id, AuditLog.bot_id == bot_id)
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
    )
    return list((await db.execute(stmt)).scalars().all())
