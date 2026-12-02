from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.models import Bot, Memory
from app.services.cost_guard import record_usage
from app.services.gemini_gateway import ModelGateway


async def create_memory(
    db: AsyncSession,
    *,
    gateway: ModelGateway,
    settings: Settings,
    workspace_id: str,
    bot_id: uuid.UUID,
    content: str,
    source: str = "manual",
) -> Memory:
    """Cria uma memória persistente para o bot, gerando embedding pgvector quando disponível."""
    embedding, tokens = await gateway.embed_text(content)
    memory = Memory(
        workspace_id=workspace_id,
        bot_id=bot_id,
        content=content.strip(),
        source=source,
        embedding=embedding,
    )
    db.add(memory)
    if tokens > 0:
        await record_usage(
            db,
            workspace_id=workspace_id,
            bot_id=bot_id,
            model=settings.gemini_embedding_model,
            operation="embedding",
            input_tokens=tokens,
            output_tokens=0,
        )
    await db.commit()
    await db.refresh(memory)
    return memory


async def search_memories(
    db: AsyncSession,
    *,
    gateway: ModelGateway,
    workspace_id: str,
    bot_id: uuid.UUID,
    query: str,
    limit: int = 5,
) -> list[Memory]:
    """Busca memórias relevantes do bot por similaridade vetorial (pgvector) com fallback textual."""
    query = query.strip()
    if not query:
        return []

    query_embedding, _ = await gateway.embed_text(query)
    if query_embedding is not None:
        stmt = (
            select(Memory)
            .where(
                Memory.workspace_id == workspace_id,
                Memory.bot_id == bot_id,
                Memory.embedding.is_not(None),
            )
            .order_by(Memory.embedding.cosine_distance(query_embedding))
            .limit(limit)
        )
        rows = list((await db.execute(stmt)).scalars().all())
        if rows:
            return rows

    # Fallback textual seguro caso ainda não existam vetores gravados
    stmt_fallback = (
        select(Memory)
        .where(
            Memory.workspace_id == workspace_id,
            Memory.bot_id == bot_id,
            Memory.content.ilike(f"%{query}%"),
        )
        .order_by(Memory.created_at.desc())
        .limit(limit)
    )
    return list((await db.execute(stmt_fallback)).scalars().all())


def build_system_instruction(bot: Bot, relevant_memories: list[Memory]) -> str:
    """Combina o prompt do bot com user.md, memory.md e memórias semânticas recuperadas."""
    sections: list[str] = [bot.system_prompt.strip() or "Você é um assistente útil e direto."]

    if bot.user_memory.strip():
        sections.append(f"## Sobre o usuário (user.md)\n{bot.user_memory.strip()}")

    if bot.bot_memory.strip():
        sections.append(f"## Memória persistente do bot (memory.md)\n{bot.bot_memory.strip()}")

    if relevant_memories:
        bullets = "\n".join(f"- {mem.content}" for mem in relevant_memories)
        sections.append(f"## Memórias relevantes recuperadas\n{bullets}")

    return "\n\n".join(sections)
