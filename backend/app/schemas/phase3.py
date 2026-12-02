from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


PolicyLiteral = Literal["always_allow", "auto_review", "ask_approval", "blocked"]


class ToolPermissionOut(BaseModel):
    tool_name: str
    category: str
    description: str
    policy: PolicyLiteral
    auto_review_safe: bool


class ToolPermissionUpdate(BaseModel):
    policy: PolicyLiteral


class ToolApprovalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    run_id: uuid.UUID
    bot_id: uuid.UUID
    room_id: uuid.UUID | None
    tool_name: str
    tool_args: dict[str, object]
    status: str
    decision_reason: str | None
    executed: bool
    created_at: datetime
    decided_at: datetime | None


class ApprovalDecisionIn(BaseModel):
    decision: Literal["approved", "denied"]
    reason: str | None = Field(default=None, max_length=500)


class TakeoverStateOut(BaseModel):
    bot_id: uuid.UUID
    state: str
    active_run_id: uuid.UUID | None
    takeover_active: bool
    changed: bool = False


class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    bot_id: uuid.UUID | None
    run_id: uuid.UUID | None
    event_type: str
    tool_name: str | None
    detail: str
    actor: str
    created_at: datetime
