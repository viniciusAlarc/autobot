from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_workspace_id
from app.core.config import Settings, get_settings
from app.db.models import Bot, Memory, Message, Room
from app.db.session import get_db
from app.schemas.phase1 import (
    BotCreate,
    BotOut,
    BotUpdate,
    MemoryCreate,
    MemoryOut,
    MessageOut,
    RoomCreate,
    RoomOut,
)
from app.services.gemini_gateway import ModelGateway, get_model_gateway
from app.services.memory_service import create_memory, search_memories

router = APIRouter(prefix="/api", tags=["bots"])


async def _get_bot_or_404(
    db: AsyncSession,
    workspace_id: str,
    bot_id: uuid.UUID,
) -> Bot:
    """Resolve o bot já filtrando pelo workspace_id (G9: outro escopo sempre 404)."""
    stmt = select(Bot).where(Bot.id == bot_id, Bot.workspace_id == workspace_id)
    bot = (await db.execute(stmt)).scalar_one_or_none()
    if bot is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bot não encontrado.")
    return bot


async def _get_room_or_404(
    db: AsyncSession,
    workspace_id: str,
    room_id: uuid.UUID,
) -> Room:
    """Resolve a sala já filtrando pelo workspace_id (G9: outro escopo sempre 404)."""
    stmt = select(Room).where(Room.id == room_id, Room.workspace_id == workspace_id)
    room = (await db.execute(stmt)).scalar_one_or_none()
    if room is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversa não encontrada.")
    return room


@router.get("/bots", response_model=list[BotOut])
async def list_bots(
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
) -> list[Bot]:
    stmt = select(Bot).where(Bot.workspace_id == workspace_id).order_by(Bot.created_at.asc())
    return list((await db.execute(stmt)).scalars().all())


@router.post("/bots", response_model=BotOut, status_code=status.HTTP_201_CREATED)
async def create_bot(
    payload: BotCreate,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
) -> Bot:
    bot = Bot(
        workspace_id=workspace_id,
        name=payload.name.strip(),
        avatar=payload.avatar.strip(),
        system_prompt=payload.system_prompt,
        default_model=payload.default_model.strip(),
        daily_budget_usd=payload.daily_budget_usd,
        max_steps=payload.max_steps,
        user_memory=payload.user_memory,
        bot_memory=payload.bot_memory,
    )
    db.add(bot)
    await db.flush()

    # Cria uma sala inicial pronta para conversa imediata
    default_room = Room(
        workspace_id=workspace_id,
        bot_id=bot.id,
        title="Conversa principal",
        kind="direct",
    )
    db.add(default_room)
    await db.commit()
    await db.refresh(bot)
    return bot


@router.get("/bots/{bot_id}", response_model=BotOut)
async def get_bot(
    bot_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
) -> Bot:
    return await _get_bot_or_404(db, workspace_id, bot_id)


@router.patch("/bots/{bot_id}", response_model=BotOut)
async def update_bot(
    bot_id: uuid.UUID,
    payload: BotUpdate,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
) -> Bot:
    bot = await _get_bot_or_404(db, workspace_id, bot_id)
    updates = payload.model_dump(exclude_unset=True)
    for field, value in updates.items():
        if isinstance(value, str) and field in {"name", "avatar", "default_model"}:
            value = value.strip()
        setattr(bot, field, value)
    await db.commit()
    await db.refresh(bot)
    return bot


@router.delete("/bots/{bot_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_bot(
    bot_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
) -> Response:
    bot = await _get_bot_or_404(db, workspace_id, bot_id)
    await db.delete(bot)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/bots/{bot_id}/rooms", response_model=list[RoomOut])
async def list_bot_rooms(
    bot_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
) -> list[Room]:
    await _get_bot_or_404(db, workspace_id, bot_id)
    stmt = (
        select(Room)
        .where(Room.workspace_id == workspace_id, Room.bot_id == bot_id)
        .order_by(Room.created_at.desc())
    )
    return list((await db.execute(stmt)).scalars().all())


@router.post("/bots/{bot_id}/rooms", response_model=RoomOut, status_code=status.HTTP_201_CREATED)
async def create_bot_room(
    bot_id: uuid.UUID,
    payload: RoomCreate,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
) -> Room:
    await _get_bot_or_404(db, workspace_id, bot_id)
    room = Room(
        workspace_id=workspace_id,
        bot_id=bot_id,
        title=payload.title.strip(),
        kind="direct",
    )
    db.add(room)
    await db.commit()
    await db.refresh(room)
    return room


@router.get("/rooms/{room_id}/messages", response_model=list[MessageOut])
async def list_room_messages(
    room_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
) -> list[MessageOut]:
    await _get_room_or_404(db, workspace_id, room_id)
    stmt = (
        select(Message)
        .where(Message.workspace_id == workspace_id, Message.room_id == room_id)
        .order_by(Message.created_at.asc())
    )
    rows = list((await db.execute(stmt)).scalars().all())
    bot_ids = {m.bot_id for m in rows if m.bot_id is not None}
    bots_by_id: dict[uuid.UUID, Bot] = {}
    if bot_ids:
        b_stmt = select(Bot).where(Bot.workspace_id == workspace_id, Bot.id.in_(bot_ids))
        bots_by_id = {b.id: b for b in (await db.execute(b_stmt)).scalars().all()}

    out: list[MessageOut] = []
    for m in rows:
        bot = bots_by_id.get(m.bot_id) if m.bot_id else None
        out.append(
            MessageOut(
                id=m.id,
                room_id=m.room_id,
                bot_id=m.bot_id,
                bot_name=bot.name if bot else None,
                bot_avatar=bot.avatar if bot else None,
                delegated_by_bot_id=m.delegated_by_bot_id,
                role=m.role,
                content=m.content,
                model=m.model,
                input_tokens=m.input_tokens,
                output_tokens=m.output_tokens,
                cost_usd=m.cost_usd,
                created_at=m.created_at,
            )
        )
    return out


@router.get("/bots/{bot_id}/memories", response_model=list[MemoryOut])
async def list_bot_memories(
    bot_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
) -> list[MemoryOut]:
    await _get_bot_or_404(db, workspace_id, bot_id)
    stmt = (
        select(Memory)
        .where(Memory.workspace_id == workspace_id, Memory.bot_id == bot_id)
        .order_by(Memory.created_at.desc())
    )
    rows = list((await db.execute(stmt)).scalars().all())
    return [MemoryOut.from_orm_memory(m) for m in rows]


@router.post(
    "/bots/{bot_id}/memories",
    response_model=MemoryOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_bot_memory(
    bot_id: uuid.UUID,
    payload: MemoryCreate,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
    gateway: ModelGateway = Depends(get_model_gateway),
    settings: Settings = Depends(get_settings),
) -> MemoryOut:
    await _get_bot_or_404(db, workspace_id, bot_id)
    memory = await create_memory(
        db,
        gateway=gateway,
        settings=settings,
        workspace_id=workspace_id,
        bot_id=bot_id,
        content=payload.content,
        source=payload.source,
    )
    return MemoryOut.from_orm_memory(memory)


@router.get("/bots/{bot_id}/memories/search", response_model=list[MemoryOut])
async def search_bot_memories(
    bot_id: uuid.UUID,
    q: str = Query(..., min_length=1, max_length=500),
    limit: int = Query(default=5, ge=1, le=20),
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
    gateway: ModelGateway = Depends(get_model_gateway),
) -> list[MemoryOut]:
    await _get_bot_or_404(db, workspace_id, bot_id)
    rows = await search_memories(
        db,
        gateway=gateway,
        workspace_id=workspace_id,
        bot_id=bot_id,
        query=q,
        limit=limit,
    )
    return [MemoryOut.from_orm_memory(m) for m in rows]


@router.delete("/bots/{bot_id}/memories/{memory_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_bot_memory(
    bot_id: uuid.UUID,
    memory_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
) -> Response:
    await _get_bot_or_404(db, workspace_id, bot_id)
    stmt = select(Memory).where(
        Memory.id == memory_id,
        Memory.bot_id == bot_id,
        Memory.workspace_id == workspace_id,
    )
    memory = (await db.execute(stmt)).scalar_one_or_none()
    if memory is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Memória não encontrada.")
    await db.delete(memory)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
