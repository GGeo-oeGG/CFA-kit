"""Воркер аналитики: потребляет доменные события, дедуплицирует, строит проекции.

Доставка at-least-once, поэтому строка дедупликации в процессоре — это контракт,
а не оптимизация. Топология принадлежит потребителю, поэтому очередь и её
dead-letter exchange объявляются здесь, а не в API:

    shop.events (topic) ──#──► analytics.projections (quorum)
                                     │ отклонения / предел доставок
                                     ▼
                              shop.events.dlx (direct)
                                     │ analytics.projections
                                     ▼
                              analytics.projections.dlq (quorum)

Некорректное сообщение отклоняется сразу. Ошибка базы данных временная,
поэтому сообщение возвращается в очередь; предел доставок quorum не даёт
«ядовитому» сообщению зациклиться и отправляет его в DLQ.

Каждое принятое сообщение пишется в одной транзакции: строка дедупликации,
сырое событие в `events` и его проекция. Неизвестные типы событий логируются,
но не проецируются, поэтому новый факт от продюсера не ломает потребителя.

Запуск: python -m app.worker
"""

import asyncio
import contextlib
import logging
import signal
from collections.abc import Awaitable, Callable

import aio_pika
from aio_pika import ExchangeType
from aio_pika.abc import (
    AbstractChannel,
    AbstractIncomingMessage,
    AbstractQueue,
)

from app.config import settings
from app.db import SessionFactory, engine, ensure_schema
from app.processor import EventProcessor, Outcome

logging.basicConfig(
    level=settings.log_level,
    format="%(asctime)s %(levelname)-8s %(name)s %(message)s",
)
log = logging.getLogger("analytics.worker")

EXCHANGE_NAME = "shop.events"
QUEUE_NAME = "analytics.projections"
DLX_NAME = "shop.events.dlx"
DLQ_NAME = "analytics.projections.dlq"
DLQ_ROUTING_KEY = "analytics.projections"
# Очередь quorum считает повторные доставки; после такого числа неудачных
# попыток сообщение уходит в DLQ вместо бесконечных повторов.
DELIVERY_LIMIT = 5


async def declare_topology(channel: AbstractChannel) -> AbstractQueue:
    """Объявить exchange, пару DLX/DLQ и очередь потребителя.

    Идемпотентно: объявления совпадают с тем, что уже есть в брокере, поэтому
    перезапуск не падает. Изменение аргументов существующей очереди требует
    её предварительного удаления (RabbitMQ строго проверяет аргументы).
    """
    exchange = await channel.declare_exchange(EXCHANGE_NAME, ExchangeType.TOPIC, durable=True)

    dlx = await channel.declare_exchange(DLX_NAME, ExchangeType.DIRECT, durable=True)
    dlq = await channel.declare_queue(
        DLQ_NAME,
        durable=True,
        arguments={"x-queue-type": "quorum"},
    )
    await dlq.bind(dlx, routing_key=DLQ_ROUTING_KEY)

    queue = await channel.declare_queue(
        QUEUE_NAME,
        durable=True,
        arguments={
            "x-queue-type": "quorum",
            "x-dead-letter-exchange": DLX_NAME,
            "x-dead-letter-routing-key": DLQ_ROUTING_KEY,
            "x-delivery-limit": DELIVERY_LIMIT,
        },
    )
    await queue.bind(exchange, routing_key="#")
    return queue


def make_handler(
    processor: EventProcessor,
) -> Callable[[AbstractIncomingMessage], Awaitable[None]]:
    async def handle(message: AbstractIncomingMessage) -> None:
        context = {"event_id": message.message_id, "event_type": message.type}
        try:
            outcome = await processor.process(message.body)
        except Exception:  # временный сбой БД/брокера: повторить
            log.exception("event processing failed, requeueing", extra=context)
            await message.nack(requeue=True)
            return

        if outcome is Outcome.malformed:
            log.warning("malformed event sent to DLQ", extra=context)
            await message.reject(requeue=False)
            return

        log.info("event %s", outcome.value, extra=context)
        await message.ack()

    return handle


async def main() -> None:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        # недоступно в Windows, которая используется только для локальной разработки
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, stop.set)

    # Сначала схема: воркер, который не может записывать доставки, не должен потреблять.
    await ensure_schema()
    processor = EventProcessor(SessionFactory)

    log.info("connecting to broker", extra={"queue": QUEUE_NAME})
    connection = await aio_pika.connect_robust(settings.rabbitmq_url)
    async with connection:
        channel = await connection.channel()
        await channel.set_qos(prefetch_count=settings.prefetch)

        queue = await declare_topology(channel)
        await queue.consume(make_handler(processor))

        log.info("worker is consuming, press Ctrl+C to stop", extra={"dlq": DLQ_NAME})
        await stop.wait()

    await engine.dispose()
    log.info("worker stopped")


if __name__ == "__main__":
    asyncio.run(main())
