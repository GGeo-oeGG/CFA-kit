from typing import Any
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Event, OrderFact, ProcessedEvent
from app.processor import EventProcessor, Outcome
from app.worker import make_handler
from tests.factories import (
    cart_item_added_envelope,
    encode,
    order_created_envelope,
    order_paid_envelope,
    product_viewed_envelope,
    user_registered_envelope,
)


def envelope_bytes() -> bytes:
    return encode(order_paid_envelope())


async def _count(
    session_factory: async_sessionmaker[AsyncSession],
    model: type[ProcessedEvent | Event | OrderFact],
) -> int:
    async with session_factory() as session:
        total = await session.scalar(select(func.count()).select_from(model))
    return int(total or 0)


async def test_first_delivery_is_recorded(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    processor = EventProcessor(session_factory)

    assert await processor.process(envelope_bytes()) is Outcome.processed
    assert await _count(session_factory, ProcessedEvent) == 1
    assert await _count(session_factory, Event) == 1


async def test_redelivery_is_deduplicated(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    body = envelope_bytes()
    processor = EventProcessor(session_factory)

    assert await processor.process(body) is Outcome.processed
    assert await processor.process(body) is Outcome.duplicate
    assert await _count(session_factory, ProcessedEvent) == 1
    assert await _count(session_factory, Event) == 1


async def test_distinct_event_ids_are_all_recorded(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    processor = EventProcessor(session_factory)

    assert await processor.process(envelope_bytes()) is Outcome.processed
    assert await processor.process(envelope_bytes()) is Outcome.processed
    assert await _count(session_factory, ProcessedEvent) == 2


async def test_malformed_messages_are_not_recorded(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    processor = EventProcessor(session_factory)

    assert await processor.process(b"{not json") is Outcome.malformed
    assert await processor.process(b'{"event_type": "order.paid"}') is Outcome.malformed
    assert await _count(session_factory, ProcessedEvent) == 0
    assert await _count(session_factory, Event) == 0


async def test_payload_that_breaks_the_contract_is_malformed(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    processor = EventProcessor(session_factory)
    broken: dict[str, Any] = order_paid_envelope(items=[])

    assert await processor.process(encode(broken)) is Outcome.malformed
    assert await _count(session_factory, ProcessedEvent) == 0


async def test_funnel_events_are_validated_and_logged_without_projection(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    processor = EventProcessor(session_factory)
    bodies = [
        encode(product_viewed_envelope()),
        encode(cart_item_added_envelope()),
        encode(order_created_envelope()),
        encode(user_registered_envelope()),
    ]

    for body in bodies:
        assert await processor.process(body) is Outcome.processed

    assert await _count(session_factory, Event) == 4
    # Из событий воронки ничего не проецируется: они — история для запроса
    # воронки, а не факты выручки.
    assert await _count(session_factory, OrderFact) == 0


async def test_session_id_is_optional_in_funnel_payloads(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    envelope = product_viewed_envelope()
    del envelope["payload"]["session_id"]

    assert await EventProcessor(session_factory).process(encode(envelope)) is Outcome.processed
    assert await _count(session_factory, Event) == 1


async def test_a_broken_funnel_payload_is_malformed(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    broken = cart_item_added_envelope()
    broken["payload"]["quantity"] = 0

    assert await EventProcessor(session_factory).process(encode(broken)) is Outcome.malformed
    assert await _count(session_factory, Event) == 0


class FakeMessage:
    """Та часть сообщения aio_pika, к которой обращается обработчик."""

    def __init__(
        self, body: bytes, *, message_id: str | None = None, type: str | None = None
    ) -> None:
        self.body = body
        self.message_id = message_id
        self.type = type
        self.acked = False
        self.rejected = False
        self.requeued: bool | None = None
        self.calls: list[Any] = []

    async def ack(self) -> None:
        self.acked = True
        self.calls.append("ack")

    async def nack(self, *, requeue: bool) -> None:
        self.requeued = requeue
        self.calls.append("nack")

    async def reject(self, *, requeue: bool) -> None:
        self.rejected = True
        self.requeued = requeue
        self.calls.append("reject")


async def test_handler_acks_a_processed_event(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    handler = make_handler(EventProcessor(session_factory))
    message = FakeMessage(envelope_bytes(), message_id=str(uuid4()), type="order.paid")

    await handler(message)  # type: ignore[arg-type]

    assert message.acked
    assert message.calls == ["ack"]


async def test_handler_dead_letters_a_malformed_event(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    handler = make_handler(EventProcessor(session_factory))
    message = FakeMessage(b"not-an-envelope")

    await handler(message)  # type: ignore[arg-type]

    assert message.rejected
    assert message.requeued is False
    assert message.calls == ["reject"]
