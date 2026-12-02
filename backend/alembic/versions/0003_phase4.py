"""Salas multi-bot e Chief of Staff (room_participants, rooms.coordinator_bot_id, messages.delegated_by_bot_id)

Revision ID: 0003_phase4
Revises: 0002_phase3
Create Date: 2026-12-02
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003_phase4"
down_revision = "0002_phase3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "rooms",
        sa.Column(
            "coordinator_bot_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("bots.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index("ix_rooms_coordinator_bot_id", "rooms", ["coordinator_bot_id"])

    op.add_column(
        "messages",
        sa.Column(
            "delegated_by_bot_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("bots.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )

    op.create_table(
        "room_participants",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("workspace_id", sa.String(length=64), nullable=False, server_default="default"),
        sa.Column(
            "room_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("rooms.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "bot_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("bots.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("room_id", "bot_id", name="uq_room_participants_room_bot"),
    )
    op.create_index("ix_room_participants_workspace_id", "room_participants", ["workspace_id"])
    op.create_index("ix_room_participants_room_id", "room_participants", ["room_id"])
    op.create_index("ix_room_participants_bot_id", "room_participants", ["bot_id"])


def downgrade() -> None:
    op.drop_index("ix_room_participants_bot_id", table_name="room_participants")
    op.drop_index("ix_room_participants_room_id", table_name="room_participants")
    op.drop_index("ix_room_participants_workspace_id", table_name="room_participants")
    op.drop_table("room_participants")

    op.drop_column("messages", "delegated_by_bot_id")

    op.drop_index("ix_rooms_coordinator_bot_id", table_name="rooms")
    op.drop_column("rooms", "coordinator_bot_id")
