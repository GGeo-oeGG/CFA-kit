"""Запись события в транзакционный outbox.

Никогда не обращайтесь отсюда к брокеру. Доставкой занимается relay (3-й этап);
эта функция лишь гарантирует, что событие коммитится атомарно с изменением
состояния, которое его породило.
"""

from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.events.models import OutboxEvent


def enqueue(
    session: AsyncSession,
    event_type: str,
    payload: dict[str, Any],
    *,
    occurred_at: datetime | None = None,
) -> OutboxEvent:
    """Добавить событие в транзакцию вызывающего.

    По умолчанию `occurred_at` равно «сейчас» на уровне столбца. Backfill
    (демо-сид) передает время, когда факт произошел на самом деле, чтобы relay
    публиковал историю по порядку, а не всё в момент запуска скрипта.
    """
    event = OutboxEvent(event_type=event_type, payload=payload)
    if occurred_at is not None:
        event.occurred_at = occurred_at
    session.add(event)
    return event
