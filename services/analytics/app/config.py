"""Настройки аналитики. Тот же подход, что в API: всё берётся из окружения."""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    analytics_database_url: str = (
        "postgresql+asyncpg://analytics:analytics@localhost:5432/analytics"
    )
    rabbitmq_url: str = "amqp://cfa:cfa@localhost:5672/"

    log_level: str = "INFO"
    # Ограничить число неподтверждённых сообщений на воркер.
    prefetch: int = Field(default=20, ge=1, le=1000)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
