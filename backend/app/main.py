from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.bots import router as bots_router
from app.api.chat import router as chat_router
from app.api.health import router as health_router
from app.api.mcp import router as mcp_router
from app.api.permissions import router as permissions_router
from app.api.rooms import router as rooms_router
from app.api.routines import router as routines_router
from app.api.sandbox import router as sandbox_router
from app.api.usage import router as usage_router
from app.api.vault import router as vault_router
from app.core.config import get_settings
from app.services.routine_runner import routine_scheduler_loop


@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    stop_event = asyncio.Event()
    scheduler_task: asyncio.Task[None] | None = None
    if settings.enable_routine_scheduler and settings.app_env != "test":
        scheduler_task = asyncio.create_task(routine_scheduler_loop(stop_event))
    try:
        yield
    finally:
        stop_event.set()
        if scheduler_task is not None:
            scheduler_task.cancel()
            try:
                await scheduler_task
            except asyncio.CancelledError:
                pass


def create_app() -> FastAPI:
    """Fábrica da aplicação FastAPI para facilitar testes isolados."""
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        lifespan=_lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(health_router)
    app.include_router(bots_router)
    app.include_router(rooms_router)
    app.include_router(usage_router)
    app.include_router(sandbox_router)
    app.include_router(permissions_router)
    app.include_router(vault_router)
    app.include_router(routines_router)
    app.include_router(mcp_router)
    app.include_router(chat_router)
    return app


app = create_app()
