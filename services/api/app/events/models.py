"""Транзакционный outbox.

Строка события и изменение состояния коммитятся в одной транзакции.
Почему не публиковать прямо из обработчика запроса: см. README -> Design
decisions. Коротко: коммит в базе и публикация в брокере не могут быть
атомарными, поэтому публикация становится повторяемой фоновой задачей
на основе этой таблицы.

Сам relay появится в 3-м этапе.
"""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import DateTime, Index, Integer, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


class OutboxEvent(Base):
    __tablename__ = "outbox"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    event_type: Mapped[str] = mapped_column(String(100), index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    __table_args__ = (
        # Relay запрашивает только неопубликованный «хвост»; держите индекс
        # небольшим, чтобы он оставался в памяти даже при миллионах строк.
        Index(
            "ix_outbox_unpublished",
            "occurred_at",
            postgresql_where=text("published_at IS NULL"),
        ),
    )

    def __repr__(self) -> str:
        return f"OutboxEvent(id={self.id!r}, type={self.event_type!r})"
