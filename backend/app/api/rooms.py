from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_workspace_id
from app.db.models import Bot, Room, RoomParticipant
from app.db.session import get_db
from app.schemas.phase4 import (
    GroupRoomCreate,
    GroupRoomOut,
    GroupRoomUpdate,
    RoomParticipantOut,
)

router = APIRouter(prefix="/api", tags=["rooms"])


async def _load_workspace_bots(
    db: AsyncSession,
    workspace_id: str,
    bot_ids: list[uuid.UUID],
) -> list[Bot]:
    """Valida que todos os bot_ids pertencem ao workspace_id (G9: outro escopo -> 404)."""
    unique_ids = list(dict.fromkeys(bot_ids))
    if not unique_ids:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Informe pelo menos um bot participante.",
        )

    stmt = select(Bot).where(Bot.workspace_id == workspace_id, Bot.id.in_(unique_ids))
    rows = list((await db.execute(stmt)).scalars().all())
    by_id = {b.id: b for b in rows}
    if len(by_id) != len(unique_ids):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Um ou mais bots informados não foram encontrados.",
        )
    return [by_id[bid] for bid in unique_ids]


async def _get_group_room_or_404(
    db: AsyncSession,
    workspace_id: str,
    room_id: uuid.UUID,
) -> Room:
    """Resolve a sala em grupo filtrada pelo workspace_id (G9)."""
    stmt = select(Room).where(
        Room.id == room_id,
        Room.workspace_id == workspace_id,
        Room.kind == "group",
    )
    room = (await db.execute(stmt)).scalar_one_or_none()
    if room is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sala em grupo não encontrada.")
    return room


async def _serialize_group_room(db: AsyncSession, workspace_id: str, room: Room) -> GroupRoomOut:
    stmt = (
        select(Bot)
        .join(RoomParticipant, RoomParticipant.bot_id == Bot.id)
        .where(
            RoomParticipant.room_id == room.id,
            RoomParticipant.workspace_id == workspace_id,
            Bot.workspace_id == workspace_id,
        )
        .order_by(RoomParticipant.created_at.asc(), Bot.name.asc())
    )
    bots = list((await db.execute(stmt)).scalars().all())
    return GroupRoomOut(
        id=room.id,
        workspace_id=room.workspace_id,
        title=room.title,
        kind=room.kind,
        coordinator_bot_id=room.coordinator_bot_id,
        participants=[
            RoomParticipantOut(
                bot_id=b.id,
                bot_name=b.name,
                bot_avatar=b.avatar,
                default_model=b.default_model,
                is_coordinator=(room.coordinator_bot_id == b.id),
            )
            for b in bots
        ],
        created_at=room.created_at,
        updated_at=room.updated_at,
    )


@router.get("/rooms", response_model=list[GroupRoomOut])
async def list_group_rooms(
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
) -> list[GroupRoomOut]:
    stmt = (
        select(Room)
        .where(Room.workspace_id == workspace_id, Room.kind == "group")
        .order_by(Room.created_at.desc())
    )
    rooms = list((await db.execute(stmt)).scalars().all())
    return [await _serialize_group_room(db, workspace_id, r) for r in rooms]


@router.post("/rooms", response_model=GroupRoomOut, status_code=status.HTTP_201_CREATED)
async def create_group_room(
    payload: GroupRoomCreate,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
) -> GroupRoomOut:
    bot_ids = list(dict.fromkeys(payload.bot_ids))
    if payload.coordinator_bot_id is not None and payload.coordinator_bot_id not in bot_ids:
        bot_ids.append(payload.coordinator_bot_id)

    bots = await _load_workspace_bots(db, workspace_id, bot_ids)

    room = Room(
        workspace_id=workspace_id,
        bot_id=None,
        coordinator_bot_id=payload.coordinator_bot_id,
        title=payload.title.strip(),
        kind="group",
    )
    db.add(room)
    await db.flush()

    for bot in bots:
        db.add(
            RoomParticipant(
                workspace_id=workspace_id,
                room_id=room.id,
                bot_id=bot.id,
            )
        )

    await db.commit()
    await db.refresh(room)
    return await _serialize_group_room(db, workspace_id, room)


@router.get("/rooms/{room_id}", response_model=GroupRoomOut)
async def get_group_room(
    room_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
) -> GroupRoomOut:
    room = await _get_group_room_or_404(db, workspace_id, room_id)
    return await _serialize_group_room(db, workspace_id, room)


@router.patch("/rooms/{room_id}", response_model=GroupRoomOut)
async def update_group_room(
    room_id: uuid.UUID,
    payload: GroupRoomUpdate,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
) -> GroupRoomOut:
    room = await _get_group_room_or_404(db, workspace_id, room_id)

    if payload.title is not None:
        room.title = payload.title.strip()

    if payload.clear_coordinator:
        room.coordinator_bot_id = None
    elif payload.coordinator_bot_id is not None:
        await _load_workspace_bots(db, workspace_id, [payload.coordinator_bot_id])
        room.coordinator_bot_id = payload.coordinator_bot_id

    if payload.bot_ids is not None:
        new_ids = list(dict.fromkeys(payload.bot_ids))
        if room.coordinator_bot_id is not None and room.coordinator_bot_id not in new_ids:
            # Se o coordenador foi removido explicitamente da lista (sem ter sido trocado nesta chamada)
            if payload.coordinator_bot_id is None:
                room.coordinator_bot_id = None
            else:
                new_ids.append(room.coordinator_bot_id)

        bots = await _load_workspace_bots(db, workspace_id, new_ids)
        await db.execute(
            delete(RoomParticipant).where(
                RoomParticipant.room_id == room.id,
                RoomParticipant.workspace_id == workspace_id,
            )
        )
        for bot in bots:
            db.add(
                RoomParticipant(
                    workspace_id=workspace_id,
                    room_id=room.id,
                    bot_id=bot.id,
                )
            )
    elif payload.coordinator_bot_id is not None:
        # Garante que o novo coordenador também seja participante da sala
        exists_stmt = select(RoomParticipant).where(
            RoomParticipant.room_id == room.id,
            RoomParticipant.bot_id == payload.coordinator_bot_id,
            RoomParticipant.workspace_id == workspace_id,
        )
        if (await db.execute(exists_stmt)).scalar_one_or_none() is None:
            db.add(
                RoomParticipant(
                    workspace_id=workspace_id,
                    room_id=room.id,
                    bot_id=payload.coordinator_bot_id,
                )
            )

    await db.commit()
    await db.refresh(room)
    return await _serialize_group_room(db, workspace_id, room)


@router.delete("/rooms/{room_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_group_room(
    room_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
) -> Response:
    room = await _get_group_room_or_404(db, workspace_id, room_id)
    await db.delete(room)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
