"""Обработка сообщений: доставка at-least-once, дедупликация по `event_id`.

Важен порядок: вставить строку дедупликации, записать сырое событие и его
проекцию, зафиксировать транзакцию, затем подтвердить (ack). Если воркер
упадёт после фиксации, но до ack, RabbitMQ доставит сообщение повторно; вторая
вставка вызовет конфликт, и повторная доставка будет пропущена. Подтверждение
до записи привело бы к потере события при сбое.

Некорректный конверт или payload, не соответствующий контракту, отклоняется до
всякой записи, поэтому сообщение можно отправить в DLQ, не отравляя очередь.
События воронки тоже проверяются, хотя пока ничто из них не проецируется.
"""

import logging
from enum import StrEnum

from pydantic import ValidationError
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Event, ProcessedEvent
from app.projections import MalformedPayload, apply, parse_payload
from app.schemas import IncomingEvent

log = logging.getLogger("analytics.processor")


class Outcome(StrEnum):
    processed = "processed"
    duplicate = "duplicate"
    malformed = "malformed"


class EventProcessor:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def process(self, body: bytes) -> Outcome:
        """Записать одну доставку. Ошибки базы данных пробрасываются: они временные.

        Некорректное сообщение — ошибка постоянная, поэтому оно сообщается
        вызывающему для отклонения в DLQ, а не повторяется бесконечно.
        """
        envelope = self._parse(body)
        if envelope is None:
            return Outcome.malformed

        try:
            parse_payload(envelope)
        except MalformedPayload as exc:
            log.warning("payload does not match its contract: %s", exc)
            return Outcome.malformed

        async with self._session_factory() as session, session.begin():
            statement = (
                insert(ProcessedEvent)
                .values(
                    event_id=envelope.event_id,
                    event_type=envelope.event_type,
                    occurred_at=envelope.occurred_at,
                )
                .on_conflict_do_nothing(index_elements=["event_id"])
                .returning(ProcessedEvent.event_id)
            )
            inserted = await session.scalar(statement)
            if inserted is None:
                return Outcome.duplicate

            session.add(
                Event(
                    event_id=envelope.event_id,
                    event_type=envelope.event_type,
                    schema_version=envelope.schema_version,
                    occurred_at=envelope.occurred_at,
                    producer=envelope.producer,
                    payload=envelope.payload,
                )
            )
            # Известные payload проверены выше; неизвестные типы событий
            # сохраняются в логе, и пока никто их не проецирует.
            await apply(session, envelope)

        return Outcome.processed

    @staticmethod
    def _parse(body: bytes) -> IncomingEvent | None:
        try:
            return IncomingEvent.model_validate_json(body)
        except ValidationError as exc:
            log.warning("malformed event rejected: %s", exc)
            return None
