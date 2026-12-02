from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.models import Bot, UsageLog


@dataclass(frozen=True)
class ModelPricing:
    id: str
    label: str
    input_per_million_usd: float
    output_per_million_usd: float


# Preços de referência por 1M de tokens (US$) para estimativa da guarda de custos.
MODEL_CATALOG: tuple[ModelPricing, ...] = (
    ModelPricing(
        id="gemini-3.8-flash",
        label="Gemini 3.8 Flash (padrão, rápido e econômico)",
        input_per_million_usd=0.30,
        output_per_million_usd=2.50,
    ),
    ModelPricing(
        id="gemini-3.5-flash-lite",
        label="Gemini 3.5 Flash-Lite (ultra econômico)",
        input_per_million_usd=0.10,
        output_per_million_usd=0.40,
    ),
    ModelPricing(
        id="gemini-3.7-flash",
        label="Gemini 3.7 Flash",
        input_per_million_usd=0.30,
        output_per_million_usd=2.50,
    ),
    ModelPricing(
        id="gemini-4-neon",
        label="Gemini 4 Neon (raciocínio avançado)",
        input_per_million_usd=1.25,
        output_per_million_usd=10.00,
    ),
    ModelPricing(
        id="gemini-4-argon",
        label="Gemini 4 Argon",
        input_per_million_usd=1.25,
        output_per_million_usd=10.00,
    ),
)

_PRICING_MAP: dict[str, ModelPricing] = {item.id: item for item in MODEL_CATALOG}
_EMBEDDING_PRICE_PER_MILLION_USD = 0.15
_FALLBACK_INPUT_PER_MILLION_USD = 0.50
_FALLBACK_OUTPUT_PER_MILLION_USD = 2.50


class BudgetExceededError(Exception):
    """Levantada quando o gasto diário do workspace ou do bot atinge o limite."""


class StepsLimitExceededError(Exception):
    """Levantada quando uma execução tenta ultrapassar o teto de passos do bot."""


def list_available_models() -> list[dict[str, object]]:
    return [
        {
            "id": m.id,
            "label": m.label,
            "input_per_million_usd": m.input_per_million_usd,
            "output_per_million_usd": m.output_per_million_usd,
        }
        for m in MODEL_CATALOG
    ]


def estimate_cost_usd(
    model: str,
    input_tokens: int,
    output_tokens: int = 0,
    *,
    operation: str = "chat",
) -> float:
    """Estima o custo em dólares com base na tabela de preços por 1M de tokens."""
    if operation == "embedding":
        cost = (max(input_tokens, 0) / 1_000_000.0) * _EMBEDDING_PRICE_PER_MILLION_USD
        return round(cost, 6)

    pricing = _PRICING_MAP.get(model)
    in_price = pricing.input_per_million_usd if pricing else _FALLBACK_INPUT_PER_MILLION_USD
    out_price = pricing.output_per_million_usd if pricing else _FALLBACK_OUTPUT_PER_MILLION_USD
    cost = (max(input_tokens, 0) / 1_000_000.0) * in_price + (
        max(output_tokens, 0) / 1_000_000.0
    ) * out_price
    return round(cost, 6)


def _start_of_today_utc() -> datetime:
    now = datetime.now(timezone.utc)
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


async def get_today_spend_usd(
    db: AsyncSession,
    workspace_id: str,
    bot_id: uuid.UUID | None = None,
) -> float:
    """Soma o custo registrado hoje (UTC) para o workspace ou para um bot específico."""
    stmt = select(func.coalesce(func.sum(UsageLog.cost_usd), 0.0)).where(
        UsageLog.workspace_id == workspace_id,
        UsageLog.created_at >= _start_of_today_utc(),
    )
    if bot_id is not None:
        stmt = stmt.where(UsageLog.bot_id == bot_id)
    result = await db.execute(stmt)
    return float(result.scalar_one() or 0.0)


async def check_execution_guard(
    db: AsyncSession,
    settings: Settings,
    workspace_id: str,
    bot: Bot,
    *,
    requested_steps: int = 1,
) -> None:
    """Bloqueia a chamada ao Gemini se teto de passos ou orçamento diário foi excedido."""
    if requested_steps > bot.max_steps:
        raise StepsLimitExceededError(
            f"Teto de passos do bot '{bot.name}' excedido ({requested_steps} > {bot.max_steps})."
        )

    workspace_today = await get_today_spend_usd(db, workspace_id)
    if workspace_today >= settings.gemini_daily_budget_usd:
        raise BudgetExceededError(
            f"Orçamento diário do workspace atingido (US$ {workspace_today:.4f} / US$ {settings.gemini_daily_budget_usd:.2f})."
        )

    bot_today = await get_today_spend_usd(db, workspace_id, bot_id=bot.id)
    if bot_today >= bot.daily_budget_usd:
        raise BudgetExceededError(
            f"Orçamento diário do bot '{bot.name}' atingido (US$ {bot_today:.4f} / US$ {bot.daily_budget_usd:.2f})."
        )


async def record_usage(
    db: AsyncSession,
    *,
    workspace_id: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    bot_id: uuid.UUID | None = None,
    room_id: uuid.UUID | None = None,
    operation: str = "chat",
    steps: int = 1,
) -> UsageLog:
    """Persiste o consumo de tokens e o custo estimado em usage_logs."""
    cost_usd = estimate_cost_usd(model, input_tokens, output_tokens, operation=operation)
    log = UsageLog(
        workspace_id=workspace_id,
        bot_id=bot_id,
        room_id=room_id,
        model=model,
        operation=operation,
        input_tokens=max(input_tokens, 0),
        output_tokens=max(output_tokens, 0),
        cost_usd=cost_usd,
        steps=max(steps, 1),
    )
    db.add(log)
    await db.flush()
    return log


async def get_usage_summary(
    db: AsyncSession,
    settings: Settings,
    workspace_id: str,
) -> dict[str, object]:
    """Retorna o resumo de uso diário e total do workspace e de cada bot."""
    today = _start_of_today_utc()

    today_row = (
        await db.execute(
            select(
                func.coalesce(func.sum(UsageLog.cost_usd), 0.0),
                func.coalesce(func.sum(UsageLog.input_tokens), 0),
                func.coalesce(func.sum(UsageLog.output_tokens), 0),
            ).where(UsageLog.workspace_id == workspace_id, UsageLog.created_at >= today)
        )
    ).one()

    total_row = (
        await db.execute(
            select(
                func.coalesce(func.sum(UsageLog.cost_usd), 0.0),
                func.coalesce(func.sum(UsageLog.input_tokens), 0),
                func.coalesce(func.sum(UsageLog.output_tokens), 0),
            ).where(UsageLog.workspace_id == workspace_id)
        )
    ).one()

    bots_stmt = select(Bot).where(Bot.workspace_id == workspace_id).order_by(Bot.created_at.asc())
    bots = list((await db.execute(bots_stmt)).scalars().all())

    per_bot_stmt = (
        select(
            UsageLog.bot_id,
            func.coalesce(func.sum(UsageLog.cost_usd), 0.0),
            func.coalesce(func.sum(UsageLog.input_tokens), 0),
            func.coalesce(func.sum(UsageLog.output_tokens), 0),
        )
        .where(
            UsageLog.workspace_id == workspace_id,
            UsageLog.created_at >= today,
            UsageLog.bot_id.is_not(None),
        )
        .group_by(UsageLog.bot_id)
    )
    per_bot_map = {
        row[0]: {
            "today_cost_usd": round(float(row[1] or 0.0), 6),
            "today_input_tokens": int(row[2] or 0),
            "today_output_tokens": int(row[3] or 0),
        }
        for row in (await db.execute(per_bot_stmt)).all()
    }

    by_bot = []
    for bot in bots:
        stats = per_bot_map.get(
            bot.id,
            {"today_cost_usd": 0.0, "today_input_tokens": 0, "today_output_tokens": 0},
        )
        by_bot.append(
            {
                "bot_id": str(bot.id),
                "bot_name": bot.name,
                "daily_budget_usd": bot.daily_budget_usd,
                **stats,
            }
        )

    return {
        "workspace_id": workspace_id,
        "daily_budget_usd": settings.gemini_daily_budget_usd,
        "today_cost_usd": round(float(today_row[0] or 0.0), 6),
        "today_input_tokens": int(today_row[1] or 0),
        "today_output_tokens": int(today_row[2] or 0),
        "total_cost_usd": round(float(total_row[0] or 0.0), 6),
        "total_input_tokens": int(total_row[1] or 0),
        "total_output_tokens": int(total_row[2] or 0),
        "by_bot": by_bot,
    }
