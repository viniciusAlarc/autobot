from __future__ import annotations

import asyncio
import inspect
import json
import logging
from datetime import datetime, timezone
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.models import Bot, ExecutionRun, McpConnector, Message, Room, Routine
from app.db.session import AsyncSessionLocal
from app.services.cost_guard import (
    BudgetExceededError,
    StepsLimitExceededError,
    check_execution_guard,
    record_usage,
)
from app.services.cron_utils import compute_next_run
from app.services.execution_state import (
    ExecutionCoordinator,
    ExecutionState,
    InvalidStateTransitionError,
    get_execution_coordinator,
)
from app.services.gemini_gateway import ModelGateway, get_model_gateway
from app.services.mcp_client import (
    McpClientProtocol,
    build_connector_headers,
    get_mcp_client,
    load_bot_mcp_tools,
)
from app.services.memory_service import build_system_instruction, search_memories
from app.services.permissions import (
    evaluate_tool_policy,
    get_effective_tool_policy,
    record_audit_event,
)
from app.services.sandbox_manager import SandboxController, get_sandbox_controller

logger = logging.getLogger(__name__)


async def execute_routine(
    db: AsyncSession,
    routine: Routine,
    *,
    settings: Settings,
    gateway: ModelGateway,
    sandbox: SandboxController,
    coordinator: ExecutionCoordinator,
    mcp_client: McpClientProtocol,
    trigger_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Executa uma rotina (cron ou webhook) em thread isolada (Room kind='routine').
    Em modo headless, ferramentas configuradas como ask_approval são bloqueadas com auditoria.
    """
    bot_stmt = select(Bot).where(Bot.id == routine.bot_id, Bot.workspace_id == routine.workspace_id)
    bot = (await db.execute(bot_stmt)).scalar_one_or_none()
    if bot is None:
        routine.last_run_at = datetime.now(timezone.utc)
        routine.last_status = "error"
        routine.last_error = "Bot associado à rotina não encontrado."
        await db.commit()
        return {"routine_id": routine.id, "room_id": None, "status": "error", "error": routine.last_error}

    now = datetime.now(timezone.utc)
    room = Room(
        workspace_id=routine.workspace_id,
        bot_id=bot.id,
        title=f"Rotina: {routine.name} ({now.strftime('%d/%m %H:%M')})",
        kind="routine",
    )
    db.add(room)
    await db.flush()

    full_prompt = routine.prompt
    if trigger_payload:
        snippet = json.dumps(trigger_payload, ensure_ascii=False)[:2000]
        full_prompt = f"{routine.prompt}\n\n[Payload do webhook]:\n{snippet}"

    user_msg = Message(
        workspace_id=routine.workspace_id,
        room_id=room.id,
        bot_id=bot.id,
        role="user",
        content=full_prompt,
    )
    db.add(user_msg)
    routine.last_run_at = now
    routine.last_room_id = room.id
    routine.last_status = "running"
    routine.last_error = None
    if routine.trigger_type == "cron" and routine.cron_expr and routine.enabled:
        try:
            routine.next_run_at = compute_next_run(routine.cron_expr, after=now)
        except ValueError:
            routine.next_run_at = None
    await db.commit()
    await db.refresh(room)

    # 1. Guarda de custos
    try:
        await check_execution_guard(db, settings, routine.workspace_id, bot, requested_steps=1)
    except (BudgetExceededError, StepsLimitExceededError) as exc:
        routine.last_status = "error"
        routine.last_error = str(exc)
        await db.commit()
        return {"routine_id": routine.id, "room_id": room.id, "status": "error", "error": str(exc)}

    # 2. Máquina de estados G10
    run = ExecutionRun(
        workspace_id=routine.workspace_id,
        bot_id=bot.id,
        room_id=room.id,
        state=ExecutionState.AGENT_ACTIVE.value,
    )
    try:
        coordinator.start_run(bot.id, run.id)
    except InvalidStateTransitionError as exc:
        routine.last_status = "error"
        routine.last_error = f"Bot ocupado ou em controle humano: {exc}"
        await db.commit()
        return {
            "routine_id": routine.id,
            "room_id": room.id,
            "status": "error",
            "error": routine.last_error,
        }

    db.add(run)
    await db.commit()
    await db.refresh(run)

    # 3. Memória e ferramentas MCP vinculadas ao bot
    relevant_memories = await search_memories(
        db,
        gateway=gateway,
        workspace_id=routine.workspace_id,
        bot_id=bot.id,
        query=full_prompt,
        limit=5,
    )
    system_instruction = build_system_instruction(bot, relevant_memories)
    mcp_tools = await load_bot_mcp_tools(db, routine.workspace_id, bot.id)
    mcp_by_name = {t.qualified_name: t for t in mcp_tools}

    async def _exec_headless_tool(name: str, args: dict[str, object]) -> dict[str, object]:
        policy = await get_effective_tool_policy(db, routine.workspace_id, bot.id, name)
        verdict = evaluate_tool_policy(policy, name)

        if verdict == "block":
            await record_audit_event(
                db,
                workspace_id=routine.workspace_id,
                bot_id=bot.id,
                run_id=run.id,
                event_type="tool_blocked",
                tool_name=name,
                detail=f"Bloqueada em rotina ({policy.value}).",
                actor="routine",
            )
            return {"ok": False, "blocked": True, "error": f"Ferramenta '{name}' bloqueada."}

        if verdict == "ask_approval":
            # Decisão 2 da Fase 5: em execução automática headless, não trava esperando humano
            await record_audit_event(
                db,
                workspace_id=routine.workspace_id,
                bot_id=bot.id,
                run_id=run.id,
                event_type="approval_skipped_headless",
                tool_name=name,
                detail="Ferramenta requer aprovação humana; bloqueada automaticamente em rotina.",
                actor="routine",
            )
            return {
                "ok": False,
                "blocked": True,
                "error": (
                    f"Ferramenta '{name}' exige aprovação humana e não pode rodar automaticamente "
                    "em uma rotina. Altere a política para 'Sempre permitir' se confiar nessa ação."
                ),
            }

        await record_audit_event(
            db,
            workspace_id=routine.workspace_id,
            bot_id=bot.id,
            run_id=run.id,
            event_type="tool_allowed",
            tool_name=name,
            detail=f"Executada em rotina ({policy.value}).",
            actor="routine",
        )

        if name in mcp_by_name:
            tool_ref = mcp_by_name[name]
            conn_stmt = select(McpConnector).where(
                McpConnector.id == tool_ref.connector_id,
                McpConnector.workspace_id == routine.workspace_id,
            )
            connector = (await db.execute(conn_stmt)).scalar_one_or_none()
            if connector is None or not connector.enabled:
                return {"ok": False, "error": f"Conector MCP '{tool_ref.connector_name}' indisponível."}
            headers = await build_connector_headers(db, settings, routine.workspace_id, connector)
            return await mcp_client.call_tool(connector.endpoint_url, headers, tool_ref.raw_name, dict(args))

        return await sandbox.exec_tool(bot.id, name, dict(args))

    chunks: list[str] = []
    input_tokens = 0
    output_tokens = 0
    steps_used = 1

    try:
        if hasattr(gateway, "run_agent_turn"):
            kwargs: dict[str, Any] = {
                "model": bot.default_model,
                "system_instruction": system_instruction,
                "history": [],
                "user_message": full_prompt,
                "tool_executor": _exec_headless_tool,
                "max_steps": bot.max_steps,
            }
            sig = inspect.signature(gateway.run_agent_turn)
            if "mcp_tools" in sig.parameters:
                kwargs["mcp_tools"] = mcp_tools
            stream = gateway.run_agent_turn(**kwargs)
        else:
            stream = gateway.stream_chat(
                model=bot.default_model,
                system_instruction=system_instruction,
                history=[],
                user_message=full_prompt,
            )

        async for event in stream:
            if event.delta:
                chunks.append(event.delta)
            if event.done:
                input_tokens = event.input_tokens
                output_tokens = event.output_tokens
                steps_used = getattr(event, "steps", 1)
    except Exception as exc:
        try:
            coordinator.transition(bot.id, ExecutionState.FAILED)
        except InvalidStateTransitionError:
            coordinator.reset_bot(bot.id)
        run.state = ExecutionState.FAILED.value
        run.error_detail = f"{type(exc).__name__}: {exc}"
        routine.last_status = "error"
        routine.last_error = run.error_detail
        await db.commit()
        return {
            "routine_id": routine.id,
            "room_id": room.id,
            "status": "error",
            "error": routine.last_error,
        }

    reply = "".join(chunks).strip() or "(sem resposta do modelo)"
    try:
        coordinator.transition(bot.id, ExecutionState.COMPLETED)
    except InvalidStateTransitionError:
        coordinator.reset_bot(bot.id)
    run.state = ExecutionState.COMPLETED.value

    usage_log = await record_usage(
        db,
        workspace_id=routine.workspace_id,
        bot_id=bot.id,
        room_id=room.id,
        model=bot.default_model,
        operation="routine",
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        steps=steps_used,
    )
    assistant_msg = Message(
        workspace_id=routine.workspace_id,
        room_id=room.id,
        bot_id=bot.id,
        role="assistant",
        content=reply,
        model=bot.default_model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=usage_log.cost_usd,
    )
    db.add(assistant_msg)
    routine.last_status = "ok"
    routine.last_error = None
    await db.commit()

    return {
        "routine_id": routine.id,
        "room_id": room.id,
        "status": "ok",
        "reply": reply,
    }


async def run_due_routines_once() -> int:
    """Verifica e executa rotinas cron vencidas com trava no Redis para evitar duplicidade."""
    settings = get_settings()
    redis_client: Redis | None = None
    try:
        redis_client = Redis.from_url(settings.redis_url, decode_responses=True)
        acquired = await redis_client.set("autobot:routine_scheduler_lock", "1", nx=True, ex=25)
        if not acquired:
            return 0
    except Exception:
        # Se o Redis estiver momentaneamente indisponível, segue sem travar o loop
        pass

    executed = 0
    try:
        now = datetime.now(timezone.utc)
        async with AsyncSessionLocal() as db:
            stmt = (
                select(Routine)
                .where(
                    Routine.enabled.is_(True),
                    Routine.trigger_type == "cron",
                    Routine.next_run_at.is_not(None),
                    Routine.next_run_at <= now,
                )
                .order_by(Routine.next_run_at.asc())
                .limit(10)
            )
            due_routines = list((await db.execute(stmt)).scalars().all())
            for routine in due_routines:
                await execute_routine(
                    db,
                    routine,
                    settings=settings,
                    gateway=get_model_gateway(),
                    sandbox=get_sandbox_controller(),
                    coordinator=get_execution_coordinator(),
                    mcp_client=get_mcp_client(),
                )
                executed += 1
    finally:
        if redis_client is not None:
            try:
                await redis_client.aclose()
            except Exception:
                pass
    return executed


async def routine_scheduler_loop(stop_event: asyncio.Event) -> None:
    """Loop assíncrono em background no lifespan do FastAPI para disparar rotinas cron."""
    settings = get_settings()
    interval = max(5, settings.routine_poll_interval_seconds)
    while not stop_event.is_set():
        try:
            await run_due_routines_once()
        except Exception as exc:
            logger.warning("Erro no scheduler de rotinas: %s", exc)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval)
        except TimeoutError:
            continue
