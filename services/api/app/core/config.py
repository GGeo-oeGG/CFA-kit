"""Настройки приложения. Все конфигурируемые значения приходят из окружения."""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    service_name: str = "cfa-kit-api"
    version: str = "0.1.0"
    environment: Literal["local", "ci", "production"] = "local"
    log_level: str = "INFO"

    database_url: str = "postgresql+asyncpg://cfa:cfa@localhost:5432/cfa"
    rabbitmq_url: str = "amqp://cfa:cfa@localhost:5672/"

    # API публикует закоммиченные строки outbox в фоновой задаче; отказ брокера
    # лишь увеличивает очередь, но не приводит к ошибкам запросов.
    outbox_relay_enabled: bool = True
    outbox_relay_batch_size: int = Field(default=100, ge=1, le=1000)
    outbox_relay_poll_interval: float = Field(default=1.0, gt=0)
    outbox_relay_retry_interval: float = Field(default=5.0, gt=0)

    # Все цены хранятся в младших единицах этой валюты, если товар явно
    # не указывает иное. Корзина не может смешивать валюты.
    base_currency: str = Field(default="EUR", min_length=3, max_length=3)

    jwt_secret: str = Field(default="dev-only-change-me-please-use-32-bytes-min", min_length=32)
    jwt_algorithm: str = "HS256"
    jwt_access_ttl_minutes: int = 30

    cors_origins: list[str] = []


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
