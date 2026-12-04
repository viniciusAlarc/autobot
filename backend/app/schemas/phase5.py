from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class VaultSecretCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    value: str = Field(..., min_length=1, max_length=8000)
    description: str = Field(default="", max_length=240)


class VaultSecretOut(BaseModel):
    """Retorna apenas metadados e dica mascarada — nunca o valor em texto puro (G13)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: str
    name: str
    description: str
    hint: str
    created_at: datetime
    updated_at: datetime


class RoutineCreate(BaseModel):
    bot_id: uuid.UUID
    name: str = Field(..., min_length=1, max_length=160)
    trigger_type: Literal["cron", "webhook"] = "cron"
    cron_expr: str | None = Field(default=None, max_length=64)
    prompt: str = Field(..., min_length=1, max_length=8000)
    enabled: bool = True


class RoutineUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    cron_expr: str | None = Field(default=None, max_length=64)
    prompt: str | None = Field(default=None, min_length=1, max_length=8000)
    enabled: bool | None = None


class RoutineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: str
    bot_id: uuid.UUID
    bot_name: str | None = None
    name: str
    trigger_type: str
    cron_expr: str | None
    webhook_token: str | None
    prompt: str
    enabled: bool
    next_run_at: datetime | None
    last_run_at: datetime | None
    last_status: str | None
    last_error: str | None
    last_room_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class RoutineRunOut(BaseModel):
    routine_id: uuid.UUID
    room_id: uuid.UUID | None
    status: str
    reply: str | None = None
    error: str | None = None


class McpToolSpec(BaseModel):
    name: str
    qualified_name: str
    description: str = ""
    input_schema: dict[str, object] = Field(default_factory=dict)


class McpConnectorCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    endpoint_url: str = Field(..., min_length=8, max_length=500)
    auth_header: str = Field(default="Authorization", min_length=1, max_length=80)
    auth_prefix: str = Field(default="Bearer ", max_length=40)
    secret_id: uuid.UUID | None = None
    enabled: bool = True


class McpConnectorUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    endpoint_url: str | None = Field(default=None, min_length=8, max_length=500)
    auth_header: str | None = Field(default=None, min_length=1, max_length=80)
    auth_prefix: str | None = Field(default=None, max_length=40)
    secret_id: uuid.UUID | None = None
    clear_secret: bool = False
    enabled: bool | None = None


class McpConnectorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: str
    name: str
    endpoint_url: str
    auth_header: str
    auth_prefix: str
    secret_id: uuid.UUID | None
    secret_name: str | None = None
    enabled: bool
    tools: list[McpToolSpec] = Field(default_factory=list)
    last_sync_at: datetime | None
    last_error: str | None
    created_at: datetime
    updated_at: datetime


class BotMcpConnectorsUpdate(BaseModel):
    connector_ids: list[uuid.UUID] = Field(default_factory=list, max_length=30)
