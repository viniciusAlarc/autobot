from __future__ import annotations

import secrets
import uuid
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_workspace_id
from app.core.config import Settings, get_settings
from app.db.models import Bot, Routine
from app.db.session import get_db
from app.schemas.phase5 import RoutineCreate, RoutineOut, RoutineRunOut, RoutineUpdate
from app.services.cron_utils import compute_next_run, validate_cron_expr
from app.services.execution_state import ExecutionCoordinator, get_execution_coordinator
from app.services.gemini_gateway import ModelGateway, get_model_gateway
from app.services.mcp_client import McpClientProtocol, get_mcp_client
from app.services.routine_runner import execute_routine
from app.services.sandbox_manager import SandboxController, get_sandbox_controller

router = APIRouter(prefix="/api", tags=["routines"])


async def _get_bot_or_404(db: AsyncSession, workspace_id: str, bot_id: uuid.UUID) -> Bot:
    stmt = select(Bot).where(Bot.id == bot_id, Bot.workspace_id == workspace_id)
    bot = (await db.execute(stmt)).scalar_one_or_none()
    if bot is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bot não encontrado.")
    return bot


async def _get_routine_or_404(db: AsyncSession, workspace_id: str, routine_id: uuid.UUID) -> Routine:
    stmt = select(Routine).where(Routine.id == routine_id, Routine.workspace_id == workspace_id)
    routine = (await db.execute(stmt)).scalar_one_or_none()
    if routine is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rotina não encontrada.")
    return routine


def _serialize_routine(routine: Routine, bot_name: str | None) -> RoutineOut:
    return RoutineOut(
        id=routine.id,
        workspace_id=routine.workspace_id,
        bot_id=routine.bot_id,
        bot_name=bot_name,
        name=routine.name,
        trigger_type=routine.trigger_type,
        cron_expr=routine.cron_expr,
        webhook_token=routine.webhook_token,
        prompt=routine.prompt,
        enabled=routine.enabled,
        next_run_at=routine.next_run_at,
        last_run_at=routine.last_run_at,
        last_status=routine.last_status,
        last_error=routine.last_error,
        last_room_id=routine.last_room_id,
        created_at=routine.created_at,
        updated_at=routine.updated_at,
    )


@router.get("/routines", response_model=list[RoutineOut])
async def list_routines(
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
) -> list[RoutineOut]:
    stmt = (
        select(Routine)
        .where(Routine.workspace_id == workspace_id)
        .order_by(Routine.created_at.desc())
    )
    rows = list((await db.execute(stmt)).scalars().all())
    bot_ids = {r.bot_id for r in rows}
    bots_by_id: dict[uuid.UUID, str] = {}
    if bot_ids:
        b_stmt = select(Bot).where(Bot.workspace_id == workspace_id, Bot.id.in_(bot_ids))
        bots_by_id = {b.id: b.name for b in (await db.execute(b_stmt)).scalars().all()}
    return [_serialize_routine(r, bots_by_id.get(r.bot_id)) for r in rows]


@router.post("/routines", response_model=RoutineOut, status_code=status.HTTP_201_CREATED)
async def create_routine(
    payload: RoutineCreate,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
) -> RoutineOut:
    bot = await _get_bot_or_404(db, workspace_id, payload.bot_id)

    cron_expr: str | None = None
    next_run_at = None
    webhook_token: str | None = None

    if payload.trigger_type == "cron":
        if not payload.cron_expr or not payload.cron_expr.strip():
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Informe a expressão cron (ex.: '0 9 * * 1-5').",
            )
        try:
            cron_expr = validate_cron_expr(payload.cron_expr)
            if payload.enabled:
                next_run_at = compute_next_run(cron_expr)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(exc),
            ) from exc
    else:
        webhook_token = secrets.token_urlsafe(24)

    routine = Routine(
        workspace_id=workspace_id,
        bot_id=bot.id,
        name=payload.name.strip(),
        trigger_type=payload.trigger_type,
        cron_expr=cron_expr,
        webhook_token=webhook_token,
        prompt=payload.prompt.strip(),
        enabled=payload.enabled,
        next_run_at=next_run_at,
    )
    db.add(routine)
    await db.commit()
    await db.refresh(routine)
    return _serialize_routine(routine, bot.name)


@router.patch("/routines/{routine_id}", response_model=RoutineOut)
async def update_routine(
    routine_id: uuid.UUID,
    payload: RoutineUpdate,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
) -> RoutineOut:
    routine = await _get_routine_or_404(db, workspace_id, routine_id)
    bot = await _get_bot_or_404(db, workspace_id, routine.bot_id)

    if payload.name is not None:
        routine.name = payload.name.strip()
    if payload.prompt is not None:
        routine.prompt = payload.prompt.strip()
    if payload.enabled is not None:
        routine.enabled = payload.enabled
    if payload.cron_expr is not None and routine.trigger_type == "cron":
        try:
            routine.cron_expr = validate_cron_expr(payload.cron_expr)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(exc),
            ) from exc

    if routine.trigger_type == "cron":
        if routine.enabled and routine.cron_expr:
            routine.next_run_at = compute_next_run(routine.cron_expr)
        else:
            routine.next_run_at = None

    await db.commit()
    await db.refresh(routine)
    return _serialize_routine(routine, bot.name)


@router.delete("/routines/{routine_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_routine(
    routine_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
) -> Response:
    routine = await _get_routine_or_404(db, workspace_id, routine_id)
    await db.delete(routine)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/routines/{routine_id}/run", response_model=RoutineRunOut)
async def run_routine_now(
    routine_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
    settings: Settings = Depends(get_settings),
    gateway: ModelGateway = Depends(get_model_gateway),
    sandbox: SandboxController = Depends(get_sandbox_controller),
    coordinator: ExecutionCoordinator = Depends(get_execution_coordinator),
    mcp_client: McpClientProtocol = Depends(get_mcp_client),
) -> RoutineRunOut:
    """Dispara manualmente uma rotina em thread isolada (Room kind='routine')."""
    routine = await _get_routine_or_404(db, workspace_id, routine_id)
    result = await execute_routine(
        db,
        routine,
        settings=settings,
        gateway=gateway,
        sandbox=sandbox,
        coordinator=coordinator,
        mcp_client=mcp_client,
    )
    return RoutineRunOut(**result)


@router.post("/webhooks/{webhook_token}", response_model=RoutineRunOut)
async def trigger_webhook_routine(
    webhook_token: str,
    payload: dict[str, Any] | None = Body(default=None),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
    gateway: ModelGateway = Depends(get_model_gateway),
    sandbox: SandboxController = Depends(get_sandbox_controller),
    coordinator: ExecutionCoordinator = Depends(get_execution_coordinator),
    mcp_client: McpClientProtocol = Depends(get_mcp_client),
) -> RoutineRunOut:
    """Endpoint público de webhook (autenticado pelo token único) que dispara a rotina em thread isolada."""
    stmt = select(Routine).where(
        Routine.webhook_token == webhook_token,
        Routine.trigger_type == "webhook",
        Routine.enabled.is_(True),
    )
    routine = (await db.execute(stmt)).scalar_one_or_none()
    if routine is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Webhook não encontrado.")

    result = await execute_routine(
        db,
        routine,
        settings=settings,
        gateway=gateway,
        sandbox=sandbox,
        coordinator=coordinator,
        mcp_client=mcp_client,
        trigger_payload=payload,
    )
    return RoutineRunOut(**result)
