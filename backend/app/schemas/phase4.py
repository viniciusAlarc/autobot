from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class RoomParticipantOut(BaseModel):
    bot_id: uuid.UUID
    bot_name: str
    bot_avatar: str
    default_model: str
    is_coordinator: bool = False


class GroupRoomCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=160)
    bot_ids: list[uuid.UUID] = Field(..., min_length=1, max_length=20)
    coordinator_bot_id: uuid.UUID | None = None


class GroupRoomUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=160)
    bot_ids: list[uuid.UUID] | None = Field(default=None, min_length=1, max_length=20)
    coordinator_bot_id: uuid.UUID | None = None
    clear_coordinator: bool = False


class GroupRoomOut(BaseModel):
    id: uuid.UUID
    workspace_id: str
    title: str
    kind: str
    coordinator_bot_id: uuid.UUID | None
    participants: list[RoomParticipantOut]
    created_at: datetime
    updated_at: datetime
