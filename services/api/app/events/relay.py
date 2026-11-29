"""Транзакционный outbox relay.

Обработчик запроса не обращается к брокеру: он коммитит бизнес-изменение и
строку outbox одновременно. Этот модуль в фоне превращает закоммиченные
строки в опубликованные сообщения.

Важны два свойства:

* Строка получает `published_at` только после подтверждения публикации RabbitMQ.
  Если процесс умрет между подтверждением и коммитом, строка будет опубликована
  повторно; потребители дедуплицируют по `event_id`, поэтому это безопасно.
* Пакет выбирается через `FOR UPDATE SKIP LOCKED`, поэтому несколько реплик API
  могут запустить relay одновременно без согласования между собой.

Relay работает как задача lifespan внутри процесса API. Outbox служит буфером:
отказ брокера задерживает аналитику, но не отклоняет заказы.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from dataclasses import dataclass
from typing import Protocol

import aio_pika
from aio_pika import DeliveryMode, ExchangeType, Message
from aio_pika.abc import AbstractExchange, AbstractRobustConnection
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.db.session import engine
from app.events.envelope import EventEnvelope
from app.events.models import OutboxEvent, utcnow

log = logging.getLogger(__name__)

EXCHANGE_NAME = "shop.events"


class Publisher(Protocol):
    """Та часть брокера, которая нужна relay; в тестах достаточно заглушки."""

    async def publish(self, event: OutboxEvent, body: bytes) -> None: ...


class AmqpPublisher:
    """Публикует постоянные сообщения в topic exchange и ждет подтверждений."""

    def __init__(self, exchange: AbstractExchange) -> None:
        self._exchange = exchange

    async def publish(self, event: OutboxEvent, body: bytes) -> None:
        await self._exchange.publish(
            Message(
                body=body,
                content_type="application/json",
                delivery_mode=DeliveryMode.PERSISTENT,
                message_id=str(event.id),
                timestamp=event.occurred_at,
                type=event.event_type,
                app_id=settings.service_name,
            ),
            routing_key=event.event_type,
            mandatory=True,
        )


def envelope_body(event: OutboxEvent) -> bytes:
    """Оборачивает строку outbox в общую для всех событий обертку."""
    envelope = EventEnvelope(
        event_id=event.id,
        event_type=event.event_type,
        occurred_at=event.occurred_at,
        payload=event.payload,
    )
    return envelope.model_dump_json().encode()


@dataclass(frozen=True, slots=True)
class BatchResult:
    published: int
    failed: bool


async def publish_batch(
    session_factory: async_sessionmaker[AsyncSession],
    publisher: Publisher,
    *,
    batch_size: int,
) -> BatchResult:
    """Опубликовать один пакет и закоммитить служебные изменения.

    Блокировки строк удерживаются до коммита после подтверждения брокером, поэтому
    параллельный relay пропускает эти строки, а не публикует их дважды. Неудачная
    публикация прерывает пакет, увеличивает `attempts` и оставляет строку
    неопубликованной до следующего тика.
    """
    published = 0
    async with session_factory() as session, session.begin():
        rows = (
            await session.scalars(
                select(OutboxEvent)
                .where(OutboxEvent.published_at.is_(None))
                .order_by(OutboxEvent.occurred_at)
                .limit(batch_size)
                .with_for_update(skip_locked=True)
            )
        ).all()

        for row in rows:
            try:
                await publisher.publish(row, envelope_body(row))
            except Exception:  # ошибка брокера не должна останавливать relay
                row.attempts += 1
                log.warning(
                    "outbox publish failed",
                    extra={
                        "event_id": str(row.id),
                        "event_type": row.event_type,
                        "attempts": row.attempts,
                    },
                    exc_info=True,
                )
                return BatchResult(published=published, failed=True)
            row.published_at = utcnow()
            published += 1

    return BatchResult(published=published, failed=False)


async def count_unpublished() -> int | None:
    """Очередь outbox для `/ready`. None означает, что подсчет завершился ошибкой."""
    try:
        async with engine.connect() as conn:
            count = await conn.scalar(
                select(func.count())
                .select_from(OutboxEvent)
                .where(OutboxEvent.published_at.is_(None))
            )
    except Exception:  # проверка не должна выбрасывать исключения
        log.warning("outbox backlog unavailable", exc_info=True)
        return None
    return int(count or 0)


class OutboxRelay:
    """Фоновый цикл публикации с собственным надежным соединением с RabbitMQ."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        amqp_url: str,
        batch_size: int,
        poll_interval: float,
        retry_interval: float,
        shutdown_timeout: float = 10.0,
    ) -> None:
        self._session_factory = session_factory
        self._amqp_url = amqp_url
        self._batch_size = batch_size
        self._poll_interval = poll_interval
        self._retry_interval = retry_interval
        self._shutdown_timeout = shutdown_timeout
        self._stop = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._connection: AbstractRobustConnection | None = None
        self._publisher: AmqpPublisher | None = None
        self._failure_streak = 0

    @property
    def connected(self) -> bool:
        return (
            self._connection is not None
            and not self._connection.is_closed
            and self._publisher is not None
        )

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def start(self) -> None:
        self._task = asyncio.create_task(self.run(), name="outbox-relay")

    async def stop(self) -> None:
        self._stop.set()
        task = self._task
        if task is not None:
            try:
                await asyncio.wait_for(task, timeout=self._shutdown_timeout)
            except TimeoutError:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            except Exception:  # завершение не должно маскировать настоящую ошибку
                log.exception("outbox relay stopped with an error")
            self._task = None
        if self._connection is not None:
            with contextlib.suppress(Exception):
                await self._connection.close()
        self._connection = None
        self._publisher = None
        log.info("outbox relay stopped")

    async def run(self) -> None:
        while not self._stop.is_set():
            publisher = self._publisher
            if not self.connected or publisher is None:
                await self._connect()
                publisher = self._publisher
                if publisher is None:
                    await self._sleep(self._retry_delay())
                    continue

            try:
                result = await publish_batch(
                    self._session_factory,
                    publisher,
                    batch_size=self._batch_size,
                )
            except Exception:  # не прерывать цикл, повторить пакет
                log.exception("outbox batch failed")
                await self._sleep(self._retry_delay())
                continue

            if result.failed:
                await self._sleep(self._retry_delay())
            elif result.published == 0:
                self._failure_streak = 0
                await self._sleep(self._poll_interval)
            else:
                self._failure_streak = 0

    async def _connect(self) -> None:
        try:
            self._connection = await aio_pika.connect_robust(self._amqp_url)
            channel = await self._connection.channel(publisher_confirms=True)
            exchange = await channel.declare_exchange(
                EXCHANGE_NAME, ExchangeType.TOPIC, durable=True
            )
        except Exception:  # брокер мог еще не подняться
            log.warning("outbox relay could not connect to the broker", exc_info=True)
            if self._connection is not None:
                await self._connection.close()
            self._connection = None
            self._publisher = None
            return

        self._publisher = AmqpPublisher(exchange)
        self._failure_streak = 0
        log.info("outbox relay connected", extra={"exchange": EXCHANGE_NAME})

    def _retry_delay(self) -> float:
        self._failure_streak += 1
        multiplier = 1 << min(self._failure_streak - 1, 3)
        return self._retry_interval * multiplier

    async def _sleep(self, seconds: float) -> None:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._stop.wait(), timeout=seconds)
