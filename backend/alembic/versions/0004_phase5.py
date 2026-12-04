"""Rotinas (cron e webhooks), conectores MCP e cofre criptografado (Fase 5)

Revision ID: 0004_phase5
Revises: 0003_phase4
Create Date: 2026-12-02
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004_phase5"
down_revision = "0003_phase4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "vault_secrets",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("workspace_id", sa.String(length=64), nullable=False, server_default="default"),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.String(length=240), nullable=False, server_default=""),
        sa.Column("encrypted_value", sa.Text(), nullable=False),
        sa.Column("hint", sa.String(length=64), nullable=False, server_default="****"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("workspace_id", "name", name="uq_vault_secrets_ws_name"),
    )
    op.create_index("ix_vault_secrets_workspace_id", "vault_secrets", ["workspace_id"])

    op.create_table(
        "routines",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("workspace_id", sa.String(length=64), nullable=False, server_default="default"),
        sa.Column(
            "bot_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("bots.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("trigger_type", sa.String(length=24), nullable=False, server_default="cron"),
        sa.Column("cron_expr", sa.String(length=64), nullable=True),
        sa.Column("webhook_token", sa.String(length=96), nullable=True, unique=True),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_status", sa.String(length=32), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "last_room_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("rooms.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_routines_workspace_id", "routines", ["workspace_id"])
    op.create_index("ix_routines_bot_id", "routines", ["bot_id"])
    op.create_index("ix_routines_webhook_token", "routines", ["webhook_token"], unique=True)
    op.create_index("ix_routines_next_run_at", "routines", ["next_run_at"])

    op.create_table(
        "mcp_connectors",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("workspace_id", sa.String(length=64), nullable=False, server_default="default"),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("endpoint_url", sa.String(length=500), nullable=False),
        sa.Column("auth_header", sa.String(length=80), nullable=False, server_default="Authorization"),
        sa.Column("auth_prefix", sa.String(length=40), nullable=False, server_default="Bearer "),
        sa.Column(
            "secret_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("vault_secrets.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "tools_cache",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("last_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_mcp_connectors_workspace_id", "mcp_connectors", ["workspace_id"])

    op.create_table(
        "bot_mcp_connectors",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("workspace_id", sa.String(length=64), nullable=False, server_default="default"),
        sa.Column(
            "bot_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("bots.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "connector_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("mcp_connectors.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("bot_id", "connector_id", name="uq_bot_mcp_connectors_bot_conn"),
    )
    op.create_index("ix_bot_mcp_connectors_workspace_id", "bot_mcp_connectors", ["workspace_id"])
    op.create_index("ix_bot_mcp_connectors_bot_id", "bot_mcp_connectors", ["bot_id"])
    op.create_index("ix_bot_mcp_connectors_connector_id", "bot_mcp_connectors", ["connector_id"])


def downgrade() -> None:
    op.drop_index("ix_bot_mcp_connectors_connector_id", table_name="bot_mcp_connectors")
    op.drop_index("ix_bot_mcp_connectors_bot_id", table_name="bot_mcp_connectors")
    op.drop_index("ix_bot_mcp_connectors_workspace_id", table_name="bot_mcp_connectors")
    op.drop_table("bot_mcp_connectors")

    op.drop_index("ix_mcp_connectors_workspace_id", table_name="mcp_connectors")
    op.drop_table("mcp_connectors")

    op.drop_index("ix_routines_next_run_at", table_name="routines")
    op.drop_index("ix_routines_webhook_token", table_name="routines")
    op.drop_index("ix_routines_bot_id", table_name="routines")
    op.drop_index("ix_routines_workspace_id", table_name="routines")
    op.drop_table("routines")

    op.drop_index("ix_vault_secrets_workspace_id", table_name="vault_secrets")
    op.drop_table("vault_secrets")
