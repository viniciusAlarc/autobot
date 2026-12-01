from dataclasses import dataclass
from typing import Callable

import psycopg
import redis
from fastapi import APIRouter, Depends, Response, status

from app.core.config import Settings, get_settings

router = APIRouter(prefix="/api", tags=["health"])


@dataclass(frozen=True)
class ServiceCheck:
    ok: bool
    detail: str


def check_postgres(settings: Settings) -> ServiceCheck:
    """Confere conexão básica com PostgreSQL e disponibilidade da extensão pgvector."""
    try:
        with psycopg.connect(settings.postgres_dsn, connect_timeout=2) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1;")
                cur.execute(
                    "SELECT EXISTS (SELECT 1 FROM pg_available_extensions WHERE name = 'vector');"
                )
                row = cur.fetchone()
                has_pgvector = bool(row and row[0])
        detail = "ok (pgvector disponível)" if has_pgvector else "ok (sem pgvector)"
        return ServiceCheck(ok=True, detail=detail)
    except Exception as exc:  # noqa: BLE001
        return ServiceCheck(ok=False, detail=f"erro de conexão: {type(exc).__name__}")


def check_redis(settings: Settings) -> ServiceCheck:
    """Confere resposta PING no Redis."""
    try:
        client = redis.Redis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=2)
        pong = client.ping()
        client.close()
        return ServiceCheck(ok=bool(pong), detail="ok" if pong else "sem resposta")
    except Exception as exc:  # noqa: BLE001
        return ServiceCheck(ok=False, detail=f"erro de conexão: {type(exc).__name__}")


def get_postgres_checker() -> Callable[[Settings], ServiceCheck]:
    return check_postgres


def get_redis_checker() -> Callable[[Settings], ServiceCheck]:
    return check_redis


@router.get("/health")
def health(
    response: Response,
    settings: Settings = Depends(get_settings),
    postgres_checker: Callable[[Settings], ServiceCheck] = Depends(get_postgres_checker),
    redis_checker: Callable[[Settings], ServiceCheck] = Depends(get_redis_checker),
) -> dict[str, object]:
    """Retorna saúde geral da API e das dependências locais (Postgres e Redis)."""
    pg_result = postgres_checker(settings)
    redis_result = redis_checker(settings)
    all_ok = pg_result.ok and redis_result.ok

    if not all_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return {
        "status": "ok" if all_ok else "degraded",
        "app": settings.app_name,
        "env": settings.app_env,
        "gemini_configured": settings.gemini_configured,
        "services": {
            "postgres": {"ok": pg_result.ok, "detail": pg_result.detail},
            "redis": {"ok": redis_result.ok, "detail": redis_result.detail},
        },
    }
