import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from jsonschema import validate
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.events.models import OutboxEvent
from app.events.relay import BatchResult, publish_batch
from tests.conftest import load_contract


class FakePublisher:
    """Собирает конверты и может имитировать отказ брокера в приёме события."""

    def __init__(self, fail_on: set[UUID] | None = None) -> None:
        self.calls: list[tuple[OutboxEvent, bytes]] = []
        self.fail_on = fail_on or set()

    async def publish(self, event: OutboxEvent, body: bytes) -> None:
        if event.id in self.fail_on:
            raise RuntimeError("broker refused the publish")
        self.calls.append((event, body))


def _order_paid_payload() -> dict[str, Any]:
    return {
        "order_id": str(uuid4()),
        "user_id": str(uuid4()),
        "amount_minor": 2598,
        "currency": "EUR",
        "items": [
            {
                "product_id": str(uuid4()),
                "category": "ceramics",
                "quantity": 2,
                "unit_price_minor": 1299,
            }
        ],
    }


async def _add_event(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    occurred_at: datetime | None = None,
) -> OutboxEvent:
    async with session_factory() as session:
        event = OutboxEvent(
            event_type="order.paid",
            payload=_order_paid_payload(),
            occurred_at=occurred_at or datetime.now(UTC),
        )
        session.add(event)
        await session.commit()
        return event


async def _stored(
    session_factory: async_sessionmaker[AsyncSession],
) -> list[OutboxEvent]:
    async with session_factory() as session:
        return list(
            (await session.scalars(select(OutboxEvent).order_by(OutboxEvent.occurred_at))).all()
        )


async def test_publish_batch_sends_envelopes_and_marks_rows(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    await _add_event(session_factory)
    await _add_event(session_factory)
    publisher = FakePublisher()

    result = await publish_batch(session_factory, publisher, batch_size=10)

    assert result == BatchResult(published=2, failed=False)
    assert len(publisher.calls) == 2

    rows = await _stored(session_factory)
    assert all(row.published_at is not None for row in rows)
    assert [row.attempts for row in rows] == [0, 0]

    schema = load_contract("order.paid.json")
    for event, body in publisher.calls:
        envelope = json.loads(body)
        assert envelope["event_id"] == str(event.id)
        assert envelope["event_type"] == "order.paid"
        assert envelope["schema_version"] == 1
        assert envelope["producer"] == "api"
        validate(instance=envelope, schema=schema)


async def test_a_failed_publish_keeps_the_row_for_the_next_tick(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    now = datetime.now(UTC)
    good = await _add_event(session_factory, occurred_at=now)
    bad = await _add_event(session_factory, occurred_at=now + timedelta(seconds=1))
    publisher = FakePublisher(fail_on={bad.id})

    result = await publish_batch(session_factory, publisher, batch_size=10)

    # Пакет останавливается на первой ошибке; предыдущая строка уже зафиксирована.
    assert result == BatchResult(published=1, failed=True)
    rows = {row.id: row for row in await _stored(session_factory)}
    assert rows[good.id].published_at is not None
    assert rows[bad.id].published_at is None
    assert rows[bad.id].attempts == 1

    # Следующий тик повторяет попытку, и успех не сбрасывает счётчик повторов.
    retry = FakePublisher()
    result = await publish_batch(session_factory, retry, batch_size=10)
    assert result == BatchResult(published=1, failed=False)
    rows = {row.id: row for row in await _stored(session_factory)}
    assert rows[bad.id].published_at is not None
    assert rows[bad.id].attempts == 1


async def test_published_rows_are_not_published_again(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    await _add_event(session_factory)
    await publish_batch(session_factory, FakePublisher(), batch_size=10)

    publisher = FakePublisher()
    result = await publish_batch(session_factory, publisher, batch_size=10)

    assert result == BatchResult(published=0, failed=False)
    assert publisher.calls == []


async def test_empty_outbox_is_a_no_op(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    result = await publish_batch(session_factory, FakePublisher(), batch_size=10)

    assert result == BatchResult(published=0, failed=False)
