"""Единая обертка для всех событий. Зеркально описана в contracts/events/*.json.

Оставляйте её простой: без бизнес-логики и доступа к базе. Это формат обмена.
"""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field


class EventEnvelope(BaseModel):
    event_id: UUID = Field(default_factory=uuid4)
    event_type: str = Field(examples=["order.paid"])
    schema_version: int = 1
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    producer: str = "api"
    payload: dict[str, Any]

    @property
    def routing_key(self) -> str:
        """Ключ маршрутизации RabbitMQ = тип события, чтобы потребители могли привязываться по префиксу."""
        return self.event_type
