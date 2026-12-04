from __future__ import annotations

import asyncio
import inspect
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.models import Bot, ExecutionRun, McpConnector, Message, Room, RoomParticipant, ToolApproval
from app.db.session import get_db
from app.services.cost_guard import (
    BudgetExceededError,
    StepsLimitExceededError,
    check_execution_guard,
    record_usage,
)
from app.services.execution_state import (
    ExecutionCoordinator,
    ExecutionState,
    InvalidStateTransitionError,
    get_execution_coordinator,
)
from app.services.gemini_gateway import ChatTurn, ModelGateway, get_model_gateway
from app.services.mcp_client import (
    McpClientProtocol,
    build_connector_headers,
    get_mcp_client,
    load_bot_mcp_tools,
)
from app.services.memory_service import build_system_instruction, search_memories
from app.services.mentions import find_participant_by_name, resolve_target_bots
from app.services.permissions import (
    evaluate_tool_policy,
    get_effective_tool_policy,
    record_audit_event,
)
from app.services.sandbox_manager import SandboxController, get_sandbox_controller

router = APIRouter(tags=["chat"])

MAX_HISTORY_MESSAGES = 20
APPROVAL_TIMEOUT_SECONDS = 600.0
MAX_DELEGATIONS_PER_TURN = 5


async def _load_group_participants(
    db: AsyncSession,
    workspace_id: str,
    room_id: uuid.UUID,
) -> list[Bot]:
    stmt = (
        select(Bot)
        .join(RoomParticipant, RoomParticipant.bot_id == Bot.id)
        .where(
            RoomParticipant.room_id == room_id,
            RoomParticipant.workspace_id == workspace_id,
            Bot.workspace_id == workspace_id,
        )
        .order_by(RoomParticipant.created_at.asc(), Bot.name.asc())
    )
    return list((await db.execute(stmt)).scalars().all())


async def _load_room_history(
    db: AsyncSession,
    workspace_id: str,
    room_id: uuid.UUID,
    *,
    is_group: bool,
    current_bot_id: uuid.UUID,
    bots_by_id: dict[uuid.UUID, Bot],
) -> list[ChatTurn]:
    history_stmt = (
        select(Message)
        .where(Message.workspace_id == workspace_id, Message.room_id == room_id)
        .order_by(Message.created_at.desc())
        .limit(MAX_HISTORY_MESSAGES)
    )
    recent_rows = list(reversed((await db.execute(history_stmt)).scalars().all()))
    turns: list[ChatTurn] = []
    for msg in recent_rows:
        if msg.role not in {"user", "assistant"}:
            continue
        if not is_group:
            turns.append(ChatTurn(role=msg.role, content=msg.content))
            continue

        if msg.role == "user":
            turns.append(ChatTurn(role="user", content=msg.content))
        elif msg.bot_id == current_bot_id:
            turns.append(ChatTurn(role="assistant", content=msg.content))
        else:
            speaker = bots_by_id.get(msg.bot_id).name if msg.bot_id in bots_by_id else "Outro bot"
            turns.append(ChatTurn(role="user", content=f"[{speaker}]: {msg.content}"))
    return turns


def _build_group_context_hint(
    room: Room,
    bot: Bot,
    participants: list[Bot],
    *,
    allow_delegation: bool,
) -> str:
    others = [p for p in participants if p.id != bot.id]
    team_lines = [
        f"- {p.name} ({p.avatar}): {p.system_prompt[:180].strip()}"
        for p in others
    ]
    team_block = "\n".join(team_lines) if team_lines else "- (nenhum outro bot na sala)"
    lines = [
        "",
        "## Contexto da sala em grupo",
        f"Você está participando da sala '{room.title}' como '{bot.name}'.",
        "Outros bots participantes na sala:",
        team_block,
    ]
    if allow_delegation and others:
        lines.extend(
            [
                "",
                "## Papel de Chief of Staff (Coordenador)",
                "Você é o Chief of Staff desta sala. Quando a tarefa se beneficiar dos especialistas acima, "
                "use a ferramenta `delegate_to_bot(bot_name, task)` para delegar subtarefas objetivas a cada especialista "
                "e depois consolide as entregas em uma resposta final clara e organizada para o usuário. "
                "Para perguntas simples que você mesmo resolve, responda diretamente sem delegar.",
            ]
        )
    return "\n".join(lines)


async def _execute_bot_turn(
    *,
    websocket: WebSocket,
    db: AsyncSession,
    gateway: ModelGateway,
    sandbox: SandboxController,
    coordinator: ExecutionCoordinator,
    settings: Settings,
    mcp_client: McpClientProtocol,
    scoped_workspace: str,
    room: Room,
    bot: Bot,
    prompt_content: str,
    history: list[ChatTurn],
    enable_tools: bool,
    is_group: bool,
    participants: list[Bot],
    allow_delegation: bool = False,
    delegated_by_bot_id: uuid.UUID | None = None,
    save_user_message: bool = False,
) -> str | None:
    """Executa um turno completo de um bot (custo, G10, memória, ferramentas, delegação e persistência)."""
    await db.refresh(bot)

    # 1. Guarda de custos e teto de passos antes de chamar o Gemini
    try:
        await check_execution_guard(
            db,
            settings,
            scoped_workspace,
            bot,
            requested_steps=1,
        )
    except (BudgetExceededError, StepsLimitExceededError) as exc:
        await websocket.send_json(
            {
                "type": "error",
                "code": "budget_exceeded",
                "bot_id": str(bot.id),
                "bot_name": bot.name,
                "detail": f"[{bot.name}] {exc}",
            }
        )
        return None

    # 2. Cria ExecutionRun e valida transição IDLE -> AGENT_ACTIVE (G10)
    run = ExecutionRun(
        workspace_id=scoped_workspace,
        bot_id=bot.id,
        room_id=room.id,
        state=ExecutionState.AGENT_ACTIVE.value,
    )
    try:
        coordinator.start_run(bot.id, run.id)
    except InvalidStateTransitionError:
        await websocket.send_json(
            {
                "type": "error",
                "code": "bot_busy_or_takeover",
                "bot_id": str(bot.id),
                "bot_name": bot.name,
                "detail": (
                    f"O bot '{bot.name}' está em controle humano ou já executando outra tarefa. "
                    "Clique em 'Devolver ao bot' antes de enviar nova mensagem."
                ),
            }
        )
        return None

    db.add(run)
    await db.commit()
    await db.refresh(run)

    if save_user_message:
        user_msg = Message(
            workspace_id=scoped_workspace,
            room_id=room.id,
            bot_id=bot.id,
            role="user",
            content=prompt_content,
        )
        db.add(user_msg)
        await db.commit()
        await db.refresh(user_msg)
        await websocket.send_json(
            {
                "type": "user_message",
                "message": {
                    "id": str(user_msg.id),
                    "room_id": str(user_msg.room_id),
                    "role": user_msg.role,
                    "content": user_msg.content,
                    "created_at": user_msg.created_at.isoformat(),
                },
            }
        )

    await websocket.send_json(
        {
            "type": "bot_turn_start",
            "run_id": str(run.id),
            "bot_id": str(bot.id),
            "bot_name": bot.name,
            "bot_avatar": bot.avatar,
            "delegated_by_bot_id": str(delegated_by_bot_id) if delegated_by_bot_id else None,
        }
    )
    await websocket.send_json(
        {
            "type": "run_state",
            "run_id": str(run.id),
            "bot_id": str(bot.id),
            "state": ExecutionState.AGENT_ACTIVE.value,
        }
    )

    # 3. Recupera memórias semânticas relevantes e monta system instruction
    relevant_memories = await search_memories(
        db,
        gateway=gateway,
        workspace_id=scoped_workspace,
        bot_id=bot.id,
        query=prompt_content,
        limit=5,
    )
    system_instruction = build_system_instruction(bot, relevant_memories)
    if is_group:
        system_instruction += _build_group_context_hint(
            room,
            bot,
            participants,
            allow_delegation=allow_delegation,
        )

    chunks: list[str] = []
    input_tokens = 0
    output_tokens = 0
    steps_used = 1
    interaction_id: str | None = None if is_group else room.last_interaction_id
    delegations_used = 0
    bots_by_id = {p.id: p for p in participants}
    mcp_tools = await load_bot_mcp_tools(db, scoped_workspace, bot.id)
    mcp_by_name = {t.qualified_name: t for t in mcp_tools}

    async def _invoke_tool(name: str, args: dict[str, object]) -> dict[str, object]:
        if name in mcp_by_name:
            tool_ref = mcp_by_name[name]
            conn_stmt = select(McpConnector).where(
                McpConnector.id == tool_ref.connector_id,
                McpConnector.workspace_id == scoped_workspace,
            )
            connector = (await db.execute(conn_stmt)).scalar_one_or_none()
            if connector is None or not connector.enabled:
                return {"ok": False, "error": f"Conector MCP '{tool_ref.connector_name}' indisponível."}
            headers = await build_connector_headers(db, settings, scoped_workspace, connector)
            return await mcp_client.call_tool(connector.endpoint_url, headers, tool_ref.raw_name, dict(args))
        return await sandbox.exec_tool(bot.id, name, dict(args))

    async def _exec_tool(name: str, args: dict[str, object]) -> dict[str, object]:
        nonlocal delegations_used

        # Ferramenta especial de delegação do Chief of Staff (profundidade máxima = 1)
        if name == "delegate_to_bot":
            if not allow_delegation:
                return {
                    "ok": False,
                    "error": "Delegação recursiva não permitida (profundidade máxima = 1).",
                }
            if delegations_used >= MAX_DELEGATIONS_PER_TURN:
                return {
                    "ok": False,
                    "error": f"Limite de {MAX_DELEGATIONS_PER_TURN} delegações neste turno atingido.",
                }

            target_name = str(args.get("bot_name", "")).strip()
            task = str(args.get("task", "")).strip()
            if not target_name or not task:
                return {"ok": False, "error": "Informe 'bot_name' e 'task' para delegar."}

            other_participants = [p for p in participants if p.id != bot.id]
            target_bot = find_participant_by_name(target_name, other_participants)
            if target_bot is None:
                available = ", ".join(p.name for p in other_participants) or "(nenhum)"
                return {
                    "ok": False,
                    "error": f"Bot '{target_name}' não encontrado nesta sala. Disponíveis: {available}.",
                }

            delegations_used += 1
            await record_audit_event(
                db,
                workspace_id=scoped_workspace,
                bot_id=bot.id,
                run_id=run.id,
                event_type="bot_delegated",
                tool_name="delegate_to_bot",
                detail=f"Delegou subtarefa para {target_bot.name}: {task[:180]}",
                actor="bot",
            )

            delegate_history = await _load_room_history(
                db,
                scoped_workspace,
                room.id,
                is_group=True,
                current_bot_id=target_bot.id,
                bots_by_id=bots_by_id,
            )
            delegate_prompt = (
                f"[Tarefa delegada pelo Chief of Staff {bot.name}]: {task}"
            )
            delegate_reply = await _execute_bot_turn(
                websocket=websocket,
                db=db,
                gateway=gateway,
                sandbox=sandbox,
                coordinator=coordinator,
                settings=settings,
                mcp_client=mcp_client,
                scoped_workspace=scoped_workspace,
                room=room,
                bot=target_bot,
                prompt_content=delegate_prompt,
                history=delegate_history,
                enable_tools=enable_tools,
                is_group=True,
                participants=participants,
                allow_delegation=False,  # Trava anti-loop (profundidade máxima = 1)
                delegated_by_bot_id=bot.id,
            )
            if delegate_reply is None:
                return {
                    "ok": False,
                    "error": f"O bot '{target_bot.name}' não conseguiu concluir a subtarefa.",
                }
            return {
                "ok": True,
                "delegated_bot": target_bot.name,
                "response": delegate_reply,
            }

        # Se o usuário assumiu o controle (HUMAN_TAKEOVER), aguarda devolução
        if await coordinator.wait_if_takeover(bot.id):
            await websocket.send_json(
                {
                    "type": "run_state",
                    "run_id": str(run.id),
                    "bot_id": str(bot.id),
                    "state": ExecutionState.AGENT_ACTIVE.value,
                }
            )
            return {
                "ok": True,
                "human_takeover": True,
                "detail": (
                    "O usuário assumiu a tela, realizou a intervenção manualmente e devolveu o controle. "
                    "Capture um screenshot para ver o estado atual antes de continuar."
                ),
            }

        policy = await get_effective_tool_policy(db, scoped_workspace, bot.id, name)
        verdict = evaluate_tool_policy(policy, name)

        if verdict == "block":
            await record_audit_event(
                db,
                workspace_id=scoped_workspace,
                bot_id=bot.id,
                run_id=run.id,
                event_type="tool_blocked",
                tool_name=name,
                detail=f"Chamada bloqueada pela política ({policy.value}).",
                actor="system",
            )
            return {
                "ok": False,
                "blocked": True,
                "error": f"Ferramenta '{name}' bloqueada pela política de permissões deste bot.",
            }

        if verdict == "allow":
            await record_audit_event(
                db,
                workspace_id=scoped_workspace,
                bot_id=bot.id,
                run_id=run.id,
                event_type="tool_allowed",
                tool_name=name,
                detail=f"Executada automaticamente ({policy.value}).",
                actor="bot",
            )
            return await _invoke_tool(name, dict(args))

        # verdict == "ask_approval": pausa em WAITING_APPROVAL até decisão no chat
        approval = ToolApproval(
            workspace_id=scoped_workspace,
            run_id=run.id,
            bot_id=bot.id,
            room_id=room.id,
            tool_name=name,
            tool_args=dict(args),
            status="pending",
            executed=False,
        )
        db.add(approval)
        run.state = ExecutionState.WAITING_APPROVAL.value
        await record_audit_event(
            db,
            workspace_id=scoped_workspace,
            bot_id=bot.id,
            run_id=run.id,
            event_type="approval_requested",
            tool_name=name,
            detail=f"Aguardando aprovação humana ({policy.value}).",
            actor="bot",
            commit=False,
        )
        await db.commit()
        await db.refresh(approval)

        future = coordinator.register_approval(bot.id, approval.id)
        await websocket.send_json(
            {
                "type": "run_state",
                "run_id": str(run.id),
                "bot_id": str(bot.id),
                "state": ExecutionState.WAITING_APPROVAL.value,
            }
        )
        await websocket.send_json(
            {
                "type": "approval_request",
                "approval": {
                    "id": str(approval.id),
                    "run_id": str(approval.run_id),
                    "bot_id": str(approval.bot_id),
                    "bot_name": bot.name,
                    "room_id": str(approval.room_id) if approval.room_id else None,
                    "tool_name": approval.tool_name,
                    "tool_args": approval.tool_args,
                    "status": approval.status,
                    "created_at": approval.created_at.isoformat(),
                },
            }
        )

        try:
            decision = await asyncio.wait_for(future, timeout=APPROVAL_TIMEOUT_SECONDS)
        except TimeoutError:
            approval.status = "expired"
            approval.decided_at = datetime.now(timezone.utc)
            run.state = ExecutionState.FAILED.value
            run.error_detail = "Tempo limite de aprovação excedido."
            await db.commit()
            await websocket.send_json(
                {
                    "type": "approval_resolved",
                    "approval_id": str(approval.id),
                    "status": "expired",
                }
            )
            raise RuntimeError("Tempo limite de aprovação humana excedido (10 min).")

        await websocket.send_json(
            {
                "type": "approval_resolved",
                "approval_id": str(approval.id),
                "status": decision,
            }
        )

        if decision == "cancelled_by_takeover":
            await websocket.send_json(
                {
                    "type": "run_state",
                    "run_id": str(run.id),
                    "bot_id": str(bot.id),
                    "state": ExecutionState.HUMAN_TAKEOVER.value,
                }
            )
            await coordinator.wait_if_takeover(bot.id)
            await websocket.send_json(
                {
                    "type": "run_state",
                    "run_id": str(run.id),
                    "bot_id": str(bot.id),
                    "state": ExecutionState.AGENT_ACTIVE.value,
                }
            )
            return {
                "ok": True,
                "human_takeover": True,
                "detail": (
                    "O usuário assumiu a tela durante o pedido de aprovação e concluiu a intervenção. "
                    "Capture um screenshot para ver o estado atual antes de continuar."
                ),
            }

        coordinator.transition(bot.id, ExecutionState.AGENT_ACTIVE)
        run.state = ExecutionState.AGENT_ACTIVE.value
        await db.commit()
        await websocket.send_json(
            {
                "type": "run_state",
                "run_id": str(run.id),
                "bot_id": str(bot.id),
                "state": ExecutionState.AGENT_ACTIVE.value,
            }
        )

        if decision != "approved":
            return {
                "ok": False,
                "denied": True,
                "error": "O usuário negou a execução desta ferramenta.",
            }

        # Idempotência (G10): garante execução única mesmo se houver concorrência
        await db.refresh(approval)
        if approval.executed:
            return {"ok": True, "already_executed": True}
        approval.executed = True
        await db.commit()

        return await sandbox.exec_tool(bot.id, name, dict(args))

    try:
        use_agent_turn = (enable_tools or allow_delegation) and hasattr(gateway, "run_agent_turn")
        if use_agent_turn:
            run_kwargs: dict[str, object] = {
                "model": bot.default_model,
                "system_instruction": system_instruction,
                "history": history,
                "user_message": prompt_content,
                "tool_executor": _exec_tool,
                "max_steps": bot.max_steps,
                "previous_interaction_id": interaction_id,
            }
            sig = inspect.signature(gateway.run_agent_turn)
            if "allow_delegation" in sig.parameters:
                run_kwargs["allow_delegation"] = allow_delegation
            if "mcp_tools" in sig.parameters:
                run_kwargs["mcp_tools"] = mcp_tools
            event_stream = gateway.run_agent_turn(**run_kwargs)
        else:
            event_stream = gateway.stream_chat(
                model=bot.default_model,
                system_instruction=system_instruction,
                history=history,
                user_message=prompt_content,
                previous_interaction_id=interaction_id,
            )

        async for event in event_stream:
            if event.tool_call:
                await websocket.send_json(
                    {
                        "type": "tool_call",
                        "bot_id": str(bot.id),
                        "bot_name": bot.name,
                        **event.tool_call,
                    }
                )
            if event.tool_result:
                await websocket.send_json(
                    {
                        "type": "tool_result",
                        "bot_id": str(bot.id),
                        "bot_name": bot.name,
                        **event.tool_result,
                    }
                )
            if event.delta:
                chunks.append(event.delta)
                chunk_payload: dict[str, object] = {"type": "chunk", "delta": event.delta}
                if is_group:
                    chunk_payload.update(
                        {
                            "bot_id": str(bot.id),
                            "bot_name": bot.name,
                            "bot_avatar": bot.avatar,
                        }
                    )
                await websocket.send_json(chunk_payload)
            if event.done:
                input_tokens = event.input_tokens
                output_tokens = event.output_tokens
                steps_used = getattr(event, "steps", 1)
                interaction_id = event.interaction_id
    except Exception as exc:
        try:
            coordinator.transition(bot.id, ExecutionState.FAILED)
        except InvalidStateTransitionError:
            coordinator.reset_bot(bot.id)
        run.state = ExecutionState.FAILED.value
        run.error_detail = f"{type(exc).__name__}: {exc}"
        await db.commit()
        await websocket.send_json(
            {
                "type": "run_state",
                "run_id": str(run.id),
                "bot_id": str(bot.id),
                "state": ExecutionState.FAILED.value,
            }
        )
        await websocket.send_json(
            {
                "type": "error",
                "code": "model_error",
                "bot_id": str(bot.id),
                "bot_name": bot.name,
                "detail": f"Falha ao consultar o Gemini ({bot.name}): {type(exc).__name__}: {exc}",
            }
        )
        return None

    full_reply = "".join(chunks).strip() or "(sem resposta do modelo)"

    # 4. Finaliza ExecutionRun (COMPLETED), registra custo e persiste resposta
    try:
        coordinator.transition(bot.id, ExecutionState.COMPLETED)
    except InvalidStateTransitionError:
        coordinator.reset_bot(bot.id)
    run.state = ExecutionState.COMPLETED.value

    usage_log = await record_usage(
        db,
        workspace_id=scoped_workspace,
        bot_id=bot.id,
        room_id=room.id,
        model=bot.default_model,
        operation="chat",
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        steps=steps_used,
    )
    assistant_msg = Message(
        workspace_id=scoped_workspace,
        room_id=room.id,
        bot_id=bot.id,
        delegated_by_bot_id=delegated_by_bot_id,
        role="assistant",
        content=full_reply,
        model=bot.default_model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=usage_log.cost_usd,
        interaction_id=interaction_id,
    )
    db.add(assistant_msg)
    if not is_group:
        room.last_interaction_id = interaction_id
    await db.commit()
    await db.refresh(assistant_msg)

    await websocket.send_json(
        {
            "type": "run_state",
            "run_id": str(run.id),
            "bot_id": str(bot.id),
            "state": ExecutionState.COMPLETED.value,
        }
    )
    await websocket.send_json(
        {
            "type": "done",
            "message": {
                "id": str(assistant_msg.id),
                "room_id": str(assistant_msg.room_id),
                "bot_id": str(bot.id),
                "bot_name": bot.name,
                "bot_avatar": bot.avatar,
                "delegated_by_bot_id": str(delegated_by_bot_id) if delegated_by_bot_id else None,
                "role": assistant_msg.role,
                "content": assistant_msg.content,
                "model": assistant_msg.model,
                "input_tokens": assistant_msg.input_tokens,
                "output_tokens": assistant_msg.output_tokens,
                "cost_usd": assistant_msg.cost_usd,
                "created_at": assistant_msg.created_at.isoformat(),
            },
            "usage": {
                "input_tokens": usage_log.input_tokens,
                "output_tokens": usage_log.output_tokens,
                "cost_usd": usage_log.cost_usd,
            },
        }
    )
    return full_reply


@router.websocket("/api/ws/rooms/{room_id}")
async def room_chat_ws(
    websocket: WebSocket,
    room_id: uuid.UUID,
    workspace_id: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    gateway: ModelGateway = Depends(get_model_gateway),
    sandbox: SandboxController = Depends(get_sandbox_controller),
    coordinator: ExecutionCoordinator = Depends(get_execution_coordinator),
    mcp_client: McpClientProtocol = Depends(get_mcp_client),
    settings: Settings = Depends(get_settings),
) -> None:
    """Canal WebSocket de chat: suporta sala direta (1 bot) e sala em grupo (@menção + Chief of Staff)."""
    scoped_workspace = (
        workspace_id.strip()[:64]
        if workspace_id and workspace_id.strip()
        else settings.default_workspace_id
    )

    # G9: resolve sala já filtrada pelo workspace antes de aceitar tráfego
    room_stmt = select(Room).where(Room.id == room_id, Room.workspace_id == scoped_workspace)
    room = (await db.execute(room_stmt)).scalar_one_or_none()
    if room is None:
        await websocket.close(code=4404, reason="Conversa não encontrada.")
        return

    is_group = room.kind == "group"
    direct_bot: Bot | None = None
    active_bot_ids: list[uuid.UUID] = []

    if not is_group:
        if room.bot_id is None:
            await websocket.close(code=4404, reason="Conversa não encontrada.")
            return
        bot_stmt = select(Bot).where(Bot.id == room.bot_id, Bot.workspace_id == scoped_workspace)
        direct_bot = (await db.execute(bot_stmt)).scalar_one_or_none()
        if direct_bot is None:
            await websocket.close(code=4404, reason="Bot não encontrado.")
            return
        active_bot_ids = [direct_bot.id]

    await websocket.accept()

    try:
        while True:
            payload = await websocket.receive_json()
            if not isinstance(payload, dict) or payload.get("type") != "message":
                await websocket.send_json(
                    {
                        "type": "error",
                        "code": "invalid_payload",
                        "detail": 'Envie {"type": "message", "content": "..."}.',
                    }
                )
                continue

            content = str(payload.get("content", "")).strip()
            if not content:
                await websocket.send_json(
                    {
                        "type": "error",
                        "code": "empty_message",
                        "detail": "A mensagem não pode estar vazia.",
                    }
                )
                continue

            enable_tools = bool(payload.get("enable_tools", True))

            if not is_group and direct_bot is not None:
                # Carrega histórico ANTES de persistir a mensagem atual
                history = await _load_room_history(
                    db,
                    scoped_workspace,
                    room.id,
                    is_group=False,
                    current_bot_id=direct_bot.id,
                    bots_by_id={direct_bot.id: direct_bot},
                )

                await _execute_bot_turn(
                    websocket=websocket,
                    db=db,
                    gateway=gateway,
                    sandbox=sandbox,
                    coordinator=coordinator,
                    settings=settings,
                    mcp_client=mcp_client,
                    scoped_workspace=scoped_workspace,
                    room=room,
                    bot=direct_bot,
                    prompt_content=content,
                    history=history,
                    enable_tools=enable_tools,
                    is_group=False,
                    participants=[direct_bot],
                    allow_delegation=False,
                    save_user_message=True,
                )
                continue

            # --- Fluxo de sala em grupo (multi-bot) ---
            await db.refresh(room)
            participants = await _load_group_participants(db, scoped_workspace, room.id)
            active_bot_ids = [p.id for p in participants]
            if not participants:
                await websocket.send_json(
                    {
                        "type": "error",
                        "code": "no_participants",
                        "detail": "Esta sala não possui bots participantes. Edite a sala para adicionar bots.",
                    }
                )
                continue

            coordinator_bot = next(
                (p for p in participants if p.id == room.coordinator_bot_id),
                None,
            )
            target_bots, routing_mode = resolve_target_bots(content, participants, coordinator_bot)

            if routing_mode == "no_target":
                names = ", ".join(f"@{p.name}" for p in participants)
                await websocket.send_json(
                    {
                        "type": "error",
                        "code": "no_mention",
                        "detail": (
                            f"Nenhum bot mencionado e a sala não tem Chief of Staff. "
                            f"Use @menção ({names} ou @todos) ou defina um coordenador na sala."
                        ),
                    }
                )
                continue

            # Persiste a mensagem do usuário uma única vez
            user_msg = Message(
                workspace_id=scoped_workspace,
                room_id=room.id,
                bot_id=None,
                role="user",
                content=content,
            )
            db.add(user_msg)
            await db.commit()
            await db.refresh(user_msg)

            await websocket.send_json(
                {
                    "type": "user_message",
                    "message": {
                        "id": str(user_msg.id),
                        "room_id": str(user_msg.room_id),
                        "role": user_msg.role,
                        "content": user_msg.content,
                        "created_at": user_msg.created_at.isoformat(),
                    },
                }
            )

            bots_by_id = {p.id: p for p in participants}
            for target_bot in target_bots:
                # Carrega histórico atualizado (excluindo a mensagem atual do usuário, que vai como user_message)
                full_history = await _load_room_history(
                    db,
                    scoped_workspace,
                    room.id,
                    is_group=True,
                    current_bot_id=target_bot.id,
                    bots_by_id=bots_by_id,
                )
                # Remove o último turno se for exatamente a mensagem recém-salva do usuário (evita duplicar no prompt)
                if full_history and full_history[-1].role == "user" and full_history[-1].content == content:
                    history_before = full_history[:-1]
                else:
                    history_before = full_history

                is_chief = (
                    room.coordinator_bot_id == target_bot.id
                    and len(participants) > 1
                )
                await _execute_bot_turn(
                    websocket=websocket,
                    db=db,
                    gateway=gateway,
                    sandbox=sandbox,
                    coordinator=coordinator,
                    settings=settings,
                    mcp_client=mcp_client,
                    scoped_workspace=scoped_workspace,
                    room=room,
                    bot=target_bot,
                    prompt_content=content,
                    history=history_before,
                    enable_tools=enable_tools,
                    is_group=True,
                    participants=participants,
                    allow_delegation=is_chief,
                )

            await websocket.send_json({"type": "turn_complete"})
    except WebSocketDisconnect:
        for bid in active_bot_ids:
            snap = coordinator.get_snapshot(bid)
            if snap["state"] in (ExecutionState.AGENT_ACTIVE.value, ExecutionState.WAITING_APPROVAL.value):
                coordinator.reset_bot(bid)
        return
