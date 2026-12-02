from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class BotCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    avatar: str = Field(default="🤖", min_length=1, max_length=64)
    system_prompt: str = Field(
        default="Você é um assistente útil, claro e direto.",
        max_length=12000,
    )
    default_model: str = Field(default="gemini-3.8-flash", min_length=1, max_length=80)
    daily_budget_usd: float = Field(default=1.0, gt=0.0, le=1000.0)
    max_steps: int = Field(default=10, ge=1, le=100)
    user_memory: str = Field(default="", max_length=20000)
    bot_memory: str = Field(default="", max_length=20000)


class BotUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    avatar: str | None = Field(default=None, min_length=1, max_length=64)
    system_prompt: str | None = Field(default=None, max_length=12000)
    default_model: str | None = Field(default=None, min_length=1, max_length=80)
    daily_budget_usd: float | None = Field(default=None, gt=0.0, le=1000.0)
    max_steps: int | None = Field(default=None, ge=1, le=100)
    user_memory: str | None = Field(default=None, max_length=20000)
    bot_memory: str | None = Field(default=None, max_length=20000)


class BotOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: str
    name: str
    avatar: str
    system_prompt: str
    default_model: str
    daily_budget_usd: float
    max_steps: int
    user_memory: str
    bot_memory: str
    created_at: datetime
    updated_at: datetime


class RoomCreate(BaseModel):
    title: str = Field(default="Nova conversa", min_length=1, max_length=160)


class RoomOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: str
    bot_id: uuid.UUID | None
    title: str
    kind: str
    created_at: datetime
    updated_at: datetime


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    room_id: uuid.UUID
    bot_id: uuid.UUID | None
    bot_name: str | None = None
    bot_avatar: str | None = None
    delegated_by_bot_id: uuid.UUID | None = None
    role: str
    content: str
    model: str | None
    input_tokens: int
    output_tokens: int
    cost_usd: float
    created_at: datetime


class MemoryCreate(BaseModel):
    content: str = Field(..., min_length=1, max_length=4000)
    source: str = Field(default="manual", pattern="^(manual|auto)$")


class MemoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    bot_id: uuid.UUID
    content: str
    source: str
    has_embedding: bool
    created_at: datetime

    @classmethod
    def from_orm_memory(cls, memory: object) -> MemoryOut:
        return cls(
            id=getattr(memory, "id"),
            bot_id=getattr(memory, "bot_id"),
            content=getattr(memory, "content"),
            source=getattr(memory, "source"),
            has_embedding=getattr(memory, "embedding") is not None,
            created_at=getattr(memory, "created_at"),
        )
