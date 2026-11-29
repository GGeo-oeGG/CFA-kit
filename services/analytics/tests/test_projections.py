"""Поведение проекций: факты — upsert, replay сходится, плохие строки пропускаются."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Event, OrderFact, OrderItemFact, ProcessedEvent
from app.processor import EventProcessor, Outcome
from app.projections import RebuildStats, rebuild
from tests.factories import encode, order_paid_envelope


async def _scalar_count(session_factory: async_sessionmaker[AsyncSession], model: type[Any]) -> int:
    async with session_factory() as session:
        total = await session.scalar(select(func.count()).select_from(model))
    return int(total or 0)


async def _revenue(
    session_factory: async_sessionmaker[AsyncSession], order_id: UUID
) -> tuple[int, int] | None:
    async with session_factory() as session:
        fact = await session.get(OrderFact, order_id)
        if fact is None:
            return None
        return fact.amount_minor, fact.unit_count


async def test_order_paid_writes_a_fact_and_its_lines(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    envelope = order_paid_envelope(amount_minor=2598)
    order_id = UUID(envelope["payload"]["order_id"])

    assert await EventProcessor(session_factory).process(encode(envelope)) is Outcome.processed

    assert await _revenue(session_factory, order_id) == (2598, 2)
    assert await _scalar_count(session_factory, OrderFact) == 1
    assert await _scalar_count(session_factory, OrderItemFact) == 1

    async with session_factory() as session:
        fact = await session.get(OrderFact, order_id)
        assert fact is not None
        assert fact.currency == "EUR"
        assert fact.event_id == UUID(envelope["event_id"])
        assert fact.item_count == 1


async def test_redelivery_does_not_double_revenue(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    body = encode(order_paid_envelope(amount_minor=2598))
    processor = EventProcessor(session_factory)

    assert await processor.process(body) is Outcome.processed
    assert await processor.process(body) is Outcome.duplicate

    async with session_factory() as session:
        revenue = await session.scalar(select(func.sum(OrderFact.amount_minor)))
    assert revenue == 2598


async def test_new_event_for_the_same_order_updates_the_projection(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Replay исправленного факта должен заменять, а не добавлять."""
    order_id = uuid4()
    product_id = uuid4()
    first = order_paid_envelope(order_id=order_id, product_id=product_id, amount_minor=2598)
    corrected = order_paid_envelope(order_id=order_id, product_id=product_id, amount_minor=1998)
    processor = EventProcessor(session_factory)

    assert await processor.process(encode(first)) is Outcome.processed
    assert await processor.process(encode(corrected)) is Outcome.processed

    assert await _scalar_count(session_factory, OrderFact) == 1
    assert await _scalar_count(session_factory, OrderItemFact) == 1
    assert await _revenue(session_factory, order_id) == (1998, 2)


async def test_unknown_event_type_is_logged_but_not_projected(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    envelope = order_paid_envelope()
    envelope["event_type"] = "coupon.redeemed"
    envelope["payload"] = {"code": "WELCOME-10"}

    assert await EventProcessor(session_factory).process(encode(envelope)) is Outcome.processed
    assert await _scalar_count(session_factory, Event) == 1
    assert await _scalar_count(session_factory, OrderFact) == 0


async def test_rebuild_reproduces_the_same_projections(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    processor = EventProcessor(session_factory)
    first = order_paid_envelope(amount_minor=1000)
    second = order_paid_envelope(
        amount_minor=2500,
        occurred_at=datetime.now(UTC) + timedelta(days=1),
    )
    assert await processor.process(encode(first)) is Outcome.processed
    assert await processor.process(encode(second)) is Outcome.processed

    async with session_factory() as session:
        before = await session.scalar(select(func.sum(OrderFact.amount_minor)))

    stats = await rebuild(session_factory)
    assert stats == RebuildStats(events=2, projected=2, ignored=0, skipped=0)

    async with session_factory() as session:
        after = await session.scalar(select(func.sum(OrderFact.amount_minor)))
        lines = await session.scalar(select(func.count()).select_from(OrderItemFact))
    assert after == before == 3500
    assert lines == 2

    # Replay идемпотентен: двойной запуск ничего не должен удваивать.
    await rebuild(session_factory)
    async with session_factory() as session:
        again = await session.scalar(select(func.sum(OrderFact.amount_minor)))
    assert again == 3500


async def test_rebuild_skips_a_bad_row_without_losing_good_ones(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    good = order_paid_envelope(amount_minor=2598)
    assert await EventProcessor(session_factory).process(encode(good)) is Outcome.processed

    # Строка, попавшая в лог, но чей payload больше не соответствует контракту.
    async with session_factory() as session, session.begin():
        session.add(
            Event(
                event_id=uuid4(),
                event_type="order.paid",
                schema_version=1,
                occurred_at=datetime.now(UTC),
                producer="api",
                payload={"order_id": "not-a-uuid"},
            )
        )

    stats = await rebuild(session_factory)
    assert stats == RebuildStats(events=2, projected=1, ignored=0, skipped=1)

    async with session_factory() as session:
        revenue = await session.scalar(select(func.sum(OrderFact.amount_minor)))
        processed = await session.scalar(select(func.count()).select_from(ProcessedEvent))
    assert revenue == 2598
    # Журнал дедупликации — не проекция: replay не должен его переписывать.
    assert processed == 1
