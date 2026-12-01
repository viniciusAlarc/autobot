from fastapi.testclient import TestClient

from app.api.health import ServiceCheck, get_postgres_checker, get_redis_checker
from app.core.config import Settings, get_settings
from app.main import create_app


def _make_client(
    *,
    pg: ServiceCheck,
    rd: ServiceCheck,
    gemini_key: str = "coloque_sua_chave_aqui",
) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(
        gemini_api_key=gemini_key,
        app_env="test",
    )
    app.dependency_overrides[get_postgres_checker] = lambda: (lambda _settings: pg)
    app.dependency_overrides[get_redis_checker] = lambda: (lambda _settings: rd)
    return TestClient(app)


def test_health_ok_when_postgres_and_redis_up() -> None:
    client = _make_client(
        pg=ServiceCheck(ok=True, detail="ok (pgvector disponível)"),
        rd=ServiceCheck(ok=True, detail="ok"),
        gemini_key="AIzaSyFakeKeyForUnitTestOnly",
    )

    res = client.get("/api/health")

    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["app"] == "Autobot"
    assert body["gemini_configured"] is True
    assert body["services"]["postgres"]["ok"] is True
    assert body["services"]["redis"]["ok"] is True
    # Garantia de segurança (G13): a chave nunca pode aparecer na resposta
    assert "AIzaSyFakeKeyForUnitTestOnly" not in res.text


def test_health_degraded_when_postgres_down() -> None:
    client = _make_client(
        pg=ServiceCheck(ok=False, detail="erro de conexão: OperationalError"),
        rd=ServiceCheck(ok=True, detail="ok"),
    )

    res = client.get("/api/health")

    assert res.status_code == 503
    body = res.json()
    assert body["status"] == "degraded"
    assert body["gemini_configured"] is False
    assert body["services"]["postgres"]["ok"] is False
    assert body["services"]["redis"]["ok"] is True


def test_health_degraded_when_redis_down() -> None:
    client = _make_client(
        pg=ServiceCheck(ok=True, detail="ok (pgvector disponível)"),
        rd=ServiceCheck(ok=False, detail="erro de conexão: ConnectionError"),
    )

    res = client.get("/api/health")

    assert res.status_code == 503
    body = res.json()
    assert body["status"] == "degraded"
    assert body["services"]["redis"]["ok"] is False


def test_unknown_route_returns_404() -> None:
    client = _make_client(
        pg=ServiceCheck(ok=True, detail="ok"),
        rd=ServiceCheck(ok=True, detail="ok"),
    )

    res = client.get("/api/rota-inexistente")

    assert res.status_code == 404
