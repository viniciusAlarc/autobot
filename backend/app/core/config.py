from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configurações centrais carregadas do ambiente (.env)."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Autobot"
    app_env: str = "development"

    gemini_api_key: str = ""
    gemini_default_model: str = "gemini-3.8-flash"
    gemini_embedding_model: str = "gemini-embedding-001"
    gemini_daily_budget_usd: float = 5.0
    gemini_default_max_steps: int = 10
    default_workspace_id: str = "default"

    sandbox_image: str = "autobot-sandbox:latest"
    sandbox_network: str = "autobot_net"
    sandbox_mem_limit: str = "1536m"

    vault_key: str = ""
    routine_poll_interval_seconds: int = 30
    enable_routine_scheduler: bool = True

    postgres_db: str = "autobot"
    postgres_user: str = "autobot"
    postgres_password: str = "autobot_dev_password"
    postgres_host: str = "postgres"
    postgres_port: int = 5432

    redis_host: str = "redis"
    redis_port: int = 6379

    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    @property
    def postgres_dsn(self) -> str:
        return (
            f"postgresql://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def sqlalchemy_database_url(self) -> str:
        return (
            f"postgresql+psycopg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def redis_url(self) -> str:
        return f"redis://{self.redis_host}:{self.redis_port}/0"

    @property
    def gemini_configured(self) -> bool:
        key = self.gemini_api_key.strip()
        return bool(key) and key != "coloque_sua_chave_aqui"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
